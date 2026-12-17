"""Exercise the documented release check, including report retention on exit 1."""

import json
from collections import Counter
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "revision-gate"


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "requires a POSIX Bash runner")
class RevisionGate(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="gutter release ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.snapshots = self.root / "field manual"
        self.env = os.environ.copy()
        if not self.env.get("GUTTER_TEST_BIN"):
            launcher = self.root / "source gutter"
            launcher.write_text(
                "#!/bin/sh\nexec " + shlex.join([sys.executable, str(ROOT / "gutter.py")])
                + ' "$@"\n', encoding="utf-8",
            )
            launcher.chmod(0o700)
            self.env["GUTTER_TEST_BIN"] = str(launcher)
        subprocess.run([sys.executable, str(EXAMPLE / "make_manual.py"), str(self.snapshots)],
                       cwd=self.root, capture_output=True, check=True, timeout=15)

    def gate(self, revision, folder="artifacts", wrong=None):
        old = self.snapshots / "baseline" / "manifest.json"
        new = self.snapshots / revision / "manifest.json"
        target = self.root / folder
        env = dict(self.env, GUTTER=wrong or self.env["GUTTER_TEST_BIN"])
        run = subprocess.run(["bash", str(EXAMPLE / "run.sh"), str(old), str(new), str(target)],
                             cwd=self.root, env=env, capture_output=True, text=True, timeout=30)
        return run, target

    def test_link_rename_fails_and_keeps_exact_reports(self):
        baseline = self.snapshots / "baseline" / "index.xml"
        candidate = self.snapshots / "candidate" / "index.xml"
        self.assertEqual(baseline.read_bytes(), candidate.read_bytes())
        run, paths = self.gate("candidate")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.stderr, (paths / "summary.txt").read_text())
        self.assertIn("1 introduced, 1 persisting, 1 resolved; 1 of 14 documents affected", run.stderr)
        self.assertIn('"index.xml": 1 introduced (missing-target: 1)', run.stderr)
        self.assertNotIn("service/diagnostics.xml", run.stderr)
        self.assertEqual({p.name for p in paths.iterdir()}, {"changes.json", "changes.sarif", "summary.txt"})
        report = json.loads((paths / "changes.json").read_bytes())
        self.assertEqual(report["format"], 7)
        documents = {d["path"]: d["report"] for d in report["documents"]}
        self.assertEqual(list(documents), sorted(documents))
        source = documents["index.xml"]["introduced"]
        finding, = source
        self.assertEqual((finding["code"], finding["target-path"], finding["target"]),
                         ("missing-target", "service/setup.xml", "sync-clock"))
        line, = finding["lines"]
        self.assertIn('service/setup.xml#sync-clock', candidate.read_text().splitlines()[line - 1])
        results = json.loads((paths / "changes.sarif").read_bytes())["runs"][0]["results"]
        by_state = {r["baselineState"]: r for r in results}
        self.assertEqual(len(results), 3)
        self.assertEqual(set(by_state), {"new", "unchanged", "absent"})
        self.assertEqual(by_state["new"]["locations"][0]["physicalLocation"],
                         {"artifactLocation": {"uri": "index.xml"}, "region": {"startLine": line}})
        absent = by_state["absent"]
        self.assertNotIn("locations", absent)
        baseline_source = absent["properties"]["gutterBaselineSource"]
        self.assertEqual(baseline_source["uri"], "service/diagnostics.xml")
        old_line, = baseline_source["lines"]
        old_diagnostics = self.snapshots / "baseline" / baseline_source["uri"]
        self.assertIn('linkend="signal-reference"', old_diagnostics.read_text().splitlines()[old_line - 1])
        self.assertNotIn(str(self.root), (paths / "changes.sarif").read_text())

    def test_repair_passes_with_existing_findings_and_retains_evidence(self):
        run, paths = self.gate("repaired")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("0 introduced, 1 persisting, 1 resolved", run.stderr)
        artifacts = {p.name: p.read_bytes() for p in paths.iterdir()}
        self.assertEqual(set(artifacts), {"changes.json", "changes.sarif", "summary.txt"})
        again, _ = self.gate("candidate")
        self.assertEqual(again.returncode, 2, again.stderr)
        self.assertEqual({p.name: p.read_bytes() for p in paths.iterdir()}, artifacts)

    def test_invalid_current_snapshot_retains_only_the_failure_log(self):
        run, paths = self.gate("does not exist")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual([p.name for p in paths.iterdir()], ["summary.txt"])
        self.assertIn("current corpus", run.stderr)
        self.assertIn("no reports saved", run.stderr)

    def test_scale_fixture_preserves_every_occurrence_when_summary_is_capped(self):
        self.snapshots = self.root / "large manual"
        generated = subprocess.run(
            [sys.executable, str(EXAMPLE / "make_manual.py"), "--stress", str(self.snapshots)],
            cwd=self.root, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(generated.returncode, 0, generated.stderr)
        relative = "appendices/station-01.xml"
        baseline = self.snapshots / "baseline" / relative
        candidate = self.snapshots / "candidate" / relative
        self.assertEqual(baseline.read_bytes(), candidate.read_bytes())
        run, reports = self.gate("candidate")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("19 introduced, 1729 persisting, 1 resolved; 19 of 32 documents affected", run.stderr)
        self.assertIn("11 more affected documents; see JSON for details", run.stderr)
        native = json.loads((reports / "changes.json").read_bytes())
        documents = {doc["path"]: doc["report"] for doc in native["documents"]}
        self.assertEqual(len(documents), 32)
        affected = {name for name, entry in documents.items() if entry["introduced"]}
        self.assertEqual(affected, {"index.xml"} | {
            f"appendices/station-{index:02d}.xml" for index in range(1, 19)
        })
        self.assertEqual(len(documents[relative]["persisting"]), 96)
        self.assertEqual(len({tuple(finding["lines"]) for finding in documents[relative]["persisting"]}), 96)
        log = json.loads((reports / "changes.sarif").read_bytes())
        states = Counter(item["baselineState"] for item in log["runs"][0]["results"])
        self.assertEqual(states, {"new": 19, "unchanged": 1729, "absent": 1})
        # Reverse manifest order in both snapshots without changing any XML.
        for rev in ("candidate", "baseline"):
            path = self.snapshots / rev / "manifest.json"
            manifest = json.loads(path.read_bytes())
            manifest["documents"].reverse()
            path.write_text(json.dumps(manifest), encoding="utf-8")
        repeated, second = self.gate("candidate", folder="artifacts again")
        self.assertEqual(repeated.returncode, 1, repeated.stderr)
        for name in ("changes.json", "changes.sarif", "summary.txt"):
            self.assertEqual((reports / name).read_bytes(), (second / name).read_bytes())
        repaired, _ = self.gate("repaired", folder="repaired artifacts")
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertIn("0 introduced, 1729 persisting, 1 resolved", repaired.stderr)

    def test_gate_invokes_the_audit_once(self):
        calls = self.root / "audit calls"
        wrapped = self.root / "counted gutter"
        wrapped.write_text(
            "#!/bin/bash\nprintf 'audit\\n' >> " + shlex.quote(str(calls))
            + "\nexec " + shlex.quote(self.env["GUTTER_TEST_BIN"]) + ' "$@"\n',
            encoding="utf-8",
        )
        wrapped.chmod(0o700)
        run, paths = self.gate("candidate", wrong=str(wrapped))
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(calls.read_text().splitlines(), ["audit"])
        self.assertTrue((paths / "changes.json").is_file())
        self.assertTrue((paths / "changes.sarif").is_file())

    def test_missing_sidecar_cannot_leave_partial_artifacts(self):
        fake = self.root / "json without sidecar"
        fake.write_text('#!/bin/bash\nprintf "{}\\n"\n', encoding="utf-8")
        fake.chmod(0o700)
        run, paths = self.gate("candidate", wrong=str(fake))
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual([p.name for p in paths.iterdir()], ["summary.txt"])
        self.assertIn("no reports saved", run.stderr)


if __name__ == "__main__":
    unittest.main()
