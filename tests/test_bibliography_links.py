"""Exercise explicit DocBook bibliography references through the public CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT

FIXTURE = ROOT / "tests" / "fixtures" / "bibliography-links.xml"


class BibliographyLinks(unittest.TestCase):
    def cli(self, *args, status):
        result = subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, status, result.stderr or result.stdout)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_target_rename_breaks_unchanged_reference_and_reverse_repairs_it(self):
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / "candidate.xml"
            changed.write_text(FIXTURE.read_text().replace(
                'xml:id="control"', 'xml:id="controls"'), encoding="utf-8")
            clean = self.cli("--source-lines", FIXTURE, status=0)
            report = self.cli("--source-lines", "--baseline", FIXTURE, changed, status=1)
            reverse = self.cli("--source-lines", "--baseline", changed, FIXTURE, status=0)
        self.assertEqual(clean["findings"], [])
        self.assertEqual(clean["references"], 0)
        finding, = report["introduced"]
        self.assertEqual((finding["code"], finding["target"], finding["source"], finding["lines"]),
                         ("missing-bibliography-target", "control", "relay", [4]))
        self.assertEqual(reverse["resolved"], [finding])

    def test_wrong_kind_and_ambiguity_when_bibliographic_label_is_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / "manual.xml"
            changed.write_text(FIXTURE.read_text().replace(
                '<anchor xml:id="wrong-kind"/>',
                '<anchor xml:id="wiring"/><anchor xml:id="wrong-kind"/>').replace(
                'linkend="control"', 'linkend="wrong-kind"'), encoding="utf-8")
            manifest = Path(directory) / "manifest.json"
            manifest.write_text('{"documents":["manual.xml"]}', encoding="utf-8")
            sarif = self.cli("--corpus", "--sarif", manifest, status=1)
        run, = sarif["runs"]
        findings = run["results"]
        self.assertEqual([f["ruleId"] for f in findings], [
            "duplicate-anchor", "wrong-bibliography-target-kind", "ambiguous-bibliography-target",
        ])
        for finding, line in zip(findings[1:], (4, 5), strict=True):
            location, = finding["locations"]
            self.assertEqual(location["physicalLocation"], {
                "artifactLocation": {"uri": "manual.xml"}, "region": {"startLine": line},
            })
            rules = run["tool"]["driver"]["rules"]
            self.assertEqual(rules[finding["ruleIndex"]]["id"], finding["ruleId"])

    def test_missing_label_is_separate_from_valid_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / "manual.xml"
            changed.write_text(FIXTURE.read_text().replace(
                'xml:id="label"', 'xml:id="new-label"'), encoding="utf-8")
            report = self.cli("--source-lines", changed, status=1)
        finding, = report["findings"]
        self.assertEqual((finding["code"], finding["target"], finding["lines"]),
                         ("missing-label", "label", [4]))
