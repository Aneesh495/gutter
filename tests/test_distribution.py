"""Check that release verification rejects incomplete or stale archives."""

import importlib.util
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "verify_distribution.py"
SPEC = importlib.util.spec_from_file_location("verify_distribution", SCRIPT)
VERIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)


class ReleasePayload(unittest.TestCase):
    files = {
        "examples/revision-gate/run.sh": b"example\n",
        "examples/revision-gate/make_manual.py": b"generator\n",
        "tests/test_revision_gate.py": b"test\n",
        "tests/fixtures/manual.xml": b"<manual/>\n",
    }

    def unpack(self, *, omit=None, replace=None):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            source = work / "checkout"
            sdist = work / "gutter_docbook-0.1.0.tar.gz"
            with tarfile.open(sdist, "w:gz") as archive:
                for name, data in self.files.items():
                    path = source / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                    if name != omit:
                        packaged = path
                        if name == replace:
                            packaged = work / "stale"
                            packaged.write_bytes(b"stale\n")
                        archive.add(packaged, arcname=f"gutter_docbook-0.1.0/{name}")
            with patch.multiple(VERIFY, ROOT=source, FIXTURES=source / "tests" / "fixtures"):
                result = VERIFY.unpack_release_tests(sdist, work / "unpacked")
            return {name: (result / name).read_bytes() for name in self.files}

    def test_reads_payload_from_source_archive(self):
        self.assertEqual(self.unpack(), self.files)

    def test_rejects_archive_missing_fixture_present_in_checkout(self):
        with self.assertRaisesRegex(AssertionError, "missing release test files: tests/fixtures/manual"):
            self.unpack(omit="tests/fixtures/manual.xml")

    def test_rejects_archive_with_stale_release_example(self):
        with self.assertRaisesRegex(AssertionError, "wrong release test file: examples/revision-gate/run"):
            self.unpack(replace="examples/revision-gate/run.sh")
