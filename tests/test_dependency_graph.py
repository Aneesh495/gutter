"""Native graph output through the same public CLI as an audit."""
from collections import deque
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DependencyGraph(unittest.TestCase):
    def graph(self, documents, names=None, *, extra=()):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in documents.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    '<article xmlns="http://docbook.org/ns/docbook" '
                    'xmlns:xl="http://www.w3.org/1999/xlink">' + body + '</article>',
                    encoding='utf-8')
            manifest = {'documents': list(documents)}
            if names:
                manifest['document-names'] = names
            (root / 'manifest.json').write_text(json.dumps(manifest))
            run = subprocess.run(
                [sys.executable, str(ROOT / 'gutter.py'), '--corpus', '--graph',
                 str(root / 'manifest.json'), *extra],
                cwd=root, text=True, capture_output=True, timeout=20)
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)

    def test_reference_states_shared_with_audit_and_no_external_edges(self):
        a = ('<para xml:id="a"><xref linkend="a"/>'
             '<link xl:href="b.xml#b">good</link>'
             '<link xl:href="b.xml#dupe">ambiguous</link>'
             '<link xl:href="b.xml#missing">missing</link>'
             '<link xl:href="not-listed.xml#x">unlisted</link>'
             '<olink targetdoc="B" targetptr="b"/>'
             '<olink targetdoc="unknown" targetptr="b"/>'
             '<link xl:href="https://example.invalid/b.xml#b">external</link>'
             '</para>')
        b = '<anchor xml:id="b"/><anchor xml:id="dupe"/><para xml:id="dupe"/>'
        graph = self.graph({'a.xml': a, 'b.xml': b}, {'B': 'b.xml'})
        self.assertEqual(graph['kind'], 'document-dependency-graph')
        self.assertEqual([r['state'] for r in graph['references']], [
            'resolved', 'resolved', 'ambiguous-target', 'missing-target',
            'unlisted-document', 'resolved', 'unmapped-document-name'])
        self.assertEqual([r['matches'] for r in graph['references']], [1,1,2,0,0,1,0])
        self.assertEqual(graph['references'][-1]['target-path'], None)
        self.assertEqual(graph['references'][-1]['target-document'], 'unknown')
        self.assertEqual(graph['documents'][0]['dependencies'], ['b.xml'])
        self.assertEqual(graph['documents'][1]['impact'], [
            {'path': 'a.xml', 'distance': 1, 'witness': ['a.xml', 'b.xml']}])
        self.assertEqual(graph['cyclic-components'], [])
        self.assertTrue(graph['references'][0]['location'].endswith('xref[1]'))

    def test_cycle_and_lexically_canonical_shortest_witness(self):
        links = {'a': ['b','c'], 'b': ['d'], 'c': ['d'], 'd': ['b'], 'e': []}
        docs = {k+'.xml': '<anchor xml:id="id"/>' + ''.join(
            f'<link xl:href="{t}.xml#id">x</link>' for t in vs)
            for k, vs in links.items()}
        graph = self.graph(docs)
        self.assertEqual(graph, self.graph(dict(reversed(list(docs.items())))))
        self.assertEqual(graph['cyclic-components'], [['b.xml','d.xml']])
        d = next(n for n in graph['documents'] if n['path'] == 'd.xml')
        self.assertEqual(d['impact'][0], {
            'path':'a.xml','distance':2,'witness':['a.xml','b.xml','d.xml']})
        e = next(n for n in graph['documents'] if n['path'] == 'e.xml')
        self.assertEqual(e['impact'], [])

    def test_seeded_independent_bfs_and_mutual_reachability_at_manifest_limit(self):
        rng = random.Random(6320)
        vertices = [f'{i:02}.xml' for i in range(32)]
        edges = {u: {v for v in vertices if int(u[:2])//8 == int(v[:2])//8
                     and u != v and rng.random() < .24} for u in vertices}
        # Add unidirectional cross-component dependencies.
        for a,b in [(0,8),(8,16),(16,24)]:
            edges[vertices[a]].add(vertices[b])
        docs = {u: '<anchor xml:id="id"/>' + ''.join(
            f'<link xl:href="{v}#id">x</link>' for v in sorted(edges[u]))
            for u in vertices}
        graph = self.graph(docs)
        def walk(start, adjacency):
            paths = {start: [start]}
            queue = deque([start])
            while queue:
                u = queue.popleft()
                for v in sorted(adjacency[u]):
                    if v not in paths:
                        paths[v] = paths[u] + [v]
                        queue.append(v)
            return paths
        reachable = {u: walk(u, edges) for u in vertices}
        reverse = {u: {v for v in vertices if u in edges[v]} for u in vertices}
        for node in graph['documents']:
            u = node['path']
            self.assertEqual(node['dependencies'], sorted(edges[u]))
            self.assertEqual(node['dependents'], sorted(reverse[u]))
            self.assertEqual(node['transitive-dependencies'], sorted(set(reachable[u]) - {u}))
            expected = walk(u, reverse)
            self.assertEqual(node['impact'], [
                {'path':v, 'distance':len(expected[v])-1, 'witness':expected[v][::-1]}
                for v in sorted(expected) if v != u])
        groups = set()
        for u in vertices:
            component = tuple(v for v in vertices if v in reachable[u] and u in reachable[v])
            if len(component) > 1:
                groups.add(component)
        self.assertEqual(graph['cyclic-components'], [list(g) for g in sorted(groups)])

    def test_grouped_adjacency_retains_reference_inventory_and_isolated_vertices(self):
        names = [f"graph-{i:02}.xml" for i in range(12)]
        edges = {u: set() for u in names}
        documents = {}
        # Deliberately reversed target ordering, different repetition counts,
        # self references and unresolved occurrences in the same corpus.
        for i, u in enumerate(names):
            links = ['<anchor xml:id="id"/>', '<xref linkend="id"/>']
            if i < 9:
                for j in sorted({(i + 1) % 9, (i + 4) % 9}, reverse=True):
                    v = names[j]
                    edges[u].add(v)
                    links += [f'<link xl:href="{v}#id">x</link>'] * (i + 2)
                    links += [f'<link xl:href="{v}#missing">x</link>']
            documents[u] = "".join(links)
        graph = self.graph(documents)
        self.assertEqual(graph, self.graph(dict(reversed(list(documents.items())))))
        self.assertEqual(len(graph["references"]), 12 + sum(2 * (i + 3) for i in range(9)))
        self.assertEqual(sum(r["state"] == "missing-target" for r in graph["references"]), 18)
        for node in graph["documents"]:
            u = node["path"]
            self.assertEqual(node["dependencies"], sorted(edges[u]))
            self.assertEqual(node["dependents"], sorted(v for v in names if u in edges[v]))
        self.assertEqual(graph["cyclic-components"], [names[:9]])

    def test_native_reachability_cover_does_not_remove_actual_docbook_references(self):
        links = {'a': ['b', 'd'], 'b': ['c'], 'c': ['d'], 'd': [], 'e': []}
        def docs(graph):
            return {u+'.xml': '<anchor xml:id="id"/>' + ''.join(
                f'<link xl:href="{v}.xml#id">x</link>' for v in vs)
                for u, vs in graph.items()}
        report = self.graph(docs(links), extra=('--reachability-cover',))
        self.assertTrue(report['applicable'])
        self.assertEqual(report['omitted'], [{'source':'a.xml','target':'d.xml'}])
        self.assertEqual(report['retained'], [
            {'source':'a.xml','target':'b.xml'}, {'source':'b.xml','target':'c.xml'},
            {'source':'c.xml','target':'d.xml'}])
        original = self.graph(docs(links))
        self.assertEqual(original['documents'][0]['dependencies'], ['b.xml','d.xml'])
        self.assertEqual(report, self.graph(dict(reversed(list(docs(links).items()))),
                                            extra=('--reachability-cover',)))
        links['d'] = ['a']
        cyclic = self.graph(docs(links), extra=('--reachability-cover',))
        self.assertFalse(cyclic['applicable'])
        self.assertNotIn('retained', cyclic)

    def test_native_cover_matches_deletion_oracle_on_seeded_dags(self):
        rng = random.Random(735)
        vertices = [str(i) for i in range(7)]
        for _ in range(8):
            links = {u: [v for v in vertices if u < v and rng.random() < .5]
                     for u in vertices}
            docs = {u+'.xml': '<anchor xml:id="id"/>' + ''.join(
                f'<link xl:href="{v}.xml#id">x</link>' for v in vs)
                for u, vs in links.items()}
            got = self.graph(docs, extra=('--reachability-cover',))
            expected = []
            for u, vs in links.items():
                for v in vs:
                    pending = [w for w in vs if w != v]
                    seen = set()
                    while pending:
                        w = pending.pop()
                        if w in seen:
                            continue
                        seen.add(w)
                        pending.extend(links[w])
                    if v not in seen:
                        expected.append({'source':u+'.xml','target':v+'.xml'})
            self.assertEqual(got['retained'], expected)


if __name__ == '__main__':
    unittest.main()
