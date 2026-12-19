"""Use normalized IDREF text without rewriting URI fragments."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def audit(xml, current=None):
    def article(body):
        return (
            '<article xmlns="http://docbook.org/ns/docbook" '
            'xmlns:xlink="http://www.w3.org/1999/xlink">' + body + '</article>'
        )

    with tempfile.TemporaryDirectory() as work:
        baseline = Path(work) / "baseline.xml"
        baseline.write_text(article(xml), encoding="utf-8")
        args = [str(baseline)]
        if current is not None:
            revision = Path(work) / "current.xml"
            revision.write_text(article(current), encoding="utf-8")
            args = ["--baseline", str(baseline), str(revision)]
        result = subprocess.run(
            [sys.executable, str(ROOT / "gutter.py"), *args],
            capture_output=True, text=True, timeout=10, check=False,
        )
        return result, json.loads(result.stdout)


class IDREFWhitespace(unittest.TestCase):
    def test_padded_navigation_and_typed_ids_resolve(self):
        result, report = audit("""
          <para xml:id="section">
            <phrase xml:id="caption">Explanation</phrase>
            <xref linkend="&#x9;section&#xA;" endterm=" caption "/>
            <footnote xml:id="note"><para>Note</para></footnote>
            <footnoteref linkend="&#xD;note&#x9;"/>
          </para>
          <glossary><glossentry xml:id="term"><glossterm>Term</glossterm>
            <glosssee otherterm="&#xA;term "/></glossentry></glossary>
        """)
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report["references"], 1)
        self.assertEqual(report["findings"], [])

    def test_padded_index_end_pairs_in_both_lookup_directions(self):
        result, report = audit("""
          <para>
            <indexterm class="startofrange" xml:id="window"><primary>Term</primary></indexterm>
            <indexterm class="endofrange" startref="&#x9;window&#xA;"/>
          </para>
        """)
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report["findings"], [])

    def test_padding_an_existing_missing_id_does_not_introduce_debt(self):
        result, report = audit(
            '<para xml:id="p"><xref linkend="lost"/></para>',
            '<para xml:id="p"><xref linkend=" &#x9;lost "/></para>',
        )
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report["introduced"], [])
        self.assertEqual(report["persisting"][0]["target"], "lost")

    def test_idrefs_are_not_split_and_xlink_fragments_are_not_trimmed(self):
        result, report = audit("""
          <para xml:id="one"><phrase xml:id="two">Two</phrase>
            <xref linkend="one two"/>
            <link xlink:href="# absent ">Not a bare fragment</link>
          </para>
        """)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["references"], 1)
        self.assertEqual(report["findings"], [
            {"code": "missing-target", "target": "one two", "source": "one"},
        ])
