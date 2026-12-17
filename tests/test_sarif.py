"""Exercise portable SARIF output through the real corpus CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_corpus import ROOT, article


class CorpusSarif(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.docs = self.root / "manual"
        self.docs.mkdir()
        self.manifest = self.docs / "manifest.json"

    def write_files(self, files):
        for name, body in files.items():
            path = self.docs / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(article(body), encoding="utf-8")
        self.manifest.write_text(json.dumps({"documents": list(files)}), encoding="utf-8")

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *args],
            cwd=self.root, capture_output=True, text=True, timeout=15,
        )

    def audit(self, *args):
        return self.cli("--corpus", str(self.manifest), *args)

    def test_cross_file_finding_points_at_source_and_encodes_relative_uri(self):
        name = "chapter notes/β & café.xml"
        self.write_files({"target.xml": '<anchor xml:id="present"/>', name:
                          '\n\n<link xl:href="../target.xml#missing">read this</link>'})
        legacy = self.audit("--source-lines", "--summary")
        completed = self.audit("--sarif", "--summary")
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertEqual(completed.stderr, legacy.stderr)
        log = json.loads(completed.stdout)
        self.assertEqual(log["version"], "2.1.0")
        run, = log["runs"]
        finding, = run["results"]
        rules = run["tool"]["driver"]["rules"]
        self.assertEqual(finding["ruleId"], "missing-target")
        self.assertEqual(rules[finding["ruleIndex"]]["id"], finding["ruleId"])
        self.assertEqual(finding["level"], "error")
        self.assertIn("target.xml", finding["message"]["text"])
        self.assertNotIn(str(self.root), completed.stdout)
        self.assertEqual(finding["locations"], [{"physicalLocation": {
            "artifactLocation": {"uri": "chapter%20notes/%CE%B2%20%26%20caf%C3%A9.xml"},
            "region": {"startLine": 3},
        }}])
        self.manifest.write_text(json.dumps({"documents": [name, "target.xml"]}), encoding="utf-8")
        self.assertEqual(self.audit("--sarif", "--summary").stdout, completed.stdout)

    def test_duplicate_anchor_uses_one_primary_and_related_declarations(self):
        self.write_files({"duplicate.xml": '\n<anchor xml:id="twice"/>\n\n'
                                            '<para xml:id="twice"/>\n<section xml:id="twice"/>'})
        completed = self.audit("--sarif")
        self.assertEqual(completed.returncode, 1, completed.stderr)
        result, = json.loads(completed.stdout)["runs"][0]["results"]
        self.assertEqual(result["ruleId"], "duplicate-anchor")
        primary, = result["locations"]
        self.assertEqual(primary["physicalLocation"]["region"], {"startLine": 2})
        self.assertEqual(
            [(item["id"], item["physicalLocation"]["artifactLocation"]["uri"],
              item["physicalLocation"]["region"]["startLine"]) for item in result["relatedLocations"]],
            [(1, "duplicate.xml", 4), (2, "duplicate.xml", 5)],
        )

    def test_clean_corpus_emits_empty_results_and_invalid_input_emits_no_log(self):
        self.write_files({"ok.xml": '<para xml:id="ok"><xref linkend="ok"/></para>'})
        completed = self.audit("--sarif")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        self.assertEqual(json.loads(completed.stdout)["runs"][0]["results"], [])
        (self.docs / "ok.xml").write_text("<malformed", encoding="utf-8")
        completed = self.audit("--sarif")
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertIn("document 'ok.xml'", completed.stderr)

    def test_summary_cap_does_not_truncate_sarif_results(self):
        self.write_files({f"chapter-{i:02d}.xml": '<xref linkend="missing"/>'
                          for i in range(11)})
        completed = self.audit("--sarif", "--summary")
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertIn("11 findings; 11 of 11 documents affected", completed.stderr)
        self.assertIn("3 more affected documents; see SARIF for details", completed.stderr)
        self.assertNotIn("chapter-08.xml", completed.stderr)
        results = json.loads(completed.stdout)["runs"][0]["results"]
        self.assertEqual(len(results), 11)
        self.assertEqual(
            results[-1]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
            "chapter-10.xml",
        )

    def test_unsupported_modes_are_usage_errors_without_a_report(self):
        self.write_files({"a.xml": '<para/>'})
        cases = (
            (("--sarif", str(self.docs / "a.xml")), "--sarif requires a corpus audit"),
            (("--sarif", "--corpus", "--baseline-corpus", str(self.manifest),
              str(self.manifest)), "--sarif requires a corpus audit"),
            (("--sarif", "--corpus", "--source-lines", str(self.manifest)), "--sarif supplies its own source locations"),
            (("--sarif", "--corpus", "--locations", str(self.manifest)), "--sarif supplies its own source locations"),
        )
        for args, diagnostic in cases:
            with self.subTest(args=args):
                completed = self.cli(*args)
                self.assertEqual(completed.returncode, 2)
                self.assertIn(diagnostic, completed.stderr)
                self.assertEqual(completed.stdout, "")


if __name__ == "__main__":
    unittest.main()
