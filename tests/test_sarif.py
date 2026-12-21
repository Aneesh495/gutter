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

    def write_files(self, files, *, directory=None):
        folder = self.docs if directory is None else self.root / directory
        manifest = folder / "manifest.json"
        for name, body in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(article(body), encoding="utf-8")
        manifest.write_text(json.dumps({"documents": list(files)}), encoding="utf-8")
        return manifest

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

    def test_prefix_rebases_current_and_resolved_locations_without_changing_json(self):
        before = self.root / "baseline checkout"
        before.mkdir()
        old = self.write_files({
            "intro.xml": '<xref linkend="old-target"/>',
            "removed.xml": '<xref linkend="deleted-target"/>',
        }, directory=before.name)
        self.write_files({"intro.xml": '<xref linkend="new-target"/>'})
        args = ("--baseline-corpus", str(old))
        prefix = "docs & notes/manual"
        standalone = self.audit(*args, "--sarif", "--sarif-prefix", prefix)
        self.assertEqual(standalone.returncode, 1, standalone.stderr)
        entries = json.loads(standalone.stdout)["runs"][0]["results"]
        introduced, = [e for e in entries if e["baselineState"] == "new"]
        resolved = [e for e in entries if e["baselineState"] == "absent"]
        self.assertEqual(len(resolved), 2)
        self.assertEqual(introduced["locations"][0]["physicalLocation"], {
            "artifactLocation": {"uri": "docs%20%26%20notes/manual/intro.xml"},
            "region": {"startLine": 1},
        })
        self.assertEqual({e["properties"]["gutterBaselineSource"]["uri"] for e in resolved},
                         {"docs%20%26%20notes/manual/intro.xml",
                          "docs%20%26%20notes/manual/removed.xml"})
        self.assertTrue(all("locations" not in e for e in resolved))
        self.assertNotIn(str(self.root), standalone.stdout)

        sidecar = self.root / "rebased.sarif"
        combined = self.audit(*args, "--sarif-out", str(sidecar), "--sarif-prefix", prefix)
        self.assertEqual(combined.returncode, 1, combined.stderr)
        self.assertEqual(sidecar.read_text(encoding="utf-8"), standalone.stdout)
        self.assertEqual(json.loads(combined.stdout), json.loads(self.audit(*args, "--source-lines").stdout))

    def test_prefix_applies_to_all_duplicate_anchor_locations(self):
        self.write_files({"duplicate.xml": '<anchor xml:id="x"/>\n<anchor xml:id="x"/>'})
        result = self.audit("--sarif", "--sarif-prefix", "handbook")
        self.assertEqual(result.returncode, 1, result.stderr)
        finding, = json.loads(result.stdout)["runs"][0]["results"]
        self.assertEqual(finding["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
                         "handbook/duplicate.xml")
        self.assertEqual(finding["relatedLocations"][0]["physicalLocation"]["artifactLocation"]["uri"],
                         "handbook/duplicate.xml")

    def test_prefix_rejects_noncanonical_paths_and_requires_corpus_sarif(self):
        self.write_files({"intro.xml": "<para>OK</para>"})
        for value in ("/docs", "../docs", "docs/./guide", "docs//guide",
                      "docs/", "", "root%20dir", "docs#one", "C:\\docs"):
            with self.subTest(value=value):
                bad = self.audit("--sarif", "--sarif-prefix", value)
                self.assertEqual(bad.returncode, 2)
                self.assertIn("canonical relative directory", bad.stderr)
                self.assertEqual(bad.stdout, "")
        for bad in (self.audit("--sarif-prefix", "docs"),
                    self.cli("--sarif", "--sarif-prefix", "docs", str(self.docs / "intro.xml"))):
            self.assertEqual(bad.returncode, 2)
            self.assertIn("--sarif-prefix requires --corpus and", bad.stderr)
            self.assertEqual(bad.stdout, "")

    def test_standalone_sarif_path_rejects_invalid_paths_before_reading(self):
        manual = self.root / "missing.xml"
        for value in ("/docs/manual.xml", "../manual.xml", "docs/../manual.xml",
                      "docs/manual.xml/", "docs/manual%20notes.xml", ""):
            with self.subTest(value=value):
                run = self.cli("--sarif", "--sarif-path", value, str(manual))
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertIn("--sarif-path must be a canonical relative file path", run.stderr)
                self.assertEqual(run.stdout, "")
        for flags in ((), ("--sarif", "--corpus")):
            run = self.cli(*flags, "--sarif-path=docs/manual.xml", str(manual))
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn("--sarif-path requires a standalone manual", run.stderr)
            self.assertEqual(run.stdout, "")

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
            (("--corpus", "--sarif", "--sarif-out", "report.sarif", str(self.manifest)),
             "not allowed with argument --sarif"),
            (("--sarif", "--corpus", "--source-lines", str(self.manifest)), "--sarif supplies its own source locations"),
            (("--sarif", "--corpus", "--locations", str(self.manifest)), "--sarif supplies its own source locations"),
        )
        for args, diagnostic in cases:
            with self.subTest(args=args):
                completed = self.cli(*args)
                self.assertEqual(completed.returncode, 2)
                self.assertIn(diagnostic, completed.stderr)
                self.assertEqual(completed.stdout, "")
                self.assertFalse((self.root / "report.sarif").exists())

    def compare(self, baseline, *args):
        return self.audit("--baseline-corpus", str(baseline), "--summary", *args)

    def baseline(self, files):
        return self.write_files(files, directory="baseline")

    def test_comparison_uses_current_locations_and_baseline_only_evidence(self):
        old = self.baseline({
            "guide.xml": '\n<xref linkend="persist"/>\n<xref linkend="fixed"/>',
            "retired chapter.xml": '\n\n<xref linkend="retired"/>',
        })
        self.write_files({
            "guide.xml": '\n\n\n<xref linkend="persist"/>\n<xref linkend="introduced"/>',
            "added.xml": '\n<xref linkend="fresh"/>',
        })
        actual = self.compare(old, "--sarif")
        native = self.compare(old, "--source-lines")
        self.assertEqual((actual.returncode, actual.stderr), (1, native.stderr))
        self.assertEqual(
            [(v["baselineState"], v.get("locations", [{}])[0].get("physicalLocation"))
             for v in json.loads(actual.stdout)["runs"][0]["results"]],
            [
                ("new", {"artifactLocation": {"uri": "added.xml"}, "region": {"startLine": 2}}),
                ("new", {"artifactLocation": {"uri": "guide.xml"}, "region": {"startLine": 5}}),
                ("unchanged", {"artifactLocation": {"uri": "guide.xml"}, "region": {"startLine": 4}}),
                ("absent", None),
                ("absent", None),
            ],
        )
        absent = [v for v in json.loads(actual.stdout)["runs"][0]["results"]
                  if v["baselineState"] == "absent"]
        self.assertTrue(all("locations" not in v and "relatedLocations" not in v for v in absent))
        self.assertEqual([v["properties"]["gutterBaselineSource"] for v in absent], [
            {"uri": "guide.xml", "lines": [3]},
            {"uri": "retired%20chapter.xml", "lines": [3]},
        ])
        self.assertNotIn(str(self.root), actual.stdout)
        self.assertNotIn("baselineState", native.stdout)

    def test_duplicate_magnitude_changes_are_updated_but_only_worsening_fails(self):
        old = self.baseline({
            "same.xml": '<anchor xml:id="x"/>\n<para xml:id="x"/>\n<section xml:id="x"/>',
        })
        for size, expected in ((2, 0), (3, 0), (4, 1)):
            with self.subTest(size=size):
                self.write_files({"same.xml": '\n'.join(['<anchor xml:id="x"/>'] * size)})
                result = self.compare(old, "--sarif")
                native = self.compare(old, "--source-lines")
                self.assertEqual((result.returncode, result.stderr), (expected, native.stderr))
                entry, = json.loads(result.stdout)["runs"][0]["results"]
                self.assertEqual(entry["baselineState"], "unchanged" if size == 3 else "updated")
                self.assertEqual(len(entry["relatedLocations"]), size - 1)

    def test_introduced_only_includes_worsened_debt_but_not_unchanged_or_fixed(self):
        old = self.baseline({
            "guide.xml": '<anchor xml:id="x"/>' * 2
                         + '<xref linkend="existing"/><xref linkend="fixed"/>',
            "retired.xml": '<xref linkend="gone"/>',
        })
        self.write_files({
            "guide.xml": '<anchor xml:id="x"/>' * 3
                         + '<xref linkend="existing"/><xref linkend="new"/>',
        })
        options = ("--sarif-introduced-only", "--sarif-prefix", "docs")
        full = self.compare(old, "--sarif")
        filtered = self.compare(old, "--sarif", *options)
        self.assertEqual((filtered.returncode, filtered.stderr), (1, full.stderr))
        results = json.loads(filtered.stdout)["runs"][0]["results"]
        self.assertEqual([(v["ruleId"], v["baselineState"]) for v in results],
                         [("duplicate-anchor", "updated"), ("missing-target", "new")])
        self.assertTrue(all(v["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
                            == "docs/guide.xml" for v in results))
        for current in ('<anchor xml:id="x"/>' * 2, '<anchor xml:id="x"/>'):
            self.write_files({"guide.xml": current + '<xref linkend="existing"/>'})
            filtered = self.compare(old, "--sarif", *options)
            self.assertEqual(filtered.returncode, 0, filtered.stderr)
            self.assertEqual(json.loads(filtered.stdout)["runs"][0]["results"], [])

    def test_introduced_only_standalone_sidecar_preserves_complete_json(self):
        old = self.docs / "before.xml"
        current = self.docs / "current.xml"
        old.write_text(article('<xref linkend="old"/><xref linkend="fixed"/>'), encoding="utf-8")
        current.write_text(article('<xref linkend="old"/><xref linkend="new"/>'), encoding="utf-8")
        args = ("--summary", "--baseline", str(old), str(current))
        native = self.cli(*args, "--source-lines")
        sidecar = self.root / "filtered.sarif"
        filtered = self.cli(*args, "--sarif-out", str(sidecar), "--sarif-introduced-only",
                            "--sarif-path", "docs/handbook.xml")
        self.assertEqual((filtered.returncode, filtered.stdout, filtered.stderr),
                         (1, native.stdout, native.stderr))
        finding, = json.loads(sidecar.read_text())["runs"][0]["results"]
        self.assertEqual(finding["baselineState"], "new")
        self.assertIn('"new"', finding["message"]["text"])
        self.assertEqual(finding["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
                         "docs/handbook.xml")

    def test_introduced_only_requires_a_baseline_and_sarif(self):
        self.write_files({"guide.xml": "<para/>"})
        path = str(self.docs / "guide.xml")
        for args in (("--sarif", path), ("--baseline", path, path),
                     ("--corpus", "--sarif", str(self.manifest))):
            with self.subTest(args=args):
                completed = self.cli("--sarif-introduced-only", *args)
                self.assertEqual(completed.returncode, 2)
                self.assertIn("requires a baseline comparison", completed.stderr)
                self.assertEqual(completed.stdout, "")

    def test_occurrences_preserve_native_counts_and_determinism(self):
        old = self.baseline({
            "guide.xml": '\n<xref linkend="repeat"/>\n<xref linkend="repeat"/>',
            "intro.xml": '<para/>',
        })
        self.write_files({"intro.xml": '<para/>', "guide.xml": '<xref linkend="repeat"/>'})
        reduced = self.compare(old, "--sarif")
        self.assertEqual(reduced.returncode, 0, reduced.stderr)
        self.assertIn("0 introduced, 1 persisting, 1 resolved", reduced.stderr)
        live, absent = json.loads(reduced.stdout)["runs"][0]["results"]
        self.assertEqual((live["baselineState"], absent["baselineState"]), ("unchanged", "absent"))
        self.assertEqual(absent["properties"]["gutterBaselineSource"]["lines"], [3])
        self.manifest.write_text('{"documents":["guide.xml","intro.xml"]}', encoding="utf-8")
        self.assertEqual(self.compare(old, "--sarif").stdout, reduced.stdout)
        self.write_files({"intro.xml": '<para/>',
                          "guide.xml": '<xref linkend="repeat"/>\n' * 3})
        grown = self.compare(old, "--sarif")
        self.assertEqual(grown.returncode, 1, grown.stderr)
        self.assertEqual([v["baselineState"] for v in json.loads(grown.stdout)["runs"][0]["results"]],
                         ["new", "unchanged", "unchanged"])

    def test_same_snapshot_output_matches_both_standalone_reports(self):
        old = self.baseline({
            "guide.xml": '<anchor xml:id="duplicate"/>' * 3 + '\n<xref linkend="fixed"/>',
        })
        self.write_files({
            "guide.xml": '<anchor xml:id="duplicate"/>' * 2 + '\n<xref linkend="new"/>',
            "new chapter.xml": '\n<xref linkend="another"/>',
        })
        sidecar = self.root / "local results.sarif"
        expected_json = self.compare(old, "--source-lines")
        expected_sarif = self.compare(old, "--sarif")
        actual = self.compare(old, "--sarif-out", str(sidecar))
        self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                         (expected_json.returncode, expected_json.stdout, expected_json.stderr))
        self.assertEqual(sidecar.read_bytes(), expected_sarif.stdout.encode("utf-8"))

    def test_sidecar_refuses_overwrite_without_partial_native_stdout(self):
        self.write_files({"guide.xml": '<xref linkend="missing"/>'})
        sidecar = self.root / "held.sarif"
        sidecar.write_bytes(b"preserve this")
        entries = set(self.root.iterdir())
        actual = self.audit("--sarif-out", str(sidecar))
        self.assertEqual((actual.returncode, actual.stdout), (2, ""))
        self.assertIn("already exists", actual.stderr)
        self.assertEqual(sidecar.read_bytes(), b"preserve this")
        self.assertEqual(set(self.root.iterdir()), entries)

    def test_invalid_baseline_produces_no_partial_sarif(self):
        old = self.baseline({"guide.xml": '<para/>'})
        self.write_files({"guide.xml": '<xref linkend="broken"/>'})
        (old.parent / "guide.xml").write_text("<bad>", encoding="utf-8")
        result = self.compare(old, "--sarif")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("baseline corpus:", result.stderr)
        sidecar = self.root / "unwritten.sarif"
        combined = self.compare(old, "--sarif-out", str(sidecar))
        self.assertEqual((combined.returncode, combined.stdout), (2, ""))
        self.assertFalse(sidecar.exists())


class SingleDocumentSarif(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="gutter single ")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def document(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(article(body), encoding="utf-8")
        return path

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            cwd=self.root, capture_output=True, text=True, timeout=15,
        )

    def test_single_document_uses_encoded_relative_file_and_exact_line(self):
        source = self.document("chapters/café & tools.xml", '\n\n<xref linkend="missing"/>')
        result = self.cli("--sarif", "--summary", source)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("1 finding; 1 of 1 documents affected", result.stderr)
        finding, = json.loads(result.stdout)["runs"][0]["results"]
        self.assertEqual(finding["locations"], [{"physicalLocation": {
            "artifactLocation": {"uri": "chapters/caf%C3%A9%20%26%20tools.xml"},
            "region": {"startLine": 3},
        }}])
        self.assertNotIn(str(self.root), result.stdout)

    def test_single_document_keeps_relative_uri_through_a_worktree_alias(self):
        self.document("chapters/guide.xml", '<xref linkend="missing"/>')
        aliases = tempfile.TemporaryDirectory(prefix="gutter path alias ")
        self.addCleanup(aliases.cleanup)
        alias = Path(aliases.name) / "worktree"
        alias.symlink_to(self.root, target_is_directory=True)
        result = self.cli("--sarif", alias / "chapters" / "guide.xml")
        self.assertEqual(result.returncode, 1, result.stderr)
        finding, = json.loads(result.stdout)["runs"][0]["results"]
        self.assertEqual(finding["locations"][0]["physicalLocation"]["artifactLocation"],
                         {"uri": "chapters/guide.xml"})
        self.assertNotIn(str(self.root), result.stdout)

    def test_comparison_sidecar_preserves_native_output_and_revision_locations(self):
        old = self.document("old/earlier.xml",
                            '\n<anchor xml:id="dup"/><anchor xml:id="dup"/>\n<xref linkend="fixed"/>')
        now = self.document("docs/current.xml",
                            '\n\n<xref linkend="introduced"/>\n<anchor xml:id="dup"/>'
                            '\n<anchor xml:id="dup"/><anchor xml:id="dup"/>')
        native = self.cli("--source-lines", "--baseline", old, now)
        log = self.cli("--sarif", "--baseline", old, now)
        sidecar = self.root / "changes.sarif"
        paired = self.cli("--sarif-out", sidecar, "--baseline", old, now)
        self.assertEqual(log.returncode, 1, log.stderr)
        self.assertEqual((paired.returncode, paired.stdout, paired.stderr),
                         (native.returncode, native.stdout, native.stderr))
        self.assertEqual(sidecar.read_bytes(), log.stdout.encode("utf-8"))
        findings = json.loads(log.stdout)["runs"][0]["results"]
        by_rule_state = {(f["ruleId"], f["baselineState"]): f for f in findings}
        self.assertEqual(set(by_rule_state), {
            ("missing-target", "new"), ("duplicate-anchor", "updated"),
            ("missing-target", "absent"),
        })
        duplicate = by_rule_state["duplicate-anchor", "updated"]
        self.assertEqual(duplicate["locations"][0]["physicalLocation"], {
            "artifactLocation": {"uri": "docs/current.xml"}, "region": {"startLine": 4},
        })
        cleared = by_rule_state["missing-target", "absent"]
        self.assertNotIn("locations", cleared)
        self.assertEqual(cleared["properties"]["gutterBaselineSource"],
                         {"uri": "old/earlier.xml", "lines": [3]})


if __name__ == "__main__":
    unittest.main()
