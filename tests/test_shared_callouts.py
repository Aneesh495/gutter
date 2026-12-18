"""Shared callout marks must resolve to a single local DocBook co."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_fragments import ROOT, manual


FIXTURE = ROOT / "tests" / "fixtures" / "shared-callouts.xml"


class SharedCallouts(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
            capture_output=True, text=True, timeout=15,
        )

    def test_removing_definition_flags_unchanged_shared_mark(self):
        valid = self.cli("--source-lines", FIXTURE)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(json.loads(valid.stdout)["references"], 0)
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / "candidate.xml"
            candidate.write_text(FIXTURE.read_text(encoding="utf-8").replace(
                'xml:id="restart-marker"', 'xml:id="relay-marker"').replace(
                'arearefs="restart-marker"', 'arearefs="relay-marker"'), encoding="utf-8")
            result = self.cli("--source-lines", "--baseline", FIXTURE, candidate)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        finding, = report["introduced"]
        self.assertEqual((finding["code"], finding["target"], finding["source"], finding["lines"]),
                         ("missing-callout-marker", "restart-marker", "restart", [6]))
        self.assertEqual((report["persisting"], report["resolved"]), ([], []))

    def test_wrong_kind_duplicate_and_foreign_markers(self):
        body = """
<section xml:id="restart"><title>Restart</title>
  <para xml:id="wrong">A paragraph is not a callout marker.</para>
  <programlisting><co xml:id="repeat"/><co xml:id="repeat"/></programlisting>
  <screen><coref linkend="wrong"/><coref linkend="repeat"/>
    <f:coref linkend="ignored"/><coref f:linkend="ignored"/>
  </screen>
</section>"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.xml"
            source.write_text(manual(body), encoding="utf-8")
            result = self.cli("--source-lines", source)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["references"], 0)
        self.assertEqual([(f["code"], f["target"]) for f in report["findings"]], [
            ("duplicate-anchor", "repeat"),
            ("wrong-callout-marker-kind", "wrong"),
            ("ambiguous-callout-marker", "repeat"),
        ])

    def test_another_corpus_manual_cannot_supply_the_callout_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source.xml").write_text(manual(
                '\n<screen><coref linkend="remote"/></screen>'), encoding="utf-8")
            (root / "other.xml").write_text(manual(
                '<programlisting><co xml:id="remote"/></programlisting>'), encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text('{"documents":["source.xml","other.xml"]}', encoding="utf-8")
            result = self.cli("--corpus", "--sarif", manifest)
        self.assertEqual(result.returncode, 1, result.stderr)
        run, = json.loads(result.stdout)["runs"]
        finding, = run["results"]
        self.assertEqual(finding["ruleId"], "missing-callout-marker")
        self.assertEqual(finding["locations"], [{"physicalLocation": {
            "artifactLocation": {"uri": "source.xml"}, "region": {"startLine": 2},
        }}])


if __name__ == "__main__":
    unittest.main()
