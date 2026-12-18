"""Exercise DocBook index zones through the CLI and corpus comparison."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT


class IndexZones(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
                              text=True, capture_output=True, timeout=15)

    def test_renamed_range_is_reported_on_unchanged_index_entry(self):
        source = (ROOT / "tests" / "fixtures" / "index-zones.xml").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            old, new = (Path(directory) / name for name in ("old.xml", "new.xml"))
            old.write_text(source, encoding="utf-8")
            new.write_text(source.replace('xml:id="warm"', 'xml:id="running"'), encoding="utf-8")
            clean = self.cli(old)
            broken = self.cli("--source-lines", "--baseline", old, new)
            fixed = self.cli("--source-lines", "--baseline", new, old)
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertEqual(json.loads(clean.stdout)["references"], 0)
        self.assertEqual(broken.returncode, 1, broken.stderr)
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        finding, = json.loads(broken.stdout)["introduced"]
        self.assertEqual((finding["code"], finding["target"], finding["source"], finding["lines"]),
                         ("missing-index-zone", "warm", "lookup", [5]))
        self.assertEqual(json.loads(fixed.stdout)["resolved"], [finding])

    def test_invalid_ambiguous_and_foreign_targets_have_distinct_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "manual.xml").write_text("""<article xmlns="http://docbook.org/ns/docbook">
<title>Field manual</title>
<para xml:id="dupe">First.</para><para xml:id="dupe">Second.</para>
<para><indexterm zone="dupe absent absent invalid:token"><primary>Boot</primary></indexterm></para>
<para><indexterm zone="&#x9; "><primary>Empty</primary></indexterm></para>
</article>""", encoding="utf-8")
            (root / "other.xml").write_text("""<article xmlns="http://docbook.org/ns/docbook">
<title>Other</title><para xml:id="absent">An anchor in another file.</para></article>""",
                                            encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text('{"documents":["manual.xml","other.xml"]}', encoding="utf-8")
            report = self.cli("--corpus", "--sarif", manifest)
        self.assertEqual(report.returncode, 1, report.stderr)
        run, = json.loads(report.stdout)["runs"]
        results = run["results"]
        self.assertEqual([r["ruleId"] for r in results], [
            "duplicate-anchor", "ambiguous-index-zone", "missing-index-zone",
            "invalid-index-zone-id", "empty-index-zones",
        ])
        rules = run["tool"]["driver"]["rules"]
        for result, line in zip(results[1:], [4, 4, 4, 5]):
            at, = result["locations"]
            self.assertEqual(at["physicalLocation"], {
                "artifactLocation": {"uri": "manual.xml"}, "region": {"startLine": line},
            })
            self.assertEqual(rules[result["ruleIndex"]]["id"], result["ruleId"])
