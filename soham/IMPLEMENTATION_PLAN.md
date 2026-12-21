# Soham’s implementation plan

## Reuse and integration gate

Check `agent/` again on current main before coding. It is protected and absent at the reviewed revision. If supplied later, inventory its registry, transport and collectors first. Extend only uncovered capabilities. Reuse `orchestr/app/security/sessions.py::current` and `csrf` for browser actions, the ownership pattern in `orchestr/app/api/runs.py::_get`, and `orchestr/app/main.py` for coordinated router registration. Keep machine authorization separate. Never copy the backend, repurpose repository test Docker privileges or create a second daemon. Test owner isolation alongside `orchestr/tests/test_v2.py` and verify no target calls on code-only runs.

All proposed task paths are conditional on a documented gap. If an existing implementation covers the task, test and reuse it. Record the exact integration diff scope in the log. Follow the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy). Independent tests and review precede Pushkar-coordinated production wiring. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works.

## Objective and scope

Own the standalone deployment agent, owner enrollment protocol, outbound HTTPS broker adapter, six-domain read-only evidence collection and infrastructure analysis. Supply scoped host advice to Pushkar. No host modification capability is authorized.

## Current implementation and reuse

orchestr/app/main.py currently registers auth, repos and runs. api/runs.py::_get demonstrates owner checks, security/sessions.py provides browser sessions and security/crypto.py protects queued GitHub tokens. These are backend integration references only. db/models.py and orchestr/migrations/versions/0001_runs.py contain runs only. docker-compose.yml is local data infrastructure. The Docker CLI in agents/tester.py serves repository testing only.

## Gaps and conflicts

There is no agent/ package, target registry, broker, enrollment, observation service or inventory provider. docs/CONDUIT_Documentation/INFRASTRUCTURE_INSPECTION.md describes design. Earlier helper, sudoers, probe and applied-proposal examples conflict with release one. Treat A6, A7, A11, A12 and A14 as reasons to reject implicit authorization and stale state.

## Proposed architecture

Separate a simulated outbound client and local immutable operation catalog from the owner-scoped control-plane broker. Only validated operation IDs with typed parameters cross the boundary. Target-side minimization precedes serialization. Backend analysis joins observations to Yash’s declared intent and sends bounded evidence requests back through Pushkar’s graph.

**Input and output** — Require AgentInput with explicit target_id, run, actor, current enrollment, policy revision, read_only scope, operation ID, nonce, expiry and deadline. Emit masked observations, capabilities, limitations and coverage. Infrastructure findings must cite observations. An unavailable domain remains unavailable even when another succeeded.

Use [contract 1.0.0 and setup](INTEGRATION_GUIDE.md). The independent package lives in `soham/inspection/` with sibling tests/ and fixtures/. The paths below are future files relative to soham/. Include the harness files listed in the guide with S01. No production files are independent edit targets.

**Dependencies** — Python 3.11+ candidate, Pydantic 2, HTTPX with fake transport, pytest, pytest-asyncio and a fake clock. Use synthetic Linux observations locally. A later Linux service, verified TLS endpoint and independently restricted container provider require separate coordination.

## Implementation phases and task gates

Tasks are ordered by local prerequisites. Roadmap numbers identify where their outputs are consumed. Use reviewed mock inputs for cross-team dependencies and repeat against real adapters before integration acceptance.

### S01 · Local policy model

**Roadmap** 04 and 10 · **Requires** Contract 1.0.0

**Proposed files** — `inspection/policy.py`, `fixtures/targets.json` and `tests/test_s01.py`.

Specify owner, target, scope revision, expiry, allowed fields and capabilities. Use synthetic identities and default-deny operation IDs for parity between broker and daemon.

**Test and completion gate** — A missing selection, unknown field or broader mode is rejected locally. Deliver record requirements for 0002.

### S02 · Bounded local executor

**Roadmap** 10 · **Requires** S01

**Proposed files** — `inspection/executor.py`, `inspection/redactor.py` and `tests/test_s02.py`.

Map approved IDs to fixed read-only calls with typed arguments and a minimal environment. Limit combined output to 64 KiB and elapsed time to the shorter of 15 seconds or remaining deadline. Limit child resources and scrub locally.

**Test and completion gate** — Record zero calls for denied arguments. Timeout and overflow stop collection and never transmit raw partial data.

### S03 · Inventory and topology

**Roadmap** 10 · **Requires** S02

**Proposed files** — `inspection/host.py`, `inspection/network.py`, `fixtures/linux.json` and `tests/test_s03.py`.

Extract approved OS metadata, interfaces, listener bindings, service identity and available firewall summaries from synthetic records. Separate unknown owner and absent evidence.

