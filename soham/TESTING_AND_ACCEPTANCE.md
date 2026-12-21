# Soham · Testing and acceptance

## Preservation regression gate

Check `agent/` again on current main before coding. It is protected and absent at the reviewed revision. If supplied later, inventory its registry, transport and collectors first. Extend only uncovered capabilities. Reuse `orchestr/app/security/sessions.py::current` and `csrf` for browser actions, the ownership pattern in `orchestr/app/api/runs.py::_get`, and `orchestr/app/main.py` for coordinated router registration. Keep machine authorization separate. Never copy the backend, repurpose repository test Docker privileges or create a second daemon. Test owner isolation alongside `orchestr/tests/test_v2.py` and verify no target calls on code-only runs.

Run the existing behavior cases before integration and repeat them after wiring in an isolated environment. Attach the revision, commands, results and reviewer sign-off. Pushkar coordinates integration only after independent review and tests. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works. A missing test or unexplained behavior change blocks acceptance.

Use the [planned setup](INTEGRATION_GUIDE.md) from soham/ after implementation approval. The independent suite command is `.\.venv\Scripts\python.exe -m pytest -q`. Run the case for each [task](IMPLEMENTATION_PLAN.md) and add the following cross-cutting tests.

| Suite | Input and required assertion |
|---|---|
| Authorization | Use two owners and two simulated targets. Deny swapped IDs, missing selection, guest access, stale policy, replay and post-revocation results. Assert zero executor calls after denial. |
| Boundaries | Inject unknown operation, unsafe path, excessive output, resource timeout and fake credential fields. Assert fixed registry denial or incomplete coverage and no secret bytes in outbound messages. |
| Topology | Compare an intended internal listener, an uncertain firewall view and a confirmed configuration mismatch. Do not infer public exposure, cloud routing or a missing policy from silence. |
| Recovery | Drop the connection during a lease, rotate credentials and reconnect after expiry. No backlog executes. Host proposal export cannot dispatch a command. |

## Evidence to retain

Capture contract version, fixture label, expected and actual outcome, command, dependency versions, exit status, date and sanitized failure details. Exercise C1–C4 at the module boundary. Mark irrelevant stages uninvoked and unavailable environments untested. No skipped or missing required check counts as a pass.

## Release handoff

No arbitrary shell, broad scanning, active HTTP probes, privilege escalation, sudo, Docker group, raw daemon socket, host writes or automatic remediation. GitHub identity grants no VPS access. Require verified enrollment plus explicit per-run target selection. Reject every mode except read_only. Without safe access return a gap.

Pushkar must rerun the relevant cases through the existing application in memory and separate-worker modes. Include owner isolation, cancellation, missing evidence and a code-only manual-delivery regression with simulated GitHub effects. Independently passing unit tests do not establish production safety. Link the integrated evidence separately from the local run.
