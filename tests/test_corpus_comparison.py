import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_corpus import ROOT, article


class CorpusComparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.old = self.root / "old"
        self.new = self.root / "new"
        self.old.mkdir()
        self.new.mkdir()

    def put(self, revision, name, body):
        path = revision / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(article(body), encoding="utf-8")

    def manifest(self, revision, *names):
        (revision / "manifest.json").write_text(json.dumps({"documents": names}), encoding="utf-8")

    def compare(self, *options, corpus=True):
        return subprocess.run([
            sys.executable, str(ROOT / "gutter.py"), *(["--corpus"] if corpus else []),
            "--baseline-corpus", str(self.old / "manifest.json"),
            str(self.new / "manifest.json"), *options,
        ], cwd=self.root, capture_output=True, text=True, timeout=15)

    def test_unchanged_source_reports_removed_anchor_and_file(self):
        for revision in (self.old, self.new):
            self.put(revision, "intro.xml", '<para xml:id="p">'
                     '<link xl:href="a/setup.xml#clock">A</link>'
                     '<link xl:href="b/setup.xml#clock">B</link>'
                     '<link xl:href="retired.xml#clock">Retired</link></para>')
            self.put(revision, "b/setup.xml", '<anchor xml:id="clock"/>')
        self.put(self.old, "a/setup.xml", '<anchor xml:id="clock"/>')
        self.put(self.new, "a/setup.xml", '<anchor xml:id="sync"/>')
        self.put(self.old, "retired.xml", '<anchor xml:id="clock"/><xref linkend="old"/>')
        self.put(self.new, "added.xml", '<xref linkend="new"/>')
        self.manifest(self.old, "retired.xml", "b/setup.xml", "intro.xml", "a/setup.xml")
        self.manifest(self.new, "intro.xml", "added.xml", "b/setup.xml", "a/setup.xml")
        result = self.compare("--locations")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        data = json.loads(result.stdout)
        self.assertEqual((data["format"], data["kind"]), (4, "corpus-comparison"))
        self.assertEqual([entry["path"] for entry in data["documents"]],
                         ["a/setup.xml", "added.xml", "b/setup.xml", "intro.xml", "retired.xml"])
        by_path = {entry["path"]: entry for entry in data["documents"]}
        intro = by_path["intro.xml"]["report"]
        self.assertEqual(intro["format"], 2)
        self.assertEqual([(f["code"], f["target-path"]) for f in intro["introduced"]],
                         [("missing-target", "a/setup.xml"), ("unlisted-document", "retired.xml")])
        self.assertTrue(intro["introduced"][1]["locations"][0].endswith("}link[3]"))
        self.assertEqual(by_path["added.xml"]["state"], "added")
        self.assertEqual(by_path["added.xml"]["report"]["introduced"][0]["target"], "new")
        self.assertEqual(by_path["retired.xml"]["state"], "removed")
        self.assertEqual(by_path["retired.xml"]["report"]["resolved"][0]["target"], "old")
        self.manifest(self.new, "b/setup.xml", "a/setup.xml", "added.xml", "intro.xml")
        self.assertEqual(self.compare("--locations").stdout, result.stdout)

    def test_counts_occurrences_per_source_and_target_at_current_or_old_location(self):
        link_a = '<link xl:href="a.xml#lost">A</link>'
        link_b = '<link xl:href="b.xml#lost">B</link>'
        for revision, links, extra in (
            (self.old, link_a + link_b, ""),
            (self.new, link_b + link_b, "<para/>"),
        ):
            self.put(revision, "index.xml", extra + f'<para xml:id="p">{links}</para>')
            self.put(revision, "a.xml", "")
            self.put(revision, "b.xml", "")
            self.put(revision, "other.xml", '<xref linkend="lost"/>')
            self.manifest(revision, "b.xml", "index.xml", "other.xml", "a.xml")
        result = self.compare("--locations")
        self.assertEqual(result.returncode, 1, result.stderr)
        by_path = {entry["path"]: entry["report"] for entry in json.loads(result.stdout)["documents"]}
        index = by_path["index.xml"]
        for key, target, suffix in (
            ("introduced", "b.xml", "}para[2]/Q{http://docbook.org/ns/docbook}link[2]"),
            ("persisting", "b.xml", "}para[2]/Q{http://docbook.org/ns/docbook}link[1]"),
            ("resolved", "a.xml", "}para[1]/Q{http://docbook.org/ns/docbook}link[1]"),
        ):
            finding, = index[key]
            self.assertEqual(finding["target-path"], target)
            self.assertTrue(finding["locations"][0].endswith(suffix), finding)
        self.assertEqual(by_path["other.xml"]["persisting"][0]["target"], "lost")

    def test_named_olinks_compare_independent_bindings_and_occurrences(self):
        for revision in (self.old, self.new):
            extra = "other" if revision == self.new else "retired"
            self.put(revision, "index.xml", '<para xml:id="p">'
                     '<olink targetdoc="guide" targetptr="lost">rebinding</olink>'
                     '<olink targetdoc="retained" targetptr="lost">unchanged</olink>'
                     f'<olink targetdoc="{extra}" targetptr="lost">unmapped</olink>'
                     '</para>')
            self.put(revision, "left.xml", "")
            self.put(revision, "right.xml", "")
            (revision / "manifest.json").write_text(json.dumps({
                "documents": ["right.xml", "left.xml", "index.xml"],
                "document-names": {"guide": "left.xml" if revision == self.old else "right.xml",
                                   "retained": "left.xml"},
            }), encoding="utf-8")
        result = self.compare("--locations")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)["documents"][0]["report"]
        for field, expected in (
            ("introduced", [("guide", "right.xml"), ("other", None)]),
            ("persisting", [("retained", "left.xml")]),
            ("resolved", [("guide", "left.xml"), ("retired", None)]),
        ):
            self.assertEqual([(item["target-document"], item.get("target-path"))
                              for item in report[field]], expected)
        self.manifest(self.new, "index.xml", "left.xml", "right.xml")
        removal = self.compare()
        self.assertEqual(removal.returncode, 0, removal.stderr)
        report = json.loads(removal.stdout)["documents"][0]["report"]
        self.assertEqual(report["introduced"], [])
        self.assertEqual(len(report["resolved"]), 3)

    def test_changing_named_link_spelling_keeps_baseline_occurrence(self):
        self.put(self.old, "index.xml", '<para xml:id="p">'
                 '<olink targetdoc="setup" targetptr="lost"/></para>')
        self.put(self.new, "index.xml", '<para xml:id="p">'
                 '<link xl:role="http://docbook.org/xlink/role/olink" xl:href="setup#lost"/></para>')
        for revision in (self.old, self.new):
            self.put(revision, "setup.xml", "")
            (revision / "manifest.json").write_text(json.dumps({
                "documents": ["index.xml", "setup.xml"],
                "document-names": {"setup": "setup.xml"},
            }), encoding="utf-8")
        result = self.compare("--locations")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        report = json.loads(result.stdout)["documents"][0]["report"]
        self.assertEqual((report["introduced"], report["resolved"]), ([], []))
        finding, = report["persisting"]
        self.assertEqual((finding["code"], finding["target-document"], finding["target-path"],
                          finding["target"]), ("missing-target", "setup", "setup.xml", "lost"))
        self.assertTrue(finding["locations"][0].endswith("}link[1]"))

    def test_duplicate_growth_is_scoped_to_each_file(self):
        anchor = '<anchor xml:id="same"/>'
        for revision, a, b in ((self.old, 2, 3), (self.new, 3, 2)):
            self.put(revision, "a.xml", anchor * a)
            self.put(revision, "b.xml", anchor * b)
            self.manifest(revision, "b.xml", "a.xml")
        result = self.compare()
        self.assertEqual(result.returncode, 1, result.stderr)
        first, second = (e["report"] for e in json.loads(result.stdout)["documents"])
        self.assertEqual(first["introduced"], [{"code": "duplicate-anchor", "target": "same", "count": 3}])
        self.assertEqual(first["resolved"], [])
        self.assertEqual(second["persisting"], [{"code": "duplicate-anchor", "target": "same", "count": 2}])
        self.assertEqual(second["introduced"], [])

    def test_only_introduced_findings_fail_and_input_errors_are_atomic(self):
        self.put(self.old, "a.xml", '<xref linkend="old"/><xref linkend="known"/>')
        self.put(self.new, "a.xml", '<xref linkend="known"/>')
        self.manifest(self.old, "a.xml")
        self.manifest(self.new, "a.xml")
        clean = self.compare()
        self.assertEqual(clean.returncode, 0, clean.stderr)
        report = json.loads(clean.stdout)["documents"][0]["report"]
        self.assertEqual(report["introduced"], [])
        self.assertEqual(report["persisting"][0]["target"], "known")
        self.assertEqual(report["resolved"][0]["target"], "old")
        for revision, role in ((self.old, "baseline"), (self.new, "current")):
            self.manifest(revision, "missing.xml")
            result = self.compare()
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn(f"{role} corpus: document 'missing.xml'", result.stderr)
            self.manifest(revision, "a.xml")
        invalid = self.compare(corpus=False)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("--baseline-corpus requires --corpus", invalid.stderr)

    def test_label_anchors_are_not_borrowed_from_other_corpus_documents(self):
        links = ('<anchor xml:id="local-destination"/>'
                 '<xref linkend="local-destination" endterm="caption"/>'
                 '<link xl:href="chapter.xml#destination">Chapter</link>')
        self.put(self.old, "index.xml",
                 '<para xml:id="p">' + links + '<phrase xml:id="caption">Text</phrase></para>')
        self.put(self.new, "index.xml",
                 '<para xml:id="p">' + links + '<phrase xml:id="caption-new">Text</phrase></para>')
        for revision in (self.old, self.new):
            self.put(revision, "chapter.xml", '<section xml:id="destination">'
                     '<title xml:id="caption">Chapter</title></section>')
            self.manifest(revision, "index.xml", "chapter.xml")
        result = self.compare()
        self.assertEqual(result.returncode, 1, result.stderr)
        by_path = {entry["path"]: entry["report"] for entry in json.loads(result.stdout)["documents"]}
        self.assertEqual(by_path["chapter.xml"]["introduced"], [])
        self.assertEqual(by_path["index.xml"]["introduced"], [
            {"code": "missing-label", "target": "caption", "source": "p"},
        ])

    def test_callout_mark_does_not_resolve_in_a_different_manifest_document(self):
        callout = ('<calloutlist><callout arearefs="mark"><para>Explanation</para>'
                   '</callout></calloutlist>')
        mark = '<programlisting><co xml:id="mark"/></programlisting>'
        self.put(self.old, "source.xml", mark + callout)
        self.put(self.new, "source.xml", callout)
        self.put(self.new, "other.xml", mark)
        self.manifest(self.old, "source.xml")
        self.manifest(self.new, "source.xml", "other.xml")
        result = self.compare()
        self.assertEqual(result.returncode, 1, result.stderr)
        reports = {e["path"]: e["report"] for e in json.loads(result.stdout)["documents"]}
        self.assertEqual(reports["source.xml"]["introduced"], [
            {"code": "missing-callout-area", "target": "mark", "source": None},
        ])
        self.assertEqual(reports["other.xml"]["introduced"], [])
