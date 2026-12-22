"""Independent inventory tests. All filesystem mutations belong to fixture setup."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from repository_analysis.snapshot import Budget, Request, Scope, Snapshot, inventory

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=1)
SCOPE = Scope(run_id="run-a", request_id="request-a", actor_id="actor-a",
              repo_id="repo-a", base_sha="fixture-a")
REQUEST = Request(scope=SCOPE, schema_version="1.0.0", deadline_at=END,
                  cancellation_requested=False)
LIMITS = dict(max_files=32, max_file_bytes=64, max_total_bytes=512, max_depth=4)


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "approved"
    path.mkdir()
    return path


def snapshot(root, *paths, **limits):
    return Snapshot(scope=SCOPE, root=root, approved_paths=paths, allowed=True,
                    expires_at=END, budget=Budget(**(LIMITS | limits)))


def read(snap):
    return inventory(REQUEST, snap, now=lambda: NOW)


def test_empty(root):
    result = read(snapshot(root))
    assert result.status == "completed"
    assert result.files == result.gaps == result.errors == ()
    assert result.coverage[0].model_dump(exclude_none=True) == dict(
        domain="code", tool="snapshot", status="completed", expected_count=0, inspected_count=0)


def test_mixed_tree(root, monkeypatch):
    tree = json.loads((Path(__file__).parents[2] / "fixtures/repository_analysis/tree.json").read_text())
    approved = []
    for name, value in tree.items():
        path = root / name
        kind = value.get("kind") if isinstance(value, dict) else "text"
        if kind == "outside_directory_link":
            continue  # Real outside link exercised separately below.
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "directory":
            path.mkdir()
        elif kind == "oversized":
            path.write_bytes(b"x" * value["bytes"])
        elif kind == "binary":
            path.write_bytes(b"x\0")
        elif kind == "unapproved":
            path.touch()
            continue
        else:
            path.write_bytes(value.encode())
        approved.append(name)

    def state():
        return {p: (p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in root.rglob("*")}

    before = state()
    expected = ["empty", "service/pyproject.toml", "service/src/index.txt",
                "service/src/main.py", "web/package.json", "web/src/index.txt"]
    opened = []
    original = Path.open

    def guard(path, mode="r", **kwargs):
        assert mode == "rb"
        opened.append(path.relative_to(root).as_posix())
        return original(path, mode, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", guard)
        result = read(snapshot(root, *approved))
        assert result == read(snapshot(root, *reversed(approved)))
    assert state() == before
    assert opened == (["asset"] + expected) * 2
    assert [item.path for item in result.files] == expected
    assert result.files[0].size == 0
    assert result.status == "incomplete" and not result.truncated
    assert result.coverage[0].expected_count == len(approved)
    assert result.coverage[0].inspected_count == len(expected)
    assert {g.path: g.reason for g in result.gaps} == {
        ".git/config": ".git", "vendor/lib": "vendor", "asset": "binary",
        "large": "oversized", "special": "unsupported",
        "web/node_modules/pkg/index.js": "node_modules"}
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


@pytest.mark.parametrize("directory", [True, False])
def test_outside_link(root, directory, monkeypatch, outside_link):
    outside = root.parent / "outside"
    outside.mkdir()
    target = outside / "index.txt"
    target.write_bytes(b"SYNTHETIC_CANARY")
    link = root / "linked"
    outside_link(link, outside if directory else target, directory)
    name = "linked/index.txt" if directory else "linked"
    (root / "large").write_bytes(b"x" * 65)
    original = Path.lstat

    def guard(path):
        assert path in (root, link, root / "large")
        return original(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", guard)
        patch.setattr(Path, "open", lambda *a, **kw: pytest.fail("Unexpected open"))
        result = read(snapshot(root, name, "large"))
    assert result.status == "incomplete" and not result.files
    assert [g.reason for g in result.gaps] == ["oversized", "link"]


def test_io_gaps(root, monkeypatch):
    (root / "blocked").touch()

    def denied(*args, **kwargs):
        raise PermissionError(str(root), "SYNTHETIC_CANARY")

    monkeypatch.setattr(Path, "open", denied)
    result = read(snapshot(root, "missing", "blocked"))
    assert result.status == "incomplete"
    assert [g.reason for g in result.gaps] == ["unreadable", "missing"]
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()
    assert str(root) not in str(result.model_dump())


@pytest.mark.parametrize("field", LIMITS)
@pytest.mark.parametrize("bad", [-1, True, 1.5, "2", None])
def test_invalid_budget(field, bad):
    with pytest.raises(ValidationError):
        Budget(**(LIMITS | {field: bad}))


@pytest.mark.parametrize("field", ["max_files", "max_file_bytes", "max_total_bytes"])
def test_zero_budget(field):
    with pytest.raises(ValidationError):
        Budget(**(LIMITS | {field: 0}))


def test_boundaries(root):
    (root / "a").write_bytes(b"ab")
    (root / "b").mkdir()
    (root / "b/c").write_bytes(b"cd")
    paths = ("b/c", "a")
    exact = read(snapshot(root, *paths, max_file_bytes=2, max_total_bytes=4,
                          max_files=2, max_depth=1))
    assert exact.status == "completed" and exact.bytes_read == 4
    assert [f.path for f in exact.files] == ["a", "b/c"]
    shallow = read(snapshot(root, *paths, max_depth=0))
    assert shallow.files == exact.files[:1] and shallow.gaps[0].reason == "depth"
    for limits, code in [({"max_files": 1}, "file_count"),
                         ({"max_total_bytes": 2}, "total_bytes"),
                         ({"max_total_bytes": 3}, "total_bytes")]:
        result = read(snapshot(root, *paths, **limits))
        assert result.truncated and result.status == "incomplete"
        assert result.coverage[0].reason == code
        assert result.files == exact.files[:1] and result.bytes_read == 2


def test_exclusions_consume_budget(root):
    (root / "a").write_bytes(b"x\0")
    (root / "b").touch()
    for limits in (dict(max_files=1), dict(max_total_bytes=2)):
        result = read(snapshot(root, "a", "b", **limits))
        assert result.truncated and result.bytes_read == 2
        assert not result.files and result.gaps[0].reason == "binary"


@pytest.mark.parametrize("path", ["", ".", "../outside", "a/../b", "a//b", "/x",
                                  r"..\x", "C:/x", "a:stream", "NUL.txt", "x\0"])
def test_invalid_path(root, path):
    result = read(snapshot(root, path))
    assert result.status == "failed" and not result.files
    assert result.errors[0].code == "invalid_path"
    assert result.errors[0].request_id == "request-a"


@pytest.mark.parametrize("change, code", [
    (dict(scope=SCOPE.model_copy(update={"base_sha": "other"})), "snapshot_mismatch"),
    (dict(scope=SCOPE.model_copy(update={"actor_id": "other"})), "snapshot_mismatch"),
    (dict(allowed=False), "policy_denied"), (dict(expires_at=NOW), "authorization_expired")])
def test_stop_before_io(root, change, code, monkeypatch):
    monkeypatch.setattr(Path, "lstat", lambda p: pytest.fail("Unexpected access"))
    result = read(snapshot(root, "x").model_copy(update=change))
    assert result.status == "failed" and result.errors[0].code == code
    assert result.coverage[0].reason == code and not result.errors[0].retryable


@pytest.mark.parametrize("cancel", [True, False])
def test_discard_late_results(root, cancel, monkeypatch):
    path = root / "a"
    path.touch()
    opened = []
    original = Path.open

    def observe(*args, **kwargs):
        opened.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(Path, "open", observe)
    result = inventory(REQUEST, snapshot(root, "a"),
                       now=lambda: NOW if cancel or not opened else END,
                       cancelled=lambda: cancel and bool(opened))
    assert opened and not result.files
    assert result.status == ("cancelled" if cancel else "failed")
    assert result.errors[0].code == ("cancelled" if cancel else "authorization_expired")


def test_deadline(root):
    request = REQUEST.model_copy(update={"deadline_at": NOW})
    result = inventory(request, snapshot(root), now=lambda: NOW)
    assert result.errors[0].code == "deadline"


def test_chunk_boundaries(root):
    (root / "text").write_bytes(b"a" * 65535 + "é".encode())
    (root / "binary").write_bytes(b"a" * 65536 + b"\0")
    (root / "unknown").write_bytes(b"\xff")
    result = read(snapshot(root, "text", "binary", "unknown",
                           max_file_bytes=65537, max_total_bytes=131075))
    assert result.bytes_read == 131075
    assert [entry.path for entry in result.files] == ["text"]
    assert [gap.reason for gap in result.gaps] == ["binary", "non_utf8"]


def test_invalid_root_and_duplicate_manifest(root):
    assert read(snapshot(Path("relative"))).errors[0].code == "invalid_root"
    with pytest.raises(ValidationError):
        snapshot(root, "a", "a")


def test_no_execution(root, monkeypatch):
    name = "y01_inert_fixture"
    (root / (name + ".py")).write_bytes(b"# SYNTHETIC_CANARY")
    monkeypatch.syspath_prepend(str(root))
    events = []

    def trace(frame, event, arg):
        if event == "call" and frame.f_code.co_filename == str(root / (name + ".py")):
            events.append(event)

    previous = sys.getprofile()
    try:
        sys.setprofile(trace)
        result = read(snapshot(root, name + ".py"))
    finally:
        sys.setprofile(previous)
    assert result.status == "completed" and not events and name not in sys.modules
