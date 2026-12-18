"""Corpus source lines must belong to the logical source path and its revision."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_corpus import ROOT, article


class CorpusSourceLines(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def make_revision(self, name, files):
        folder = self.root / name
        for path, body in files.items():
            file = folder / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(article(body).encode("utf-8"))
        manifest = folder / "manifest.json"
        manifest.write_text(json.dumps({"documents": list(files)}), encoding="utf-8")
        return manifest

    def run_cli(self, manifest, *options, baseline=None):
        args = ["--corpus", "--summary", *options, str(manifest)]
        if baseline is not None:
            args += ["--baseline-corpus", str(baseline)]
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *args],
            cwd=self.root, capture_output=True, text=True, timeout=15,
        )

    def test_same_xpath_in_two_files_has_independent_line_numbers(self):
        manifest = self.make_revision("manual", {
            "chapters/second.xml": '\r\n\r\n<xref linkend="absent"/>',
            "a.xml": '\n<xref linkend="absent"/>',
        })
        result = self.run_cli(manifest, "--source-lines")
        legacy = self.run_cli(manifest, "--locations")
        self.assertEqual(result.returncode, 1, result.stderr)
        headline, first, second = legacy.stderr.splitlines()
        self.assertEqual(result.stderr.splitlines(), [
            headline, first + "; first at line 2", second + "; first at line 3",
        ])
        report = json.loads(result.stdout)
        self.assertEqual((report["format"], report["kind"]), (6, "corpus"))
        a, b = report["documents"]
        self.assertEqual([a["path"], b["path"]], ["a.xml", "chapters/second.xml"])
        fa, fb = (entry["report"]["findings"][0] for entry in (a, b))
        self.assertEqual(fa["locations"], fb["locations"])
        self.assertEqual([fa.pop("lines"), fb.pop("lines")], [[2], [3]])
        for document in report["documents"]:
            self.assertEqual(document["report"]["format"], 5)
            document["report"]["format"] = 2
        report["format"] = 3
        self.assertEqual(report, json.loads(legacy.stdout))

    def test_comparison_uses_actual_revision_for_added_removed_and_retained_files(self):
        old = self.make_revision("old", {
            "intro.xml": '\n<link xl:href="setup.xml#clock"/>\n<xref linkend="still-missing"/>',
            "setup.xml": '<anchor xml:id="clock"/>',
            "removed.xml": '\n\n\n<xref linkend="retired"/>',
        })
        current = self.make_revision("new", {
            "new.xml": '\n\n<xref linkend="new-missing"/>',
            "setup.xml": '<anchor xml:id="renamed"/>',
            "intro.xml": '\n<link xl:href="setup.xml#clock"/>\n\n\n<xref linkend="still-missing"/>',
        })
        result = self.run_cli(current, "--source-lines", baseline=old)
        legacy = self.run_cli(current, "--locations", baseline=old)
        self.assertEqual(result.returncode, 1, result.stderr)
        headline, first, second = legacy.stderr.splitlines()
        self.assertEqual(result.stderr.splitlines(), [
            headline, first + "; first at line 2", second + "; first at line 3",
        ])
        report = json.loads(result.stdout)
        self.assertEqual((report["format"], report["kind"]), (7, "corpus-comparison"))
        by_path = {entry["path"]: entry for entry in report["documents"]}
        intro = by_path["intro.xml"]["report"]
        self.assertEqual(intro["introduced"][0]["target-path"], "setup.xml")
        self.assertEqual(intro["introduced"][0]["lines"], [2])
        self.assertEqual(intro["persisting"][0]["lines"], [5])
        self.assertEqual(by_path["new.xml"]["state"], "added")
        self.assertEqual(by_path["new.xml"]["report"]["introduced"][0]["lines"], [3])
        self.assertEqual(by_path["removed.xml"]["state"], "removed")
        self.assertEqual(by_path["removed.xml"]["report"]["resolved"][0]["lines"], [4])
        for document in report["documents"]:
            detail = document["report"]
            self.assertEqual(detail["format"], 5)
            detail["format"] = 2
            for key in ("introduced", "persisting", "resolved"):
                for finding in detail[key]:
                    del finding["lines"]
        report["format"] = 4
        self.assertEqual(report, json.loads(legacy.stdout))

    def test_invalid_corpus_produces_no_partial_report(self):
        manifest = self.make_revision("bad", {"a.xml": '<xref linkend="missing"/>'})
        (manifest.parent / "z.xml").write_text("<bad>", encoding="utf-8")
        manifest.write_text('{"documents":["a.xml","z.xml"]}', encoding="utf-8")
        result = self.run_cli(manifest, "--source-lines")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("document 'z.xml': expected a DocBook", result.stderr)

    def test_unchanged_source_gets_a_line_when_only_the_target_changes(self):
        source = '\n\n<link xl:href="setup.xml#clock"/>'
        old = self.make_revision("old", {
            "intro.xml": source,
            "setup.xml": '<anchor xml:id="clock"/>',
        })
        current = self.make_revision("new", {
            "setup.xml": '<anchor xml:id="renamed"/>',
            "intro.xml": source,
        })
        forward = self.run_cli(current, "--source-lines", baseline=old)
        reverse = self.run_cli(old, "--source-lines", baseline=current)
        self.assertEqual((forward.returncode, reverse.returncode), (1, 0))
        for result, field in ((forward, "introduced"), (reverse, "resolved")):
            entry = json.loads(result.stdout)["documents"][0]
            self.assertEqual(entry["path"], "intro.xml")
            finding, = entry["report"][field]
            self.assertEqual((finding["target-path"], finding["lines"]), ("setup.xml", [3]))
        current.write_text('{"documents":["intro.xml","setup.xml"]}', encoding="utf-8")
        reorder = self.run_cli(current, "--source-lines", baseline=old)
        self.assertEqual((reorder.stdout, reorder.stderr), (forward.stdout, forward.stderr))
