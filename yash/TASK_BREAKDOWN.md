# Yash · Work queue

**Before every task**, record the current implementation, reuse decision and exact intended integration point. Treat proposed files as conditional on a real gap. Apply the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) before changing behavior.

All items are planned. Follow the linked task gates in [the full plan](IMPLEMENTATION_PLAN.md). Cross-team fixture dependencies permit local development but require a real compatibility test before release.

| Task | Roadmap | Deliverable | Depends on | Evidence for handoff |
|---|---|---|---|---|
| Y01 | 02 | Snapshot reader · snapshot.py, fixtures/tree.json | Contract 1.0.0 | A fixture with outside links and oversized files returns a bounded inventory and explicit gaps. |
| Y02 | 08 | Repository context · inventory.py, routes.py | Y01 | Compare expected Python, Node, Go, Rust and Maven paths. Dynamic routes stay unknown. No module loads. |
| Y03 | 03 and 08 | Semgrep result validation · semgrep_adapter.py, fixtures/semgrep.json | Y01 | Replay missing executable, complete zero, partial, malformed, timeout and non-success output. Only complete zero is empty success. |
| Y04 | 08 | Advisory evidence · dependencies.py, fixtures/advisories.json | Y02 | Two versions of one dependency remain separate. Missing tool reports unavailable and uncertain ranges never become confirmed. |
| Y05 | 08 | Secret and config evidence · secrets_adapter.py, config_checks.py | Y02 | Fake secrets disappear from every returned field. Benign examples and unknown directives remain qualified. |
| Y06 | 08 | Aggregate findings · normalize.py, coverage.py | Y03–Y05 | Permute adapter ordering and repeat scans. IDs remain stable and distinct rules survive. Optional gaps remain visible. |
| Y07 | 08–09 | Graph and rescan port · adapter.py, rescan.py | Y06 | Replay C1 and C3 plus changed rules. Missing rescan cannot clear an original finding. Pushkar can inject both calls without external tools. |
| Y08 | 14 and 17 | Evaluation handoff · fixtures/labels.json, handoff.md | Y07 | Cross-check labels with Pushkar. Each published finding has a resolvable evidence reference and each gap a reason. |

## Handoff order

Give Pushkar the scanner and rescan port with stable location fields. Give Soham sanitized declared ports, routes and config references through RepoContext. Give Sukant coverage examples and separate severity and confidence. No module reads another developer’s live workspace.

Record blocked dependencies and the exact scenario used in [the log](IMPLEMENTATION_LOG.md). Do not mark an adapter integrated on fixture-only evidence.
