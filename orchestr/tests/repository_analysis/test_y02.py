"""Offline Y02 contract checks against real Y01 inventories of inert trees."""
import json
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from repository_analysis.inventory import summarize
from repository_analysis.snapshot import Budget, Request, Scope, Snapshot, inventory

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
END = NOW + timedelta(minutes=1)
SCOPE = Scope(run_id="run-a", request_id="request-a", actor_id="actor-a",
              repo_id="repo-a", base_sha="fixture-a")
REQUEST = Request(schema_version="1.0.0", scope=SCOPE, deadline_at=END,
                  cancellation_requested=False)
CASES = json.loads((Path(__file__).parents[2] / "fixtures/repository_analysis/context.json").read_text())


def build(root, name="python", *, allowed=True, limit=50):
    paths = CASES[name]["paths"]
    for path in paths:
        if path != "missing.py":
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"# SYNTHETIC_CANARY")
    snap = Snapshot(scope=SCOPE, root=root, approved_paths=tuple(paths),
                    allowed=allowed, expires_at=END,
                    budget=Budget(max_files=limit, max_file_bytes=50,
                                  max_total_bytes=4096, max_depth=10))
    return inventory(REQUEST, snap, now=lambda: NOW)


def project(inv, claims=()):
    return summarize(REQUEST, inv, "main", json.dumps({"files": claims}), now=NOW)


def case(root, name):
    return project(build(root, name), CASES[name]["files"])


def codes(result):
    return {w.code for w in result.warnings}


@pytest.mark.parametrize("name,language,manifest,manager", [
    ("python", "Python", "pyproject.toml", "pip"),
    ("node", "JavaScript", "package.json", "npm"),
    ("go", "Go", "go.mod", "go"),
    ("rust", "Rust", "Cargo.toml", "cargo"),
    ("maven", "Java", "pom.xml", "maven"),
])
def test_ecosystem(tmp_path, name, language, manifest, manager):
    result = case(tmp_path, name)
    assert result.status == "completed" and not result.warnings
    assert result.repo_context.languages == (language,)
    assert result.repo_context.manifests == (manifest,)
    package, = result.packages
    assert (package.root, package.manifest, package.manager) == (".", manifest, manager)


def test_contract(tmp_path):
    result = case(tmp_path, "python")
    data = json.loads(result.model_dump_json(exclude_none=True))
    assert data["schema_version"] == "1.0.0" and data["run_id"] == "run-a"
    assert data["repo_context"] == {
        "repo_id": "repo-a", "base_sha": "fixture-a", "ref": "main",
        "languages": ["Python"], "frameworks": ["FastAPI"],
        "manifests": ["pyproject.toml"], "entry_points": ["app.py"],
        "routes": ["/health"], "declared_ports": [8000],
        "configs": ["Dockerfile", "compose.yaml", "proxy.conf"], "test_roots": ["tests"],
    }
    assert "SYNTHETIC_CANARY" not in str(data)
    assert all("reason" not in c for c in data["coverage"])


def test_mixed_and_duplicate_names(tmp_path):
    result = case(tmp_path, "mixed")
    ctx = result.repo_context
    assert ctx.languages == ("JavaScript", "Python")
    assert ctx.frameworks == ("Flask", "React")
    assert ctx.test_roots == ("api/tests", "web/tests")
    assert ctx.configs == ("compose.yml",)
    assert [p.root for p in result.packages] == ["api", "web"]
    assert all(p.manager is None for p in result.packages)


def test_nested_roots(tmp_path):
    result = case(tmp_path, "nested")
    assert {p.root for p in result.packages} == {".", "packages/a", "packages/a/tools", "packages/b"}
    assert len(result.repo_context.manifests) == 4
    assert not result.repo_context.languages  # Node manifest alone does not establish JS.


def test_empty(tmp_path):
    result = case(tmp_path, "empty")
    assert result.status == "completed"
    assert not result.packages and not result.repo_context.languages
    assert result.coverage[-1].inspected_count == 0


