# Yash’s implementation plan

## Reuse and integration gate

Use `orchestr/app/agents/scanner.py::_resolve_semgrep` and `parse_semgrep` through the existing scan boundary. Add validation for incomplete output around the parser. Extend `orchestr/app/models/schemas.py` Finding and ScanResult through compatible projections. Preserve `orchestr/app/agents/coder.py::extract_windowed_context` inputs and `orchestr/app/agents/tester.py::verify_rescan` comparisons. Do not duplicate the Semgrep runner, workspace cloning or test execution. Compare old and new file, line, severity and rule fields using `orchestr/tests/test_improvements.py`.

All proposed task paths are conditional on a documented gap. If an existing implementation covers the task, test and reuse it. Record the exact integration diff scope in the log. Follow the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy). Independent tests and review precede Pushkar-coordinated production wiring. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works.

## Objective and scope

Own static inventory, Semgrep adaptation, offline dependency evidence, secrets and configuration checks, normalized findings, and repeatable rescans. Supply evidence to Pushkar without deciding whether a patch is verified.

## Current implementation and reuse

orchestr/app/agents/scanner.py locates Semgrep through _resolve_semgrep and parse_semgrep maps results to F1-style IDs, messages and 500-character evidence. agents/coder.py uses file and line for context and an npm import heuristic. agents/tester.py::verify_rescan compares file/rule counts. services/orchestrator.py::Pipeline.scan currently takes a workdir. Keep severity compatibility and file/line projections for all three consumers.

## Gaps and conflicts

Audit A2 shows parseable errors can look empty. A3, A4, A8 and A11 show why omitted rescans, ambient subprocess environments, unsafe paths and source excerpts cannot be trusted. No dedicated inventory, advisory lookup or secret adapter exists. A declared npm package is not evidence of a safe version.

## Proposed architecture

Separate a bounded manifest reader from pure metadata parsers. Run isolated tool adapters behind one injected runner, then normalize evidence and aggregate coverage per root and tool. Keep baseline and rescan rule versions comparable. Treat checked-in deployment configuration as declared intent only. Soham owns runtime observations.

**Input and output** — Take AgentInput with a separately resolved immutable snapshot, allowed file budget, rule identity and deadline. Return repo_context from repo_analyzer and AgentOutput from scanner with findings, masked evidence, coverage and warnings. Distinguish completed with findings, completed with no findings, incomplete, unavailable and failed. A missing optional adapter leaves other results usable with a visible coverage gap.

Use [contract 1.0.0 and setup](INTEGRATION_GUIDE.md). The independent package lives in `yash/repository_analysis/` with sibling tests/ and fixtures/. The paths below are future files relative to yash/. Include the harness files listed in the guide with Y01. No production files are independent edit targets.

**Dependencies** — Python 3.11+ candidate, Pydantic 2, pytest, safe YAML parser and packaging/version parsers agreed with Pushkar. Default to recorded sanitized tool outputs. Real Semgrep, offline OSV and Gitleaks require approved isolated images and pinned rule or advisory data.

## Implementation phases and task gates

Tasks are ordered by local prerequisites. Roadmap numbers identify where their outputs are consumed. Use reviewed mock inputs for cross-team dependencies and repeat against real adapters before integration acceptance.

### Y01 · Snapshot reader

**Roadmap** 02 · **Requires** Contract 1.0.0

**Proposed files** — `repository_analysis/snapshot.py`, `fixtures/tree.json` and `tests/test_y01.py`.

Enumerate approved tracked regular files only. Exclude Git metadata, vendor folders, binary data and links. Bound depth, count and bytes to prevent unbounded reads.

**Test and completion gate** — A fixture with outside links and oversized files returns a bounded inventory and explicit gaps.

### Y02 · Repository context

**Roadmap** 08 · **Requires** Y01

**Proposed files** — `repository_analysis/inventory.py`, `repository_analysis/routes.py` and `tests/test_y02.py`.

Discover package roots, language and framework signatures, manifests, entry points, static routes, test roots, Dockerfiles, Compose and proxy declarations. Keep uncertain matches qualified.

**Test and completion gate** — Compare expected Python, Node, Go, Rust and Maven paths. Dynamic routes stay unknown. No module loads.

### Y03 · Semgrep result validation

**Roadmap** 03 and 08 · **Requires** Y01

