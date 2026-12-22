# Soham · Deployment and infrastructure inspection

Provides the read-only deployment inspection policy, redaction, collection, broker, analysis, and host proposal modules in `inspection/`.

## What exists

- `inspection/`: Policy and operation registry (`policy.py`), bounded executor and secret redactor (`executor.py`, `redactor.py`), collectors (`host.py`, `network.py`, `proxy.py`, `dns.py`, `containers.py`), enrollment and outbound client (`enrollment.py`, `client.py`), broker and leases (`broker.py`, `leases.py`), six-domain analyzer and follow-up (`analyzer.py`, `followup.py`, `adapter.py`), inert host proposals (`proposals.py`), and CLI demo (`demo.py`).
- `orchestr/app/services/team.py` integrates `inspection/analyzer.py::analyze_infrastructure`, `inspection/proposals.py::build_proposal_from_finding`, `inspection/host.py::Observation`, `inspection/policy.py`, and `inspection/redactor.py::redact_text` against operator-provisioned `CONDUIT_TARGET_RECORDS`.
- `orchestr/app/api/agent.py` provides a local single-process enrollment/heartbeat/poll preview (disabled in production and queue mode). No live VPS transport is active.
- `fixtures/`, `tests/` (`test_s01.py` through `test_s09.py`), and `requirements-dev.txt`.

## Documents

- [Integration guide](INTEGRATION_GUIDE.md)
