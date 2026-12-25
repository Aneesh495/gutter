"""Portable exact graph receipts; replay never loads paths named in a receipt."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GraphReceipt(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ('corpus', 'corpus-baseline'):
            shutil.copytree(ROOT/'tests'/'fixtures'/name, self.root/name)

    def run_graph(self, *options, baseline=True, cwd=None):
        cmd = [sys.executable, str(ROOT/'gutter.py'), '--graph', '--corpus']
        if baseline:
            cmd += ['--baseline-corpus',str(self.root/'corpus-baseline/manifest.json')]
        return subprocess.run(cmd+[str(self.root/'corpus/manifest.json'),*options],
                              cwd=cwd or self.root, capture_output=True, timeout=30)

    def test_replay_exact_bytes_and_logical_manifest_order(self):
        original = self.run_graph('--graph-receipt')
        self.assertEqual(original.returncode,0,original.stderr)
        receipt = self.root/'receipt.json'
        receipt.write_bytes(original.stdout)
        data = json.loads(original.stdout)
        self.assertEqual(data['kind'],'gutter-graph-receipt')
        self.assertEqual(data['report']['kind'],'document-dependency-comparison')
        self.assertEqual(data['stylesheet-sha256'],sha256(
            (ROOT/'gutter_audit/audit.xsl').read_bytes()).hexdigest())
        entry = data['current']['documents'][0]
        self.assertEqual(entry['utf8-sha256'],sha256(
            (self.root/'corpus'/entry['path']).read_text(encoding='utf-8-sig').encode()).hexdigest())
        manifest = self.root/'corpus/manifest.json'
        reordered = json.loads(manifest.read_text())
        reordered['documents'].reverse()
        manifest.write_text(json.dumps(reordered))
        self.assertEqual(self.run_graph('--graph-receipt').stdout, original.stdout)
        verified = self.run_graph('--verify-graph-receipt',str(receipt),cwd=self.root/'corpus')
        self.assertEqual(verified.returncode,0,verified.stderr)
        self.assertEqual(json.loads(verified.stdout),{
            'kind':'graph-replay','verified':True,'receipt-sha256':sha256(original.stdout).hexdigest()})

    def test_document_change_even_with_same_graph_and_tampered_receipt_rejected(self):
        original = self.run_graph('--graph-receipt',baseline=False)
        self.assertEqual(original.returncode,0,original.stderr)
        path = self.root/'receipt.json'
        path.write_bytes(original.stdout)
        doc = self.root/'corpus/intro.xml'
        before = doc.read_text()
        doc.write_text(before.replace('Collector manual','New manual title'))
        recomputed = self.run_graph('--graph-receipt',baseline=False)
        self.assertEqual(json.loads(original.stdout)['report'],json.loads(recomputed.stdout)['report'])
        result = self.run_graph('--verify-graph-receipt',str(path),baseline=False)
        self.assertEqual(result.returncode,2)
        self.assertEqual(result.stdout,b'')
        doc.write_text(before)
        modified = json.loads(original.stdout)
        modified['current']['documents'][0]['path'] = 'unrelated.xml'
        path.write_text(json.dumps(modified))
        result = self.run_graph('--verify-graph-receipt',str(path),baseline=False)
        self.assertEqual(result.returncode,2)
        self.assertIn(b'does not match',result.stderr)
        self.assertEqual(result.stdout,b'')

    def test_baseline_presence_is_bound(self):
        receipt = self.root/'receipt.json'
        original = self.run_graph('--graph-receipt')
        self.assertEqual(original.returncode,0,original.stderr)
        receipt.write_bytes(original.stdout)
        result = self.run_graph('--verify-graph-receipt',str(receipt),baseline=False)
        self.assertEqual(result.returncode,2)
        self.assertEqual(result.stdout,b'')


if __name__ == '__main__':
    unittest.main()
