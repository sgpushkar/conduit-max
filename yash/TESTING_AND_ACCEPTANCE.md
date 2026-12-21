# Yash · Testing and acceptance

## Preservation regression gate

Use `orchestr/app/agents/scanner.py::_resolve_semgrep` and `parse_semgrep` through the existing scan boundary. Add validation for incomplete output around the parser. Extend `orchestr/app/models/schemas.py` Finding and ScanResult through compatible projections. Preserve `orchestr/app/agents/coder.py::extract_windowed_context` inputs and `orchestr/app/agents/tester.py::verify_rescan` comparisons. Do not duplicate the Semgrep runner, workspace cloning or test execution. Compare old and new file, line, severity and rule fields using `orchestr/tests/test_improvements.py`.

Run the existing behavior cases before integration and repeat them after wiring in an isolated environment. Attach the revision, commands, results and reviewer sign-off. Pushkar coordinates integration only after independent review and tests. Any removal or replacement requires an explicit documented architectural decision and passing regression tests demonstrating the replacement works. A missing test or unexplained behavior change blocks acceptance.

Use the [planned setup](INTEGRATION_GUIDE.md) from yash/ after implementation approval. The independent suite command is `.\.venv\Scripts\python.exe -m pytest -q`. Run the case for each [task](IMPLEMENTATION_PLAN.md) and add the following cross-cutting tests.

| Suite | Input and required assertion |
|---|---|
| Coverage | Replay completed results with both empty and populated arrays, parseable errors, unavailable executable, timeout, unsupported root and truncated JSON. Only the first empty complete result may state no findings in scope. |
| Inventory | Pair a Python service and Node package with duplicate filenames and a linked directory outside the fixture. Expect stable relative paths and zero reads outside the snapshot. |
| Privacy | Embed synthetic credential markers in source and tool diagnostics. Assert masked evidence still identifies the correct line and serialized output contains no raw marker. |
| Rescan | Move a finding within a file, change rules, add a second package version and omit a required adapter. Preserve unmatched evidence and mark comparisons with changed coverage inconclusive. |

## Evidence to retain

Capture contract version, fixture label, expected and actual outcome, command, dependency versions, exit status, date and sanitized failure details. Exercise C1–C4 at the module boundary. Mark irrelevant stages uninvoked and unavailable environments untested. No skipped or missing required check counts as a pass.

## Release handoff

Stop a scan on snapshot mismatch, escaped paths, policy denial or expired authorization. Report unsupported roots, stale advisory data and truncation independently. Never install a repository's dependencies, import project modules, run build hooks, upload source or invoke a host test runner.

Pushkar must rerun the relevant cases through the existing application in memory and separate-worker modes. Include owner isolation, cancellation, missing evidence and a code-only manual-delivery regression with simulated GitHub effects. Independently passing unit tests do not establish production safety. Link the integrated evidence separately from the local run.
