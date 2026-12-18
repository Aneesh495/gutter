"""Check range relationships without auditing the rendered index."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT, manual


class IndexRanges(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            capture_output=True, text=True, timeout=15,
        )

    def document(self, name, body):
        path = self.root / name
        path.write_text(manual(body), encoding="utf-8")
        return path

    def test_endpoints_report_wrong_kind_ambiguity_and_reverse_order(self):
        path = self.document("ranges.xml", """
<indexterm class="endofrange" startref="late"/>
<indexterm class="startofrange" xml:id="late"><primary>Late</primary></indexterm>
<indexterm class="startofrange" xml:id="duplicate"><primary>Ambiguous</primary></indexterm>
<anchor xml:id="duplicate"/>
<indexterm xml:id="single"><primary>Not a range start</primary></indexterm>
<indexterm class="endofrange" startref="single"/>
<indexterm class="endofrange" startref="duplicate"/>
<indexterm class="endofrange"/>
<f:indexterm class="endofrange" startref="ignored"/>
""")
        result = self.cli("--source-lines", path)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["references"], 0)
        self.assertEqual(
            [(f["code"], f["target"], f["lines"]) for f in report["findings"]],
            [
                ("duplicate-anchor", "duplicate", [4, 5]),
                ("reversed-index-range", "late", [2]),
                ("wrong-index-range-start-kind", "single", [7]),
                ("ambiguous-index-range-start", "duplicate", [8]),
                ("missing-index-range-start", "", [9]),
            ],
        )

    def test_deleting_the_end_flags_the_unchanged_start_and_repair_resolves_it(self):
        broken = ROOT / "tests" / "fixtures" / "index-ranges.xml"
        repaired = self.root / "repaired.xml"
        repaired.write_text(broken.read_text(encoding="utf-8").replace(
            "  </section>", '    <indexterm class="endofrange" startref="motor-calibration"/>\n'
            "  </section>"
        ), encoding="utf-8")
        for before, after, code, group in (
            (repaired, broken, 1, "introduced"),
            (broken, repaired, 0, "resolved"),
        ):
            with self.subTest(group=group):
                result = self.cli("--source-lines", "--baseline", before, after)
                self.assertEqual(result.returncode, code, result.stderr)
                report = json.loads(result.stdout)
                finding, = report[group]
                self.assertEqual((finding["code"], finding["target"], finding["lines"]),
                                 ("missing-index-range-end", "motor-calibration", [5]))

    def test_key_is_local_and_extra_ends_annotate_only_the_extra_marker(self):
        self.document("a.xml", """
<indexterm class="startofrange" xml:id="setup"><primary>Setup</primary></indexterm>
<indexterm class="endofrange" startref="setup"/>
<indexterm class="endofrange" startref="setup"/>
""")
        self.document("b.xml", '\n<indexterm class="endofrange" startref="setup"/>')
        manifest = self.root / "manifest.json"
        manifest.write_text('{"documents":["b.xml","a.xml"]}', encoding="utf-8")
        result = self.cli("--corpus", "--sarif", manifest)
        self.assertEqual(result.returncode, 1, result.stderr)
        run, = json.loads(result.stdout)["runs"]
        rules = run["tool"]["driver"]["rules"]
        readings = []
        for finding in run["results"]:
            self.assertEqual(rules[finding["ruleIndex"]]["id"], finding["ruleId"])
            where, = finding["locations"]
            location = where["physicalLocation"]
            readings.append((finding["ruleId"], location["artifactLocation"]["uri"],
                             location["region"]["startLine"]))
        self.assertEqual(readings, [
            ("extra-index-range-end", "a.xml", 4),
            ("missing-index-range-start", "b.xml", 2),
        ])
