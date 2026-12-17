#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || ! -d "$1" ]]; then
  printf 'Usage: bash tools/verify_ci.sh WHEELHOUSE_DIRECTORY\n' >&2
  exit 2
fi

# Resolve both paths before changing the caller's current directory.
wheelhouse="$(cd -- "$1" && pwd -P)"
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
work="$(mktemp -d "${TMPDIR:-/tmp}/gutter-ci.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT

unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1
python -I -m venv "$work/venv"
python_ci="$work/venv/bin/python"
"$python_ci" -I -m pip --isolated --disable-pip-version-check install \
  --no-index --only-binary=:all: --no-deps --require-hashes \
  --find-links "$wheelhouse" -r "$root/tools/ci-lock.txt"
"$python_ci" -I -m unittest discover -s "$root/tests" -v
"$python_ci" -I "$root/tools/verify_distribution.py" --wheelhouse "$wheelhouse"
