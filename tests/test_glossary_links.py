"""Check glossary links through the revision gate and its output formats."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT

FIXTURE = ROOT / "tests" / "fixtures" / "glossary-links.xml"


class GlossaryLinks(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            capture_output=True, text=True, timeout=15,
        )

    def test_only_explicit_docbook_targets_are_checked(self):
        audited = self.cli("--source-lines", FIXTURE)
        self.assertEqual(audited.returncode, 1, audited.stderr)
        self.assertEqual(audited.stderr, "")
        report = json.loads(audited.stdout)
        self.assertEqual(report["references"], 1)
        finding, = report["findings"]
        self.assertEqual(
            (finding["code"], finding["target"], finding["source"], finding["lines"]),
            ("wrong-glossary-target-kind", "not-a-term", "control", [18]),
        )

    def test_renamed_entry_breaks_unchanged_glossary_references(self):
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / "candidate.xml"
            original = FIXTURE.read_text(encoding="utf-8")
            candidate.write_text(original.replace('xml:id="thermal"', 'xml:id="heat-cap"'),
                                 encoding="utf-8")
            audited = self.cli("--source-lines", "--baseline", FIXTURE, candidate)
            repaired = self.cli("--source-lines", "--baseline", candidate, FIXTURE)
        self.assertEqual(audited.returncode, 1, audited.stderr)
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        report = json.loads(audited.stdout)
        self.assertEqual(report["resolved"], [])
        self.assertEqual([f["code"] for f in report["persisting"]], ["wrong-glossary-target-kind"])
        introduced = [(f["code"], f["target"], f["source"], f["lines"])
                      for f in report["introduced"]]
        self.assertEqual(introduced, [
            ("missing-glossary-target", "thermal", "heat", [11]),
            ("missing-glossary-target", "thermal", "control", [17]),
        ])
        reverse = json.loads(repaired.stdout)
        self.assertEqual(reverse["introduced"], [])
        self.assertEqual([(f["source"], f["lines"]) for f in reverse["resolved"]],
                         [("heat", [11]), ("control", [17])])

    def test_ambiguity_is_local_and_reported_before_checking_kind(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = FIXTURE.read_text(encoding="utf-8")
            (root / "manual.xml").write_text(
                original.replace('<anchor xml:id="not-a-term"/>',
                                 '<anchor xml:id="thermal"/><anchor xml:id="not-a-term"/>')
                .replace('otherterm="not-a-term"', 'otherterm="external"'),
                encoding="utf-8",
            )
            (root / "other.xml").write_text(
                '<article xmlns="http://docbook.org/ns/docbook"><title>Other</title><glossary>'
                '<glossentry xml:id="external"><glossterm>Other</glossterm>'
                '<glossdef><para>Another book.</para></glossdef></glossentry></glossary></article>',
                encoding="utf-8",
            )
            manifest = root / "manifest.json"
            manifest.write_text('{"documents":["manual.xml","other.xml"]}', encoding="utf-8")
            audited = self.cli("--corpus", "--sarif", manifest)
        self.assertEqual(audited.returncode, 1, audited.stderr)
        run, = json.loads(audited.stdout)["runs"]
        results = run["results"]
        self.assertEqual([r["ruleId"] for r in results], [
            "duplicate-anchor", "ambiguous-glossary-target",
            "ambiguous-glossary-target", "missing-glossary-target",
        ])
        for result, line in zip(results[1:], (11, 17, 18), strict=True):
            at, = result["locations"]
            self.assertEqual(at["physicalLocation"], {
                "artifactLocation": {"uri": "manual.xml"}, "region": {"startLine": line},
            })
            rules = run["tool"]["driver"]["rules"]
            self.assertEqual(rules[result["ruleIndex"]]["id"], result["ruleId"])

    def test_inline_terms_detect_an_unchanged_link_after_entry_rename(self):
        fixture = ROOT / "tests" / "fixtures" / "inline-glossary-links.xml"
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / "revised.xml"
            candidate.write_text(fixture.read_text(encoding="utf-8").replace(
                'xml:id="thermal"', 'xml:id="heat-cap"'), encoding="utf-8")
            clean = self.cli("--source-lines", fixture)
            revised = self.cli("--source-lines", "--baseline", fixture, candidate)
            repaired = self.cli("--source-lines", "--baseline", candidate, fixture)
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertEqual(json.loads(clean.stdout)["findings"], [])
        self.assertEqual(json.loads(clean.stdout)["references"], 0)
        self.assertEqual(revised.returncode, 1, revised.stderr or revised.stdout)
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        changes = json.loads(revised.stdout)
        self.assertEqual([
            (finding["code"], finding["target"], finding["source"], finding["lines"])
            for finding in changes["introduced"]
        ], [
            ("missing-glossary-target", "thermal", "overview", [4]),
            ("missing-glossary-target", "thermal", "overview", [5]),
        ])
        self.assertEqual(json.loads(repaired.stdout)["resolved"], changes["introduced"])

    def test_inline_glossary_refs_require_one_typed_destination(self):
        fixture = ROOT / "tests" / "fixtures" / "inline-glossary-links.xml"
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / "revised.xml"
            candidate.write_text(fixture.read_text(encoding="utf-8")
                .replace('<firstterm linkend="thermal">', '<firstterm linkend="overview">')
                .replace('<glossary>', '<glossary><anchor xml:id="thermal"/>'),
                encoding="utf-8")
            revised = self.cli("--source-lines", candidate)
        self.assertEqual(revised.returncode, 1, revised.stderr or revised.stdout)
        self.assertEqual([
            (finding["code"], finding["target"], finding["lines"])
            for finding in json.loads(revised.stdout)["findings"][1:]
        ], [
            ("wrong-glossary-target-kind", "overview", [4]),
            ("ambiguous-glossary-target", "thermal", [5]),
        ])
