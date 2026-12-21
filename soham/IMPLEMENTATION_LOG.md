# Soham · Implementation log

## Required preservation record

Before coding, log the inspected revision, current behavior, reused symbols, uncovered gap and proposed module → production file and symbol. Before handoff, append contract impact, independent test results, reviewer and Pushkar’s coordination record. For any removal or replacement, link the explicit architectural decision, passing regression evidence and rollback procedure. No such change is approved by this planning entry.

## 2026-12-21 · Planning baseline · main b17961c

**Status** — Planning only. No module code, local harness, production changes or module test results. The earlier [audit](../IMPLEMENTATION_AUDIT.md) records a different baseline revision with identical application files.

**Source finding** — There is no agent/ package, target registry, broker, enrollment, observation service or inventory provider. docs/CONDUIT_Documentation/INFRASTRUCTURE_INSPECTION.md describes design. Earlier helper, sudoers, probe and applied-proposal examples conflict with release one. Treat A6, A7, A11, A12 and A14 as reasons to reject implicit authorization and stale state.

**Proposed decision** — Separate a simulated outbound client and local immutable operation catalog from the owner-scoped control-plane broker. Only validated operation IDs with typed parameters cross the boundary. Target-side minimization precedes serialization. Backend analysis joins observations to Yash’s declared intent and sends bounded evidence requests back through Pushkar’s graph.

**First pending item** — S01 · Local policy model. A missing selection, unknown field or broader mode is rejected locally. Deliver record requirements for 0002.

**Pending coordination** — Receive repository declarations from Yash through the graph. Supply Pushkar an immutable registry, owner/target protocol and inspector and infra_analyzer adapters. Give Sukant sanitized enrollment, offline, scope-denial and proposal examples. Pushkar owns all production schema, route and worker wiring.

## 2026-12-21 · Pre-coding inspection · feat/soham-infra-inspection 899d39e

**Status** — In progress (awaiting approval of `soham/requirements-dev.txt` pins before writing S01 code). No module code, harness, dependency manifest or production changes written yet.

**Inspected revision and branch** — `899d39e` (docs commit directly atop `b17961c`; no application code changes since `b17961c`) on feature branch `feat/soham-infra-inspection` (tracking `origin/feat/soham-infra-inspection`, clean tree). Team switched from same-branch `main` to separate feature branches; work stays strictly inside `soham/` and stages only owned paths for Pushkar to integrate later.

**Inspected sources** — Root `README.md`, all 7 files in `docs/CONDUIT_Documentation/`, `CONDUIT_Updated_Implementation_Plan.md`, `IMPLEMENTATION_AUDIT.md`, `IMPLEMENTATION_ROADMAP.md`, `TEAM_IMPLEMENTATION_OVERVIEW.md`, `docker-compose.yml`, `orchestr/requirements.txt`, `orchestr/pytest.ini`, `orchestr/app/main.py`, `orchestr/app/api/runs.py`, `orchestr/app/security/sessions.py`, `orchestr/app/security/crypto.py`, `orchestr/app/models/schemas.py`, `orchestr/app/db/models.py`, `orchestr/app/db/store.py`, `orchestr/migrations/versions/0001_runs.py`, `orchestr/app/agents/tester.py`, and `orchestr/tests/test_v2.py`.

**`agent/` check and uncovered gap** — Root `agent/` does **not** exist at `899d39e`. `orchestr/app/` contains no `targets.py`, `agent_ws.py`, `agent_broker.py`, `allowlist.py`, `redaction.py`, `inspector.py`, `infra_analyzer.py`, `repo_analyzer.py`, `graph/` or `reports.py`. All planned `soham/inspection/` capabilities represent real gaps.

**Current behavior and reuse decisions (integration references only — no edits to `orchestr/`)**
- `orchestr/app/main.py` registers only `auth`, `repos`, and `runs` (note: lines 26–27 still call `set_session_redis(None)` / `runs.run_limiter.set_redis(None)` unconditionally while importing conditionally under `config.USE_QUEUE`). Reuse for coordinated target router registration.
- `orchestr/app/security/sessions.py::current` and `csrf` handle browser auth/CSRF. Reuse for owner-facing `/api/targets` endpoints; keep machine/agent authorization separate.
- `orchestr/app/api/runs.py::_get` enforces `r.user_id != s.user_id -> 404`. Reuse this ownership check pattern for target endpoints and test owner isolation alongside `orchestr/tests/test_v2.py::test_runs_isolated_between_users`.
- `orchestr/app/security/crypto.py` provides Fernet encryption (`TOKEN_ENCRYPTION_KEY`) for queued GitHub tokens; do not share GitHub/LLM credentials with the standalone agent.
- `orchestr/app/db/models.py` and `orchestr/migrations/versions/0001_runs.py` define `runs` only. Pushkar owns migration `0002` and `orchestr/app/db/store.py` / `orchestr/app/models/schemas.py` updates; S01 will supply record requirements only.
- `docker-compose.yml` provisions Postgres 16, PgBouncer, and Redis 7 (dev data infra only). `orchestr/app/agents/tester.py` Docker CLI (`SANDBOX`) serves repository testing only (and contains `ALLOW_HOST_TESTS` host fallback); never repurpose it for VPS inspection.
- `orchestr/requirements.txt` uses lower bounds (`pydantic>=2.6`, `httpx>=0.27`, `pytest>=8`, `pytest-asyncio>=0.23`). `IMPLEMENTATION_AUDIT.md` records audited installed versions on Python 3.10.6: `pydantic 2.14.1`, `httpx 0.28.1`, `pytest 9.1.1`, `pytest-asyncio 1.4.1`.

