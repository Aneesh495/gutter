"""Run pure typed-IDREF decisions in Saxon, independent of the CLI."""
import json
from pathlib import Path
import tempfile
import unittest

from saxonche import PySaxonProcessor

ROOT = Path(__file__).resolve().parents[1]


class NativeTypedIDREF(unittest.TestCase):
    def test_native_match_cardinality_and_namespace(self):
        with tempfile.TemporaryDirectory() as directory:
            suite = Path(directory) / "native.xsl"
            suite.write_text(f'''<xsl:stylesheet version="3.0"
 xmlns:xsl="http://www.w3.org/1999/XSL/Transform" xmlns:xs="http://www.w3.org/2001/XMLSchema"
 xmlns:g="urn:gutter:audit" xmlns:db="http://docbook.org/ns/docbook" xmlns:f="urn:foreign">
 <xsl:import href="{(ROOT / 'gutter_audit/audit.xsl').as_uri()}"/>
 <xsl:output method="json"/>
 <xsl:template name="test">
  <xsl:variable name="nodes" as="element()+"><db:co/><db:area/><f:co/></xsl:variable>
  <xsl:variable name="expected" select="(xs:QName('db:co'), xs:QName('db:area'))"/>
  <xsl:sequence select="array {{
   g:typed-idref-code((), $expected, 'marker'),
   g:typed-idref-code($nodes[1], $expected, 'marker'),
   g:typed-idref-code($nodes[2], $expected, 'marker'),
   g:typed-idref-code($nodes[3], $expected, 'marker'),
   g:typed-idref-code($nodes[position() le 2], $expected, 'marker'),
   g:typed-idref-code($nodes[3], xs:QName('db:co'), 'marker')
  }}"/>
 </xsl:template></xsl:stylesheet>''', encoding="utf-8")
            with PySaxonProcessor(license=False) as processor:
                executable = processor.new_xslt30_processor().compile_stylesheet(stylesheet_file=str(suite))
                actual = json.loads(executable.call_template_returning_string('test'))
        self.assertEqual(actual, ['missing-marker', 'wrong-marker-kind', 'ambiguous-marker', 'wrong-marker-kind'])
