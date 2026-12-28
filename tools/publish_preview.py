"""Publish one immutable, exact-source Gutter preview after verified CI."""
from __future__ import annotations
import argparse
from collections.abc import Mapping
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from build_preview import ARCHIVES, sha

TAG = "v0.3.0-preview"
TITLE = "Gutter v0.3.0-preview"
REPOSITORY = "Aneesh495/gutter"
REPOSITORY_ID = "1503497050"
ASSETS = (*ARCHIVES, "SHA256SUMS", "receipt.json")
DECLARATION = {"tag": TAG, "title": TITLE, "prerelease": True}


def read_json(p):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate release evidence field")
            result[key] = value
        return result
    return json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=unique)


def event_commit(env: Mapping[str, str]) -> str:
    if (env.get("GITHUB_REPOSITORY") != REPOSITORY
            or env.get("GITHUB_REPOSITORY_ID") != REPOSITORY_ID
            or env.get("GITHUB_EVENT_NAME") != "push"
            or env.get("GITHUB_REF") != "refs/heads/main"):
        raise ValueError("Preview publication requires the owned main push")
    commit = env.get("GITHUB_SHA", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid source commit")
    return commit


def validate_dist(dist: Path, commit=None, tree=None):
    if sorted(p.name for p in dist.iterdir()) != sorted(ASSETS):
        raise ValueError("Unexpected release artifact members")
    for name in ASSETS:
        path = dist / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Release artifact must contain regular files")
    expected = [{"name": name, "size": (dist/name).stat().st_size,
                 "sha256": sha((dist/name).read_bytes())} for name in sorted(ARCHIVES)]
    checksum = "".join(f"{entry['sha256']}  {entry['name']}\n" for entry in expected)
    if (dist/"SHA256SUMS").read_text(encoding="ascii") != checksum:
        raise ValueError("Release archive checksum mismatch")
    receipt = read_json(dist/"receipt.json")
    if (set(receipt) != {"format", "commit", "tree", "archives"}
            or type(receipt["format"]) is not int or receipt["format"] != 1
            or receipt["archives"] != expected
            or not all(isinstance(receipt[k], str) and re.fullmatch(r"[0-9a-f]{40}", receipt[k])
                       for k in ("commit", "tree"))
            or (commit is not None and receipt["commit"] != commit)
            or (tree is not None and receipt["tree"] != tree)):
        raise ValueError("Release receipt does not bind exact archive and source")
    return receipt


def _tag_sha(tag):
    if not isinstance(tag, dict) or not isinstance(tag.get("object"), dict):
        raise ValueError("Missing preview tag")
    obj = tag["object"]
    if obj.get("type") != "commit" or not re.fullmatch(r"[0-9a-f]{40}", obj.get("sha", "")):
        raise ValueError("Preview tag must directly identify a commit")
    return obj["sha"]


def _validate_release(release):
    if (not isinstance(release, dict) or release.get("tag_name") != TAG
            or release.get("prerelease") is not True or release.get("draft") is not False
            or sorted(x.get("name", "") for x in release.get("assets", [])) != sorted(ASSETS)):
        raise ValueError("Existing preview is incomplete or unexpected; no mutation")


def publish(provider, commit: str, dist: Path):
    tag, release = provider.get_tag(), provider.get_release()
    if tag is None and release is None:
        provider.create(commit, dist)
        if _tag_sha(provider.get_tag()) != commit:
            raise ValueError("Tag does not identify the verified source")
        _validate_release(provider.get_release())
        provider.verify_assets(dist)
        return "published"
    existing = _tag_sha(tag)
    _validate_release(release)
    if existing != commit:
        raise ValueError("Existing immutable preview refers to another commit; no mutation")
    provider.verify_assets(dist)
    return "verified"


class GitHubProvider:
    def __init__(self, token):
        if not token:
            raise ValueError("Repository release job token missing")
        self.token = token

    def _get(self, suffix):
        request = Request(f"https://api.github.com/repos/{REPOSITORY}/{suffix}",
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with urlopen(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise

    def get_tag(self):
        return self._get(f"git/ref/tags/{TAG}")

    def get_release(self):
        return self._get(f"releases/tags/{TAG}")

    def create(self, commit, dist):
        subprocess.run(["gh", "release", "create", TAG, "--repo", REPOSITORY,
            "--target", commit, "--title", TITLE, "--prerelease", "--notes",
            "Verified DocBook corpus graph, revision impact, anchor repair planning, dependency-first component waves, minimal reachability cover, cyclic path certificates, and operation-bound revision receipts. Verify SHA256SUMS and receipt.json before installing the wheel.",
            *[str(dist/name) for name in ASSETS]], check=True, timeout=120)

    def verify_assets(self, dist):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            subprocess.run(["gh", "release", "download", TAG, "--repo", REPOSITORY,
                "--dir", tmp, *sum((["--pattern", name] for name in ASSETS), [])], check=True, timeout=120)
            validate_dist(target)
            for name in ASSETS:
                if (target/name).read_bytes() != (dist/name).read_bytes():
                    raise ValueError("Downloaded asset differs from verified artifact")


def main():
    root = Path(__file__).resolve().parents[1]
    if read_json(root/"release"/"preview.json") != DECLARATION:
        raise ValueError("Unexpected preview declaration")
    parser = argparse.ArgumentParser()
    parser.add_argument("dist", type=Path)
    args = parser.parse_args()
    commit = event_commit(os.environ)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=root, text=True).strip()
    if head != commit:
        raise ValueError("Checked-out source does not match event")
    print("Verified artifact receipt:", json.dumps(validate_dist(args.dist, commit, tree)))
    print("Preview result:", publish(GitHubProvider(os.environ.get("GH_TOKEN", "")), commit, args.dist))


if __name__ == "__main__":
    main()