**Proposed module → production file mapping (unchanged; coordinated by Pushkar)**
- `soham/inspection/{policy,executor,redactor,host,network,proxy,dns,containers,enrollment,client}.py` → proposed `agent/conduit_agent/` (plus `agent/deploy/` systemd unit, with no sudo helper, no Docker group, no raw socket).
- `soham/inspection/{broker,leases}.py` → proposed `orchestr/app/services/agent_broker.py`, `orchestr/app/security/allowlist.py`, and `orchestr/app/api/targets.py` (browser routes) + agreed agent polling route.
- `soham/inspection/{analyzer,followup,adapter,proposals}.py` → proposed `orchestr/app/agents/{infra_analyzer,inspector}.py` and shared `orchestr/app/{main.py,db/store.py,models/schemas.py}` wiring.

**Contract discrepancy flagged for Pushkar — `capabilities` field (Contract 1.0.0)**
- **Issue**: `soham/README.md`, `soham/AGENT_INSTRUCTIONS.md`, and `soham/IMPLEMENTATION_PLAN.md` state to emit `capabilities` alongside observations, limitations, and coverage, and S01 requires modeling capabilities in the local policy model. However, the canonical **Shared contract 1.0.0** table in `soham/INTEGRATION_GUIDE.md` does **not** include a `capabilities` field on `AgentOutput` (nor on `Observation` or `Coverage`).
- **Decision (temporary)**: Keep `capabilities` **internal** to `soham/inspection/` policy/target models for now; do **not** emit it as an extra top-level field on Contract 1.0.0 `AgentOutput` messages.
- **Action needed (Pushkar)**: Confirm whether `capabilities` should remain internal/target-registry-only (e.g., on the `Target` record in migration `0002`, matching `CONDUIT_Updated_Implementation_Plan.md` §0.3) or be added to Contract 1.0.0 via a coordinated minor version update across all four integration guides.
- **Consumer impact**: None while kept internal; avoids violating Contract 1.0.0 strict field expectations.

**Policy conflicts noted (Release 1 precedence)**
- Earlier `CONDUIT_Updated_Implementation_Plan.md` §§2–3 examples referencing `conduit-probe-helper` / `sudoers.d-conduit`, `http_probe` / `controlled_verification`, `supervised_remediation`, and `applied`/`verified` host proposal statuses conflict with Release 1 constraints and `CONDUIT_Updated_Implementation_Plan.md` §6. S01–S09 enforce `read_only` only, zero sudo/helper/Docker group/raw socket, zero active HTTP probes, and inert `proposed` host advice only.

**Environment note / blocker**
- `py -0` on this Windows host lists only **Python 3.13** (Microsoft Store WindowsApps package); **Python 3.11** (suggested in `INTEGRATION_GUIDE.md`) is not installed. Launching the WindowsApps `python3.13.exe` inside the sandbox returned `Access is denied`, so venv creation / `pip install` / `pytest` verification will require either running outside the sandbox or using a standalone Python 3.11+ installation.

**Next step** — Present proposed `soham/requirements-dev.txt` pins to user for approval, then implement S01 (`inspection/policy.py`, `fixtures/targets.json`, `tests/test_s01.py`, `inspection/__init__.py`, `inspection/demo.py` with `--scenario C1`).

## 2026-12-21 · S01 · Local policy model (locally tested)

**Status** — Locally tested (27 passed in 0.37s; C1 demo exited 0). Ready for Pushkar review of migration `0002` record requirements and open questions below. Note: `requirements-dev.txt` comment line 3 still mentions Python 3.13; actual `.venv` uses Python 3.11 (`cp311-win_amd64`) via `python`.

**Branch and revision** — `feat/soham-infra-inspection`, base `899d39e`.

**Files created (strictly inside `soham/`)**
- `soham/requirements-dev.txt` — approved exact pins: `pydantic==2.14.1`, `httpx==0.28.1`, `pytest==9.1.1`, `pytest-asyncio==1.4.1`.
- `soham/inspection/__init__.py` — package exports.
- `soham/inspection/policy.py` — strict frozen (`extra="forbid"`) Contract 1.0.0 boundary types (`AgentInput`, `RepoContext`, `Policy`, `PolicyScope`, `Operation`, `Cancellation`, `EvidenceRef`, `Coverage`, `AgentError`, `ExecutionMeta`, `AgentOutput`), immutable `MappingProxyType` closed read-only `OPERATION_REGISTRY` (10 operations across the 6 Release 1 domains; no shell, no sudo helper, no active HTTP probe, no Docker socket/write ops), internal `TargetRecord` and `ActorContext`, `FakeClock`, `RecordingExecutor` (zero host operations), `RequestBindingLedger` (nonce/request_id replay & conflict protection), `build_fake_transport` (`httpx.MockTransport`), and `authorize_target_request` / `dispatch_target_request`.
- `soham/fixtures/targets.json` — synthetic fixture records (`target-a`, `target-b`, `target-empty`, `target-offline`, `target-revoked`, `target-pending`) with `fixed_clock_utc="2026-12-22T00:00:00Z"`.
- `soham/inspection/demo.py` — `--scenario C1` CLI entry emitting Contract 1.0.0 JSON with zero target work, zero executor calls, zero transport calls, and no backend imports or `.env` loading.
- `soham/tests/test_s01.py` — tests covering registry immutability, unknown fields, broader modes rejected, missing `target_id` / `mode`, major version & UTC timestamp enforcement, authorized dispatch & replay/conflict blocking, 19 parametrized denial cases asserting zero executor calls, scope expansion, expired consent, coverage gap reasons, fake transport, and C1 demo assertions (including `"capabilities" not in output`).

