"""Regression checks for archive restoration, using temporary evidence only."""
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from checkpoint_history import digest, restore, verify


class HistoryChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.archive = self.root / "history.tar.gz"
        self.name = "docs/checkpoint-g/example.txt"
        self.content = b"preserved evidence\n"
        with tarfile.open(self.archive, "w:gz") as bundle:
            info = tarfile.TarInfo(self.name)
            info.size = len(self.content)
            bundle.addfile(info, io.BytesIO(self.content))
        self.manifest = {
            "archive_sha256": digest(self.archive),
            "files": {self.name: {"size": len(self.content),
                                  "sha256": hashlib.sha256(self.content).hexdigest()}},
        }

    def test_roundtrip_and_identical_file(self):
        self.assertEqual(verify(self.archive, self.manifest), 1)
        self.assertEqual(restore(self.root, self.archive, self.manifest, {self.name}), 1)
        self.assertEqual((self.root / self.name).read_bytes(), self.content)
        self.assertEqual(restore(self.root, self.archive, self.manifest, {self.name}), 0)

    def test_changed_file_is_preserved(self):
        target = self.root / self.name
        target.parent.mkdir(parents=True)
        target.write_bytes(b"new work")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            restore(self.root, self.archive, self.manifest, {self.name})
        self.assertEqual(target.read_bytes(), b"new work")

    def test_corrupt_archive(self):
        with self.archive.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(ValueError, "Archive SHA"):
            restore(self.root, self.archive, self.manifest, {self.name})
        self.assertFalse((self.root / "docs").exists())

    def test_wrong_member_hash_is_not_published(self):
        self.manifest["files"][self.name]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Content SHA"):
            restore(self.root, self.archive, self.manifest, {self.name})
        self.assertFalse((self.root / self.name).exists())
        self.assertEqual(list((self.root / self.name).parent.iterdir()), [])

    def test_path_traversal(self):
        for name in ("/tmp/escape", "docs/checkpoint-g/../../../escape", "backend/escape"):
            with self.subTest(name=name):
                self.manifest["files"][name] = self.manifest["files"][self.name]
                with self.assertRaisesRegex(ValueError, "Unsafe"):
                    restore(self.root, self.archive, self.manifest, {name})

    def test_symlink_parent(self):
        (self.root / "docs").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            restore(self.root, self.archive, self.manifest, {self.name})

    def test_unknown_selection(self):
        with self.assertRaisesRegex(ValueError, "Unknown"):
            restore(self.root, self.archive, self.manifest, {"missing"})

    def test_missing_archive_member(self):
        missing = "docs/checkpoint-g/missing.txt"
        self.manifest["files"][missing] = self.manifest["files"][self.name]
        with self.assertRaisesRegex(ValueError, "Missing"):
            restore(self.root, self.archive, self.manifest, {missing})


if __name__ == "__main__":
    unittest.main()
