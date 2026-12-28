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
        self.assertEqual(graph['components'], [
            {'id': paths[u], 'members': [paths[v] for v in vertices if group[v] == u],
             'cyclic': sum(group[v] == u for v in vertices) > 1,
             'dependencies': [paths[v] for v in sorted(deps[u])]} for u in ids])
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

    def test_only_resolved_edges_and_multiplicity(self):
        docs = {'a.xml': '<anchor xml:id="id"/><link xl:href="b.xml#id">one</link>'
                         '<link xl:href="b.xml#id">two</link><link xl:href="c.xml#missing">bad</link>',
                'b.xml': '<anchor xml:id="id"/>', 'c.xml': '<anchor xml:id="id"/>'}
        got = graph_test.DependencyGraph().graph(docs, extra=('--component-plan',))
        self.assertEqual(got['waves'], [{'wave':1, 'components':['b.xml','c.xml']},
                                         {'wave':2, 'components':['a.xml']}])
        self.assertEqual(got['edges'], [{'source':'a.xml','target':'b.xml',
            'witnesses':[{'source':'a.xml','target':'b.xml','resolved-references':2}]}])


if __name__ == '__main__':
    unittest.main()
