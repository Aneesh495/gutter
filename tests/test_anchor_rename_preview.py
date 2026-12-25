"""A what-if rename follows the same native audit and never changes source files."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class AnchorRenamePreview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.docs = {
            'a.xml': '<article xmlns="http://docbook.org/ns/docbook" '
                     'xmlns:xl="http://www.w3.org/1999/xlink"><link xl:href="b.xml#tip">tip</link></article>',
            'b.xml': '<article xmlns="http://docbook.org/ns/docbook" '
                     'xmlns:xl="http://www.w3.org/1999/xlink"><para><footnote xml:id="tip">'
                     '<para>tip</para></footnote><footnoteref linkend="tip"/>'
                     '<xref linkend="tip"/><xref linkend="renamed"/></para><anchor xml:id="occupied"/></article>',
        }
        for name,text in self.docs.items():
            (self.root/name).write_text(text)
        self.manifest = self.root/'manifest.json'
        self.manifest.write_text(json.dumps({'documents':list(self.docs)}))

    def run_preview(self, document, old, new):
        return subprocess.run([sys.executable,str(ROOT/'gutter.py'),'--corpus','--graph',
                               str(self.manifest),'--preview-anchor-rename',document,old,new],
                              cwd=self.root,capture_output=True,text=True,timeout=30)

    def test_local_and_cross_document_references_with_typed_audit(self):
        outcome = self.run_preview('b.xml','tip','renamed')
        self.assertEqual(outcome.returncode,0,outcome.stderr)
        report = json.loads(outcome.stdout)
        self.assertEqual(report['kind'],'anchor-rename-preview')
        self.assertEqual(report['operation'],{'path':'b.xml','old':'tip','new':'renamed'})
        self.assertEqual({(a['id'],a['state']) for a in report['graph']['anchor-changes']},
                         {('renamed','added'),('tip','removed')})
        docs = {d['path']:d['report'] for d in report['audit']['documents']}
        self.assertIn('missing-target',{f['code'] for f in docs['a.xml']['introduced']})
        self.assertEqual({f['code'] for f in docs['b.xml']['introduced']},
                         {'missing-target','missing-footnote'})
        self.assertEqual({f['target'] for f in docs['b.xml']['resolved']},{'renamed'})
        for name,text in self.docs.items():
            self.assertEqual((self.root/name).read_text(),text)

    def test_invalid_or_colliding_rename_is_not_an_edit(self):
        for args in [('missing.xml','tip','new'),('b.xml','tip','tip'),
                     ('b.xml','tip','occupied'),('b.xml','missing','new'),
                     ('b.xml','tip','not a name')]:
            with self.subTest(args=args):
                result = self.run_preview(*args)
                self.assertEqual(result.returncode,2)
                self.assertEqual(result.stdout,'')
        self.assertEqual((self.root/'b.xml').read_text(),self.docs['b.xml'])


if __name__ == '__main__':
    unittest.main()
