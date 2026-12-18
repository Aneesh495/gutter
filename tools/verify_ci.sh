#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || ! -d "$1" ]]; then
  printf 'Usage: bash tools/verify_ci.sh WHEELHOUSE_DIRECTORY\n' >&2
  exit 2
fi

# Resolve both paths before changing the caller's current directory.
wheelhouse="$(cd -- "$1" && pwd -P)"
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
# The wheel hashes describe CPython 3.12. Check the selected interpreter
# before creating a venv, so an unrelated pip resolution error is not the hint.
python_tool="${PYTHON:-python}"
if ! command -v "$python_tool" >/dev/null 2>&1; then
  printf 'Python interpreter not found: %s. Set PYTHON to CPython 3.12.\n' "$python_tool" >&2
  exit 2
fi
if ! "$python_tool" -I -c 'import sys; raise SystemExit(0 if sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12) else 1)'; then
  printf 'Locked verification needs CPython 3.12; selected: %s\n' "$python_tool" >&2
  exit 2
fi
work="$(mktemp -d "${TMPDIR:-/tmp}/gutter-ci.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT

unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1
"$python_tool" -I -m venv "$work/venv"
python_ci="$work/venv/bin/python"
"$python_ci" -I -m pip --isolated --disable-pip-version-check install \
  --no-index --only-binary=:all: --no-deps --require-hashes \
  --find-links "$wheelhouse" -r "$root/tools/ci-lock.txt"
"$python_ci" -I -m unittest discover -s "$root/tests" -v
"$python_ci" -I "$root/tools/verify_distribution.py" --wheelhouse "$wheelhouse"