**Proposed files** — `repository_analysis/semgrep_adapter.py`, `fixtures/semgrep.json` and `tests/test_y03.py`.

Adapt existing resolution and severity mapping through a constrained runner. Validate exit, results, errors, coverage and rule identity to close A2. Preserve usable partial findings.

**Test and completion gate** — Replay missing executable, complete zero, partial, malformed, timeout and non-success output. Only complete zero is empty success.

### Y04 · Advisory evidence

**Roadmap** 08 · **Requires** Y02

**Proposed files** — `repository_analysis/dependencies.py`, `fixtures/advisories.json` and `tests/test_y04.py`.

Associate manifest roots, exact lock versions, ecosystem and offline advisory revision. Distinguish unresolved ranges, unsupported ecosystems and stale feeds.

**Test and completion gate** — Two versions of one dependency remain separate. Missing tool reports unavailable and uncertain ranges never become confirmed.

### Y05 · Secret and config evidence

**Roadmap** 08 · **Requires** Y02

**Proposed files** — `repository_analysis/secrets_adapter.py`, `repository_analysis/config_checks.py` and `tests/test_y05.py`.

Use inert Gitleaks results and masked pattern detection. Parse tracked configuration with safe loaders. Record only rule, masked location and deployment intent to limit exposure.

**Test and completion gate** — Fake secrets disappear from every returned field. Benign examples and unknown directives remain qualified.

### Y06 · Aggregate findings

**Roadmap** 08 · **Requires** Y03–Y05

**Proposed files** — `repository_analysis/normalize.py`, `repository_analysis/coverage.py` and `tests/test_y06.py`.

Derive stable per-run IDs using normalized path, category, rule, location and package identity. Merge supporting evidence without losing tool provenance. Enforce result limits with truncation metadata.

**Test and completion gate** — Permute adapter ordering and repeat scans. IDs remain stable and distinct rules survive. Optional gaps remain visible.

### Y07 · Graph and rescan port

**Roadmap** 08–09 · **Requires** Y06

**Proposed files** — `repository_analysis/adapter.py`, `repository_analysis/rescan.py` and `tests/test_y07.py`.

Expose pure inventory and scan calls returning the shared envelopes. Compare candidate scans against the pinned baseline and report residual, new and uncomparable findings.

**Test and completion gate** — Replay C1 and C3 plus changed rules. Missing rescan cannot clear an original finding. Pushkar can inject both calls without external tools.

### Y08 · Evaluation handoff

**Roadmap** 14 and 17 · **Requires** Y07

**Proposed files** — `fixtures/labels.json`, `handoff.md` and `tests/test_y08.py`.

Provide benign, positive and unsupported fixtures with independent expected labels, tool versions and coverage limitations for Sukant’s evaluation.

**Test and completion gate** — Cross-check labels with Pushkar. Each published finding has a resolvable evidence reference and each gap a reason.

## Errors, security and blockers

Stop a scan on snapshot mismatch, escaped paths, policy denial or expired authorization. Report unsupported roots, stale advisory data and truncation independently. Never install a repository's dependencies, import project modules, run build hooks, upload source or invoke a host test runner.

Return typed redacted errors with request IDs. Do not retry a denial, invent evidence or hide a coverage gap. Check deadlines and cancellation around external work. Keep failed fixtures and decisions in the log without raw source or credentials.

## Integration and definition of done

Supply Y03 failure records early for roadmap 03. After graph parity in 07, Pushkar registers inventory then scan in 08 and passes the same rule and snapshot metadata to tester rescans in 09. Translate old file/line fields at the boundary. Keep the legacy scanner available for compatible runs without upgrading untrusted historic results. Hand off code/config fixtures for 14 and 17.

Complete the [test matrix](TESTING_AND_ACCEPTANCE.md), attach reproducible results for every task and document any missing environment. Require a reviewed mapping from the independent package into the existing application, including dependencies, rollback and negative tests. Mark independent readiness and production integration separately. Only the latter requires Pushkar’s end-to-end acceptance.

Sources include [the audit](../IMPLEMENTATION_AUDIT.md), [roadmap](../IMPLEMENTATION_ROADMAP.md) and [updated plan §6](../CONDUIT_Updated_Implementation_Plan.md). Local paths and contract choices are proposed team decisions.
