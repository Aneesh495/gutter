"""Verify typed DocBook command synopsis references via the CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT, manual


FIXTURE = ROOT / "tests" / "fixtures" / "synopsis-fragments.xml"


class SynopsisFragments(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            capture_output=True, text=True, timeout=15,
        )

    def test_renamed_fragment_annotation_points_to_unchanged_option_list(self):
        valid = self.cli("--source-lines", FIXTURE)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(json.loads(valid.stdout)["references"], 0)
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / "candidate.xml"
            candidate.write_text(FIXTURE.read_text(encoding="utf-8").replace(
                'xml:id="retry-options"', 'xml:id="retries"'), encoding="utf-8")
            result = self.cli("--source-lines", "--baseline", FIXTURE, candidate)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        finding, = report["introduced"]
        self.assertEqual((finding["code"], finding["target"], finding["source"], finding["lines"]),
                         ("missing-synopsis-fragment", "retry-options", "commands", [8]))
        self.assertEqual((report["persisting"], report["resolved"]), ([], []))

    def test_kind_and_ambiguity_are_distinct_and_foreign_nodes_are_ignored(self):
        body = """
<cmdsynopsis xml:id="source">
  <command>relayctl</command>
  <arg><synopfragmentref linkend="wrong">wrong</synopfragmentref></arg>
  <arg><synopfragmentref linkend="repeat">ambiguous</synopfragmentref></arg>
  <f:synopfragmentref linkend="ignored">foreign</f:synopfragmentref>
  <arg><synopfragmentref f:linkend="ignored">foreign attribute</synopfragmentref></arg>
  <synopfragment xml:id="repeat"><arg>one</arg></synopfragment>
  <synopfragment xml:id="repeat"><arg>two</arg></synopfragment>
</cmdsynopsis>
<para xml:id="wrong">Not a fragment.</para>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.xml"
            path.write_text(manual(body), encoding="utf-8")
            result = self.cli("--source-lines", path)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["references"], 0)
        duplicate, *findings = report["findings"]
        self.assertEqual(duplicate["code"], "duplicate-anchor")
        self.assertEqual([(f["code"], f["target"], f["source"]) for f in findings], [
            ("wrong-synopsis-fragment-kind", "wrong", "source"),
            ("ambiguous-synopsis-fragment", "repeat", "source"),
        ])

    def test_corpus_cannot_satisfy_typed_local_reference_from_a_neighbor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source.xml").write_text(manual(
                '\n<cmdsynopsis><command>relayctl</command><arg>'
                '<synopfragmentref linkend="neighbor">retry</synopfragmentref>'
                '</arg></cmdsynopsis>'), encoding="utf-8")
            (root / "neighbor.xml").write_text(manual(
                '<cmdsynopsis><command>relayctl</command><synopfragment xml:id="neighbor">'
                '<arg>--retry</arg></synopfragment></cmdsynopsis>'), encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text('{"documents":["source.xml","neighbor.xml"]}', encoding="utf-8")
            result = self.cli("--corpus", "--sarif", manifest)
        self.assertEqual(result.returncode, 1, result.stderr)
        run, = json.loads(result.stdout)["runs"]
        finding, = run["results"]
        self.assertEqual(finding["ruleId"], "missing-synopsis-fragment")
        self.assertEqual(finding["locations"], [{"physicalLocation": {
            "artifactLocation": {"uri": "source.xml"}, "region": {"startLine": 2},
        }}])
