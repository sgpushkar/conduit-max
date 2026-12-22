"""Copy only regular tracked files into a disposable, bounded snapshot."""
import asyncio
import hashlib
import os
from pathlib import Path
import stat

from app.services.proc import run_cmd


def _regular_path(root, name):
    parts = name.split("/")
    if ("\\" in name or ":" in name or "\ufffd" in name or len(parts) > 32
            or any(p.casefold().rstrip(" .") in {"", ".git"} or p.endswith((" ", ".")) for p in parts)):
        raise ValueError("Invalid tracked path")
    path = root
    for part in parts:
        path = path / part
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Linked path")
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not path.resolve().is_relative_to(root):
        raise ValueError("Invalid tracked file")
    return path, info


def _copy(root, index, dest):
    entries = index[:-1].split("\0")
    if len(entries) > 10000:
        raise ValueError("Too many files")
    total = 0
    digest = hashlib.sha256(index.encode())
    for entry in entries:
        header, name = entry.split("\t", 1)
        mode, _, stage = header.split()
        if mode not in {"100644", "100755"} or stage != "0":
            raise ValueError("Non-regular or unresolved index entry")
        path, info = _regular_path(root, name)
        total += info.st_size
        if total > 64 * 1024 * 1024 or info.st_size > 8 * 1024 * 1024:
            raise ValueError("Snapshot limit exceeded")
        with path.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError("File changed")
            content = stream.read(info.st_size + 1)
        if len(content) != info.st_size:
            raise ValueError("File changed")
        if os.name != "nt" and bool(info.st_mode & 0o111) != (mode == "100755"):
            raise ValueError("Unexpected mode change")
        digest.update(hashlib.sha256(content).digest())
        if dest:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(content)
            if os.name != "nt":
                target.chmod(0o755 if mode == "100755" else 0o644)
    return digest.hexdigest()


async def identity(workdir: Path, destination: Path | None = None):
    return await _index_identity(workdir, "HEAD", destination)


async def prepared_identity(workdir: Path, commit: str):
    """Check an already staged fixture against the persisted commit object."""
    if len(commit) not in (40, 64) or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("Invalid candidate commit")
    return await _index_identity(workdir, commit, None)


async def _index_identity(workdir, expected, destination):
    root = workdir.resolve(strict=True)
    if destination and destination.resolve().is_relative_to(root):
        raise ValueError("Snapshot inside repository")
    code, _ = await run_cmd(["git", "diff", "--cached", "--quiet", "--no-ext-diff", expected, "--"],
                            cwd=root, timeout=15)
    if code != 0:
        raise ValueError("Index differs from base")
    code, index = await run_cmd(["git", "ls-files", "--stage", "-z"], cwd=root, timeout=15)
    if code != 0 or not index.endswith("\0") or len(index) >= 5_000_000:
        raise ValueError("Invalid Git index")
    return index, await asyncio.to_thread(_copy, root, index, destination)


def _check_copy(snapshot, index, expected):
    tracked = {entry.split("\t", 1)[1] for entry in index[:-1].split("\0")}
    for path in snapshot.rglob("*"):
        if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Unexpected link")
        if not path.is_dir() and path.relative_to(snapshot).as_posix() not in tracked:
            raise ValueError("Unexpected snapshot file")
    if _copy(snapshot, index, None) != expected:
        raise ValueError("Snapshot changed")


async def check_copy(snapshot, identity):
    await asyncio.to_thread(_check_copy, snapshot, *identity)
