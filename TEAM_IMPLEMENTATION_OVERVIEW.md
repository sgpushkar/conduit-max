# CONDUIT · Team implementation overview

**Planning baseline** — main at `b17961c`, 21 December 2026. This package covers planning phases 0–9. The numbered [implementation roadmap](IMPLEMENTATION_ROADMAP.md) phases 00–17 remain future work. No module, dependency, migration or production behavior has been added. The harness paths and contract version below are proposed engineering decisions.

## Existing application preservation policy

**One CONDUIT application.** Treat `orchestr/`, `viewr/` and `agent/` as protected production foundations. The reviewed checkout contains no root `agent/` directory. Reserve that path and recheck current main before proposing new agent files. Do not recreate any application or copy production code into a personal folder.

1. **Study before coding.** Each owner records the current revision, behavior, relevant tests and exact existing paths and symbols. Identify services, models, API clients, components, utilities and infrastructure to reuse. Explain the missing capability before proposing a new file.
2. **Develop inside the assigned folder.** Add only the missing behavior, thin adapters and focused tests. Preserve shared contracts and existing entry points. Use injected test doubles for external effects. Production paths require explicit coordination with Pushkar, including for Pushkar’s own work.
3. **Review before wiring.** Log independent test commands, outcomes and reviewer sign-off. Document source module → exact production file and symbol, caller, affected contracts, prerequisites and rollback. Pushkar coordinates the smallest integration change after review. Keep one maintained implementation of each capability.
4. **Preserve existing functionality.** Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works. Record the old behavior, reason, affected callers, migration, before/after evidence and rollback. Until both conditions hold, preserve the existing path and block unsafe rollout. This applies to proposed automation, host fallback and graph migrations too.

This policy governs every task and takes precedence over illustrative file lists or earlier migration suggestions.

## Start here

Give each coding agent its own brief and plan together. Each folder also contains a README, task queue, ownership rules, integration guide, acceptance matrix and implementation log. Work in the named personal folder during independent development.

| Owner | Assignment and handoff | Start | Tasks |
|---|---|---|---|
| [Pushkar](pushkar/README.md) | Contracts, bounded LangGraph, backend safety, verification and manual delivery, integration tests and release coordination | [Brief](pushkar/AGENT_INSTRUCTIONS.md) · [Plan](pushkar/IMPLEMENTATION_PLAN.md) | [P01–P12](pushkar/TASK_BREAKDOWN.md) |
| [Yash](yash/README.md) | Pinned repository context, static analyzers, normalized evidence, coverage and repeatable rescans | [Brief](yash/AGENT_INSTRUCTIONS.md) · [Plan](yash/IMPLEMENTATION_PLAN.md) | [Y01–Y08](yash/TASK_BREAKDOWN.md) |
| [Soham](soham/README.md) | Outbound read-only agent, enrollment protocol, broker, six-domain evidence and inert host proposals | [Brief](soham/AGENT_INSTRUCTIONS.md) · [Plan](soham/IMPLEMENTATION_PLAN.md) | [S01–S09](soham/TASK_BREAKDOWN.md) |
| [Sukant](sukant/README.md) | Existing console extensions, report projections, accessible exports and evaluation dashboard | [Brief](sukant/AGENT_INSTRUCTIONS.md) · [Plan](sukant/IMPLEMENTATION_PLAN.md) | [U01–U08](sukant/TASK_BREAKDOWN.md) |

## Evidence and conflicts

The [audit](IMPLEMENTATION_AUDIT.md) reviewed `641850e`. Comparing it with this baseline shows documentation additions only. The root README, backend, frontend and Compose files match. The once-untracked plan and docs are now tracked. The audit's 41 backend and four frontend passes are previous results. They do not establish production integration or fix the memory shutdown error.