def test_unknown(tmp_path):
    result = case(tmp_path, "unknown")
    assert codes(result) == {"unsupported_language", "unknown_framework", "unknown_project"}
    assert result.status == "incomplete" and not result.repo_context.frameworks
    assert not result.repo_context.languages and not result.repo_context.manifests


def test_optional_metadata(tmp_path):
    ctx = case(tmp_path, "node").repo_context
    assert ctx.entry_points == ("src/index.js",)
    assert ctx.configs == ctx.routes == ctx.declared_ports == ctx.test_roots == ()


def test_reference_must_exist(tmp_path):
    result = project(build(tmp_path, "empty"), [{"path": "absent/package.json", "manager": "npm"}])
    assert codes(result) == {"unavailable_reference"}
    assert not result.packages and not result.repo_context.manifests


def test_unresolved_routes(tmp_path):
    result = project(build(tmp_path), [{"path": "app.py", "routes": [
        {"kind": "dynamic", "path": "SYNTHETIC_CANARY"},
        {"kind": "static", "path": "/z"}, {"kind": "static", "path": "/a"},
        {"kind": "static", "path": "/z"}]}])
    assert result.repo_context.routes == ("/a", "/z")
    assert codes(result) == {"dynamic_route"}
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


@pytest.mark.parametrize("claim", [
    {"routes": [{"kind": "static", "path": path}]}
    for path in ["/../x", "/{id}", "/:id", "https://example.invalid", "//x", "/x?secret"]
] + [{"routes": [{"kind": "static"}]}, {"routes": [{"kind": "other"}]},
     {"routes": "bad"}, {"ports": [True]}, {"ports": [65536]}, {"ports": [0]},
     {"framework": 1}, {"entry_point": "true"}, {"unsupported": "SYNTHETIC_CANARY"}])
def test_malformed_claim(tmp_path, claim):
    result = project(build(tmp_path), [{"path": "app.py", **claim}])
    assert result.status == "failed" and result.repo_context is None
    assert result.errors[0].code == "invalid_metadata"
    assert result.errors[0].request_id == SCOPE.request_id
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_bad_json_and_duplicate_claim(tmp_path):
    inv = build(tmp_path)
    for result in (summarize(REQUEST, inv, "main", "{SYNTHETIC_CANARY", now=NOW),
                   project(inv, [{"path": "app.py"}] * 2)):
        assert result.errors[0].code == "invalid_metadata"
        assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_conflict(tmp_path):
    result = project(build(tmp_path), [{"path": "app.py", "language": "Go"},
                                       {"path": "pyproject.toml", "manager": "npm"}])
    assert codes(result) == {"ambiguous_language", "unsupported_manager"}
    assert "Go" not in result.repo_context.languages
    assert result.packages[0].manager is None


def test_order(tmp_path):
    inv = build(tmp_path, "mixed")
    claims = CASES["mixed"]["files"]
    baseline = project(inv, claims).model_dump_json()
    reverse = inv.model_copy(update={"files": inv.files[::-1]})
    assert project(reverse, claims[::-1]).model_dump_json() == baseline
    assert project(inv, claims).model_dump_json() == baseline


def test_partial(tmp_path):
    inv = build(tmp_path, "partial")
    result = project(inv, CASES["partial"]["files"])
    assert result.status == "incomplete" and result.coverage[:-1] == inv.coverage
    assert codes(result) == {"inventory_incomplete", "inventory_vendor", "inventory_missing",
                             "unavailable_reference"}
    assert result.repo_context.languages == ("Python",)
    assert not result.repo_context.entry_points and not result.packages
    assert "missing.py" not in result.model_dump_json()


def test_truncation(tmp_path):
    inv = build(tmp_path, limit=1)
    result = project(inv, CASES["python"]["files"])
    assert result.status == "incomplete" and "inventory_truncated" in codes(result)
    assert result.coverage[0].reason == "file_count"
    assert not result.repo_context.routes and not result.packages


