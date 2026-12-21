# Pushkar · Work queue

**Before every task**, record the current implementation, reuse decision and exact intended integration point. Treat proposed files as conditional on a real gap. Apply the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) before changing behavior.

P01–P11 are locally tested and awaiting review. P03 uses synthetic scanner outcomes pending Y03 compatibility testing. P04 and P06 have migration proposals [0002](0002_PROPOSAL.md) and [0003](0003_PROPOSAL.md) with no live schema changes. P05 uses simulated delivery. P06 uses a local journal and fake broker. P07 uses an injected LangGraph pipeline. P08 recovery is tested with memory checkpoints. P11 uses synthetic host advice and report inputs. P10 uses a simulated S08 broker. P09 uses synthetic Y07 inputs. P12 remains planned. Follow the linked task gates in [the full plan](IMPLEMENTATION_PLAN.md). Cross-team fixture dependencies permit local development but require a real compatibility test before release.

| Task | Roadmap | Deliverable | Depends on | Evidence for handoff |
|---|---|---|---|---|
| P01 | 00 | Baseline and ownership · contracts.py, fixtures/legacy.json | None | Round-trip C1–C4 and reject unknown major versions. Publish reviewed identifiers to all three owners. |
| P02 | 01–02 | Admission and execution boundary · admission.py, workspace.py | P01 | Fake revoked sessions, untrusted paths, absent Docker and eviction. Deny each unsafe operation before effect. |
| P03 | 03 | Repair the decision baseline · verdict.py, retries.py | P02 and Y03 scanner cases | Reverse failure, unavailable rescan, zero tests and stale evidence all block a green verdict. Rejection terminates. |
| P04 | 04 | Version and redact state · evidence.py, projections.py | P03 | Quarantine invalid snapshots. Canary bytes never appear in serialized state, events, logs or mock prompts. |
| P05 | 05 | Manual delivery barrier · delivery.py | P04 | Reject stale credentials and changed payloads. Prove one simulated conduit/* delivery and preserve local and discard choices. |
| P06 | 06 | Durable job and event flow · claims.py, events.py | P05 | Two fake workers cannot claim concurrently. Gaps replay once and cancellation survives stale saves. |
| P07 | 07 | Four-node parity · state.py, nodes.py, edges.py, builder.py | P06 | Compare corrected legacy and graph traces for empty, failed, recovered, rejected and awaiting-approval runs. |
| P08 | 07 | Checkpoint recovery · checkpoints.py | P07 | Restart at each node and approval. Reject mismatched thread owners and unsupported checkpoint versions. |
| P09 | 08–09 | Repository adapter and independent gates · repository_port.py, review_gate.py | P08 and Y07 | Mock model approval cannot override failed deterministic checks. Optional omissions do not poison unrelated findings. |
| P10 | 10–13 | Target branch and bounded feedback · target_port.py, routing.py | P09 and S08 | C1 and C2 diverge correctly. Revoke during a request and verify late evidence cannot authorize another action. |
| P11 | 14–15 | Proposal and reporting integration · proposal_gate.py, report_port.py | P10, S09 and U06 | Host-only runs create no commit. Mixed results show partial verification, never a delivered host change. |
| P12 | 16–17 | Cutover rehearsal · rehearsal.py, recovery.md | P11 and U08 | All module manifests and negative cases have evidence. Block rollout on any false verification, duplicated effect or unreadable history. |

## Handoff order

Take Yash’s coverage and rescan adapter, Soham’s broker and analysis ports, and Sukant’s event/report projections. Exercise each with synthetic envelopes before importing production services. Keep an adapter per module and a single state-transition authority.

Record blocked dependencies and the exact scenario used in [the log](IMPLEMENTATION_LOG.md). Do not mark an adapter integrated on fixture-only evidence.
