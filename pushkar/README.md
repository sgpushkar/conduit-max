# Pushkar · Agent orchestration and integration

Provides the bounded LangGraph workflow, coordination contracts, artifact-bound delivery, and recovery modules in `coordination/`.

## What exists

- `coordination/`: LangGraph builder (`builder.py`, `state.py`, `nodes.py`, `edges.py`), admission and workspace guards (`admission.py`, `workspace.py`), verification and retries (`verdict.py`, `retries.py`, `review_gate.py`, `repository_port.py`), evidence and projections (`evidence.py`, `projections.py`), artifact-bound delivery (`delivery.py`), claims and events (`claims.py`, `events.py`, `checkpoints.py`), target/report/proposal ports (`target_port.py`, `routing.py`, `proposal_gate.py`, `report_port.py`), and rehearsal/demo (`rehearsal.py`, `demo.py`, `contracts.py`).
- `orchestr/app/services/team.py` integrates `coordination/builder.py` (`compile_steps`), `coordination/delivery.py` (`ProposalContent`, `bundle_digest`), and `coordination/evidence.py` (`Scope`).
- `orchestr/app/services/reports.py` uses `coordination/projections.py` (`Snapshot`, `read_history`).
- `fixtures/` and `tests/` (`test_legacy.py`, `test_p01.py` through `test_p12.py`).
- Database migration proposals [0002_PROPOSAL.md](0002_PROPOSAL.md) and [0003_PROPOSAL.md](0003_PROPOSAL.md) (not yet implemented in `orchestr/migrations/versions/`).

## Documents

- [Integration guide](INTEGRATION_GUIDE.md)
- [Cutover rehearsal and recovery](recovery.md)
- [0002 proposal](0002_PROPOSAL.md)
- [0003 proposal](0003_PROPOSAL.md)
