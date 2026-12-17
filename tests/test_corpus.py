import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCBOOK = 'http://docbook.org/ns/docbook'
XLINK = 'http://www.w3.org/1999/xlink'


def article(body):
    return f'<article xmlns="{DOCBOOK}" xmlns:xl="{XLINK}">{body}</article>'


class Corpus(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.outer = Path(temp.name)
        self.root = self.outer / "manual"
        self.root.mkdir()
        (self.root / "chapters").mkdir()
        self.manifest = self.root / "manual.json"

    def put(self, name, body):
        (self.root / name).write_text(article(body), encoding="utf-8")

    def run_manifest(self, text, *args):
        self.manifest.write_text(text, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), "--corpus", str(self.manifest), *args],
            cwd=self.outer, capture_output=True, text=True, timeout=15,
        )

    def assert_input_error(self, result, message):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(message, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_reports_local_diagnostics_under_stable_paths(self):
        self.put("chapters/β.xml",
                 '<para xml:id="intro"><xref linkend="missing"/></para>')
        self.put("a.xml", '<para xml:id="intro"><link xl:href="#intro">local</link>'
                 '<link xl:href="chapters/β.xml#missing">not yet checked</link></para>')
        options = ("--locations",)
        result = self.run_manifest(json.dumps({"documents": ["chapters/β.xml", "a.xml"]}), *options)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, self.run_manifest(
            json.dumps({"documents": ["a.xml", "chapters/β.xml"]}), *options).stdout)
        data = json.loads(result.stdout)
        self.assertEqual((data["format"], data["kind"]), (3, "corpus"))
        first, second = data["documents"]
        self.assertEqual([first["path"], second["path"]], ["a.xml", "chapters/β.xml"])
        self.assertEqual(first["report"]["format"], 2)
        self.assertEqual(first["report"]["references"], 1)
        self.assertEqual(first["report"]["findings"], [])
        finding, = second["report"]["findings"]
        self.assertEqual((finding["target"], finding["source"]), ("missing", "intro"))
        self.assertTrue(finding["locations"][0].endswith("}xref[1]"))

    def test_reports_nothing_partial_if_one_file_is_invalid(self):
        self.put("a.xml", '<xref linkend="missing"/>')
        (self.root / "z.xml").write_text("<not-docbook/>", encoding="utf-8")
        self.assert_input_error(self.run_manifest('{"documents":["a.xml","z.xml"]}'),
                                "document 'z.xml': expected a DocBook 5")

    def test_rejects_bad_manifests_and_conflicting_baseline(self):
        self.put("a.xml", "")
        cases = [
            ('{"documents":[]}', "1 to 32"),
            (json.dumps({"documents": ["file-%d.xml" % i for i in range(33)]}), "1 to 32"),
            ('{"documents":["a.xml"],"documents":["a.xml"]}', "duplicate manifest field"),
            ('{"documents":["a.xml"],"other":true}', "only a documents array"),
            ('{"documents":["a.xml","a.xml"]}', "duplicate document path"),
            ('{"documents":["a.xml",42]}', "document paths must be strings"),
        ]
        for text, message in cases:
            with self.subTest(message=message):
                self.assert_input_error(self.run_manifest(text), message)
        for bad in ("../private.xml", "/tmp/other.xml", "chapters/../a.xml", "./a.xml",
                    "chapters//part.xml", "C:/other.xml", "chapters\\part.xml",
                    "remote.xml#anchor", "x%20y.xml", "line\nbreak.xml"):
            with self.subTest(path=bad):
                self.assert_input_error(
                    self.run_manifest(json.dumps({"documents": [bad]})),
                    "noncanonical document path",
                )
        self.assert_input_error(self.run_manifest('{"documents":["a.xml"]}', "--baseline", "other.xml"),
                                "not allowed with argument --corpus")

    def test_never_reads_an_outside_file_or_accepts_an_alias(self):
        self.put("a.xml", "")
        (self.outer / "private.xml").write_text("not XML", encoding="utf-8")
        (self.root / "escape.xml").symlink_to(self.outer / "private.xml")
        self.assert_input_error(self.run_manifest('{"documents":["escape.xml"]}'),
                                "resolves outside the manifest directory")
        os.link(self.root / "a.xml", self.root / "alias.xml")
        self.assert_input_error(self.run_manifest('{"documents":["a.xml","alias.xml"]}'),
                                "names the same file")
        self.assert_input_error(self.run_manifest('{"documents":["chapters"]}'),
                                "not a regular file")

    def test_bounds_manifest_and_total_xml_bytes(self):
        self.assert_input_error(self.run_manifest(" " * 65537), "manifest exceeds 64 KiB")
        payload = " " * (17 * 1024 * 1024)
        self.put("a.xml", payload)
        self.put("b.xml", payload)
        self.assert_input_error(self.run_manifest('{"documents":["a.xml","b.xml"]}'),
                                "combined document input exceeds 32 MiB")

    def test_clean_book_and_article_can_share_a_corpus(self):
        self.put("a.xml", '<anchor xml:id="same"/>')
        (self.root / "book.xml").write_text(
            f'<book xmlns="{DOCBOOK}"><chapter xml:id="same"/></book>', encoding="utf-8")
        result = self.run_manifest('{"documents":["book.xml","a.xml"]}')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([r["report"]["format"] for r in json.loads(result.stdout)["documents"]], [1, 1])
