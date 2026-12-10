"""Inspect and restore locally archived checkpoint evidence without overwriting files."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/checkpoint-g/HISTORY_MANIFEST.json"


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def destination(root: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    if (relative.is_absolute() or ".." in relative.parts
            or not name.startswith("docs/checkpoint-g/") or "\\" in name):
        raise ValueError(f"Unsafe archive path: {name}")
    target = root / relative
    for parent in [target, *target.parents]:
        if parent == root:
            break
        if parent.is_symlink():
            raise ValueError(f"Symlink in destination: {parent}")
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Destination escapes repository: {name}")
    return target


def restore(root: Path, archive: Path, manifest: dict, names: set[str]) -> int:
    unknown = names - manifest["files"].keys()
    if unknown:
        raise ValueError(f"Unknown archive paths: {sorted(unknown)}")
    if digest(archive) != manifest["archive_sha256"]:
        raise ValueError("Archive SHA-256 does not match the manifest")
    targets = {name: destination(root, name) for name in names}
    for name, target in targets.items():
        if target.exists() and (not target.is_file()
                                or digest(target) != manifest["files"][name]["sha256"]):
            raise ValueError(f"Refusing to overwrite changed file: {name}")
    found: set[str] = set()
    restored = 0
    with tarfile.open(archive, "r|gz") as bundle:
        for member in bundle:
            if member.name not in names:
                continue
            if member.name in found or not member.isfile():
                raise ValueError(f"Invalid archive member: {member.name}")
            found.add(member.name)
            expected = manifest["files"][member.name]
            if member.size != expected["size"]:
                raise ValueError(f"Size mismatch: {member.name}")
            target = destination(root, member.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
                    temporary = Path(output.name)
                    content_hash = hashlib.sha256()
                    source = bundle.extractfile(member)
                    assert source is not None
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        content_hash.update(block)
                        output.write(block)
                if content_hash.hexdigest() != expected["sha256"]:
                    raise ValueError(f"Content SHA-256 mismatch: {member.name}")
                if not target.exists():
                    # Atomic no-overwrite publication; archived permissions are not executed.
                    os.link(temporary, target)
                    restored += 1
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            if found == names:
                break
    if found != names:
        raise ValueError(f"Missing archive members: {sorted(names - found)}")
    return restored


def verify(archive: Path, manifest: dict) -> int:
    if digest(archive) != manifest["archive_sha256"]:
        raise ValueError("Archive SHA-256 does not match the manifest")
    found = set()
    with tarfile.open(archive, "r|gz") as bundle:
        for member in bundle:
            destination(ROOT, member.name)
            if not member.isfile() or member.name in found or member.name not in manifest["files"]:
                raise ValueError(f"Unexpected archive member: {member.name}")
            expected = manifest["files"][member.name]
            result = hashlib.sha256()
            source = bundle.extractfile(member)
            assert source is not None
            for block in iter(lambda: source.read(1024 * 1024), b""):
                result.update(block)
            if member.size != expected["size"] or result.hexdigest() != expected["sha256"]:
                raise ValueError(f"Invalid archived content: {member.name}")
            found.add(member.name)
    if found != manifest["files"].keys():
        raise ValueError("Archive is missing manifest entries")
    return len(found)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "verify", "restore"))
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--contains", default="")
    parser.add_argument("--prefix")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text())
    archive = args.archive or ROOT / manifest["archive"]
    if args.action == "list":
        matches = [p for p in manifest["files"] if args.contains in p]
        for name in matches[:args.limit]:
            print(f"{manifest['files'][name]['size']:>12}  {name}")
        print(f"{len(matches)} matching files")
    elif args.action == "verify":
        print(f"Verified {verify(archive, manifest)} files")
    else:
        names = set(args.paths)
        if args.prefix:
            names.update(p for p in manifest["files"] if p.startswith(args.prefix))
        if not names:
            parser.error("restore needs at least one path or --prefix")
        print(f"Restored {restore(ROOT, archive, manifest, names)} files")


if __name__ == "__main__":
    main()