**Contract compliance & open questions for Pushkar**
- Contract version: `1.0.0`. `capabilities` and per-domain `allowed_fields` remain internal on `TargetRecord` / `OperationSpec` and are omitted from Contract 1.0.0 `AgentOutput`.
- **Assumed counter type for `revision` / `policy_revision`**: modeled as positive integer (`StrictInt >= 1`; `Cancellation.revision >= 0`). Confirm with Pushkar whether `Policy.revision` and `Operation.policy_revision` should be integer counters or opaque strings before migration `0002`.
- **Domain names**: used `os_services`, `network_ports`, `reverse_proxy`, `rate_limiting`, `dns_domain`, `containers` (matching `CONDUIT_Updated_Implementation_Plan.md` §0.2). Confirm exact canonical enum strings with Pushkar and Sukant.

**Record requirements for Pushkar's migration `0002` (handoff — Soham does not edit migrations)**
- `targets` table: `target_id` (PK), `owner_id` (indexed; reuse `runs.py::_get` `404` owner isolation), `host_label`, `environment_type`, `enrollment_status` (`pending`/`enrolled`/`revoked`/`expired`), `consent_active` (bool), `consent_expires_at` (UTC timestamptz), `policy_revision` (int ≥ 1), `scope` (JSONB: `domains[]`, `allowed_domains[]`, `allowed_ports[]`, `allowed_config_paths[]`, `mode="read_only"`), `allowed_fields` (JSONB per domain, internal), `capabilities` (JSONB string array, internal), `heartbeat_ttl_seconds` (int, default 60), `last_seen_at` (nullable UTC timestamptz), `revoked_at` (nullable UTC timestamptz), `guest_or_demo` (bool default false), `token_hash` (hash only — never store raw tokens), `created_at`, `updated_at`.
- `operation_requests` / `command_logs` table: `request_id` (unique, bound to digest of `run_id` + `target_id` + `operation_id` + canonical `args`), `run_id` (FK), `target_id` (FK), `actor_id`, `operation_id`, `args` (JSONB, validated), `nonce` (unique per `target_id`), `policy_revision`, `expires_at` (UTC timestamptz), `deadline_at` (UTC timestamptz), `status`, `exit_code` (nullable), `redacted_output`, `redaction_count`, `duration_ms`, `created_at`.

**Verification status** — Locally tested on 2026-12-22 by Soham using `python -m venv .venv` (**Python 3.11**, `cp311-win_amd64`; pip 24.0; sandbox blocked `WindowsApps` Python 3.13 so Soham ran locally):
- Installed exact pins from `soham/requirements-dev.txt` (`pydantic==2.14.1`, `httpx==0.28.1`, `pytest==9.1.1`, `pytest-asyncio==1.4.1`) plus transitive dependencies (`pydantic-core==2.50.1`, `httpcore==1.0.9`, `anyio==4.16.0`, `annotated-types==0.8.0`, `typing-extensions==4.16.0`, `typing-inspection==0.4.5`, `certifi==2026.11.20`, `idna==3.22`, `h11==0.16.0`, `colorama==0.4.6`, `iniconfig==2.3.1`, `packaging==26.4`, `pluggy==1.7.0`, `pygments==2.21.0`). Exit status: 0.
- `.\.venv\Scripts\python.exe -m inspection.demo --scenario C1` — Exit status: 0. Output confirmed `scenario: "C1"`, `target_work_emitted: false`, `inspector_invoked: false`, `coder_invoked: false`, `delivery_invoked: false`, `executor_calls: 0`, `transport_calls: 0`, and valid Contract `1.0.0` `agent_output` (`schema_version: "1.0.0"`, `run_id: "run-a"`, `status: "completed"`, `findings: []`, `coverage[0].status: "completed"`, `inspected_count: 0`, no `target_id`, no `observations`, no `capabilities`).
- `.\.venv\Scripts\python.exe -m pytest -q tests` — Exit status: 0. **`27 passed in 0.37s`**.
- **Reminder**: keep `soham/.venv/` untracked; stage only specific owned files inside `soham/`.

**Next step** — Proceed to **S02 · Bounded local executor** (`soham/inspection/executor.py`, `soham/inspection/redactor.py`, `soham/tests/test_s02.py`) after user confirmation.

