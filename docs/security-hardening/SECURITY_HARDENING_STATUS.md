# CONDUIT V1 security hardening
22 December 2026 • Working baseline `6b2311a` on main • **Release on hold**

The original application and seven-stage model remain in place. The first milestone covers A4 and A5 plus the release controls needed to keep untrusted jobs and automated publication paused. [Audit register](IMPLEMENTATION_AUDIT_2026_12_22_FOLLOWUP.md) · [Tests](TEST_RESULTS.md) · [Remaining gates](RELEASE_READINESS_CHECKLIST.md)

## First milestone

- **A4** — Removed host runners and online install fallback. The process launcher builds a limited environment with an ephemeral home and only accepts a narrowly scoped GitHub header for explicit clone and push calls. Python syntax checks compile bytes without importing checkout code. JavaScript syntax checks for Node suites run in the container.
- **A5** — Check the reviewed diff and unstaged candidate against the index. Reject staged content and unsupported entries. Rescan a tracked snapshot, recheck the snapshot before and after the suite and recheck the checkout at the end. The sandbox uses an offline, non-root container, read-only source and temporary writable memory. Missing suites and unavailable isolation cannot verify a run.
- **Admission** — The API and production clone path enforce the remote processing hold. A cached automation request cannot authorize delivery. The API still accepts the bundled fixture. Repository history is owner scoped. Discovery no longer passes arbitrary URLs to Git. No new schema or package installation is required.

## Next milestones in dependency order

1. Complete A8 across coder, restore and delivery, then A7 destination enforcement before enabling any remote source. Keep A4/A5 under review on every supported runner.
2. Add A11 outbound minimization, secret filtering, retention and error controls. Complete A6/A13 once owner and guest scopes can be reserved atomically across API instances.
3. Close A12 and A9/A14 with atomic OAuth consumption, authenticated staging and provider reconciliation. Preserve manual consent and never replay ambiguous effects.
4. Extend the shared graph, worker, stores and events for A10/A14/A15. Test separate processes, crash windows, recovery, cancellation and authorization loss.
5. Connect observed worker and sandbox capabilities to A16–A18. Reconcile UI state through session changes and reconnects.
6. Review the deployment foundation before a controlled read-only pilot. There is no tracked top-level `agent/` at this baseline. Use Soham's existing contracts. Evaluation requires independently labeled cases and documented denominators.

No step above authorizes production rollout, host modification or a live provider test.