def test_authority(tmp_path):
    inv = build(tmp_path, allowed=False)
    assert project(inv).repo_context is None
    good = build(tmp_path)
    foreign = good.model_copy(update={"run_id": "other"})
    assert project(foreign).errors[0].code == "run_mismatch"
    assert summarize(REQUEST, good, "main", now=END).errors[0].code == "deadline"
    cancelled = REQUEST.model_copy(update={"cancellation_requested": True})
    assert summarize(cancelled, good, "main", now=NOW).status == "cancelled"


@pytest.mark.parametrize("path", ["../app.py", "vendor/package.json", ".git/config", "missing.py"])
def test_invalid_inventory_paths(tmp_path, path):
    inv = build(tmp_path, "partial")
    entry = inv.files[0].model_copy(update={"path": path})
    result = project(inv.model_copy(update={"files": (entry,)}))
    assert result.repo_context is None and result.errors[0].code == "invalid_inventory"


def test_inconsistent_coverage(tmp_path):
    inv = build(tmp_path)
    record = inv.coverage[0].model_copy(update={"expected_count": 100})
    result = project(inv.model_copy(update={"coverage": (record,)}))
    assert result.status == "incomplete" and "inventory_incomplete" in codes(result)
    assert result.coverage[0] == record


def test_unrecognized_gap_is_sanitized(tmp_path):
    inv = build(tmp_path, "partial")
    gap = inv.gaps[0].model_copy(update={"reason": "SYNTHETIC_CANARY"})
    result = project(inv.model_copy(update={"gaps": (gap,)}))
    assert "inventory_excluded" in codes(result)
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_offline_metadata_only(tmp_path, monkeypatch):
    inv = build(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected access during projection")

    with monkeypatch.context() as patch:
        for owner, attr in [(Path, "open"), (socket, "create_connection"),
                            (socket.socket, "connect"), (subprocess, "Popen")]:
            patch.setattr(owner, attr, forbidden)
        patch.setattr(sys, "meta_path", [])
        result = project(inv, CASES["python"]["files"])
    assert result.repo_context.entry_points == ("app.py",)


@pytest.mark.parametrize("name", ["python", "node", "go", "rust", "maven"])
def test_inventory_only_vs_declarations(tmp_path, name):
    inv = build(tmp_path, name)
    bare = project(inv)
    declared = project(inv, CASES[name]["files"])
    ctx = bare.repo_context
    assert ctx.languages == declared.repo_context.languages
    assert ctx.manifests == declared.repo_context.manifests
    assert ctx.entry_points == ctx.frameworks == ctx.routes == ctx.declared_ports == ()
    assert bare.packages[0].manager is None
    if name == "python":
        assert ctx.configs == ("Dockerfile", "compose.yaml")
        assert ctx.test_roots == ("tests",)


@pytest.mark.parametrize("raw", [
    '{"files":[],"files":[]}',
    '{"files":[{"path":"unknown","path":"app.py"}]}',
    '{"files":[{"path":"app.py","routes":[{"kind":"dynamic","kind":"static","path":"/"}]}]}',
])
def test_repeated_json_keys(tmp_path, raw):
    result = summarize(REQUEST, build(tmp_path), "main", raw, now=NOW)
    assert result.status == "failed" and result.errors[0].code == "invalid_metadata"


@pytest.mark.parametrize("claims", [
    [{"path": "missing.py"}] * 2,
    [{"path": "../SYNTHETIC_CANARY"}],
    [{"path": "missing.py", "ports": [-1]}],
    [{"path": "missing.py", "routes": [{"kind": "static", "path": "/:id"}]}],
])
def test_malformed_unavailable_claims(tmp_path, claims):
    result = project(build(tmp_path), claims)
    assert result.status == "failed" and result.errors[0].code == "invalid_metadata"
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()


@pytest.mark.parametrize("field", ["tool", "domain", "reason"])
def test_untrusted_coverage_text(tmp_path, field):
    inv = build(tmp_path, "partial")
    record = inv.coverage[0].model_copy(update={field: "SYNTHETIC_CANARY"})
    result = project(inv.model_copy(update={"coverage": (record,)}))
    assert "SYNTHETIC_CANARY" not in result.model_dump_json()
    assert result.errors[0].code == "invalid_inventory"


def test_conflicting_framework(tmp_path):
    result = project(build(tmp_path), [{"path": "app.py", "framework": "Express"}])
    assert result.repo_context.frameworks == ()
    assert codes(result) == {"ambiguous_framework"}


def test_duplicate_inventory_records(tmp_path):
    inv = build(tmp_path, "partial")
    for field in ("gaps", "coverage", "files"):
        repeated = inv.model_copy(update={field: getattr(inv, field) * 2})
        assert project(repeated).errors[0].code == "invalid_inventory"


def test_partial_coverage_survives_bad_metadata(tmp_path):
    inv = build(tmp_path, "partial")
    result = project(inv, [{"path": "app.py", "ports": [0]}])
    assert result.status == "failed" and result.coverage[:-1] == inv.coverage
    assert result.coverage[-1].expected_count == len(inv.files)


def test_multiple_manifests_are_distinct_from_duplicate_paths(tmp_path):
    inv = build(tmp_path)
    entry = inv.files[0].model_copy(update={"path": "requirements.txt"})
    coverage = inv.coverage[0].model_copy(update={"expected_count": 7, "inspected_count": 7})
    result = project(inv.model_copy(update={"files": (*inv.files, entry), "coverage": (coverage,)}))
    assert result.repo_context.manifests == ("pyproject.toml", "requirements.txt")
    assert {p.root for p in result.packages} == {"."}


def test_mixed_tree_with_outside_link(tmp_path, monkeypatch, outside_link):
    root = tmp_path / "approved"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "package.json").write_bytes(b"SYNTHETIC_CANARY")
    outside_link(root / "linked", outside, True)
    paths = CASES["mixed"]["paths"]
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).touch()
    snap = Snapshot(scope=SCOPE, root=root, approved_paths=(*paths, "linked/package.json"),
                    allowed=True, expires_at=END,
                    budget=Budget(max_files=10, max_file_bytes=64, max_total_bytes=128, max_depth=4))
    original = Path.open
    opened = []

    def guard(path, *args, **kwargs):
        assert path.relative_to(root).as_posix() in paths
        opened.append(path)
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", guard)
        inv = inventory(REQUEST, snap, now=lambda: NOW)
        result = project(inv, [{"path": "linked/package.json", "routes": [
            {"kind": "static", "path": "/private"}]}])
    assert len(opened) == len(paths)
    assert result.status == "incomplete" and "inventory_link" in codes(result)
    assert result.repo_context.test_roots == ("api/tests", "web/tests")
    assert result.repo_context.manifests == ("api/pyproject.toml", "web/package.json")
    assert not result.repo_context.routes


@pytest.mark.parametrize("ref", ["/SYNTHETIC_CANARY", "C:/SYNTHETIC_CANARY",
                                 r"C:\SYNTHETIC_CANARY", "../SYNTHETIC_CANARY"])
def test_reject_host_paths_as_refs(tmp_path, ref):
    result = summarize(REQUEST, build(tmp_path), ref, now=NOW)
    assert result.status == "failed" and "SYNTHETIC_CANARY" not in result.model_dump_json()


def test_branch_ref_and_metadata_order(tmp_path):
    inv = build(tmp_path)
    result = summarize(REQUEST, inv, "refs/heads/feature-a", now=NOW)
    assert result.repo_context.ref == "refs/heads/feature-a"
    for ports in ([8080, 80, 80], [80, 8080]):
        assert project(inv, [{"path": "app.py", "ports": ports}]).repo_context.declared_ports == (80, 8080)