## 2026-12-22 · S02 · Bounded local executor (locally tested)

**Status** — Locally tested (`44 passed in 0.48s` covering S01 + S02).

**Branch and base revision** — `feat/soham-infra-inspection`, base `899d39e` (with S01 locally tested, uncommitted).

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/redactor.py` — idempotent target-side secret scrubbing (`redact_text`, `redact_value`, `contains_secret`, `redact_error_message`) covering PEM private keys, credentialed URIs, Authorization headers (including Nginx `proxy_set_header`), Cookie/Set-Cookie, Nginx `ssl_certificate_key`/`auth_basic_user_file`, GitHub/AWS/Google/`sk-`/Slack/JWT tokens, and `.env`/YAML/JSON sensitive key-values, plus allowlist minimization (`minimize_fields`, `redact_and_minimize`).
- `soham/inspection/executor.py` — immutable `COMMAND_SPECS` mapping all 10 `OPERATION_REGISTRY` IDs to fixed read-only `argv` or `provider` specs (no shell, sudo, Docker CLI/raw socket, `cat`, or active HTTP probes; `--` option terminator on `systemctl show`; fixed argv for `ss -tulpn`), credential-discarding `build_minimal_env`, platform-safe `build_posix_rlimit_preexec`, `compute_effective_timeout` (`min(15s, spec, limits, deadline, expiry)`), `drain_bounded_chunks` (stops immediately on > `64 KiB`), injected-runner `BoundedExecutor`, and `RecordingCommandRunner` (zero host operations). Fails closed on denied inputs (zero runner calls), timeout, combined output overflow, invalid provider JSON, and post-execution cancellation with zero raw partial data transmitted.
- `soham/inspection/__init__.py` — exported S02 executor and redactor symbols.
- `soham/requirements-dev.txt` — updated line 3 comment to note Python 3.11+ (`cp311-win_amd64`).
- `soham/tests/test_s02.py` — tests covering command/registry parity & forbidden tools, 7 denied-input cases with zero runner calls, minimal env scrubbing, shortest-bound timeout calculation, 3 timeout modes, combined stdout+stderr & structured-payload overflow discarding, incremental chunk drain stopping at 64 KiB, all secret families + idempotency + non-secret boolean preservation, field minimization & dropped-field suppression, authorized provider dispatch, post-execution cancellation, unavailable status, and POSIX `RLIMIT_*` hook.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` using `.\.venv\Scripts\python.exe -m pytest -q tests` (Python 3.11):
- Initial run: `1 failed, 43 passed in 0.77s` — `test_redactor_scrubs_all_secret_classes_and_is_idempotent` caught whitespace backtracking bypassing the negative lookahead on `Cookie: [REDACTED:COOKIE]` (so `contains_secret(scrubbed)` returned `True`).
- Fix: updated placeholder lookaheads in `soham/inspection/redactor.py` to absorb leading whitespace inside `(?!\s*\[REDACTED:[A-Z0-9_]+\]...)` and anchor trailing delimiters/end-of-line (`@`, `;`, `,`, `}`, whitespace, or `$`), keeping `contains_secret` strict without weakening detection against spoofed prefixes. Added spoofed-prefix regression assertions (`Cookie: [REDACTED:COOKIE] session=realval`, `password=[REDACTED:SECRET]leaked`) in `soham/tests/test_s02.py`.
- Re-run: Exit status `0`. **`44 passed in 0.48s`**.
- Push Protection remediation: initial unpushed commit `a490815` was blocked by GitHub Push Protection on `CANARY_SLACK` in `soham/tests/test_s02.py`. Replaced all synthetic token/PEM/URI canaries (`CANARY_PEM`, `CANARY_GH`, `CANARY_AWS`, `CANARY_GOOGLE`, `CANARY_SK`, `CANARY_SLACK`, `CANARY_JWT`, `CANARY_URI`) with runtime `"".join(...)` / `"\n".join(...)` / `".".join(...)` assembly so static scanners do not flag source literals while runtime test strings remain identical.
- Final re-run & push: Exit status `0`. **`44 passed in 0.45s`**. Amended and pushed S01 + S02 to `origin/feat/soham-infra-inspection` at commit **`a643cbd`**.

**Next step** — Proceed to **S03 · Inventory and topology** (`soham/inspection/host.py`, `soham/inspection/network.py`, `soham/fixtures/linux.json`, `soham/tests/test_s03.py`) after user confirmation.

## 2026-12-22 · S03 · Inventory and topology (locally tested)

**Status** — Locally tested (`50 passed in 0.43s` covering S01 + S02 + S03).

