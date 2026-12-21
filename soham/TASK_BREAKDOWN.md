# Soham · Work queue

**Before every task**, record the current implementation, reuse decision and exact intended integration point. Treat proposed files as conditional on a real gap. Apply the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) before changing behavior.

All items are planned. Follow the linked task gates in [the full plan](IMPLEMENTATION_PLAN.md). Cross-team fixture dependencies permit local development but require a real compatibility test before release.

| Task | Roadmap | Deliverable | Depends on | Evidence for handoff |
|---|---|---|---|---|
| S01 | 04 and 10 | Local policy model · policy.py, fixtures/targets.json | Contract 1.0.0 | A missing selection, unknown field or broader mode is rejected locally. Deliver record requirements for 0002. |
| S02 | 10 | Bounded local executor · executor.py, redactor.py | S01 | Record zero calls for denied arguments. Timeout and overflow stop collection and never transmit raw partial data. |
| S03 | 10 | Inventory and topology · host.py, network.py, fixtures/linux.json | S02 | Loopback, private, wildcard and IPv6 records retain context. Restricted firewall access yields unavailable. |
| S04 | 10 | Deployment context · proxy.py, dns.py, containers.py | S02 | Unsafe config paths, missing provider, out-of-scope records and incomplete proxy includes yield gaps. No direct daemon client. |
| S05 | 11 | Enrollment and heartbeat · enrollment.py, client.py | S03–S04 | With fake time, consume a token once, rotate and revoke. Mark offline after configured 60-second heartbeat TTL and deny stale sessions. |
| S06 | 12 | Broker and revocation · broker.py, leases.py | S05 | Concurrent polls claim at most once. Revocation, disconnect and expired retries cannot restore authority or leak results. |
| S07 | 13 | Six-domain correlation · analyzer.py, fixtures/intent.json | S06 and RepoContext fixture | Benign and ambiguous fixtures remain observations or suspected. Confirmed items cite valid evidence and distinct confidence. |
| S08 | 12–13 | Inspection graph port · adapter.py, followup.py | S07 | C2 exercises zero code findings then disconnect. Duplicates, cancellation, deadline or exhausted budget stop with limitations. |
| S09 | 14 and 17 | Inert host advice · proposals.py, fixtures/labels.json | S08 | Missing rollback blocks export. No proposal can enter the operation registry. Export never implies applied or fixed_verified. |

## Handoff order

Receive repository declarations from Yash through the graph. Supply Pushkar an immutable registry, owner/target protocol and inspector and infra_analyzer adapters. Give Sukant sanitized enrollment, offline, scope-denial and proposal examples. Pushkar owns all production schema, route and worker wiring.

Record blocked dependencies and the exact scenario used in [the log](IMPLEMENTATION_LOG.md). Do not mark an adapter integrated on fixture-only evidence.
