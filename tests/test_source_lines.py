"""Exercise the public source-line mode against real DocBook markup."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DECL = '<article xmlns="http://docbook.org/ns/docbook" xmlns:f="https://example.org/names/foreign">'


class SourceLines(unittest.TestCase):
    def report(self, current, baseline=None, *options):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "current.xml"
            path.write_bytes(current.encode("utf-8"))
            args = [*options, str(path)]
            if baseline is not None:
                old = path.with_name("baseline.xml")
                old.write_bytes(baseline.encode("utf-8"))
                args.extend(("--baseline", str(old)))
            return subprocess.run(
                [sys.executable, str(ROOT / "gutter.py"), *args],
                check=False, capture_output=True, text=True, timeout=10,
            )

    def test_duplicate_anchors_and_namespaced_siblings_use_start_tag_lines(self):
        current = "\ufeff" + "\r\n".join((
            DECL,                                             # 1
            '<para xml:id="same">é</para>',                    # 2
            '<f:para><xref linkend="nested"/></f:para>',       # 3
            '<para>',                                         # 4
            '<xref',                                          # 5
            '  linkend="miss"/>',                             # 6
            '<f:xref linkend="ignored"/>',                     # 7
            '<xref linkend="miss"/>',                         # 8
            '</para>',                                        # 9
            '<para xml:id="same"/>',                          # 10
            '</article>',
        ))
        result = self.report(current, None, "--source-lines", "--summary")
        legacy = self.report(current, None, "--locations", "--summary")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(legacy.stderr, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["format"], 5)
        self.assertEqual([f.pop("lines") for f in report["findings"]], [[2, 10], [3], [5], [8]])
        report["format"] = 2
        self.assertEqual(report, json.loads(legacy.stdout))

    def test_comparison_uses_the_correct_revision_for_each_line(self):
        baseline = "\n".join((
            DECL,
            '<para xml:id="home"><xref linkend="stays"/></para>',
            "",
            '<xref linkend="fixed"/>',
            '</article>',
        ))
        current = "\n".join((
            DECL,
            '<anchor xml:id="fixed"/>',
            '<xref linkend="new-miss"/>',
            '',
            '<para xml:id="home"><xref linkend="stays"/></para>',
            '</article>',
        ))
        result = self.report(current, baseline, "--source-lines")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["kind"], "comparison")
        self.assertEqual(report["introduced"][0]["lines"], [3])
        self.assertEqual(report["persisting"][0]["lines"], [5])
        self.assertEqual(report["resolved"][0]["lines"], [4])
        self.assertEqual(report["resolved"][0]["target"], "fixed")

    def test_two_findings_share_one_path_under_an_unnamespaced_element(self):
        current = "\n".join((
            DECL,
            '<local xmlns="" xmlns:d="http://docbook.org/ns/docbook">',
            '<d:xref linkend="gone" endterm="no-label"/>',
            '</local>',
            '</article>',
        ))
        result = self.report(current, None, "--source-lines")
        self.assertEqual(result.returncode, 1, result.stderr)
        findings = json.loads(result.stdout)["findings"]
        self.assertEqual({finding["target"] for finding in findings}, {"gone", "no-label"})
        self.assertEqual([finding["lines"] for finding in findings], [[3], [3]])
        self.assertEqual(findings[0]["locations"], findings[1]["locations"])
        self.assertIn("/Q{}local[1]/", findings[0]["locations"][0])

    def test_corpus_flag_is_rejected_before_reading_input(self):
        result = self.report("not a manifest", None, "--source-lines", "--corpus")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("--source-lines is only available for single-file audits", result.stderr)
