"""Native component planning tested against independent literal reachability."""
import random
import unittest

import test_dependency_graph as graph_test


class ComponentPlan(unittest.TestCase):
    def check_plan(self, links):
        vertices = sorted(links)
        paths = {v: v + '.xml' for v in vertices}
        docs = {paths[u]: '<anchor xml:id="id"/>' + ''.join(
            f'<link xl:href="{paths[v]}#id">x</link>' for v in sorted(links[u]))
            for u in vertices}
        graph = graph_test.DependencyGraph().graph(docs, extra=('--component-plan',))
        self.assertEqual(graph['kind'], 'document-component-plan')
        self.assertEqual(graph, graph_test.DependencyGraph().graph(
            dict(reversed(list(docs.items()))), extra=('--component-plan',)))
        reach = {}
        for start in vertices:
            seen = {start}
            pending = [start]
            while pending:
                for v in links[pending.pop()]:
                    if v not in seen:
                        seen.add(v)
                        pending.append(v)
            reach[start] = seen
        group = {u: min(v for v in reach[u] if u in reach[v]) for u in vertices}
        ids = sorted(set(group.values()))
        deps = {u: {group[v] for x in vertices if group[x] == u
                    for v in links[x] if group[v] != u} for u in ids}
        self.assertEqual([{k:v for k,v in entry.items() if k != 'certificate'}
                          for entry in graph['components']], [
            {'id': paths[u], 'members': [paths[v] for v in vertices if group[v] == u],
             'cyclic': sum(group[v] == u for v in vertices) > 1,
             'dependencies': [paths[v] for v in sorted(deps[u])]} for u in ids])
        # Literal internal adjacency and mutual reachability witnesses.
        from collections import deque
        def shortest(start, target, allowed):
            pending = deque([[start]])
            seen = {start}
            while pending:
                path = pending.popleft()
                if path[-1] == target:
                    return [paths[u] for u in path]
                for v in sorted(links[path[-1]] & allowed):
                    if v not in seen:
                        seen.add(v)
                        pending.append(path + [v])
            self.fail("component oracle could not reach member")
        for entry in graph['components']:
            root = entry['id'][:-4]
            members = {v for v in vertices if group[v] == root}
            expected = {'root':paths[root],
                        'mutual-paths':[{'member':paths[v],
                            'from-root':shortest(root,v,members),
                            'to-root':shortest(v,root,members)}
                            for v in sorted(members-{root})],
                        'internal-edges':[{'source':paths[u],'target':paths[v],
                            'resolved-references':1} for u in sorted(members)
                            for v in sorted(links[u] & members)]}
            self.assertEqual(entry['certificate'],expected)
        want_edges = []
        for u in ids:
            for v in sorted(deps[u]):
                want_edges.append({'source': paths[u], 'target': paths[v],
                    'witnesses': [{'source': paths[x], 'target': paths[y], 'resolved-references': 1}
                                  for x in vertices if group[x] == u
                                  for y in sorted(links[x]) if group[y] == v]})
        self.assertEqual(graph['edges'], want_edges)
        remaining = set(ids)
        expected = []
        while remaining:
            ready = sorted(u for u in remaining if not deps[u] & remaining)
            self.assertTrue(ready)
            expected.append({'wave': len(expected)+1, 'components': [paths[u] for u in ready]})
            remaining.difference_update(ready)
        self.assertEqual(graph['waves'], expected)
        # Independent edge-deletion reachability oracle on the component graph.
        def reachable(start, adjacency):
            seen = {start}
            pending = [start]
            while pending:
                for v in adjacency[pending.pop()]:
                    if v not in seen:
                        seen.add(v)
                        pending.append(v)
            return seen
        wanted = {(u,v) for u in ids for v in deps[u]}
        redundant = set()
        for u,v in wanted:
            removed = {x:set(ys) for x,ys in deps.items()}
            removed[u].remove(v)
            if v in reachable(u, removed):
                redundant.add((u,v))
        cover = graph['reachability-cover']
        kept = {(e['source'],e['target']) for e in cover['retained']}
        self.assertEqual(kept, {(paths[u],paths[v]) for u,v in wanted-redundant})
        self.assertEqual({(e['source'],e['target']) for e in cover['omitted']},
                         {(paths[u],paths[v]) for u,v in redundant})
        for e in cover['omitted']:
            witness = e['witness']
            self.assertEqual((witness[0],witness[-1]),(e['source'],e['target']))
            self.assertGreaterEqual(len(witness),3)
            self.assertTrue(all(pair in kept for pair in zip(witness,witness[1:])))
        return graph

    def test_merged_cycle_and_dependency_waves(self):
        self.check_plan({'a': {'b', 'd'}, 'b': {'a', 'c'}, 'c': {'d'},
                         'd': set(), 'e': {'a'}, 'f': set()})

    def test_seeded_literal_oracle(self):
        rng = random.Random(1037)
        vertices = [str(i) for i in range(9)]
        for _ in range(12):
            self.check_plan({u: {v for v in vertices if v != u and rng.random() < .19}
                             for u in vertices})

    def test_manifest_limit_component_chain_and_shortcuts(self):
        vertices = [f'{i:02}' for i in range(32)]
        links = {u:set() for u in vertices}
        for i in range(0,32,4):
            for j in range(i,i+4):
                links[vertices[j]].add(vertices[i+(j-i+1)%4])
            if i+4 < 32:
                links[vertices[i]].add(vertices[i+4])
            if i+8 < 32:
                links[vertices[i]].add(vertices[i+8])
        got = self.check_plan(links)
        self.assertEqual(len(got['components']),8)
        self.assertEqual(len(got['reachability-cover']['retained']),7)
        self.assertEqual(len(got['reachability-cover']['omitted']),6)
        self.assertEqual(len(got['waves']),8)


    def test_component_witness_forward_lexicographic_ties(self):
        # Reverse BFS discovers d/c before e/b; forward BFS from z
        # prefers b/e. Distances, not reversed witness paths, preserve this.
        links = {'a': {'z'}, 'b': {'e'}, 'c': {'d'},
                 'd': {'a'}, 'e': {'a'}, 'z': {'b', 'c'}}
        graph = self.check_plan(links)
        proof = graph['components'][0]['certificate']['mutual-paths']
        witness = next(row for row in proof if row['member'] == 'z.xml')
        self.assertEqual(witness['to-root'], ['z.xml','b.xml','e.xml','a.xml'])
        vertices = [f'{i:02}' for i in range(16)]
        dense = {u: {vertices[(i+j)%16] for j in range(1,8)}
                 for i,u in enumerate(vertices)}
        self.check_plan(dense)

    def test_only_resolved_edges_and_multiplicity(self):
        docs = {'a.xml': '<anchor xml:id="id"/><link xl:href="b.xml#id">one</link>'
                         '<link xl:href="b.xml#id">two</link><link xl:href="c.xml#missing">bad</link>',
                'b.xml': '<anchor xml:id="id"/>', 'c.xml': '<anchor xml:id="id"/>'}
        got = graph_test.DependencyGraph().graph(docs, extra=('--component-plan',))
        self.assertEqual(got['waves'], [{'wave':1, 'components':['b.xml','c.xml']},
                                         {'wave':2, 'components':['a.xml']}])
        self.assertEqual(got['edges'], [{'source':'a.xml','target':'b.xml',
            'witnesses':[{'source':'a.xml','target':'b.xml','resolved-references':2}]}])

    def test_revision_split_and_replay(self):
        import json
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for version in ('old','new'):
                folder = root/version
                folder.mkdir()
                docs = {'a.xml':'<anchor xml:id="id"/><link xl:href="b.xml#id">x</link>',
                        'b.xml':'<anchor xml:id="id"/>' +
                          ('<link xl:href="a.xml#id">x</link>' if version == 'old' else ''),
                        'c.xml':'<anchor xml:id="id"/><link xl:href="a.xml#id">x</link>'}
                for name,body in docs.items():
                    (folder/name).write_text('<article xmlns="http://docbook.org/ns/docbook" '
                        'xmlns:xl="http://www.w3.org/1999/xlink">'+body+'</article>')
                (folder/'manifest.json').write_text(json.dumps({'documents':list(docs)}))
            command = [sys.executable,str(graph_test.ROOT/'gutter.py'),'--corpus','--graph',
                '--component-plan','--baseline-corpus',str(root/'old/manifest.json'),
                str(root/'new/manifest.json')]
            def invoke(*extra):
                return subprocess.run([*command,*extra],cwd=root,capture_output=True,timeout=25)
            result = invoke()
            self.assertEqual(result.returncode,0,result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['kind'],'document-component-plan-comparison')
            changes = {entry['path']:entry for entry in report['document-changes']}
            self.assertEqual(changes['a.xml']['lost-members'],['b.xml'])
            self.assertEqual(changes['b.xml']['lost-members'],['a.xml'])
            self.assertEqual((changes['c.xml']['before']['wave'],changes['c.xml']['after']['wave']),(2,3))
            self.assertEqual(changes['c.xml']['gained-members'],[])
            receipt = root/'receipt.json'
            generated = invoke('--analysis-receipt')
            self.assertEqual(generated.returncode,0,generated.stderr)
            receipt.write_bytes(generated.stdout)
            envelope = json.loads(generated.stdout)
            self.assertEqual(envelope['operation'],{'kind':'component-plan-comparison'})
            self.assertEqual(envelope['report'],report)
            verified = invoke('--verify-analysis-receipt',str(receipt))
            self.assertEqual(verified.returncode,0,verified.stderr)
            receipt.write_bytes(generated.stdout+b' ')
            denied = invoke('--verify-analysis-receipt',str(receipt))
            self.assertEqual((denied.returncode,denied.stdout),(2,b''))


if __name__ == '__main__':
    unittest.main()
