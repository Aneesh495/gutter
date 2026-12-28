"""Release container integrity and exact-source publication gates."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from build_preview import VERSION, ARCHIVES, canonical_sdist, sha, wheel_payload
from publish_preview import DECLARATION, ASSETS, TAG, event_commit, publish, validate_dist


def tar_fixture(mtime, names):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name in names:
            item = tarfile.TarInfo(name)
            item.mtime = mtime
            data = name.encode()
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    return output.getvalue()


def wheel_fixture(tamper=False):
    output = io.BytesIO()
    body = b"package"
    digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode().rstrip("=")
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("pkg.py", b"changed" if tamper else body)
        archive.writestr("pkg.dist-info/RECORD", f"pkg.py,sha256={digest},7\npkg.dist-info/RECORD,,\n")
    return output.getvalue()


class PreviewArchiveTests(unittest.TestCase):
    def test_current_preview_version_and_immutable_declaration_agree(self):
        root = Path(__file__).resolve().parents[1]
        version_lines = [line.strip() for line in (root / "pyproject.toml").read_text().splitlines()
                         if line.strip().startswith("version = ")]
        self.assertEqual(version_lines, [f'version = "{VERSION}"'])
        self.assertEqual(TAG, "v" + VERSION.removesuffix("rc1") + "-preview")
        self.assertEqual(json.loads((root / "release" / "preview.json").read_text()), DECLARATION)

    def test_canonical_sdist_metadata_and_order(self):
        first = canonical_sdist(tar_fixture(1, ["pkg/b", "pkg/a"]))
        second = canonical_sdist(tar_fixture(2, ["pkg/a", "pkg/b"]))
        self.assertEqual(first, second)
        with tarfile.open(fileobj=io.BytesIO(first), mode="r:gz") as archive:
            self.assertEqual(archive.extractfile("pkg/a").read(), b"pkg/a")
        with self.assertRaises(ValueError):
            canonical_sdist(tar_fixture(1, ["../outside"]))
        with self.assertRaises(ValueError):
            canonical_sdist(tar_fixture(1, ["pkg/a", "pkg/a"]))

    def test_wheel_record_detects_payload_mutation(self):
        self.assertEqual(wheel_payload(wheel_fixture())["pkg.py"], b"package")
        with self.assertRaises(ValueError):
            wheel_payload(wheel_fixture(tamper=True))


class PreviewPublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        entries = []
        for name in sorted(ARCHIVES):
            data = name.encode()
            (self.root/name).write_bytes(data)
            entries.append({"name": name, "size": len(data), "sha256": sha(data)})
        (self.root/"SHA256SUMS").write_text("".join(f"{x['sha256']}  {x['name']}\n" for x in entries))
        self.receipt = {"format": 1, "commit": "1"*40, "tree": "2"*40, "archives": entries}
        (self.root/"receipt.json").write_text(json.dumps(self.receipt))

    def test_receipt_binding_and_asset_tamper(self):
        self.assertEqual(validate_dist(self.root, "1"*40, "2"*40), self.receipt)
        with self.assertRaises(ValueError):
            validate_dist(self.root, "1"*40, "3"*40)
        (self.root/ARCHIVES[0]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            validate_dist(self.root)

    def test_publication_identity_and_existing_partial_release(self):
        env = {"GITHUB_REPOSITORY": "Aneesh495/gutter", "GITHUB_REPOSITORY_ID": "1503497050",
               "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": "1"*40}
        self.assertEqual(event_commit(env), "1"*40)
        for key in env:
            with self.assertRaises(ValueError):
                event_commit(dict(env, **{key: "wrong"}))
        class Partial:
            def get_tag(self): return {"object": {"type": "commit", "sha": "1"*40}}
            def get_release(self): return None
            def create(self, *args): raise AssertionError("unexpected write")
        with self.assertRaises(ValueError):
            publish(Partial(), "1"*40, self.root)


if __name__ == "__main__":
    unittest.main()
, (root / "pyproject.toml").read_text())
        self.assertEqual(versions, [VERSION])
        self.assertEqual(TAG, "v" + VERSION.removesuffix("rc1") + "-preview")
        self.assertEqual(json.loads((root / "release" / "preview.json").read_text()), DECLARATION)
        workflow = (root / ".github" / "workflows" / "release.yml").read_text()
        for archive in ARCHIVES:
            self.assertIn(archive, workflow)

    def test_canonical_sdist_metadata_and_order(self):
        first = canonical_sdist(tar_fixture(1, ["pkg/b", "pkg/a"]))
        second = canonical_sdist(tar_fixture(2, ["pkg/a", "pkg/b"]))
        self.assertEqual(first, second)
        with tarfile.open(fileobj=io.BytesIO(first), mode="r:gz") as archive:
            self.assertEqual(archive.extractfile("pkg/a").read(), b"pkg/a")
        with self.assertRaises(ValueError):
            canonical_sdist(tar_fixture(1, ["../outside"]))
        with self.assertRaises(ValueError):
            canonical_sdist(tar_fixture(1, ["pkg/a", "pkg/a"]))

    def test_wheel_record_detects_payload_mutation(self):
        self.assertEqual(wheel_payload(wheel_fixture())["pkg.py"], b"package")
        with self.assertRaises(ValueError):
            wheel_payload(wheel_fixture(tamper=True))


class PreviewPublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        entries = []
        for name in sorted(ARCHIVES):
            data = name.encode()
            (self.root/name).write_bytes(data)
            entries.append({"name": name, "size": len(data), "sha256": sha(data)})
        (self.root/"SHA256SUMS").write_text("".join(f"{x['sha256']}  {x['name']}\n" for x in entries))
        self.receipt = {"format": 1, "commit": "1"*40, "tree": "2"*40, "archives": entries}
        (self.root/"receipt.json").write_text(json.dumps(self.receipt))

    def test_receipt_binding_and_asset_tamper(self):
        self.assertEqual(validate_dist(self.root, "1"*40, "2"*40), self.receipt)
        with self.assertRaises(ValueError):
            validate_dist(self.root, "1"*40, "3"*40)
        (self.root/ARCHIVES[0]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            validate_dist(self.root)

    def test_publication_identity_and_existing_partial_release(self):
        env = {"GITHUB_REPOSITORY": "Aneesh495/gutter", "GITHUB_REPOSITORY_ID": "1503497050",
               "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": "1"*40}
        self.assertEqual(event_commit(env), "1"*40)
        for key in env:
            with self.assertRaises(ValueError):
                event_commit(dict(env, **{key: "wrong"}))
        class Partial:
            def get_tag(self): return {"object": {"type": "commit", "sha": "1"*40}}
            def get_release(self): return None
            def create(self, *args): raise AssertionError("unexpected write")
        with self.assertRaises(ValueError):
            publish(Partial(), "1"*40, self.root)


if __name__ == "__main__":
    unittest.main()