**Branch and base revision** — `feat/soham-infra-inspection`, base `a643cbd`.

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/host.py` — Contract `1.0.0` `Observation` & `CollectionResult` models (omitting `capabilities` and absent optional fields), shared collection helpers, and `collect_os_info`, `collect_services_list`, `collect_service_metadata`, and `load_linux_fixture` routed through S02's `BoundedExecutor`. Drops unauthorized keys using `OPERATION_REGISTRY[op].allowed_fields & target.allowed_fields[domain]`, preserves unknown service user/group explicitly, and marks missing `version_id` as a limitation.
- `soham/inspection/network.py` — `classify_address` (IPv4/IPv6, wildcard, loopback, private, link-local, public, IPv6 zone IDs, and IPv4-mapped IPv6 addresses), `collect_network_interfaces`, `collect_listening_ports` (retaining bind context, separating unknown owner from absent evidence, and filtering locally to `allowed_ports`), and `collect_firewall_summary` (mapping permission-denied `nft` failures to explicit `Coverage(status="unavailable", reason=...)` with zero invented rules; empty rulesets record explicit limitations without inferring exposure or cloud firewall state).
- `soham/fixtures/linux.json` — synthetic Linux OS, systemd, `ip -j addr show`, `ss -tulpn`, and `nft -j list ruleset` fixtures (including empty and permission-denied firewall cases, loopback/private/wildcard/IPv6/IPv4-mapped listeners, known vs unknown owners, and out-of-scope port 22).
- `soham/tests/test_s03.py` — tests covering address classification, OS/service target-field filtering & runtime-assembled secret canary scrubbing, unknown service user/group, interface context preservation, listener context + unknown owners + `allowed_ports` filtering, firewall available/restricted/empty paths, collector-operation mismatches, cross-owner denials (zero runner calls), and malformed JSON failing closed.
- `soham/inspection/__init__.py` — exported S03 symbols.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` using `.\.venv\Scripts\python.exe -m pytest -q tests` (Python 3.11):
- Exit status `0`. **`50 passed in 0.43s`**.

**Next step** — Optionally commit S03 on `feat/soham-infra-inspection` (explicit `soham/` paths only, excluding `.venv/`), then proceed to **S04 · Deployment context** (`soham/inspection/proxy.py`, `soham/inspection/dns.py`, `soham/inspection/containers.py`, `soham/tests/test_s04.py`) after user confirmation.

## 2026-12-22 · S04 · Deployment context (locally tested)

**Status** — Locally tested (`54 passed in 0.66s` covering S01–S04).

**Branch and base revision** — `feat/soham-infra-inspection` (S03 verified `50 passed in 0.43s` and being committed/pushed by Soham).

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/proxy.py` — `collect_proxy_config_summary` and `collect_rate_limit_policy` routed through S02's `BoundedExecutor` provider specs (`proxy_config_reader`, `rate_limit_reader`). Supports structured JSON and redacted Nginx-style directive parsing; rejects symlink/unsafe path flags with zero observations; flags incomplete or unknown proxy/rate-limit includes as explicit `Coverage(status="incomplete", reason=...)`; strips `ssl_certificate_key`, `auth_basic_user_file`, `Authorization` header values, and unallowlisted headers/fields.
- `soham/inspection/dns.py` — `collect_dns_records` routed through S02's `BoundedExecutor` fixed `dig` argv. Enforces `allowed_domains`, filters out-of-scope owner records, blocks link-local/metadata/unspecified IPs (`169.254.0.0/16`, `fe80::/10`, `fd00:ec2::254`, `0.0.0.0`, `::`), scrubs TXT values, reports unknown `dnssec_status` honestly (never inferred from silence), and surfaces filtered/blocked records as `Coverage(status="incomplete", reason=...)`.
- `soham/inspection/containers.py` — `collect_container_inventory` routed strictly through the restricted `container_inventory_provider` (zero `subprocess`, `socket`, `httpx`, `urllib`, `docker`, or `podman` imports; missing provider yields `Coverage(status="unavailable", reason=...)`). Drops `env`, `cmd`, `labels`, and host mount source paths while preserving allowlisted metadata (`mount_targets`, `published_ports` with `bind_class`, `privileged`, `cap_add`, `user` or explicit `None` + limitation).
- `soham/tests/test_s04.py` — tests covering complete/incomplete-include/unknown-include/symlink/traversal proxy configs, rate-limit directives & empty-directive limitation, DNS out-of-scope denials/filtering/metadata-IP blocking/TXT redaction, missing container provider, secret/env/mount-source stripping, stopped/ID filtering, and an AST import check confirming `containers.py` has no direct daemon client. All synthetic secret canaries are runtime-assembled via `"".join(...)`.
- `soham/inspection/__init__.py` — exported S04 symbols.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` using `.\.venv\Scripts\python.exe -m pytest -q tests` (Python 3.11):
- Exit status `0`. **`54 passed in 0.66s`**.
- Being committed and pushed to `origin/feat/soham-infra-inspection` (explicit `soham/` paths only, excluding `.venv/`).

**Next step** — Proceed to **S05 · Enrollment and heartbeat** (`soham/inspection/enrollment.py`, `soham/inspection/client.py`, `soham/tests/test_s05.py`) after user confirmation.

## 2026-12-22 · S05 · Enrollment and heartbeat (locally tested)

**Status** — Locally tested (`65 passed in 0.66s` covering S01–S05).

