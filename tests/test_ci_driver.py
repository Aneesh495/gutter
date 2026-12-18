"""Check the preflight and interpreter selection of the offline CI driver."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "tools" / "verify_ci.sh"


class CIDriver(unittest.TestCase):
    def run_driver(self, scratch, executable):
        return subprocess.run(
            ["bash", DRIVER, scratch],
            cwd=scratch,
            env={**os.environ, "PYTHON": str(executable)},
            capture_output=True,
            text=True,
            timeout=15,
        )

    def test_missing_interpreter_reports_the_selected_command(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing interpreter"
            result = self.run_driver(directory, path)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn(f"Python interpreter not found: {path}", result.stderr)
            self.assertIn("CPython 3.12", result.stderr)

    def test_rejected_runtime_stops_before_creating_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wrong python"
            path.write_text('#!/bin/sh\n[ "$2" = "-m" ] && [ "$3" = "venv" ] && exit 88\nexit 1\n')
            path.chmod(0o755)
            result = self.run_driver(directory, path)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn(f"Locked verification needs CPython 3.12; selected: {path}", result.stderr)

    @unittest.skipUnless(sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12),
                         "the lock requires CPython 3.12")
    def test_supported_override_with_spaces_drives_venv_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "python 3.12 wrapper"
            path.write_text(
                '#!/bin/sh\n'
                'if [ "$2" = "-m" ] && [ "$3" = "venv" ]; then exit 23; fi\n'
                f'exec {shlex.quote(sys.executable)} "$@"\n'
            )
            path.chmod(0o755)
            result = self.run_driver(directory, path)
            self.assertEqual(result.returncode, 23, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
