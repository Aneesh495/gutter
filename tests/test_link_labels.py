"""Check borrowed labels without changing navigation counts."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT, manual


class LinkLabels(unittest.TestCase):
    def audit(self, *args, status):
        result = subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, status, result.stderr or result.stdout)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_renamed_label_breaks_unchanged_empty_link(self):
        with tempfile.TemporaryDirectory() as directory:
            old = ROOT / "tests" / "fixtures" / "link-label.xml"
            new = Path(directory) / "renamed.xml"
            new.write_text(old.read_text(encoding="utf-8").replace(
                'xml:id="relay-caption"', 'xml:id="new-caption"'), encoding="utf-8")
            report = self.audit("--source-lines", "--baseline", old, new, status=1)
            reverse = self.audit("--source-lines", "--baseline", new, old, status=0)
        found, = report["introduced"]
        self.assertEqual((found["code"], found["target"], found["source"], found["lines"]),
                         ("missing-label", "relay-caption", "setup", [4]))
        self.assertEqual(reverse["resolved"], [found])

    def test_only_empty_internal_links_borrow_the_label(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "example.xml"
            source.write_text(manual(
                '<para xml:id="p"><phrase xml:id="caption">Caption</phrase>'
                '<anchor xml:id="twin"/><anchor xml:id="twin"/>'
                '<link linkend="p" endterm="caption"/>'
                '<link linkend="p" endterm="twin"> \n <!--layout--> </link>'
                '<link linkend="p" endterm="missing">Own label</link>'
                '<link linkend="p" endterm="missing"><emphasis>Own label</emphasis></link>'
                '<link xl:href="#p" endterm="missing"/>'
                '<link endterm="missing"/>'
                '<f:link linkend="p" endterm="missing"/></para>'
            ), encoding="utf-8")
            report = self.audit("--locations", source, status=1)
        self.assertEqual(report["references"], 5)
        self.assertEqual([(f["code"], f["target"]) for f in report["findings"]], [
            ("duplicate-anchor", "twin"), ("ambiguous-label", "twin"),
        ])
        self.assertTrue(report["findings"][1]["locations"][0].endswith("}link[2]"))
