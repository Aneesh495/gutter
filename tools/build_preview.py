"""Build deterministic, source-bound Gutter preview distributions."""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.2.0rc1"
PREFIX = f"gutter_docbook-{VERSION}"
SDIST = f"{PREFIX}.tar.gz"
WHEEL = f"{PREFIX}-py3-none-any.whl"
ARCHIVES = (SDIST, WHEEL)
EPOCH = 946684800


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name(name: str) -> str:
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError("Invalid archive path")
    return str(path)


def canonical_sdist(raw: bytes) -> bytes:
    """Normalize only container metadata, keeping each regular file and executable bit."""
    entries = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as src:
        for member in src:
            name = safe_name(member.name)
            if name in entries or not (member.isfile() or member.isdir()):
                raise ValueError("Duplicate or unsupported source archive member")
            data = src.extractfile(member).read() if member.isfile() else b""
            entries[name] = (member.isdir(), member.mode, data)
    if not entries:
        raise ValueError("Empty source archive")
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", filename="", mtime=0) as compressor:
        with tarfile.open(fileobj=compressor, mode="w", format=tarfile.PAX_FORMAT) as dest:
            for name, (directory, mode, data) in sorted(entries.items()):
                member = tarfile.TarInfo(name)
                member.mtime = EPOCH
                member.mode = 0o755 if directory or mode & 0o111 else 0o644
                member.type = tarfile.DIRTYPE if directory else tarfile.REGTYPE
                member.size = len(data)
                dest.addfile(member, None if directory else io.BytesIO(data))
    return out.getvalue()


def wheel_payload(raw: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        contents = {}
        for item in archive.infolist():
            name = safe_name(item.filename)
            if name in contents or item.is_dir() or (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Duplicate or unsupported wheel member")
            contents[name] = archive.read(item)
    record_name, = [name for name in contents if name.endswith(".dist-info/RECORD")]
    seen = set()
    for name, digest, size in csv.reader(io.StringIO(contents[record_name].decode())):
        if name in seen or name not in contents:
            raise ValueError("Unexpected or duplicate wheel RECORD member")
        seen.add(name)
        if name == record_name:
            if digest or size:
                raise ValueError("RECORD must not hash itself")
        else:
            actual = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(contents[name]).digest()).decode().rstrip("=")
            if digest != actual or size != str(len(contents[name])):
                raise ValueError("Wheel RECORD hash or size mismatch")
    if seen != set(contents):
        raise ValueError("Wheel member missing from RECORD")
    return contents


def run(command, root, env=None):
    return subprocess.run(command, cwd=root, env=env, check=True, capture_output=True, timeout=120).stdout


def git(root, *args):
    return run(["git", *args], root)


def build_once(snapshot: bytes, scratch: Path, timezone: str):
    source = scratch / "source"
    source.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(snapshot), mode="r:") as archive:
        archive.extractall(source, filter="data")
    dist = scratch / "dist"
    dist.mkdir()
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(EPOCH), PYTHONHASHSEED="0", TZ=timezone)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    run([sys.executable, "-c",
         "from setuptools.build_meta import build_sdist; import sys; build_sdist(sys.argv[1])", str(dist)],
        source, env)
    raw_sdist = (dist / SDIST).read_bytes()
    sdist = canonical_sdist(raw_sdist)
    (dist / SDIST).write_bytes(sdist)
    unpacked = scratch / "unpacked"
    unpacked.mkdir()
    with tarfile.open(fileobj=io.BytesIO(sdist), mode="r:gz") as archive:
        archive.extractall(unpacked, filter="data")
    extracted = unpacked / PREFIX
    # Every tracked project file relevant to the installed/source product must
    # be included, and the archive may add only normal setuptools metadata.
    for file in source.rglob("*"):
        if not file.is_file():
            continue
        relative = file.relative_to(source)
        if relative.parts[0] in {".github", ".gitignore"} or relative.parts[0].endswith(".egg-info"):
            continue
        if relative.parts[0] == "dist" or "__pycache__" in relative.parts:
            continue
        packaged = extracted / relative
        if (not packaged.is_file() or packaged.read_bytes() != file.read_bytes()
                or bool(packaged.stat().st_mode & 0o111) != bool(file.stat().st_mode & 0o111)):
            raise ValueError(f"Source archive missing or changed: {relative}")
    run([sys.executable, "-c",
         "from setuptools.build_meta import build_wheel; import sys; build_wheel(sys.argv[1])", str(dist)],
        extracted, env)
    wheel = (dist / WHEEL).read_bytes()
    contents = wheel_payload(wheel)
    for path in ("gutter_audit/audit.xsl", "gutter_audit/cli.py", "gutter_audit/sarif.py", "gutter_audit/__init__.py"):
        if contents.get(path) != (source / path).read_bytes():
            raise ValueError(f"Wheel contains wrong source payload: {path}")
    return {SDIST: sdist, WHEEL: wheel}


def build(root: Path, output: Path):
    if git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Release requires a clean committed checkout")
    if output == root or root in output.parents:
        raise ValueError("Release output must be outside the source checkout")
    commit = git(root, "rev-parse", "HEAD").decode().strip()
    tree = git(root, "rev-parse", "HEAD^{tree}").decode().strip()
    snapshot = git(root, "archive", "--format=tar", commit)
    with tempfile.TemporaryDirectory(prefix="gutter-preview-") as tmp:
        first = build_once(snapshot, Path(tmp) / "first", "UTC")
        second = build_once(snapshot, Path(tmp) / "second checkout", "Pacific/Honolulu")
    if first != second:
        raise ValueError("Independent clean distribution builds differ")
    output.mkdir()
    for name, data in first.items():
        (output / name).write_bytes(data)
    (output / "SHA256SUMS").write_text("".join(f"{sha(first[name])}  {name}\n" for name in sorted(first)), encoding="ascii")
    receipt = {"format": 1, "commit": commit, "tree": tree,
               "archives": [{"name": name, "size": len(first[name]), "sha256": sha(first[name])} for name in sorted(first)]}
    (output / "receipt.json").write_text(json.dumps(receipt, sort_keys=True, separators=(",", ":"))+"\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build(ROOT, args.output.resolve())
