"""Exact tracked-file policy for edits, recovery, testing and delivery."""
import asyncio
from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import tempfile

from app.services.proc import _sync_run, run_cmd
from app.services.sandbox import _regular_path


NEW_TEST = re.compile(r"(?:test_[\w-]+|[\w-]+_test)\.py|[\w.-]+\.(?:test|spec)\.[cm]?[jt]sx?|[\w-]+_test\.go")
SUPPRESSION = re.compile(r"(?i)nosem|nosec|noqa|nosonar|eslint-disable")


def suppresses(diff):
    """True if a patch adds a comment or ignore file that hides findings. One the changed line already had is kept."""
    for section in re.split(r"(?m)^diff --git ", diff):
        added = Counter()
        for line in section.splitlines():
            if line.startswith("+++") and line.endswith("ignore"):
                return True
            if line.startswith(("+", "-")) and (mark := SUPPRESSION.search(line)):
                added[line[mark.start():].strip()] += 1 if line[0] == "+" else -1
        if any(count > 0 for count in added.values()):
            return True
    return False


def created(diff):
    lines = diff.split("\n")
    return [lines[i+1][6:].removesuffix("\t") for i, line in enumerate(lines[:-1])
            if line == "--- /dev/null" and lines[i+1].startswith("+++ b/")]


async def track_new(root, names):
    """Record new files as intent-to-add, so git diff shows them and the index still matches HEAD."""
    return not names or (await run_cmd(["git", "--literal-pathspecs", "add", "-N", "--", *names], cwd=root))[0] == 0


@dataclass(frozen=True)
class TrackedFiles:
    root: Path
    names: frozenset[str]

    @classmethod
    def read(cls, workdir):
        root = workdir.resolve(strict=True)
        metadata = (root / ".git").lstat()
        if (root != workdir.absolute() or not stat.S_ISDIR(metadata.st_mode)
                or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Expected a dedicated checkout")
        code, _ = _sync_run(["git", "diff", "--cached", "--quiet", "--no-ext-diff", "HEAD", "--"], root, 15, None)
        if code != 0:
            raise ValueError("Index does not match HEAD")
        code, index = _sync_run(["git", "ls-files", "--stage", "-z"], root, 15, None)
        if code != 0 or not index.endswith("\0") or "\ufffd" in index:
            raise ValueError("Cannot establish tracked files")
        names = set()
        for entry in index[:-1].split("\0"):
            header, name = entry.split("\t", 1)
            mode, _, stage = header.split()
            if stage == "0" and mode in ("100644", "100755"):
                names.add(name)
        return cls(root, frozenset(names))

    def path(self, name, allowed=None):
        if (name not in self.names or (allowed is not None and name not in allowed)
                or not name.isprintable() or name != name.strip()):
            raise ValueError("Path outside tracked scope")
        path, _ = _regular_path(self.root, name)
        return path

    def new_test(self, name):
        """A path where one new test file may be created. Existing files are never returned."""
        base = name.rsplit("/", 1)[-1]
        if (not NEW_TEST.fullmatch(base) or name in self.names or not name.isprintable() or len(name) > 200
                or "\\" in name or ":" in name
                or any(p.casefold().rstrip(" .") in {"", ".git"} or p.endswith((" ", ".")) for p in name.split("/"))):
            raise ValueError("Not a new test file")
        path = self.root / name
        # resolve() equality refuses links and Windows short or differently cased names in the parents.
        if os.path.lexists(path) or path.parent.resolve() != path.parent:
            raise ValueError("Not a new test file")
        return path

    def write(self, name, original, content):
        path = self.path(name)
        info = path.lstat()
        with path.open("r+b") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())) or stream.read() != original:
                raise ValueError("Target changed")
            self.path(name)
            stream.seek(0)
            stream.write(content)
            stream.truncate()

    def targets(self, diff, allowed=None):
        """Allow ordinary text edits only. Every path header must agree."""
        if not diff or len(diff) >= 5_000_000 or "\0" in diff or "\ufffd" in diff:
            raise ValueError("Invalid patch")
        lines = diff.split("\n")
        if lines[-1] == "":
            lines.pop()
        names = []
        new = set()
        i = 0
        while i < len(lines):
            git_header, created = None, False
            if lines[i].startswith("diff --git "):
                git_header = lines[i]
                i += 1
                created = i < len(lines) and lines[i] == "new file mode 100644"
                i += created
                if i < len(lines) and re.fullmatch(r"index [0-9a-f]+\.\.[0-9a-f]+(?: 100(?:644|755))?", lines[i]):
                    i += 1
            if created and i + 2 < len(lines) and lines[i] == "--- /dev/null" and lines[i+1].startswith("+++ b/"):
                name = lines[i+1][6:].removesuffix("\t")
                new.add(name)
            elif created or i + 2 >= len(lines) or not lines[i].startswith("--- a/"):
                raise ValueError("Only existing text files may be edited")
            else:
                name = lines[i][6:].removesuffix("\t")
            if (name in names or lines[i+1].removesuffix("\t") != "+++ b/" + name
                    or (git_header and git_header != f"diff --git a/{name} b/{name}")):
                raise ValueError("Inconsistent patch paths")
            if name in new and not NEW_TEST.fullmatch(name.rsplit("/", 1)[-1]):
                raise ValueError("Only new test files may be created")
            if name in new and name not in self.names:
                self.new_test(name)
            else:
                self.path(name, None if name in new else allowed)
            names.append(name)
            i += 2
            if not lines[i].startswith("@@ "):
                raise ValueError("Missing hunk")
            while i < len(lines) and not lines[i].startswith(("diff --git ", "--- ")):
                line = lines[i]
                if not (line.startswith((" ", "+", "-", "@@ ")) or line == "\\ No newline at end of file"):
                    raise ValueError("Unsupported patch syntax")
                i += 1
        if not names:
            raise ValueError("Empty patch")
        return names


