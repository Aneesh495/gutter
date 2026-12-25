import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

class AnalysisReceipt(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        (self.root/'a.xml').write_text('<article xmlns="http://docbook.org/ns/docbook" '
            'xmlns:xl="http://www.w3.org/1999/xlink"><link xl:href="b.xml#tip">x</link></article>')
        (self.root/'b.xml').write_text('<article xmlns="http://docbook.org/ns/docbook"><anchor xml:id="tip"/></article>')
        (self.root/'manifest.json').write_text(json.dumps({'documents':['a.xml','b.xml']}))

    def invoke(self,*args):
        return subprocess.run([sys.executable,str(ROOT/'gutter.py'),'--corpus','--graph',
            str(self.root/'manifest.json'),*args],cwd=self.root,capture_output=True,timeout=30)

    def test_plan_replay_binds_exact_operation_and_source(self):
        op=('--plan-anchor-rename','b.xml','tip','renamed')
        result=self.invoke(*op,'--analysis-receipt')
        self.assertEqual(result.returncode,0,result.stderr)
        receipt=self.root/'receipt.json'
        receipt.write_bytes(result.stdout)
        envelope=json.loads(result.stdout)
        self.assertEqual(envelope['kind'],'gutter-graph-analysis-receipt')
        self.assertEqual(envelope['operation'],{'kind':'anchor-rename-plan','rename':['b.xml','tip','renamed']})
        self.assertEqual(envelope['report']['kind'],'anchor-rename-plan')
        verified=self.invoke(*op,'--verify-analysis-receipt',str(receipt))
        self.assertEqual(verified.returncode,0,verified.stderr)
        self.assertEqual(json.loads(verified.stdout)['receipt-sha256'],hashlib.sha256(result.stdout).hexdigest())
        self.assertEqual(self.invoke('--plan-anchor-rename','b.xml','tip','other','--verify-analysis-receipt',str(receipt)).returncode,2)
        original=(self.root/'a.xml').read_text()
        (self.root/'a.xml').write_text(original.replace('>x<','>y<'))
        self.assertEqual(self.invoke(*op,'--verify-analysis-receipt',str(receipt)).returncode,2)

    def test_review_seed_order_canonical_but_selection_is_bound(self):
        original=self.invoke('--review-document','a.xml','--review-document','b.xml','--analysis-receipt')
        self.assertEqual(original.returncode,0,original.stderr)
        receipt=self.root/'review.json'
        receipt.write_bytes(original.stdout)
        swapped=self.invoke('--review-document','b.xml','--review-document','a.xml','--verify-analysis-receipt',str(receipt))
        self.assertEqual(swapped.returncode,0,swapped.stderr)
        self.assertEqual(self.invoke('--review-document','b.xml','--verify-analysis-receipt',str(receipt)).returncode,2)
        self.assertEqual(self.invoke('--analysis-receipt').returncode,2)

if __name__=='__main__':
    unittest.main()
