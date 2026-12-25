"""Graph revisions distinguish anchor semantics from layout and occurrence count."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

def compare(old, new, old_names=None, new_names=None):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for sub, documents, names in [('old',old,old_names),('new',new,new_names)]:
            folder = root / sub
            folder.mkdir()
            for name, body in documents.items():
                (folder / name).write_text(
                    '<article xmlns="http://docbook.org/ns/docbook" '
                    'xmlns:xl="http://www.w3.org/1999/xlink">'+body+'</article>')
            manifest = {'documents': list(documents)}
            if names:
                manifest['document-names'] = names
            (folder/'manifest.json').write_text(json.dumps(manifest))
        result = subprocess.run(
            [sys.executable,str(ROOT/'gutter.py'),'--corpus','--graph',
             '--baseline-corpus',str(root/'old/manifest.json'),str(root/'new/manifest.json')],
            cwd=root, capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise AssertionError(result.stderr)
        return json.loads(result.stdout)


class DependencyComparison(unittest.TestCase):
    def test_deleted_anchor_breaks_unchanged_reference_and_old_impact(self):
        old = {'a.xml':'<anchor xml:id="a"/><link xl:href="b.xml#b">b</link>',
               'b.xml':'<anchor xml:id="b"/>',
               'c.xml':'<link xl:href="a.xml#a">a</link>'}
        new = dict(old)
        new['b.xml'] = '<anchor xml:id="renamed"/>'
        data = compare(old, new)
        self.assertEqual(data['kind'], 'document-dependency-comparison')
        self.assertEqual({(a['id'],a['state']) for a in data['anchor-changes']},
                         {('b','removed'),('renamed','added')})
        refs = {(r['count-delta'],(r['before'] or r['after'])['state'])
                for r in data['reference-changes']}
        self.assertEqual(refs, {(-1,'resolved'),(1,'missing-target')})
        self.assertEqual(data['dependency-changes'], [{
            'path':'a.xml','state':'retained','added-dependencies':[],
            'removed-dependencies':['b.xml']}])
        b = next(r for r in data['review-plan'] if r['path']=='b.xml')
        self.assertEqual(b['baseline-impact'], [
            {'path':'a.xml','distance':1,'witness':['a.xml','b.xml']},
            {'path':'c.xml','distance':2,'witness':['c.xml','a.xml','b.xml']}])
        self.assertEqual(b['current-impact'], [])

    def test_layout_reordering_is_not_semantic_change_but_duplicate_counts_are(self):
        target = '<anchor xml:id="a"/>'
        ref = '<link xl:href="a.xml#a">a</link>'
        old = {'a.xml':target,'b.xml':'<para>'+ref+'</para>'}
        moved = {'a.xml':'<para/>'+target,'b.xml':'<para/><para>'+ref+'</para>'}
        data = compare(old,moved)
        for field in ['anchor-changes','reference-changes','dependency-changes','review-plan']:
            self.assertEqual(data[field], [])
        duplicate = dict(moved)
        duplicate['b.xml'] += ref
        data = compare(old,duplicate)
        self.assertEqual(len(data['reference-changes']),1)
        change = data['reference-changes'][0]
        self.assertEqual((change['count-delta'],change['before']['count'],change['after']['count']),(1,1,2))
        self.assertEqual(len(change['after']['locations']),2)
        self.assertEqual(data['dependency-changes'],[])

    def test_named_retarget_and_document_removal(self):
        old = {'a.xml':'<olink targetdoc="guide" targetptr="x"/>',
               'b.xml':'<anchor xml:id="x"/>','c.xml':'<anchor xml:id="x"/>'}
        new = {'a.xml':old['a.xml'],'c.xml':old['c.xml']}
        data = compare(old,new,{'guide':'b.xml'},{'guide':'c.xml'})
        self.assertEqual(data['dependency-changes'],[
            {'path':'a.xml','state':'retained','added-dependencies':['c.xml'],'removed-dependencies':['b.xml']},
            {'path':'b.xml','state':'removed','added-dependencies':[],'removed-dependencies':[]}])
        self.assertEqual({(r['count-delta'],(r['before'] or r['after'])['target-path'])
                          for r in data['reference-changes']},{(-1,'b.xml'),(1,'c.xml')})
        self.assertEqual(data['baseline-cyclic-components'],[])
        self.assertEqual(data['current-cyclic-components'],[])


if __name__ == '__main__':
    unittest.main()
