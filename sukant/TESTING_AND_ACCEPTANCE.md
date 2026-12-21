# Sukant · Testing and acceptance

## Preservation regression gate

Extend `viewr/src/App.tsx` and `viewr/src/lib/api.ts` through props, callbacks and existing session, run and SSE helpers. Reuse `viewr/src/components/ScannerHero.tsx`, `PipelineBoard.tsx`, `RunHistoryPanel.tsx` and `RemediationWorkspace.tsx` for selection, progress, history and evidence. Map report projections to `orchestr/app/api/runs.py::report` through Pushkar. Do not scaffold a second app, API client, authentication flow or event transport. Preserve the interactions in `viewr/src/__tests__/components.test.tsx` and test new panels through the existing toolchain.

Run the existing behavior cases before integration and repeat them after wiring in an isolated environment. Attach the revision, commands, results and reviewer sign-off. Pushkar coordinates integration only after independent review and tests. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works. A missing test or unexplained behavior change blocks acceptance.

Use the [planned setup](INTEGRATION_GUIDE.md) from sukant/ after implementation approval. The independent suite command is `..\viewr\node_modules\.bin\vitest.cmd run --config vitest.config.ts`. Run the case for each [task](IMPLEMENTATION_PLAN.md) and add the following cross-cutting tests.

| Suite | Input and required assertion |
|---|---|
| Session | Log out with an active run and delayed fetch. Authenticate as a different user. No old token, selected attempt, history, approval or stream result survives. |
| Interaction | Keyboard-only enrollment, target selection, revoke, stale approval and export work at narrow widths. Test focus return, readable status text and reduced motion without WebGL. |
| Stream | Replay duplicate, missing and out-of-order events with a silent heartbeat. Poll and reconcile to the committed result. A cancel request stays pending until confirmed. |
| Evidence | Compare C3 across DOM, JSON and Markdown. Mixed outcomes remain partial. Empty benchmark data reads unavailable. A known false verification fails evaluation. |

## Evidence to retain

Capture contract version, fixture label, expected and actual outcome, command, dependency versions, exit status, date and sanitized failure details. Exercise C1–C4 at the module boundary. Mark irrelevant stages uninvoked and unavailable environments untested. No skipped or missing required check counts as a pass.

## Release handoff

Do not display credentials in URLs, logs, persistent storage, replay events or reports. Clear transient credentials and old identity data on session change. Never retry a denied approval as a guest. Block action on stale attempts, unknown schema, inactive target or missing proof.

Pushkar must rerun the relevant cases through the existing application in memory and separate-worker modes. Include owner isolation, cancellation, missing evidence and a code-only manual-delivery regression with simulated GitHub effects. Independently passing unit tests do not establish production safety. Link the integrated evidence separately from the local run.