async def manifest(root):
    return await asyncio.to_thread(TrackedFiles.read, root)


async def apply_checked(root, diff, *, allowed=None, reverse_check=False, command=run_cmd):
    """Compare the policy parser with Git's own path list before applying."""
    try:
        files = await manifest(root)
        names = files.targets(diff, allowed)
        with tempfile.TemporaryDirectory(prefix="conduit-patch-") as folder:
            scratch = Path(folder).resolve()
            if scratch.is_relative_to(files.root):
                raise ValueError("Unsafe scratch directory")
            patch = scratch / "change.diff"
            patch.write_bytes(diff.encode())
            args = ["git", "apply", "--recount"]
            code, listing = await run_cmd([*args, "--numstat", "-z", "--", str(patch)], cwd=root)
            if code != 0 or not listing.endswith("\0"):
                raise ValueError("Cannot verify Git patch paths")
            rows = listing[:-1].split("\0")
            if any(not re.match(r"^\d+\t\d+\t", row) for row in rows):
                raise ValueError("Non-text edit")
            if [row.split("\t", 2)[2] for row in rows] != names:
                raise ValueError("Git patch path mismatch")
            flags = ["--reverse", "--check"] if reverse_check else []
            code, output = await command([*args, *flags, "--", str(patch)], cwd=root)
            if code == 0 and not reverse_check and not await track_new(root, created(diff)):
                raise ValueError("Cannot track new file")
            return code, output
    except (ValueError, OSError):
        return 1, "Patch rejected by tracked-file policy"


async def restore(root, checkpoint):
    """Restore only validated edited paths. Never reset an entire tree."""
    try:
        files = await manifest(root)
        if checkpoint:
            files.targets(checkpoint)
        code, current = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=root)
        if code != 0:
            return False
        if current == checkpoint:
            return True
        if current:
            names = files.targets(current)
            new = created(current)
            if new:
                paths = [files.path(name) for name in new]
                if (await run_cmd(["git", "--literal-pathspecs", "rm", "--cached", "-q", "-f", "--", *new], cwd=root))[0] != 0:
                    return False
                for path in paths:
                    path.unlink()
            names = [name for name in names if name not in new]
            if names:
                code, _ = await run_cmd(["git", "--literal-pathspecs", "restore", "--worktree", "--", *names], cwd=root)
                if code != 0:
                    return False
        if checkpoint and (await apply_checked(root, checkpoint))[0] != 0:
            return False
        return (await run_cmd(["git", "diff", "--no-ext-diff"], cwd=root)) == (0, checkpoint)
    except (ValueError, OSError):
        return False


async def candidate_paths(root, diff, *, committed=False):
    try:
        files = await manifest(root)
        names = files.targets(diff)
        code, current = await run_cmd(["git", "diff", "--no-ext-diff"], cwd=root)
        if code != 0 or current != ("" if committed else diff):
            return []
        return names
    except (ValueError, OSError):
        return []
