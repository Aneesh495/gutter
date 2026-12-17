import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_corpus import ROOT, article

FIXTURES = ROOT / "tests/fixtures"


def gutter(*args):
    return subprocess.run([sys.executable, str(ROOT / "gutter.py"), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8", timeout=15)


class Summary(unittest.TestCase):
    def paired(self, *args):
        plain = gutter(*args)
        brief = gutter("--summary", *args)
        self.assertTrue(plain.stdout, plain.stderr)
        self.assertEqual(brief.stdout, plain.stdout)
        self.assertEqual(brief.returncode, plain.returncode)
        self.assertEqual(plain.stderr, "")
        return brief

    def test_audit_and_baseline_leave_machine_output_alone(self):
        changed = FIXTURES / "manual-revised.xml"
        plain = self.paired(changed)
        self.assertEqual(plain.returncode, 1)
        self.assertEqual(plain.stderr.splitlines(), [
            "gutter: 1 finding; 1 of 1 documents affected",
            '  "manual-revised.xml": 1 finding (missing-target: 1)',
        ])
        compared = self.paired("--locations", "--baseline", FIXTURES / "manual.xml", changed)
        self.assertEqual(compared.returncode, 1)
        self.assertEqual(compared.stderr.splitlines(), [
            "gutter: 1 introduced, 0 persisting, 0 resolved; 1 of 1 documents affected",
            '  "manual-revised.xml": 1 introduced (missing-target: 1)',
        ])

    def test_corpus_names_the_source_and_counts_the_break(self):
        current = FIXTURES / "corpus/manifest.json"
        baseline = FIXTURES / "corpus-baseline/manifest.json"
        audit = self.paired("--corpus", current)
        self.assertEqual(audit.returncode, 1)
        self.assertEqual(audit.stderr.splitlines(), [
            "gutter: 1 finding; 1 of 2 documents affected",
            '  "intro.xml": 1 finding (missing-target: 1)',
        ])
        compared = self.paired("--corpus", "--baseline-corpus", baseline, current)
        self.assertEqual(compared.returncode, 1)
        self.assertEqual(compared.stderr.splitlines(), [
            "gutter: 1 introduced, 0 persisting, 0 resolved; 1 of 2 documents affected",
            '  "intro.xml": 1 introduced (missing-target: 1)',
        ])

    def test_persisting_debt_does_not_fail_or_list_an_affected_file(self):
        manifest = FIXTURES / "corpus/manifest.json"
        result = self.paired("--corpus", "--baseline-corpus", manifest, manifest)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr,
                         "gutter: 0 introduced, 1 persisting, 0 resolved; 0 of 2 documents affected\n")

    def test_count_every_break_but_bound_the_affected_file_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = [f"doc-{i:02}.xml" for i in range(12)]
            for name in names:
                (root / name).write_text(article('<xref linkend="missing"/><xref linkend="missing"/>'),
                                         encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"documents": list(reversed(names))}), encoding="utf-8")
            result = self.paired("--corpus", manifest)
        lines = result.stderr.splitlines()
        self.assertEqual(lines[0], "gutter: 24 findings; 12 of 12 documents affected")
        self.assertEqual(lines[1:-1],
                         [f'  "{n}": 2 findings (missing-target: 2)' for n in names[:8]])
        self.assertEqual(lines[-1], "  4 more affected documents; see JSON for details")

    def test_invalid_input_still_has_only_the_input_error(self):
        bad = FIXTURES / "not-present.xml"
        plain = gutter(bad)
        brief = gutter("--summary", bad)
        self.assertEqual(brief.returncode, 2)
        self.assertEqual(brief.stdout, "")
        self.assertEqual(brief.stderr, plain.stderr)
        self.assertIn("current input", brief.stderr)
