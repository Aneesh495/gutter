"""Exercise typed footnote references through the CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT, manual


class FootnoteReferences(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            capture_output=True, text=True, timeout=15,
        )

    def test_typed_targets_do_not_change_navigation_count(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.xml"
            source.write_text(manual(
                '<para xml:id="source"><footnote xml:id="note"><para>Note</para></footnote>'
                '<anchor xml:id="other"/><footnote xml:id="same"><para>Note</para></footnote>'
                '<anchor xml:id="same"/><footnoteref linkend="note"/>'
                '<footnoteref linkend="gone"/><footnoteref linkend="same"/>'
                '<footnoteref linkend="other"/><f:footnoteref linkend="unrelated"/>'
                '<xref linkend="other"/></para>'), encoding="utf-8")
            audited = self.cli("--locations", source)
        self.assertEqual(audited.returncode, 1, audited.stderr)
        self.assertEqual(audited.stderr, "")
        report = json.loads(audited.stdout)
        self.assertEqual(report["references"], 1)
        duplicate, *typed = report["findings"]
        self.assertEqual(duplicate["code"], "duplicate-anchor")
        self.assertEqual([(f["code"], f["target"], f["source"]) for f in typed], [
            ("missing-footnote", "gone", "source"),
            ("ambiguous-footnote", "same", "source"),
            ("wrong-footnote-kind", "other", "source"),
        ])
        for index, finding in enumerate(typed, 2):
            path, = finding["locations"]
            self.assertTrue(path.endswith(f"}}footnoteref[{index}]"), path)

    def test_anchor_rename_breaks_unchanged_table_cell(self):
        candidate = ROOT / "tests" / "fixtures" / "footnote-refs.xml"
        revised = candidate.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "before.xml"
            baseline.write_text(revised.replace(
                'xml:id="ambient"', 'xml:id="room-temp"'
            ), encoding="utf-8")
            audited = self.cli("--source-lines", "--baseline", baseline, candidate)
        self.assertEqual(audited.returncode, 1, audited.stderr)
        report = json.loads(audited.stdout)
        self.assertEqual(report["persisting"], [])
        self.assertEqual(report["resolved"], [])
        broken, = report["introduced"]
        self.assertEqual((broken["code"], broken["target"], broken["lines"]),
                         ("missing-footnote", "room-temp", [15]))

    def test_corpus_does_not_borrow_a_footnote_and_annotates_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source.xml").write_text(manual(
                '\n<para><footnoteref linkend="shared"/></para>'), encoding="utf-8")
            (root / "other.xml").write_text(manual(
                '<para><footnote xml:id="shared"><para>Not local</para></footnote></para>'
            ), encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text('{"documents":["source.xml","other.xml"]}', encoding="utf-8")
            audited = self.cli("--corpus", "--sarif", manifest)
        self.assertEqual(audited.returncode, 1, audited.stderr)
        run, = json.loads(audited.stdout)["runs"]
        finding, = run["results"]
        self.assertEqual(finding["ruleId"], "missing-footnote")
        self.assertEqual(run["tool"]["driver"]["rules"][finding["ruleIndex"]]["id"],
                         "missing-footnote")
        self.assertEqual(finding["locations"], [{"physicalLocation": {
            "artifactLocation": {"uri": "source.xml"}, "region": {"startLine": 2},
        }}])
