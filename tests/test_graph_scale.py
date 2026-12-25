"""Representative bounded corpus: 32 manuals, 8,192 reference occurrences.

The independent ring oracle can determine every dependency distance and exactly
how many references an anchor rename breaks without invoking the product.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GraphScale(unittest.TestCase):
    def test_manifest_limit_ring_and_revision_breaking_high_fan_in(self):
        n, repetitions = 32, 256
        names = [f'doc-{i:02}.xml' for i in range(n)]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for i, name in enumerate(names):
                target = names[(i + 1) % n]
                references = ''.join(f'<link xl:href="{target}#entry">entry</link>'
                                     for _ in range(repetitions))
                (root/name).write_text(
                    '<article xmlns="http://docbook.org/ns/docbook" '
                    'xmlns:xl="http://www.w3.org/1999/xlink"><para xml:id="entry">'
                    + references + '</para></article>')
            manifest = root/'manifest.json'
            manifest.write_text(json.dumps({'documents':names}))
            args = [sys.executable,str(ROOT/'gutter.py'),'--corpus','--graph',str(manifest)]
            snapshot = subprocess.run(args,cwd=root,capture_output=True,timeout=45)
            self.assertEqual(snapshot.returncode,0,snapshot.stderr)
            graph = json.loads(snapshot.stdout)
            self.assertEqual(len(graph['references']),n*repetitions)
            self.assertEqual(graph['cyclic-components'],[names])
            for i, node in enumerate(graph['documents']):
                self.assertEqual(node['path'],names[i])
                self.assertEqual(node['dependencies'],[names[(i+1)%n]])
                self.assertEqual(len(node['impact']),n-1)
                for witness in node['impact']:
                    start = names.index(witness['path'])
                    expected_distance = (i-start)%n
                    self.assertEqual(witness['distance'],expected_distance)
                    self.assertEqual(witness['witness'],
                                     [names[(start+j)%n] for j in range(expected_distance+1)])
            preview = subprocess.run(args+['--preview-anchor-rename',names[0],'entry','renamed'],
                                     cwd=root,capture_output=True,timeout=45)
            self.assertEqual(preview.returncode,0,preview.stderr)
            change = json.loads(preview.stdout)
            graph_delta = change['graph']
            self.assertEqual(graph_delta['baseline-cyclic-components'],[names])
            self.assertEqual(graph_delta['current-cyclic-components'],[])
            # References in doc-00 change source-anchor identity when its
            # paragraph's ID changes; the only new missing targets occur in doc-31.
            broken = [d for d in graph_delta['reference-changes']
                      if d['after'] and d['after']['state']=='missing-target']
            self.assertEqual(len(broken),1)
            self.assertEqual(broken[0]['source-path'],names[-1])
            self.assertEqual(broken[0]['count-delta'],repetitions)
            self.assertEqual(len(broken[0]['after']['locations']),repetitions)
            source = next(d for d in change['audit']['documents'] if d['path']==names[-1])
            self.assertEqual(len(source['report']['introduced']),repetitions)
            self.assertEqual(graph_delta['dependency-changes'],[{
                'path':names[-1],'state':'retained','added-dependencies':[],
                'removed-dependencies':[names[0]]}])


if __name__ == '__main__':
    unittest.main()
