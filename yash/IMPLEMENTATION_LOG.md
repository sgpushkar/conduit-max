# Yash · Implementation log

## Required preservation record

Before coding, log the inspected revision, current behavior, reused symbols, uncovered gap and proposed module → production file and symbol. Before handoff, append contract impact, independent test results, reviewer and Pushkar’s coordination record. For any removal or replacement, link the explicit architectural decision, passing regression evidence and rollback procedure. No such change is approved by this planning entry.

## 2026-12-21 · Planning baseline · main b17961c

**Status** — Planning only. No module code, local harness, production changes or module test results. The earlier [audit](../IMPLEMENTATION_AUDIT.md) records a different baseline revision with identical application files.

**Source finding** — Audit A2 shows parseable errors can look empty. A3, A4, A8 and A11 show why omitted rescans, ambient subprocess environments, unsafe paths and source excerpts cannot be trusted. No dedicated inventory, advisory lookup or secret adapter exists. A declared npm package is not evidence of a safe version.

**Proposed decision** — Separate a bounded manifest reader from pure metadata parsers. Run isolated tool adapters behind one injected runner, then normalize evidence and aggregate coverage per root and tool. Keep baseline and rescan rule versions comparable. Treat checked-in deployment configuration as declared intent only. Soham owns runtime observations.

**First pending item** — Y01 · Snapshot reader. A fixture with outside links and oversized files returns a bounded inventory and explicit gaps.

**Pending coordination** — Give Pushkar the scanner and rescan port with stable location fields. Give Soham sanitized declared ports, routes and config references through RepoContext. Give Sukant coverage examples and separate severity and confidence. No module reads another developer’s live workspace.

## Recording future work

Append dated entries with task ID, author, revision, files, contract version, setup changes and rationale. Include expected vs actual results, exact test commands, exit status, redacted evidence location, outstanding blockers and next owner. Label each entry planned, in progress, blocked, locally tested or integration accepted. Preserve superseded decisions and link corrective entries.

## 2026-12-21 · Y01 · Preservation record · in progress

Yash Desai · feat/yash-repository-analysis-security-scanner · 899d39ea49f284905b6f44856270cb93af7b2a84 (also local main) · contract 1.0.0 independent fixture target. User authorized independent work on this branch only.

Pipeline.clone/head_sha supply a checkout and revision. Pipeline.scan takes a workdir. Neither enumerates an approved manifest. security.validation.safe_join resolves links and coder._safe_target_path permits basename fallback. Neither preserves manifest-only, no-link semantics. No local reader or tests exist. Add repository_analysis/{__init__,snapshot,demo}.py, fixtures/tree.json and tests/test_y01.py under yash/. Keep inventory separate from execution.

Proposed handoff to Pushkar via orchestr/app/agents/repo_analyzer.py (new, symbol pending agreement) before services/orchestrator.py::Pipeline.scan. Retain scanner._resolve_semgrep/parse_semgrep, schemas.Finding/ScanResult, coder.extract_windowed_context and tester.verify_rescan with existing file, line, severity and rule projections. Preserve orchestr/tests/test_improvements.py for coordinated regression. No replacements or contract edits.

Requires trusted immutable checkout, scoped approval, manifest and limits from resolver. Their wire shape is unspecified. Use local inputs only. Python 3.11+, Pydantic 2 and pytest planned. No reviewed pins, requirements-dev.txt or yash/.venv. Dependency review blocks installation and test execution.

## 2026-12-21 · Y01 · Implementation evidence · blocked

Yash Desai · 899d39ea49f284905b6f44856270cb93af7b2a84 · feat/yash-repository-analysis-security-scanner · contract 1.0.0. Implementation present, independent testing pending. Only this log modified. Created repository_analysis/__init__.py, repository_analysis/snapshot.py, repository_analysis/demo.py, fixtures/tree.json and tests/test_y01.py. Reuse and future mapping remain as recorded above. No dependency, application or shared schema changes.

Local inventory(request, snapshot) takes a scoped AgentInput projection plus a trusted resolver object. The resolver must bind authorization to the operation, request, actor, run, repo and SHA, enforce manifest size and canonical spelling, and supply a fixed local tree with trusted ancestors. No protection against concurrent replacement of a mutable checkout is claimed. No rule execution. Pass rule identity through the future adapter. No inferred permissions from RepoContext.

Local choices pending review with Pushkar: sorted unique slash paths, portable path restrictions, root depth zero, count attempted entries including exclusions, charge all bytes read, stop on global exhaustion. Exclude .git, vendor, node_modules, links/reparse points and unsupported entries including multiply linked files. NUL marks binary and invalid UTF-8 gets a separate gap. This heuristic can miss binary data that looks like text. Unlisted paths are never discovered. Counts cover only the approved manifest. Failures discard partial files. Internal inventory is not AgentOutput. Project coverage and errors with absent options omitted.

Expected mixed-tree evidence in tests/test_y01.py: six files and six gaps without the separately tested link or unapproved path. Link cases require temporary symlink creation privileges and assert no file opens. C1 demo inventories the JSON fixture itself with no target. C2–C4, scanner output, rescan and production regression remain outside this phase.

From yash/ the following syntax and JSON check passed (exit 0, Python 3.13 isolated, no module imports from the project).

```powershell
py -3.13 -I -S -c "from pathlib import Path; import json; files=list(Path('repository_analysis').glob('*.py'))+list(Path('tests').glob('*.py')); assert len(files)==4; [compile(p.read_bytes(),str(p),'exec') for p in files]; assert len(json.loads(Path('fixtures/tree.json').read_bytes()))==14"
```

Test-Path .venv/Scripts/python.exe returned False. py -0p lists 3.13 and 3.10 only. No reviewed requirements-dev.txt. No install or fallback host tests. Pending commands from yash/ after dependency and interpreter review:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_y01.py -v
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m repository_analysis.demo --scenario C1
```

Expected all assertions passing and completed C1 inventory. Actual collection, passes, failures, skips and exit codes unavailable. All runtime cases untested. No reviewer sign-off or production coordination yet. Next owner Yash with Pushkar for reviewed pins and interpreter, then run the guide setup and these checks before Y02. No integration acceptance.
