import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def manual(body):
    return ('<article xmlns="http://docbook.org/ns/docbook" '
            'xmlns:xl="http://www.w3.org/1999/xlink" xmlns:f="urn:foreign">'
            + body + '</article>')


class Fragments(unittest.TestCase):
    def audit(self, body, baseline=None, locations=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current = root / "current.xml"
            current.write_text(manual(body), encoding="utf-8")
            # Neither unparseable files nor unavailable URLs are inputs to the audit.
            (root / "other.xml").write_text("not XML", encoding="utf-8")
            args = [str(current)]
            if baseline is not None:
                old = root / "old.xml"
                old.write_text(manual(baseline), encoding="utf-8")
                args += ["--baseline", str(old)]
            if locations:
                args += ["--locations"]
            result = subprocess.run(
                [sys.executable, str(ROOT / "gutter.py"), *args],
                capture_output=True, text=True, timeout=10,
            )
        self.assertFalse(result.stderr, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_indexes_bare_fragments_but_does_not_fetch_other_references(self):
        status, report = self.audit(
            '<section xml:id="setup"><title>Setup</title><para>'
            '<link xl:href="#réglage">valid</link>'
            '<phrase xl:href="#missing">broken</phrase>'
            '<link linkend="réglage" xl:href="#ignored">prefers IDREF</link>'
            '<link xl:href="#dupe">ambiguous</link>'
            '<anchor xml:id="réglage"/><anchor xml:id="dupe"/><anchor xml:id="dupe"/>'
            '<link xl:href="other.xml#missing">other file</link>'
            '<link xl:href="https://example.invalid/manual#missing">remote</link>'
            '<link xl:href="file:///no-such-manual.xml#missing">file URL</link>'
            '<link xl:href="#">empty</link><link xl:href="#xpointer(id(1))">scheme</link>'
            '<link xl:href="#%C3%A9">encoded</link>'
            '<link xl:href="#missing ">whitespace</link>'
            '<link xl:type="locator" xl:href="#missing">extended locator</link>'
            '<f:link xl:href="#missing">foreign</f:link></para>'
            '<para xml:base="other.xml"><link xl:href="#missing">different base</link></para>'
            '</section>'
        )
        self.assertEqual(status, 1)
        self.assertEqual(report["format"], 1)
        self.assertEqual(report["references"], 4)
        self.assertEqual(report["findings"], [
            {"code": "duplicate-anchor", "target": "dupe", "count": 2},
            {"code": "missing-target", "target": "missing", "source": "setup"},
            {"code": "ambiguous-target", "target": "dupe", "source": "setup"},
        ])

    def test_renaming_an_anchor_breaks_unchanged_link_and_reports_its_path(self):
        old = ('<section xml:id="setup"><para><link xl:href="#clock">clock</link>'
               '</para></section><anchor xml:id="clock"/>')
        new = old.replace('xml:id="clock"', 'xml:id="new-clock"')
        status, comparison = self.audit(new, baseline=old, locations=True)
        self.assertEqual(status, 1)
        self.assertEqual(comparison["format"], 2)
        self.assertEqual(comparison["persisting"], [])
        self.assertEqual(comparison["resolved"], [])
        finding, = comparison["introduced"]
        self.assertEqual((finding["code"], finding["target"], finding["source"]),
                         ("missing-target", "clock", "setup"))
        path, = finding["locations"]
        self.assertTrue(path.endswith('}section[1]/Q{http://docbook.org/ns/docbook}para[1]'
                                      '/Q{http://docbook.org/ns/docbook}link[1]'), path)

    def test_changing_only_link_syntax_does_not_reintroduce_existing_finding(self):
        old = '<para xml:id="setup"><link linkend="missing">old</link></para>'
        new = old.replace('linkend="missing"', 'xl:href="#missing"')
        status, comparison = self.audit(new, baseline=old)
        self.assertEqual(status, 0)
        self.assertEqual(comparison["introduced"], [])
        self.assertEqual(comparison["resolved"], [])
        self.assertEqual(comparison["persisting"], [
            {"code": "missing-target", "target": "missing", "source": "setup"},
        ])

    def test_label_and_destination_are_independent(self):
        status, report = self.audit(
            '<para xml:id="source"><anchor xml:id="destination"/><phrase xml:id="valid">Text</phrase>'
            '<phrase xml:id="dupe">One</phrase><phrase xml:id="dupe">Two</phrase>'
            '<xref linkend="destination" endterm="missing"/>'
            '<xref linkend="destination" endterm="dupe"/>'
            '<xref linkend="bad" endterm="valid"/>'
            '<xref linkend="both" endterm="both"/>'
            '<xref linkend="destination" endterm="valid"/>'
            '<link linkend="destination" endterm="ignored-label">Explicit text</link>'
            '<f:xref linkend="destination" endterm="foreign"/></para>'
        )
        self.assertEqual(status, 1)
        self.assertEqual(report["references"], 6)
        self.assertEqual(report["findings"], [
            {"code": "duplicate-anchor", "target": "dupe", "count": 2},
            {"code": "missing-target", "target": "bad", "source": "source"},
            {"code": "missing-target", "target": "both", "source": "source"},
            {"code": "missing-label", "target": "missing", "source": "source"},
            {"code": "ambiguous-label", "target": "dupe", "source": "source"},
            {"code": "missing-label", "target": "both", "source": "source"},
        ])

    def test_renamed_label_leaves_existing_destination_finding_persisting(self):
        before = ('<para xml:id="source"><xref linkend="old-target" endterm="wording"/>'
                  '<phrase xml:id="wording">Text</phrase></para>')
        after = before.replace('xml:id="wording"', 'xml:id="wording-new"')
        status, comparison = self.audit(after, baseline=before, locations=True)
        self.assertEqual(status, 1)
        self.assertEqual(comparison["resolved"], [])
        introduced, = comparison["introduced"]
        persisting, = comparison["persisting"]
        self.assertEqual((introduced["code"], introduced["target"], introduced["source"]),
                         ("missing-label", "wording", "source"))
        self.assertEqual((persisting["code"], persisting["target"], persisting["source"]),
                         ("missing-target", "old-target", "source"))
        self.assertEqual(introduced["locations"], persisting["locations"])
        self.assertTrue(introduced["locations"][0].endswith("}xref[1]"))
        status, comparison = self.audit(before, baseline=after)
        self.assertEqual(status, 0)
        self.assertEqual(comparison["introduced"], [])
        self.assertEqual(comparison["resolved"], [
            {"code": "missing-label", "target": "wording", "source": "source"},
        ])
