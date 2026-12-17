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
                 '<link xl:href="chapters/β.xml#intro">cross-file</link></para>')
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
        self.assertEqual(first["report"]["references"], 2)
        self.assertEqual(first["report"]["findings"], [])
        finding, = second["report"]["findings"]
        self.assertEqual((finding["target"], finding["source"]), ("missing", "intro"))
        self.assertTrue(finding["locations"][0].endswith("}xref[1]"))

    def test_cross_file_refs_use_source_directory_and_exact_target(self):
        (self.root / "other").mkdir()
        self.put("other/sibling.xml", '<anchor xml:id="other"/>')
        self.put("chapters/sibling.xml", '<anchor xml:id="unique"/><anchor xml:id="repeated"/>'
                 '<para xml:id="repeated"/>')
        self.put("chapters/source.xml", '<para xml:id="context">'
                 '<link xl:href="./sibling.xml#unique">valid</link>'
                 '<link xl:href="sibling.xml#repeated">ambiguous</link>'
                 '<link xl:href="sibling.xml#other">wrong file</link>'
                 '<link xl:href="../other/sibling.xml#other">valid parent</link>'
                 '<link xl:href="../other/sibling.xml#unique">wrong file again</link>'
                 '</para>')
        result = self.run_manifest(json.dumps({"documents": [
            "other/sibling.xml", "chapters/source.xml", "chapters/sibling.xml",
        ]}), "--locations")
        self.assertEqual(result.returncode, 1, result.stderr)
        entries = {item["path"]: item["report"] for item in json.loads(result.stdout)["documents"]}
        report = entries["chapters/source.xml"]
        self.assertEqual(report["references"], 5)
        findings = report["findings"]
        self.assertEqual([(f["code"], f["target-path"], f["target"], f["source"]) for f in findings],
                         [("ambiguous-target", "chapters/sibling.xml", "repeated", "context"),
                          ("missing-target", "chapters/sibling.xml", "other", "context"),
                          ("missing-target", "other/sibling.xml", "unique", "context")])
        for index, finding in zip((2, 3, 5), findings):
            self.assertTrue(finding["locations"][0].endswith(f"}}link[{index}]"))
        self.assertEqual(entries["chapters/sibling.xml"]["findings"][0]["code"], "duplicate-anchor")

    def test_only_simple_confined_paths_are_checked_without_opening_link_targets(self):
        (self.root / "not-listed.xml").write_text("not XML", encoding="utf-8")
        (self.outer / "outside.xml").write_text("not XML", encoding="utf-8")
        self.put("a.xml", '<para xml:id="here">'
                 '<link xl:href="not-listed.xml#x">missing from manifest</link>'
                 '<link xl:href="not-present.xml#x">also missing</link>'
                 '<link xl:href="../outside.xml#x">outside</link>'
                 '<link xl:href="../manual/a.xml#bogus">leaves root then reenters</link>'
                 '<link xl:href="/tmp/a.xml#x">absolute</link>'
                 '<link xl:href="file:a.xml#x">scheme</link>'
                 '<link xl:href="https://example.invalid/a.xml#x">remote</link>'
                 '<link xl:href="a%2Exml#x">escaped</link>'
                 '<link xl:href="a.xml?q=1#x">query</link>'
                 '<link xl:href="a.xml#xpointer(id(1))">not NCName</link>'
                 '<link xl:href="a.xml# x">not a bare name</link>'
                 '<link xl:href="chapters//a.xml#x">double slash</link>'
                 '<link xl:href="a.xml#x" xl:type="locator">extended</link>'
                 '<phrase xml:base="chapters/"><link xl:href="a.xml#x">base</link></phrase>'
                 '<link xl:href="a.xml#here">explicit self</link>'
                 '<link linkend="here" xl:href="not-listed.xml#other">linkend wins</link></para>')
        result = self.run_manifest('{"documents":["a.xml"]}')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)["documents"][0]["report"]
        self.assertEqual(report["references"], 4)
        self.assertEqual(report["findings"], [
            {"code": "unlisted-document", "target-path": "not-listed.xml", "target": "x", "source": "here"},
            {"code": "unlisted-document", "target-path": "not-present.xml", "target": "x", "source": "here"},
        ])

    def test_named_olinks_use_only_explicit_manifest_bindings(self):
        self.put("a.xml", '<para xml:id="source">'
                 '<olink targetdoc="guide" targetptr="clock">valid</olink>'
                 '<olink targetdoc="urn:manual:guide" targetptr="clock">second name</olink>'
                 '<olink targetdoc="guide" targetptr="removed">missing anchor</olink>'
                 '<olink targetdoc="guide" targetptr="duplicated">multiple anchors</olink>'
                 '<olink targetdoc="Guide" targetptr="clock">not a filename or root ID lookup</olink>'
                 '<olink targetdoc="https://example.invalid/guide" targetptr="clock">no fetch</olink>'
                 '<olink targetdoc="guide" targetptr="xpointer(foo)">different convention</olink>'
                 '<olink targetdoc="guide">no bare pointer</olink>'
                 '<olink targetdoc="guide" targetptr=" clock ">no whitespace folding</olink>'
                 '<olink targetdoc="guide" targetptr="clock" localinfo="alternate">custom</olink>'
                 '<link xl:href="chapters/guide.xml#clock">still a relative reference</link></para>')
        self.put("chapters/guide.xml", '<anchor xml:id="clock"/><anchor xml:id="Guide"/>'
                 '<anchor xml:id="duplicated"/><anchor xml:id="duplicated"/>')
        (self.root / "Guide.xml").write_text(
            article('<anchor xml:id="clock"/>').replace('<article ', '<article xml:id="Guide" '),
            encoding="utf-8",
        )
        documents = ["a.xml", "chapters/guide.xml", "Guide.xml"]
        aliases = {"guide": "chapters/guide.xml", "urn:manual:guide": "chapters/guide.xml"}
        def audit(docs, names):
            return self.run_manifest(json.dumps({"documents": docs, "document-names": names}),
                                     "--locations")
        result = audit(documents, aliases)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, audit(documents[::-1], dict(reversed(list(aliases.items())))).stdout)
        entries = {entry["path"]: entry["report"] for entry in json.loads(result.stdout)["documents"]}
        report = entries["a.xml"]
        self.assertEqual(report["references"], 7)
        self.assertEqual([(f["code"], f["target-document"], f.get("target-path"), f["target"])
                          for f in report["findings"]],
                         [("missing-target", "guide", "chapters/guide.xml", "removed"),
                          ("ambiguous-target", "guide", "chapters/guide.xml", "duplicated"),
                          ("unmapped-document-name", "Guide", None, "clock"),
                          ("unmapped-document-name", "https://example.invalid/guide", None, "clock")])
        for index, finding in enumerate(report["findings"], 3):
            self.assertEqual(finding["source"], "source")
            self.assertTrue(finding["locations"][0].endswith(f"}}olink[{index}]"))
        unnamed = self.run_manifest(json.dumps({"documents": documents}))
        first = next(entry["report"] for entry in json.loads(unnamed.stdout)["documents"]
                     if entry["path"] == "a.xml")
        self.assertEqual((first["references"], first["findings"]), (1, []))

    def test_olink_role_uses_literal_names_not_paths_in_named_mode(self):
        role = 'xl:role="http://docbook.org/xlink/role/olink"'
        self.put("a.xml", '<para xml:id="source">'
                 f'<phrase {role} xl:type="simple" xl:href="guide.xml#named"/>'
                 f'<link {role} xl:href="guide.xml#duplicated"/>'
                 f'<link {role} xl:href="guide.xml#relative"/>'
                 '<link xl:href="guide.xml#relative"/>'
                 f'<link {role} xl:href="chapters/guide.xml#named"/>'
                 f'<link {role} xl:href="https://example.invalid/help#named"/>'
                 f'<link {role} xl:href="#missing"/>'
                 f'<link {role} xl:href="guide.xml#"/>'
                 f'<link {role} xl:href="guide.xml#named#extra"/>'
                 f'<link {role} xl:href="guide.xml# named "/>'
                 f'<link {role} xl:href="guide.xml#named" xl:type="extended"/>'
                 f'<phrase xml:base="chapters/"><link {role} xl:href="guide.xml#named"/></phrase>'
                 f'<link {role} xl:href="guide.xml#named" localinfo="custom"/>'
                 f'<link {role} xl:href="guide.xml#named" type="custom"/>'
                 f'<link {role} linkend="source" xl:href="ignored#other"/>'
                 '<link xl:role="urn:other" xl:href="guide.xml#relative"/>'
                 '</para>')
        self.put("guide.xml", '<anchor xml:id="relative"/>')
        self.put("chapters/guide.xml", '<anchor xml:id="named"/>'
                 '<anchor xml:id="duplicated"/><anchor xml:id="duplicated"/>')
        docs = ["guide.xml", "a.xml", "chapters/guide.xml"]

        def source_report(options):
            result = self.run_manifest(json.dumps({"documents": docs, **options}), "--locations")
            self.assertEqual((result.returncode, result.stderr), (1, ""))
            return json.loads(result.stdout)["documents"][0]["report"]

        report = source_report({"document-names": {"guide.xml": "chapters/guide.xml"}})
        self.assertEqual(report["references"], 8)
        self.assertEqual([(f["code"], f["target-document"], f.get("target-path"), f["target"])
                          for f in report["findings"]],
                         [("ambiguous-target", "guide.xml", "chapters/guide.xml", "duplicated"),
                          ("missing-target", "guide.xml", "chapters/guide.xml", "relative"),
                          ("unmapped-document-name", "chapters/guide.xml", None, "named"),
                          ("unmapped-document-name", "https://example.invalid/help", None, "named")])
        for index, finding in zip((1, 2, 4, 5), report["findings"]):
            self.assertEqual(finding["source"], "source")
            self.assertTrue(finding["locations"][0].endswith(f"}}link[{index}]"))

        # Without the map, legacy relative and local fragment checks are unchanged.
        legacy = source_report({})
        self.assertEqual(legacy["references"], 10)
        self.assertEqual([(f.get("target-path"), f["target"]) for f in legacy["findings"]],
                         [("guide.xml", "named"), ("guide.xml", "duplicated"), (None, "missing"),
                          ("guide.xml", "named"), ("guide.xml", "named")])
        self.assertTrue(all("target-document" not in f for f in legacy["findings"]))

    def test_document_names_cannot_add_inputs_or_override_bindings(self):
        self.put("a.xml", "")
        (self.root / "never-read.xml").write_text("not XML", encoding="utf-8")
        for names, message in (
            ([], "document-names must be an object"),
            ({}, "document-names must list 1 to 128 names"),
            ({f"name-{i}": "a.xml" for i in range(129)}, "document-names must list 1 to 128 names"),
            ({"": "a.xml"}, "invalid document name"),
            ({"bad name": "a.xml"}, "invalid document name"),
            ({"bad#name": "a.xml"}, "invalid document name"),
            ({"a" * 1025: "a.xml"}, "invalid document name"),
            ({"manual": 12}, "must name a listed document path"),
            ({"manual": "never-read.xml"}, "must name a listed document path"),
            ({"manual": "../outside.xml"}, "must name a listed document path"),
        ):
            with self.subTest(message=message, value_type=type(names).__name__):
                self.assert_input_error(self.run_manifest(
                    json.dumps({"documents": ["a.xml"], "document-names": names})), message)
        self.assert_input_error(self.run_manifest(
            '{"documents":["a.xml"],"document-names":{"one":"a.xml","one":"a.xml"}}'),
            "duplicate manifest field")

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