**Test and completion gate** — Loopback, private, wildcard and IPv6 records retain context. Restricted firewall access yields unavailable.

### S04 · Deployment context

**Roadmap** 10 · **Requires** S02

**Proposed files** — `inspection/proxy.py`, `inspection/dns.py`, `inspection/containers.py` and `tests/test_s04.py`.

Extract only approved proxy routes, TLS and rate policy, scoped DNS records and filtered deployment/container metadata. Keep secrets, unrestricted dumps and unapproved addresses out.

**Test and completion gate** — Unsafe config paths, missing provider, out-of-scope records and incomplete proxy includes yield gaps. No direct daemon client.

### S05 · Enrollment and heartbeat

**Roadmap** 11 · **Requires** S03–S04

**Proposed files** — `inspection/enrollment.py`, `inspection/client.py` and `tests/test_s05.py`.

Model owner confirmation, proof of installation, expiring one-use enrollment and a separately rotating credential. Use outbound authenticated HTTPS polling with certificate checks, no redirects and bounded reconnect backoff.

**Test and completion gate** — With fake time, consume a token once, rotate and revoke. Mark offline after configured 60-second heartbeat TTL and deny stale sessions.

### S06 · Broker and revocation

**Roadmap** 12 · **Requires** S05

**Proposed files** — `inspection/broker.py`, `inspection/leases.py` and `tests/test_s06.py`.

Bind operation claims to actor, run, target, scope, nonce and expiry. Recheck authorization at dispatch, execution and return. Deny redirects, metadata destinations and unauthorized DNS changes.

**Test and completion gate** — Concurrent polls claim at most once. Revocation, disconnect and expired retries cannot restore authority or leak results.

### S07 · Six-domain correlation

**Roadmap** 13 · **Requires** S06 and RepoContext fixture

**Proposed files** — `inspection/analyzer.py`, `fixtures/intent.json` and `tests/test_s07.py`.

Correlate network/firewall, OS/services, reverse proxy, rate limiting, DNS and containers with declared intent. Promote observations only with evidence rules. Return specific gaps.

**Test and completion gate** — Benign and ambiguous fixtures remain observations or suspected. Confirmed items cite valid evidence and distinct confidence.

### S08 · Inspection graph port

**Roadmap** 12–13 · **Requires** S07

**Proposed files** — `inspection/adapter.py`, `inspection/followup.py` and `tests/test_s08.py`.

Expose inspector and infra_analyzer results. Deduplicate normalized requests and consume the shared remaining step/loop budget, initially 12 steps and three loops. Pushkar controls graph recursion.

**Test and completion gate** — C2 exercises zero code findings then disconnect. Duplicates, cancellation, deadline or exhausted budget stop with limitations.

### S09 · Inert host advice

**Roadmap** 14 and 17 · **Requires** S08

**Proposed files** — `inspection/proposals.py`, `fixtures/labels.json` and `tests/test_s09.py`.

Return proposed configuration, evidence, pre-checks, impact, risk, rollback and manual verification steps. Include independent positive and negative labels.

**Test and completion gate** — Missing rollback blocks export. No proposal can enter the operation registry. Export never implies applied or fixed_verified.

## Errors, security and blockers

No arbitrary shell, broad scanning, active HTTP probes, privilege escalation, sudo, Docker group, raw daemon socket, host writes or automatic remediation. GitHub identity grants no VPS access. Require verified enrollment plus explicit per-run target selection. Reject every mode except read_only. Without safe access return a gap.

Return typed redacted errors with request IDs. Do not retry a denial, invent evidence or hide a coverage gap. Check deadlines and cancellation around external work. Keep failed fixtures and decisions in the log without raw source or credentials.

## Integration and definition of done

Hand Pushkar the target and operation record requirements before roadmap 04. Package the local prototype only after 10 passes. In 11 add owner-scoped /api/targets management with separate agent credentials. In 12 add optional target_id and connect outbound polling. In 13 register analysis feedback. At 14 pass inert proposals for independent review. Revoke credentials and stop dispatch on rollback. No live installation belongs to independent work.

Complete the [test matrix](TESTING_AND_ACCEPTANCE.md), attach reproducible results for every task and document any missing environment. Require a reviewed mapping from the independent package into the existing application, including dependencies, rollback and negative tests. Mark independent readiness and production integration separately. Only the latter requires Pushkar’s end-to-end acceptance.

Sources include [the audit](../IMPLEMENTATION_AUDIT.md), [roadmap](../IMPLEMENTATION_ROADMAP.md) and [updated plan §6](../CONDUIT_Updated_Implementation_Plan.md). Local paths and contract choices are proposed team decisions.
