"""Native repair plans never rewrite unrelated IDs or on-disk input."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RenamePlan(unittest.TestCase):
    def run_plan(self, documents, source, old, new, names=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path, body in documents.items():
                (root/path).write_text(
                    '<article xmlns="http://docbook.org/ns/docbook" '
                    'xmlns:xl="http://www.w3.org/1999/xlink">' + body + '</article>')
            manifest = {'documents':list(documents)}
            if names:
                manifest['document-names'] = names
            (root/'manifest.json').write_text(json.dumps(manifest))
            before = {p.name:p.read_bytes() for p in root.iterdir()}
            result = subprocess.run([sys.executable,str(ROOT/'gutter.py'),'--corpus','--graph',
                                     str(root/'manifest.json'),'--plan-anchor-rename',source,old,new],
                                    cwd=root, capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual({p.name:p.read_bytes() for p in root.iterdir()},before)
            return json.loads(result.stdout)

    def test_same_id_in_other_document_and_external_reference_are_untouched(self):
        docs={
            'a.xml':'<anchor xml:id="tip"/><xref linkend="tip"/>'
                    '<link xl:href="./b.xml#tip">rename</link>'
                    '<link xl:href="https://example.invalid/#tip">external</link>'
                    '<olink targetdoc="B" targetptr="tip"/>',
            'b.xml':'<footnote xml:id="tip"><para>note</para></footnote>'
                    '<footnoteref linkend="tip"/><xref linkend="tip"/>',
        }
        plan=self.run_plan(docs,'b.xml','tip','renamed',{'B':'b.xml'})
        self.assertEqual(plan['kind'],'anchor-rename-plan')
        edits=plan['edits']
        self.assertEqual(len(edits),5)
        self.assertEqual({(e['path'],e['before'],e['after']) for e in edits},{
            ('a.xml','./b.xml#tip','./b.xml#renamed'),
            ('a.xml','tip','renamed'),('b.xml','tip','renamed')})
        self.assertEqual(sum(e['kind']=='navigation' for e in edits),3)
        self.assertTrue(all(not e['before'].startswith('https:') for e in edits))
        self.assertEqual(sum(len(d['report']['introduced']) for d in plan['bare-audit']['documents']),4)
        self.assertEqual(sum(len(d['report']['introduced']) for d in plan['planned-audit']['documents']),0)
        self.assertEqual(plan['planned-graph']['dependency-changes'],[])

    def test_list_tokens_preserve_separation_and_wrong_kind_remains_visible(self):
        docs={'a.xml':'<co xml:id="tip"/><co xml:id="tip2"/>'
                       '<callout arearefs="tip  tip2 tip"><para>x</para></callout>'
                       '<indexterm zone="tip2 tip"><primary>x</primary></indexterm>'
                       '<coref linkend="tip"/><footnoteref linkend="tip"/>'}
        plan=self.run_plan(docs,'a.xml','tip','new-tip')
        values=[(e['before'],e['after']) for e in plan['edits']]
        self.assertIn(('tip  tip2 tip','new-tip  tip2 new-tip'),values)
        self.assertIn(('tip2 tip','tip2 new-tip'),values)
        self.assertEqual(len(plan['edits']),4)
        audit=plan['planned-audit']['documents'][0]['report']
        self.assertEqual([f['code'] for f in audit['introduced']],['missing-footnote'])
        self.assertEqual([f['code'] for f in audit['resolved']],['wrong-footnote-kind'])


if __name__ == '__main__':
    unittest.main()