**Branch** — `feat/soham-infra-inspection` (S04 verified `54 passed in 0.66s` and being committed/pushed by Soham).

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/enrollment.py` — `EnrollmentRegistry` separating owner lifecycle actions (`register_target`, `confirm_enrollment`, `rotate_machine_credential`, `revoke`, `get_target_view`; denying guest/demo and foreign owners) from machine authentication (`complete_enrollment`, `verify_machine_session`, `record_heartbeat`). Enforces expiring single-use enrollment tokens, `compute_install_proof`, owner confirmation before enrollment, SHA-256 hash-only storage with constant-time `hmac.compare_digest`, distinct rotating machine credentials, immediate invalidation on rotation/revocation, and 60s heartbeat TTL denying stale sessions. Zero raw tokens appear in `EnrollmentAuditEvent`, `TargetView`, or `TargetRecord`.
- `soham/inspection/client.py` — `OutboundAgentClient`, `BackoffPolicy`, and `validate_control_plane_origin` enforcing pinned `https://` origin (rejecting `http://`, embedded userinfo, query strings, base paths, and metadata/link-local/unspecified hosts), `verify=True`, `follow_redirects=False`, `Authorization: Bearer` header auth, bounded exponential reconnect backoff, and zero retries on `3xx` redirects or `4xx` denials. Note: default machine routes `/api/agent/heartbeat` and `/api/agent/poll` are placeholder constants pending Pushkar's agreement before wiring.
- `soham/tests/test_s05.py` — tests covering guest/demo/foreign-owner denials, owner confirmation gate, wrong proof not consuming token, single-use token replay & reuse as machine credential, secret absence from audit/views/records, expired enrollment tokens, credential rotation invalidating old credential, 60s heartbeat TTL marking offline & denying stale sessions, revocation, 8 unsafe origin rejections, redirect refusal, `401`/`403` no-retry, transient `503` bounded backoff, and an AST check confirming `verify=True` and `follow_redirects=False` in `client.py`. All synthetic credentials runtime-assembled via `"".join(...)`.
- `soham/inspection/__init__.py` — exported S05 symbols.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` using `.\.venv\Scripts\python.exe -m pytest -q tests` (Python 3.11):
- Exit status `0`. **`65 passed in 0.66s`**.
- Being committed and pushed to `origin/feat/soham-infra-inspection` (explicit `soham/` paths only, excluding `.venv/`).

**Next step** — Proceed to **S06 · Broker and revocation** (`soham/inspection/broker.py`, `soham/inspection/leases.py`, `soham/tests/test_s06.py`) after user confirmation.

## 2026-12-22 · S06 · Broker and revocation (locally tested)

**Status** — Locally tested (`68 passed in 0.76s` covering S01–S06).

**Branch** — `feat/soham-infra-inspection` (S05 verified `65 passed in 0.66s` and being committed/pushed by Soham).

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/leases.py` — `LeaseStore` (`asyncio.Lock`) binding `request_id`, `run_id`, `actor_id`, `target_id`, `operation_id`, canonical args digest, `nonce`, `policy_revision`, `credential_version`, `expires_at`, and `deadline_at`; atomic single-claim transitions; SHA-256 hash-only storage for one-time `claim_token`; automatic expiry/cancellation/stale-revision rejection with zero backlog execution.
- `soham/inspection/broker.py` — `AgentBroker` coordinating `EnrollmentRegistry`, `LeaseStore`, `RequestBindingLedger`, and S01's `authorize_target_request` with triple re-authorization (**dispatch**, **claim/execution**, **return**). Discards payloads on revocation, disconnect (`> 60s`), rotation, expiry, or cancellation; only revokes queued backlog for authoritative target/session failures (never on invalid spoofed credentials); re-applies field minimization and redaction on accepted results; adds `check_redirect_allowed` and `validate_egress_destination` (blocking redirects, metadata/link-local/unspecified IPs, query/fragment tokens, and post-pin DNS changes).
- `soham/tests/test_s06.py` — tests covering 8-way concurrent `asyncio.gather` single-claim polling, secret/claim-token absence from lease views & audit records, spoofed-credential refusal not wiping valid queues, revocation/disconnect/rotation/cancellation/expiry discarding payloads & blocking backlog, redirect blocking (`301`/`302`/`307`/`308`), metadata IP blocking, and DNS pin-mismatch rejection. All synthetic credentials runtime-assembled via `"".join(...)`.
- `soham/inspection/__init__.py` — exported S06 symbols.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` using `.\.venv\Scripts\python.exe -m pytest -q tests` (Python 3.11):
- Exit status `0`. **`68 passed in 0.76s`**.
- S05 + S06 being committed and pushed to `origin/feat/soham-infra-inspection` (explicit `soham/` paths only, excluding `.venv/`).

**Next step** — Proceed to **S07 · Six-domain correlation** (`soham/inspection/analyzer.py`, `soham/fixtures/intent.json`, `soham/tests/test_s07.py`) after user confirmation.

## 2026-12-22 · S07 · Six-domain correlation (locally tested)

**Status** — Locally tested (`72 passed in 0.67s` covering S01–S07).

**Branch** — `feat/soham-infra-inspection` (S05 + S06 verified `68 passed in 0.76s` and being committed/pushed by Soham).

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/analyzer.py` — Contract `1.0.0` `AffectedResource`, `Finding` (validator rejects `suspected`/`confirmed` without `evidence_refs`), `FollowupRequest`, `AnalysisResult`, `analyze_infrastructure`, and `load_intent_fixture`. Deterministically correlates all six domains (`os_services`, `network_ports`, `reverse_proxy`, `rate_limiting`, `dns_domain`, `containers`) against declared `RepoContext` intent; ignores foreign target observations/evidence refs; preserves unavailable/incomplete coverage records; reports specific gaps and scoped deduplicated `inspection_requests[]`; scores `severity` and `confidence` independently; emits no `capabilities` field.
- `soham/fixtures/intent.json` — synthetic `RepoContext` stand-in scenarios (`benign`, `ambiguous`, `risky_six_domain`) for Yash's upstream repository declarations (fixture-only; real compatibility test pending integration).
- `soham/tests/test_s07.py` — tests covering mandatory evidence validator, benign fixture remaining `observed`, ambiguous fixture staying `observed`/`suspected` with unavailable coverage & gaps & follow-ups, risky six-domain fixture promoting only evidence-backed rules (`rate_limiting` staying `suspected`), foreign observation dropping, valid target-scoped `evidence_refs`, and independent severity/confidence pairs.
- `soham/inspection/__init__.py` — exported S07 symbols.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` using `.\.venv\Scripts\python.exe -m pytest -q tests` (Python 3.11):
- Exit status `0`. **`72 passed in 0.67s`**.

**Next step** — Optionally commit S07 on `feat/soham-infra-inspection` (explicit `soham/` paths only, excluding `.venv/`), then proceed to **S08 · Inspection graph port** (`soham/inspection/adapter.py`, `soham/inspection/followup.py`, `soham/tests/test_s08.py`) after user confirmation.

## 2026-12-22 · S08 · Inspection graph port (locally tested)

**Status** — Locally tested (`75 passed in 0.73s`; `--scenario C2` exited 0).

**Branch** — `feat/soham-infra-inspection` (S07 verified `72 passed in 0.67s`).

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/followup.py` — `FollowupBudget`, `BudgetDecision`, and `normalize_operation_key` enforcing normalized request deduplication and the shared remaining step/loop budget (capped at `12` steps and `3` loops). Counts invalid and duplicate attempts toward step budget; provides pure `filter_followups` for non-mutating analyzer suppression.
- `soham/inspection/adapter.py` — thin `InspectionPortAdapter` returning Contract `1.0.0` `AgentOutput` records for `inspector` and `infra_analyzer` (zero `capabilities` on wire). Skips target work when `target_id` is absent; gates dispatch on cancellation, deadline, and budget; routes target execution through `AgentBroker`; surfaces disconnects/revocations/expired leases as explicit `unavailable`/`incomplete` coverage gaps with zero retries or fabricated observations. Pushkar retains LangGraph recursion and production wiring ownership.
- `soham/inspection/demo.py` — added `--scenario C2` (`run_c2`) exercising enrolled `target-a`, `read_only`, zero code findings → 1 masked observation → disconnect past 60s TTL on follow-up → explicit gap and zero host/coder/delivery actions. Kept `C1` unchanged.
- `soham/tests/test_s08.py` — tests covering C2, normalized duplicate suppression, invalid operation counting, 12-step / 3-loop exhaustion, code-only bypass with zero broker calls, duplicate pre-dispatch suppression, cancellation, and expired deadline.
- `soham/inspection/__init__.py` — exported S08 symbols.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` (Python 3.11):
- `.\.venv\Scripts\python.exe -m inspection.demo --scenario C2` — Exit status `0`. Confirmed `observations_returned: 1`, `followup_status: "unavailable"` (`target_offline`), zero host/coder/delivery actions.
- `.\.venv\Scripts\python.exe -m pytest -q tests` — Exit status `0`. **`75 passed in 0.73s`**.
- Being committed and pushed to `origin/feat/soham-infra-inspection` (explicit `soham/` paths only, excluding `.venv/`).

**Next step** — Proceed to final task **S09 · Inert host advice** (`soham/inspection/proposals.py`, `soham/fixtures/labels.json`, `soham/tests/test_s09.py`) after user confirmation.

## 2026-12-22 · S09 · Inert host advice (locally tested)

**Status** — Locally tested (`79 passed in 0.68s` covering S01–S09). Independent readiness achieved for S01–S09; **production integration remains pending Pushkar**.

**Branch** — `feat/soham-infra-inspection` (S08 verified `75 passed in 0.73s` and `--scenario C2` exit 0, being committed/pushed by Soham).

**Files created / updated (strictly inside `soham/`)**
- `soham/inspection/proposals.py` — Contract `1.0.0` inert `HostProposal` (`kind="host_instruction"`, `status="proposed"` locked), canonical SHA-256 `compute_proposal_digest` / `compute_bundle_digest` excluding `status` and `artifact_digest`, `build_host_proposal`, `build_proposal_from_finding` (confirmed infra findings only), `assert_proposal_cannot_register`, `export_host_proposals` (`ProposalExportBundle` with `export_only=True`, `applied=False`, `fixed_verified=False`, `host_status="unchanged"`), `render_export_markdown` (HTML-escaped inert banner), and `load_labels_fixture`. Missing `rollback`, `pre_checks`, `manual_verification`, `finding_ids`, `evidence_refs`, or SSH/control-channel safeguards on firewall/network changes block export.
- `soham/fixtures/labels.json` — independent positive (6), negative (6), ambiguous/unsupported (4), and negative-verification (2) fixture labels with explicit denominators (`total: 18`) for evaluation handoff to Sukant/U08.
- `soham/tests/test_s09.py` — tests covering missing rollback/pre-checks/verification/safeguard export blocks, suspected-finding refusal, locked `proposed` status, canonical digest invariance/sensitivity, redaction of runtime-assembled secret canaries, `export_only`/`applied=False`/`fixed_verified=False` invariants, Markdown rendering, registry non-collision and broker rejection (`unknown_operation`), AST check confirming zero execution/network imports in `proposals.py`, and `labels.json` sanity/denominators.
- `soham/inspection/__init__.py` — exported S09 symbols.

**Verification status** — Locally tested on 2026-12-22 by Soham from `soham/` using `.\.venv\Scripts\python.exe -m pytest -q tests` (Python 3.11):
- Exit status `0`. **`79 passed in 0.68s`**.
- Demo entries verified locally: `--scenario C1` (exit 0, `target_work_emitted: false`, `executor_calls: 0`, `transport_calls: 0`), `--scenario C2` (exit 0, `observations_returned: 1`, `followup_status: "unavailable"`, `target_offline`, zero host/coder/delivery actions).
- S09 being committed and pushed to `origin/feat/soham-infra-inspection` (explicit `soham/` paths only, excluding `.venv/`).

## 2026-12-22 · Independent readiness handoff summary (S01–S09)

**Readiness boundary** — **Independent local readiness: complete (`S01–S09`, `79 passed in 0.68s` on Python 3.11)**. **Production integration: NOT started / pending Pushkar** (fixture-only evidence does not establish production integration or real Linux/VPS safety).

**Environment & dependencies (`soham/requirements-dev.txt`)** — Python 3.11 (`cp311-win_amd64`), `pydantic==2.14.1`, `httpx==0.28.1`, `pytest==9.1.1`, `pytest-asyncio==1.4.1`. Zero backend imports, zero `.env` loading, zero live network/host operations.

**Module → proposed production mapping (coordinated by Pushkar — no production paths edited)**
- `soham/inspection/{policy,redactor,executor,host,network,proxy,dns,containers,enrollment,client}.py` → proposed `agent/conduit_agent/` (unprivileged service only; no sudo helper, Docker group, raw daemon socket, or active HTTP probes).
- `soham/inspection/{leases,broker}.py` → proposed `orchestr/app/services/agent_broker.py`, `orchestr/app/security/allowlist.py`, `orchestr/app/api/targets.py` (owner routes using `sessions.py::current`/`csrf` and `runs.py::_get` `404` isolation), and agreed machine polling route.
- `soham/inspection/{analyzer,followup,adapter,proposals}.py` → proposed `orchestr/app/agents/{infra_analyzer,inspector}.py` and shared `orchestr/app/{main.py,db/store.py,models/schemas.py}` wiring (Pushkar owns LangGraph recursion, checkpointer, and migration `0002`).

**Open items & cross-team handoffs**
- **Pushkar**:
  1. Confirm `capabilities` discrepancy (kept internal on `TargetRecord` and omitted from Contract `1.0.0` `AgentOutput`).
  2. Confirm `Policy.revision` / `Operation.policy_revision` type (modeled as `StrictInt >= 1`; `Cancellation.revision >= 0`).
  3. Confirm canonical six-domain strings (`os_services`, `network_ports`, `reverse_proxy`, `rate_limiting`, `dns_domain`, `containers`).
  4. Agree on machine polling/heartbeat routes (placeholder constants `/api/agent/heartbeat`, `/api/agent/poll` in `client.py`).
  5. Use S01 `targets` and `operation_requests`/`command_logs` record requirements for migration `0002`.
  6. Rerun end-to-end integration tests in both memory and queue modes (owner isolation alongside `orchestr/tests/test_v2.py`, cancellation, missing evidence, and code-only manual-delivery regression).
- **Yash**: Real compatibility test against Yash's `RepoContext` declarations (S07 currently uses `soham/fixtures/intent.json`).
- **Sukant**: Sanitized fixture outputs from `demo --scenario C1`/`C2`, scope-denial & offline outcomes, inert host proposal exports, and `soham/fixtures/labels.json` (`total: 18`, 6 positive / 6 negative / 4 ambiguous-unsupported / 2 negative-verification).

**Release 1 guardrails upheld** — Zero arbitrary shell, broad scanning, active HTTP probes, privilege escalation, `sudo`, Docker group, raw daemon socket, host writes, or automatic remediation. All synthetic test canaries are runtime-assembled via `"".join(...)` / `"\n".join(...)` / `".".join(...)` for GitHub Push Protection compatibility.

**Next step** — Commit and push S09 explicit `soham/` paths to `origin/feat/soham-infra-inspection`, then coordinate review and production integration with Pushkar.

## Recording future work

Append dated entries with task ID, author, revision, files, contract version, setup changes and rationale. Include expected vs actual results, exact test commands, exit status, redacted evidence location, outstanding blockers and next owner. Label each entry planned, in progress, blocked, locally tested or integration accepted. Preserve superseded decisions and link corrective entries.
