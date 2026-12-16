import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def manual(body):
    return f'<article xmlns="http://docbook.org/ns/docbook">{body}</article>'


def finding(target, source="links", code="missing-target"):
    return {"code": code, "target": target, "source": source}


class Comparison(unittest.TestCase):
    def run_pair(self, baseline, current):
        with tempfile.TemporaryDirectory() as directory:
            before = Path(directory) / "before.xml"
            after = Path(directory) / "after.xml"
            before.write_text(baseline, encoding="utf-8")
            after.write_text(current, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(ROOT / "gutter.py"), "--baseline", str(before), str(after)],
                check=False, capture_output=True, text=True, timeout=10,
            )

    def observed(self, baseline, current, expected_code):
        result = self.run_pair(manual(baseline), manual(current))
        self.assertEqual(result.returncode, expected_code, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["format"], 1)
        self.assertEqual(report["kind"], "comparison")
        return {status: report[status] for status in ("introduced", "persisting", "resolved")}

    def test_unchanged_source_breaks_when_a_target_disappears(self):
        links = '<para xml:id="links"><xref linkend="old"/><xref linkend="gone"/><xref linkend="fixed"/></para>'
        report = self.observed(links + '<anchor xml:id="gone"/>',
                               links + '<anchor xml:id="fixed"/>', 1)
        self.assertEqual(report, {
            "introduced": [finding("gone")], "persisting": [finding("old")],
            "resolved": [finding("fixed")],
        })

    def test_existing_debt_does_not_fail_and_source_id_distinguishes_findings(self):
        before = '<para xml:id="links"><xref linkend="old"/><xref linkend="old"/></para>'
        unchanged = self.observed(before, before, 0)
        self.assertEqual(unchanged["persisting"], [finding("old"), finding("old")])
        after = before + '<para xml:id="new"><xref linkend="old"/></para>'
        report = self.observed(before, after, 1)
        self.assertEqual(report["introduced"], [finding("old", "new")])
        self.assertEqual(len(report["persisting"]), 2)

    def test_repeated_anonymous_findings_track_multiplicity_and_keep_order(self):
        before = '<para><xref linkend="café"/><xref linkend="other"/><xref linkend="café"/></para>'
        after = '<para><xref linkend="café"/><xref linkend="café"/><xref linkend="new"/><xref linkend="café"/></para>'
        report = self.observed(before, after, 1)
        self.assertEqual(report, {
            "introduced": [finding("new", None), finding("café", None)],
            "persisting": [finding("café", None), finding("café", None)],
            "resolved": [finding("other", None)],
        })

    def test_resolution_can_succeed_even_while_other_findings_remain(self):
        before = '<para><xref linkend="old"/><xref linkend="repaired"/></para>'
        after = before + '<anchor xml:id="repaired"/>'
        self.assertEqual(self.observed(before, after, 0), {
            "introduced": [], "persisting": [finding("old", None)],
            "resolved": [finding("repaired", None)],
        })

    def test_only_worsening_duplicate_counts_fail_the_gate(self):
        before = '<para xml:id="copy"/>' * 2 + '<para xml:id="links"><xref linkend="copy"/></para>'
        after = before + '<para xml:id="copy"/>'
        report = self.observed(before, after, 1)
        self.assertEqual(report["persisting"], [finding("copy", code="ambiguous-target")])
        self.assertEqual(report["introduced"], [{"code": "duplicate-anchor", "target": "copy", "count": 3}])
        self.assertEqual(report["resolved"], [])
        improved = self.observed(after, before, 0)
        self.assertEqual(improved["introduced"], [])
        self.assertEqual(improved["resolved"], [])
        self.assertEqual(improved["persisting"], [
            {"code": "duplicate-anchor", "target": "copy", "count": 2},
            finding("copy", code="ambiguous-target"),
        ])

    def test_both_inputs_use_the_read_boundary(self):
        for before, after, side in (
            ('<!DOCTYPE article>' + manual(""), manual(""), "baseline"),
            (manual(""), '<!DOCTYPE article>' + manual(""), "current"),
        ):
            with self.subTest(side=side):
                result = self.run_pair(before, after)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"{side} input:", result.stderr)
                self.assertIn("DOCTYPE", result.stderr)


if __name__ == "__main__":
    unittest.main()
