import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Audit(unittest.TestCase):
    def run_xml(self, xml):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manual.xml"
            path.write_text(xml, encoding="utf-8")
            return self.run_path(path)

    def run_path(self, path):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), str(path)],
            check=False, capture_output=True, text=True, timeout=10,
        )

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX FIFO")
    def test_fifo_input_is_rejected_without_waiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pipe.xml"
            os.mkfifo(path)
            for args, role in (
                ([str(path)], "current input"),
                (["--baseline", str(path), str(ROOT / "tests/fixtures/manual.xml")], "baseline input"),
                (["--corpus", str(path)], "manifest"),
            ):
                with self.subTest(args=args):
                    result = subprocess.run(
                        [sys.executable, str(ROOT / "gutter.py"), *args],
                        capture_output=True, text=True, timeout=3,
                    )
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("regular file", result.stderr)
                    self.assertIn(role, result.stderr)

    def test_directory_input_has_clear_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_path(Path(tmp))
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn("regular file", result.stderr)


    def test_example(self):
        result = self.run_path(ROOT / "tests/fixtures/manual.xml")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "format": 1, "anchors": 3, "references": 1, "findings": [],
        })

    def test_missing_duplicate_and_foreign_namespace(self):
        result = self.run_xml("""
          <book xmlns="http://docbook.org/ns/docbook" xmlns:f="urn:foreign" xml:id="book">
            <chapter xml:id="copy"><para>First</para></chapter>
            <chapter xml:id="copy"><para>Second</para></chapter>
            <chapter xml:id="source">
              <para><xref linkend="missing"/><link linkend="copy">Copy</link></para>
              <f:xref linkend="ignored"/><f:anchor xml:id="missing"/>
            </chapter>
          </book>""")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotEqual(result.stdout, "", result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "format": 1, "anchors": 4, "references": 2,
            "findings": [
                {"code": "duplicate-anchor", "target": "copy", "count": 2},
                {"code": "missing-target", "target": "missing", "source": "source"},
                {"code": "ambiguous-target", "target": "copy", "source": "source"},
            ],
        })

    def test_non_ascii_targets_and_unlabeled_sources(self):
        result = self.run_xml("""
          <d:article xmlns:d="http://docbook.org/ns/docbook">
            <d:para xml:id="café">Title</d:para>
            <d:para><d:xref linkend="café"/><d:xref linkend="absent"/></d:para>
          </d:article>""")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotEqual(result.stdout, "", result.stderr)
        self.assertEqual(json.loads(result.stdout)["findings"], [
            {"code": "missing-target", "target": "absent", "source": None},
        ])

    def test_include_is_not_expanded(self):
        result = self.run_xml("""
          <book xmlns="http://docbook.org/ns/docbook"
                xmlns:xi="http://www.w3.org/2001/XInclude">
            <xi:include href="not-a-document-in-this-directory.xml"/>
          </book>""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["anchors"], 0)

    def test_invalid_inputs_do_not_emit_report(self):
        for xml in (
                '<!DOCTYPE book><book/>',
                '<unrelated/>',
                '<book>',
                '<?xml version="1.0" encoding="UTF-16"?><book/>',
        ):
            with self.subTest(xml=xml):
                result = self.run_xml(xml)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("gutter:", result.stderr)


if __name__ == "__main__":
    unittest.main()