| Source difference | Planning resolution |
|---|---|
| [Root README](README.md) says two attempts, Docker-only execution and some absent features. [config.py](orchestr/app/config.py) defaults to six, [tester.py](orchestr/app/agents/tester.py) permits host fallback, and [runs.py](orchestr/app/api/runs.py) implements protected APIs and limits. | Preserve working authentication, run history and code-only flows. Gate the proposed host fallback migration in 02 on the preservation policy. Enforce a persisted positive retry budget. |
| [Architecture](docs/CONDUIT_Documentation/ARCHITECTURE.md) diagrams LangGraph. [Orchestrator](orchestr/app/services/orchestrator.py) currently calls four Pipeline agents imperatively. | Keep the facade and injectable Pipeline. Prove corrected four-agent parity before wiring seven roles. Follow the [agent workflows](docs/CONDUIT_Documentation/AGENT_WORKFLOWS.md) with terminal rejection. |
| [Earlier roadmap](docs/CONDUIT_Documentation/ROADMAP.md) puts inspection first. The [updated plan](CONDUIT_Updated_Implementation_Plan.md) includes helper privileges, active probes and optional legacy binding. | Follow implementation roadmap 00–17 and the stricter user constraints. Start with local simulated fixtures. Require explicit approval binding everywhere. No host privilege escalation or changes. |
| [Security model](docs/CONDUIT_Documentation/SECURITY_MODEL.md) requires evidence and authorization. The current verifier accepts a pass plus a skipped suite and [ScannerHero](viewr/src/components/ScannerHero.tsx) enables automatic PRs when credentials exist. | Migrate to explicit authorization, stop implicit automation, preserve manual delivery and distinguish each finding’s proof. |
| [Inspection design](docs/CONDUIT_Documentation/INFRASTRUCTURE_INSPECTION.md) and [overview](docs/CONDUIT_Documentation/PROJECT_OVERVIEW.md) describe future capabilities. [main.py](orchestr/app/main.py) has no target router. [0001](orchestr/migrations/versions/0001_runs.py) creates runs only. | Reserve future agent/ and target APIs for coordinated integration. Keep the [documentation README](docs/CONDUIT_Documentation/README.md) distinction between current and proposed features. |
| Roadmap 15 includes execution history among four exports. The team brief requests an executive view. | Include Executive Security Summary, Repository Security Report, Infrastructure Security Report and Remediation and Verification Report. Preserve execution history as an exportable appendix. The active [App](viewr/src/App.tsx) gets the 2D console first. 3D remains optional. |

## Dependency overview

```text
Pushkar P01 contract and scenarios
  ├── Yash Y01–Y07 ── repo context, coverage, rescans ──► P03, P09
  ├── Soham S01–S08 ── policy, target evidence ─────────► P04, P10
  ├── Sukant U01–U06 ── consumer and export fixtures ───► P04–P06, P11
  └── Pushkar P02–P08 ── safe legacy path and graph ───► P09–P11
Y02 declared intent ──► S07 correlation
Y08 + S09 fixture labels ──► U08 evaluation ──► P12 release rehearsal
```

Arrows indicate handoffs. Early consumers take the minimum fixture slice, such as Y03 scanner errors for P03 and S01 scope for P04. They need not wait for the entire producer range. U06 consumes proposal fixtures before P11 wires the actual server. Each owner can start locally from [contract 1.0.0](pushkar/INTEGRATION_GUIDE.md) and C1–C4. Freeze the first reviewed examples together, then compare each producer against the same consumer expectations. Changes require a written proposal, affected-owner review, synchronized updates to all four copies and compatibility evidence.

**Runtime ownership** — Pushkar supplies typed state, deadlines, cancellation, claims, audit order and checkpoints. Yash produces repository context and application findings. Soham uses declarations only as context for separately authorized target evidence. Pushkar routes confirmed items to existing coder, independent reviewer and tester, and owns final verdicts and delivery. Sukant owns UI, report structure and metrics. Pushkar implements the authorized backend projection and validates it against Sukant’s expected exports. No personal package becomes a second production entry point.

## Integration sequence and gates

