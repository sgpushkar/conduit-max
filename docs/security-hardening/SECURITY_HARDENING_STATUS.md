# CONDUIT V1 security hardening
22 December 2026 • Working baseline `6b2311a` on main • **Release on hold**

The original application and seven-stage model remain in place. The first milestone covers A4 and A5 plus the release controls needed to keep untrusted jobs and automated publication paused. [Audit register](IMPLEMENTATION_AUDIT_2026_12_22_FOLLOWUP.md) · [Tests](TEST_RESULTS.md) · [Remaining gates](RELEASE_READINESS_CHECKLIST.md)

## First milestone

- **A4** — Removed host runners and online install fallback. The process launcher builds a limited environment with an ephemeral home and only accepts a narrowly scoped GitHub header for explicit clone and push calls. Python syntax checks compile bytes without importing checkout code. JavaScript syntax checks for Node suites run in the container.
- **A5** — Check the reviewed diff and unstaged candidate against the index. Reject staged content and unsupported entries. Rescan a tracked snapshot, recheck the snapshot before and after the suite and recheck the checkout at the end. The sandbox uses an offline, non-root container, read-only source and temporary writable memory. Missing suites and unavailable isolation cannot verify a run.
- **Admission** — The API and production clone path enforce the remote processing hold. A cached automation request cannot authorize delivery. The API still accepts the bundled fixture. Repository history is owner scoped. Discovery no longer passes arbitrary URLs to Git. No new schema or package installation is required.

## Solo implementation branch

The implementation branch `feat/conduit-v1-solo-hardening` starts at `43a8e8c`, which includes three local commits beyond the plan's `6b2311a` reference. Fast-forward pull found no newer upstream main. The only pre-existing working tree entry was the untracked historical audit. The initial six suites passed 959 tests without modification.

**A8** — `orchestr/app/services/patches.py` checks the clean index, exact paths, file type and links. Coder context and generation are limited to the batch's tracked findings plus existing test files when explicitly requested. Text diffs require matching old and new names and agreement with Git. Scratch files live outside the checkout. Checkpoint restoration and both candidate commit paths use literal, validated path lists. Unknown formats, renames, modes, creation, deletion, binary patches and untracked regression files fail closed. Preserve private worker-owned checkout directories. Concurrent filesystem substitution by another host principal is outside the fixture evidence.

**A7** — GitHub REST, OAuth exchange, clone and push check resolved addresses and disable redirects and inherited proxies. Git requires IPv4 and a build advertising `http.curloptResolve`. The remote hold stays active until operator egress controls and staging are independently tested.

**A11** — Reused coordination and inspection redactors for model traffic and SSE. The model client rejects non-HTTPS, userinfo, query strings and fragments. Model replies that require filtering are withheld to preserve patch integrity. Custom model endpoints must use HTTPS without URL credentials. Synthetic tests cannot certify detection of arbitrary secrets or provider deletion.

**A6/A13** — Guests and demos may run the bundled fixture only, with one shared rate window and execution limit. Token-bearing accounts have individual limits. A queued row reserves capacity until awaiting approval or a terminal state. The active limit has a minimum of one. Start with positive rate limits and drain old guest runs before rollout because legacy rows lack the guest flag. Use the in-memory store only in a single process. PostgreSQL serializes admission transactions. Normal failed dispatch conditionally closes queued rows. A process crash still requires recovery work.

**A12** — A valid callback exchanges state for a short-lived anonymous marker bounded by the original session expiry. Memory uses a lock and Redis uses compare-and-set with preserved TTL. Completion requires the marker to remain active. Successful login rotates the session ID. Failed or denied exchanges require a fresh login. No live provider account was used.

**A9/A14 local delivery controls** — The remote intake path requires a canonical full name and numeric provider repository ID. New remote approval digests include the candidate commit and repository scope. Local bundle digests remain unchanged. Earlier runs without provider identity cannot publish. Start a new review if the workspace is missing and reconstruction changes the commit. After a push the branch and base must match. A PR response must contain exactly the expected open PR, repository IDs, refs, commits and canonical URL. On a 422 or server failure, one read can reconcile an exact result. An ambiguous effect remains claimed for operator review. The user limited GitHub tests to local fixtures. No staging operation was performed.

## Worker recovery branch

The API now reads committed snapshots for distributed SSE. Polling compares redacted snapshot IDs and rechecks access before yielding. A reconnect sees current state with its transition history. Intermediate snapshots can coalesce. This is not an ordered archive of every intermediate payload.

The worker can resume controlled fixtures after a scan, successful patch, approved review or passing test report has been saved. It validates the checkout, exact diff, owner, base, attempt history, deadline and saved evidence. The next transition consumes the checkpoint before new work begins. A stale reservation can be reclaimed by a replacement ARQ worker. The generation field fences stale writes. Drain old workers before rollout. Mixed versions can bypass fencing.

The graph stores the stage and attempt number. The run record holds the evidence. When the run record commits ahead of LangGraph, the worker can advance exactly one matching node after revalidating its output. A patch increments its attempt on entry, so its input and output attempt values differ by one. A retry never receives a new attempt budget. A recovered candidate still needs manual approval.

## Next milestones in dependency order

1. Validate A7 on the deployed network before enabling any remote source. Keep A4/A5 under review on every supported runner.
2. Validate A11 retention, logging and provider policy in staging. Validate A6/A13 sizing and recovery after unexpected process loss.
3. Exercise A12 and A9/A14 in authenticated staging with provider reconciliation. Preserve manual consent and never replay ambiguous effects.
4. Validate API restarts, real HTTP disconnects, slow network clients, target revocation and provider reconciliation. Local fixtures passed commit recovery and cancellation immediately before approval with live and replacement workers. The queue-mode stream iterator passed session revocation and reconnect checks. Ambiguous results stay blocked.
5. Validate fleet-level health, individual sandbox images and browser reconnection under concurrent identity changes.
6. Review the deployment foundation before a controlled read-only pilot. There is no tracked top-level `agent/` at this baseline. Use Soham's existing contracts. Evaluation requires independently labeled cases and documented denominators.

No step above authorizes production rollout, host modification or a live provider test.


The application graph now accepts the existing LangGraph PostgreSQL saver with synchronous durability. Production workers require explicit checkpoint configuration. An interrupted fixture with a validated, persisted scan can continue from the scan boundary. Inconsistent graph and run state stops recovery. Recovery of arbitrary intermediate stages, provider operations and deployed TLS verification remains outstanding.


## Agent and evaluation follow-up

A disabled-by-default local agent channel reuses the existing owner registry and outbound client. It has no host execution or inspection dispatch. See the deployment model for restrictions. The evaluation dashboard now measures remediation decisions, verification attempts, workflow completion and recovery only from explicit boolean observations. Null and missing observations remain unavailable. Existing dashboard datasets are synthetic. The separate adapter replay uses pre-existing Y08 labels.
