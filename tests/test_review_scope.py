"""Conservative selection follows attempted references without claiming breakage."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

class ReviewScope(unittest.TestCase):
    def run_scope(self, docs, seeds):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name,body in docs.items():
                (root/name).write_text('<article xmlns="http://docbook.org/ns/docbook" '
                    'xmlns:xl="http://www.w3.org/1999/xlink">'+body+'</article>')
            (root/'manifest.json').write_text(json.dumps({'documents':list(docs)}))
            return subprocess.run([sys.executable,str(ROOT/'gutter.py'),'--graph','--corpus',
                str(root/'manifest.json'),*[v for name in seeds for v in ('--review-document',name)]],
                cwd=root,text=True,capture_output=True,timeout=25)

    def test_missing_anchor_path_retains_upstream_review(self):
        docs={'a.xml':'<anchor xml:id="a"/><link xl:href="b.xml#missing">x</link>',
              'b.xml':'<anchor xml:id="b"/>',
              'c.xml':'<link xl:href="a.xml#a">x</link>',
              'd.xml':'<link xl:href="b.xml#b">x</link>',
              'external.xml':'<link xl:href="https://example.invalid/b.xml#b">x</link>'}
        outcome=self.run_scope(docs,['b.xml'])
        self.assertEqual(outcome.returncode,0,outcome.stderr)
        data=json.loads(outcome.stdout)
        self.assertEqual(data['outside-scope'],['external.xml'])
        audits={r['path']:r['report'] for r in data['selected-audit']}
        self.assertEqual(set(audits),{'a.xml','b.xml','c.xml','d.xml'})
        self.assertEqual([f['code'] for f in audits['a.xml']['findings']],['missing-target'])
        self.assertEqual(audits['c.xml']['findings'],[])
        reports={r['path']:r['witnesses'][0] for r in data['review-documents']}
        self.assertEqual(reports['b.xml']['kind'],'changed')
        self.assertEqual(reports['d.xml']['kind'],'resolved-reachable')
        self.assertEqual(reports['a.xml']['kind'],'attempted-only-reachable')
        self.assertEqual(reports['c.xml']['witness'],['c.xml','a.xml','b.xml'])
        self.assertEqual(reports['c.xml']['edges'][-1],{'source':'a.xml','target':'b.xml',
            'resolved':0,'unresolved':1,'states':['missing-target']})

    def test_prefers_resolved_witness_and_preserves_all_seeds(self):
        docs={'a.xml':'<anchor xml:id="a"/><link xl:href="c.xml#missing">short</link>'
                      '<link xl:href="b.xml#b">long</link>',
              'b.xml':'<anchor xml:id="b"/><link xl:href="c.xml#c">x</link>',
              'c.xml':'<anchor xml:id="c"/>'}
        result=self.run_scope(docs,['c.xml','b.xml'])
        self.assertEqual(result.returncode,0,result.stderr)
        scope=json.loads(result.stdout)
        a=scope['review-documents'][0]
        self.assertEqual([w['changed-path'] for w in a['witnesses']],['b.xml','c.xml'])
        self.assertEqual(a['witnesses'][1]['witness'],['a.xml','b.xml','c.xml'])
        self.assertEqual(a['witnesses'][1]['kind'],'resolved-reachable')
        for seeds in [['b.xml','b.xml'],['unknown.xml']]:
            invalid=self.run_scope(docs,seeds)
            self.assertEqual(invalid.returncode,2)
            self.assertEqual(invalid.stdout,'')


if __name__=='__main__':
    unittest.main()
