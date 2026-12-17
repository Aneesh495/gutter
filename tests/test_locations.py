import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = "http://docbook.org/ns/docbook"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def article(body):
    return f'<article xmlns="{NS}" xmlns:f="urn:foreign">{body}</article>'


class Locations(unittest.TestCase):
    def run_audit(self, current, baseline=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "current.xml").write_text(current, encoding="utf-8")
            args = ["--locations", str(root / "current.xml")]
            if baseline is not None:
                (root / "baseline.xml").write_text(baseline, encoding="utf-8")
                args += ["--baseline", str(root / "baseline.xml")]
            return subprocess.run(
                [sys.executable, str(ROOT / "gutter.py"), *args],
                check=False, capture_output=True, text=True, timeout=10,
            )

    def resolve(self, xml, location):
        # Check both the namespace and the same-expanded-name sibling index.
        root = ET.fromstring(xml)
        parts = location.removeprefix("/").split(f"/Q{{{NS}}}")
        self.assertTrue(parts[0].startswith(f"Q{{{NS}}}"), location)
        parts[0] = parts[0].removeprefix(f"Q{{{NS}}}")
        self.assertEqual(parts[0], "article[1]")
        node = root
        for segment in parts[1:]:
            name, index = segment.removesuffix("]").split("[")
            node = node.findall(f"{{{NS}}}{name}")[int(index) - 1]
        return node

    def test_duplicate_anchors_and_same_named_siblings_are_distinct(self):
        current = article(
            '<section xml:id="links"><para xml:id="dup"/>'
            '<para><xref linkend="missing"/><f:xref linkend="ignored"/>'
            '<xref linkend="missing"/><link linkend="dup">copy</link></para></section>'
            '<section><para xml:id="dup"/></section>'
        )
        result = self.run_audit(current)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["format"], 2)
        self.assertEqual([report["anchors"], report["references"]], [3, 3])
        dup, first, second, ambiguous = report["findings"]
        self.assertEqual(dup["code"], "duplicate-anchor")
        self.assertEqual(dup["count"], 2)
        self.assertEqual(len(set(dup["locations"])), 2)
        self.assertEqual([self.resolve(current, p).get(XML_ID) for p in dup["locations"]], ["dup", "dup"])
        self.assertTrue(dup["locations"][0].endswith("/Q{" + NS + "}para[1]"))
        self.assertTrue(dup["locations"][1].endswith("/Q{" + NS + "}section[2]/Q{" + NS + "}para[1]"))
        self.assertEqual(first["source"], "links")
        self.assertEqual(second["source"], "links")
        self.assertTrue(first["locations"][0].endswith("}xref[1]"))
        self.assertTrue(second["locations"][0].endswith("}xref[2]"))
        for finding in (first, second, ambiguous):
            self.assertEqual(len(finding["locations"]), 1)
            self.assertEqual(self.resolve(current, finding["locations"][0]).get("linkend"), finding["target"])

    def test_move_keeps_existing_finding_and_resolved_points_into_baseline(self):
        baseline = article(
            '<section xml:id="links"><para><xref linkend="persistent"/><xref linkend="repaired"/></para></section>'
        )
        current = article(
            '<section/><section xml:id="links">\n\n<para/><para><xref linkend="persistent"/></para></section>'
            '<anchor xml:id="repaired"/>'
        )
        result = self.run_audit(current, baseline)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual([report["format"], report["kind"]], [2, "comparison"])
        self.assertEqual(report["introduced"], [])
        persistent, = report["persisting"]
        resolved, = report["resolved"]
        self.assertIn("}section[2]/", persistent["locations"][0])
        self.assertEqual(self.resolve(current, persistent["locations"][0]).get("linkend"), "persistent")
        self.assertIn("}section[1]/", resolved["locations"][0])
        self.assertEqual(self.resolve(baseline, resolved["locations"][0]).get("linkend"), "repaired")
