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

    def test_nested_corpus_gate_uses_checkout_relative_sarif_paths(self):
        old = self.snapshots / "baseline" / "manifest.json"
        new = self.snapshots / "candidate" / "manifest.json"
        output = self.root / "nested artifacts"
        result = subprocess.run(
            ["bash", str(EXAMPLE / "run.sh"), "--sarif-prefix=docs & notes/manual",
             str(old), str(new), str(output)],
            cwd=self.root, env={**self.env, "GUTTER": self.env["GUTTER_TEST_BIN"]},
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        findings = json.loads((output / "changes.sarif").read_bytes())["runs"][0]["results"]
        by_state = {finding["baselineState"]: finding for finding in findings}
        location = by_state["new"]["locations"][0]["physicalLocation"]
        self.assertEqual(location["artifactLocation"]["uri"], "docs%20%26%20notes/manual/index.xml")
        resolved = by_state["absent"]
        self.assertNotIn("locations", resolved)
        self.assertEqual(resolved["properties"]["gutterBaselineSource"]["uri"],
                         "docs%20%26%20notes/manual/service/diagnostics.xml")
        report = json.loads((output / "changes.json").read_bytes())
        self.assertIn("index.xml", {item["path"] for item in report["documents"]})
        self.assertIn('"index.xml": 1 introduced', result.stderr)

    def test_introduced_only_gate_preserves_full_evidence_for_both_exit_codes(self):
        baseline = self.snapshots / "baseline" / "manifest.json"
        for revision, status in (("candidate", 1), ("repaired", 0)):
            with self.subTest(revision=revision):
                default, complete = self.gate(revision, folder=f"{revision}-complete")
                output = self.root / f"{revision}-filtered"
                run = subprocess.run(
                    ["bash", str(EXAMPLE / "run.sh"), "--sarif-prefix=docs & notes",
                     "--sarif-introduced-only", str(baseline),
                     str(self.snapshots / revision / "manifest.json"), str(output)],
                    cwd=self.root, env={**self.env, "GUTTER": self.env["GUTTER_TEST_BIN"]},
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(run.returncode, status, run.stderr)
                self.assertEqual((default.returncode, default.stderr), (status, run.stderr))
                for name in ("changes.json", "summary.txt"):
                    self.assertEqual((output / name).read_bytes(), (complete / name).read_bytes())
                results = json.loads((output / "changes.sarif").read_bytes())["runs"][0]["results"]
                self.assertEqual(len(results), status)
                if results:
                    self.assertEqual(results[0]["baselineState"], "new")
                    location = results[0]["locations"][0]["physicalLocation"]
                    self.assertEqual(location["artifactLocation"], {"uri": "docs%20%26%20notes/index.xml"})

    def test_standalone_gate_filters_annotations_with_an_explicit_path(self):
        xml = '<article xmlns="http://docbook.org/ns/docbook"><para>{}</para></article>'
        old, current = self.root / "old.xml", self.root / "current.xml"
        old.write_text(xml.format('<xref linkend="known-debt"/>'), encoding="utf-8")
        current.write_text(xml.format('<xref linkend="known-debt"/><xref linkend="new"/>'),
                           encoding="utf-8")
        output = self.root / "standalone filtered"
        run = subprocess.run(
            ["bash", str(EXAMPLE / "run.sh"), "--single", "--sarif-path=manual/chapter.xml",
             "--sarif-introduced-only", str(old), str(current), str(output)],
            cwd=self.root, env={**self.env, "GUTTER": self.env["GUTTER_TEST_BIN"]},
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 1, run.stderr)
        native = json.loads((output / "changes.json").read_bytes())
        self.assertEqual([entry["target"] for entry in native["persisting"]], ["known-debt"])
        finding, = json.loads((output / "changes.sarif").read_bytes())["runs"][0]["results"]
        self.assertEqual(finding["baselineState"], "new")
        location = finding["locations"][0]["physicalLocation"]
        self.assertEqual(location["artifactLocation"], {"uri": "manual/chapter.xml"})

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

    @unittest.skipUnless(shutil.which("git"), "requires Git for committed snapshots")
    def test_gate_compares_committed_snapshots_not_the_callers_worktree(self):
        repo = self.root / "manual repo"
        repo.mkdir()
        git_env = {
            **self.env,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }

        def git(*args):
            return subprocess.run(
                ["git", "-c", "user.name=Gutter Fixture",
                 "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", *args],
                cwd=repo, env=git_env, check=True, capture_output=True, text=True,
                timeout=15,
            ).stdout.strip()

        git("init", "-q")

        def commit_snapshot(revision):
            for item in repo.iterdir():
                if item.name == ".git":
                    continue
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
            shutil.copytree(self.snapshots / revision, repo, dirs_exist_ok=True)
            # Keep the same manifest bytes across revisions; only the XML changes.
            shutil.copyfile(self.snapshots / "baseline" / "manifest.json", repo / "manifest.json")
            git("add", "-A")
            git("commit", "-qm", revision)
            return git("rev-parse", "HEAD")

        base = commit_snapshot("baseline")
        broken = commit_snapshot("candidate")
        fixed = commit_snapshot("repaired")
        self.assertEqual(git("diff", "--name-only", base, broken).splitlines(),
                         ["service/diagnostics.xml", "service/setup.xml"])
        (repo / "index.xml").write_text("not even XML", encoding="utf-8")
        baseline = self.root / "pinned baseline"
        git("worktree", "add", "--quiet", "--detach", str(baseline), base)
        expected = ((broken, 1, 1), (fixed, 0, 0))
        for ref, exit_code, introduced in expected:
            with self.subTest(ref=ref):
                current = self.root / f"pinned current {exit_code}"
                artifacts = self.root / f"artifacts {exit_code}"
                git("worktree", "add", "--quiet", "--detach", str(current), ref)
                result = subprocess.run(
                    ["bash", str(EXAMPLE / "run.sh"), str(baseline / "manifest.json"),
                     str(current / "manifest.json"), str(artifacts)],
                    cwd=repo, env={**self.env, "GUTTER": self.env["GUTTER_TEST_BIN"]},
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, exit_code, result.stderr)
                report = json.loads((artifacts / "changes.json").read_bytes())
                source = next(d["report"] for d in report["documents"] if d["path"] == "index.xml")
                self.assertEqual(len(source["introduced"]), introduced)
                self.assertIn(f"{introduced} introduced, 1 persisting, 1 resolved", result.stderr)
        self.assertEqual((repo / "index.xml").read_text(), "not even XML")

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

    def single_gate(self, old, current, folder):
        reports = self.root / folder
        run = subprocess.run(
            ["bash", str(EXAMPLE / "run.sh"), "--single", old, current, str(reports)],
            cwd=self.root, env={**self.env, "GUTTER": self.env["GUTTER_TEST_BIN"]},
            capture_output=True, text=True, timeout=30,
        )
        return run, reports

    def test_single_manual_gate_matches_summary_and_retains_both_reports(self):
        original = (ROOT / "tests" / "fixtures" / "manual.xml").read_text(encoding="utf-8")
        # Keep the original pointer and rename its destination, just as a
        # documentation-only change might do. Test option-like input names.
        (self.root / "-baseline manual.xml").write_text(original, encoding="utf-8")
        (self.root / "-candidate #manual.xml").write_text(
            original.replace('xml:id="sync-clock"', 'xml:id="renamed-clock"'), encoding="utf-8",
        )
        run, reports = self.single_gate("-baseline manual.xml", "-candidate #manual.xml", "one")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.stderr, (reports / "summary.txt").read_text())
        self.assertEqual({p.name for p in reports.iterdir()},
                         {"changes.json", "changes.sarif", "summary.txt"})
        native = json.loads((reports / "changes.json").read_bytes())
        self.assertEqual(native["format"], 5)
        finding, = native["introduced"]
        self.assertEqual((finding["code"], finding["target"]), ("missing-target", "sync-clock"))
        line, = finding["lines"]
        result, = json.loads((reports / "changes.sarif").read_bytes())["runs"][0]["results"]
        self.assertEqual(result["baselineState"], "new")
        self.assertEqual(result["locations"][0]["physicalLocation"],
                         {"artifactLocation": {"uri": "-candidate%20%23manual.xml"},
                          "region": {"startLine": line}})
        repaired, _ = self.single_gate("-baseline manual.xml", "-baseline manual.xml", "repaired")
        self.assertEqual(repaired.returncode, 0, repaired.stderr)

    def test_single_gate_can_report_one_logical_path_for_detached_snapshots(self):
        for name, target in (("before", "old-missing"), ("after", "new-missing")):
            file = self.root / name / "manual.xml"
            file.parent.mkdir()
            file.write_text(
                '<article xmlns="http://docbook.org/ns/docbook">\n'
                f'<para><xref linkend="{target}"/></para>\n</article>',
                encoding="utf-8",
            )
        reports = self.root / "one detached manual"
        run = subprocess.run(
            ["bash", str(EXAMPLE / "run.sh"), "--single", "--sarif-path=docs & notes/manual.xml",
             "before/manual.xml", "after/manual.xml", str(reports)],
            cwd=self.root, env={**self.env, "GUTTER": self.env["GUTTER_TEST_BIN"]},
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 1, run.stderr)
        results = json.loads((reports / "changes.sarif").read_bytes())["runs"][0]["results"]
        by_state = {finding["baselineState"]: finding for finding in results}
        expected = "docs%20%26%20notes/manual.xml"
        current = by_state["new"]["locations"][0]["physicalLocation"]
        self.assertEqual(current,
                         {"artifactLocation": {"uri": expected}, "region": {"startLine": 2}})
        old = by_state["absent"]
        self.assertNotIn("locations", old)
        self.assertEqual(old["properties"]["gutterBaselineSource"],
                         {"uri": expected, "lines": [2]})
        native = json.loads((reports / "changes.json").read_bytes())
        self.assertEqual([f["target"] for f in native["introduced"]], ["new-missing"])
        self.assertEqual([f["target"] for f in native["resolved"]], ["old-missing"])

    def test_single_manual_input_error_keeps_only_failure_log(self):
        fixture = ROOT / "tests" / "fixtures" / "manual.xml"
        run, reports = self.single_gate(str(fixture), "missing.xml", "failure")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual([p.name for p in reports.iterdir()], ["summary.txt"])
        self.assertIn("missing.xml", run.stderr)
        self.assertIn("no reports saved", run.stderr)


if __name__ == "__main__":
    unittest.main()