| Roadmap | Coordinated work and acceptance |
|---|---|
| 00–03 | Reproduce baseline and lifespan, enforce actor-bound access, isolate execution and repair scanner/verification errors. Exercise A1–A8, A10, A12–A13, A16–A17. Require negative cases before remote effects. |
| 04–06 | Introduce versioned dual readers, redaction, protected artifacts, additive migration rehearsals, bound approval, durable worker claims and sequenced SSE with replay. Exercise A9, A11 and A14–A15. Test actual PostgreSQL, PgBouncer and Redis separately from SQLite and mocks. |
| 07–09 | Compare memory and PostgreSQL saver traces across cancellation and restart. Wrap Scanner, Coder, Reviewer and Tester first. Add Repository Analysis and expand Application Vulnerability Scanner. Require independent review plus complete per-finding proof. |
| 10–13 | Prove least privilege and local redaction before enrollment. Add outbound HTTPS broker, Deployment Inspection and Infrastructure Analysis. Verify an explicitly selected authorized target runs even on zero code findings. Test disconnect, revocation, evidence loops and budget exhaustion. |
| 14–15 | Validate repository config, dependencies and code in isolation. Keep host proposals inert. Compare all four reports and history with persisted outcomes. Test identity switching, approval conflicts, inaccessible targets and keyboard-only navigation. Close A18. |
| 16–17 | Add event-driven 3D only after 2D parity or record deferral. Rerun migration, backend, agent, UI, types and production build gates. Evaluate nonempty labeled risky, benign, unsupported and negative-verification sets. Require zero false verifications, report denominators and rehearse rollback. |

## Same-branch protocol

All four developers use main. Check `git status -sb` and pull latest with `git pull --ff-only origin main` before work. Stop on a dirty shared path or divergence and coordinate with its owner. Take the team's single push slot, stage individual owned paths only, review `git diff --cached --name-only` and the staged diff, commit your own changes, then pull main again before pushing. If the remote advanced and fast-forward fails, preserve both histories and coordinate reconciliation. Never use blind `git add .`, force-push, overwrite another person's edits or commit .env, secrets, tokens, credentials, virtual environments or generated dependencies. Release the slot after confirming the push. No developer branches or personal branch merge step. Pushkar coordinates production wiring, review and tests.

**Protected paths** — orchestr/, viewr/, future agent/, docs/, root configuration and dependencies, shared contracts, locks, migrations and production entry points require coordination. Never modify another teammate’s directory without permission. For each integration record one writer, approved paths, contract version, reviewers, test evidence and rollback action. Team work stays on main. The application's separate conduit/* branch policy concerns delivery to user repositories.

## Blockers and team decisions

1. Pushkar and all consumers must ratify contract 1.0.0, choose the legacy client window and approve the proposed pause of auto-PR. Existing unbound approvals cannot establish current consent.
2. Pushkar must resolve the audited Python 3.10.6 versus documented 3.11+ baseline, compatible graph/saver pins, storage encryption, retention, direct saver connectivity and migration rollback.
3. Yash and Pushkar must agree on scanner versions, coverage thresholds, offline sources and required checks by finding type. Missing evidence blocks verification regardless of model output.
4. Soham needs a separately authorized owner, test target, scope, expiry and restricted inventory source before any pilot. Until then use fixtures only. Require read_only, no general shell, sudo, Docker group or raw socket, no broad scans or host remediation.
5. Sukant and both evidence producers must approve fixture labels, metrics and export compatibility. Missing denominators remain unavailable. The project PDF referenced in the updated plan was not present.

## Overall completion

For future release acceptance, every owner supplies a reproducible setup, task log, negative tests and sanitized fixture evidence. Pushkar verifies a code-only run and an explicitly authorized simulated dual-layer run through the existing orchestr/ and viewr/ paths in memory and queue modes. Require matching stored events, evidence, reports, cancellation and manual delivery outcomes without duplicate effects. Keep rollout blocked on failed controls, unverifiable results, broken upgrades or untested restoration. Independent unit tests alone cannot authorize deployment.

The present deliverable is the planning package. Application implementation and external operations remain pending separate approval.
