# CONDUIT: plan to make all seven agents work (23 Dec 2026)

Goal: on a real repository you trust, every agent does real work, "verified" means something, and the app behaves as the two PDFs describe.

"Run" below means I reproduced it. "Code" means I read it in the source but did not reproduce it. Paths are under `orchestr/`.

## Status (23 Dec 2026)

Done: phase 1 (items 1 to 6), phase 2 (items 7 to 10), items 11, 12 and 15, and item 19 through the demo sandbox (see README).

Different from the plan:

- Item 1: a reply with an invented placeholder is rejected. A dropped one is allowed, because removing a hardcoded secret is a valid fix.
- Item 5: works in the demo sandbox only, not when the backend runs directly on the host.
- Item 6: exact for pytest. For npm, if tests already failed before the patch, the check is reported as unavailable.
- Item 11: container checks are not collected, because they need the Docker socket.

Not done: items 13, 14, 16, 17, 18 and 20.

## 1. What is wrong

### Runs fail or never verify

| ID | Problem | Effect | Evidence |
|----|---------|--------|----------|
| F1 | A model reply is thrown away if it has a line that mentions `password`, `token`, `secret` or `api_key`. The same lines are masked in the source sent to the model. | Fixes to login, auth and secret code mostly cannot work. | Run: `const password = req.body.password;` becomes `[REDACTED]`. `app/services/llm.py:25` |
| F2 | A repo with a `tests/` folder or `pyproject.toml` is tested with pytest, even if it is a Node project. | Wrong test runner. | Run. `app/agents/tester.py:18` |
| F3 | Dependencies are never installed and tests run with no network. | Most real projects' tests cannot run, so nothing is verified. | Code. `app/agents/tester.py` |
| F4 | Tests are not run before the patch. | A test that was already failing counts against the fix. | Code |
| F5 | Verified needs zero findings in the whole repo. | One unfixable finding, or more than 50, means no pull request at all. | Code. `tester.py:74`, `config.py:23` |
| F6 | If the first batch of five findings fails, or includes a sensitive file, the whole patch attempt fails. | One bad finding blocks the other fixable ones. | Code. `coder.py:192,300` |
| F7 | Any Semgrep parse error fails the whole scan. | One odd file stops the run. | Code. `scanner.py:59` |
| F8 | Files over 8,000 characters are sent with line numbers added to each line. | The model's search text may not match the file. | Code. `coder.py:98` |
| F9 | The reviewer sees only the first 1,500 characters of each changed file. Model replies are capped at 4,000 tokens. | Good fixes rejected, large fixes cut off. | Code. `reviewer.py:32`, `llm.py:73` |

### A run can be marked verified when it should not be

| ID | Problem | Evidence |
|----|---------|----------|
| V1 | The patch can silence a finding with a `nosemgrep` comment. Nothing checks for it. | Code: the scanner does not pass `--disable-nosem`, and nothing inspects the diff |
| V2 | With "generate regression test" on, the model may edit **any** existing test file, so it can weaken tests. | Code. `coder.py:185` |
| V3 | If the configured model fails, another Gemini model is used without saying so. | Code. `llm.py:64` |

### Agents from the PDFs that do not do their job

| ID | Problem |
|----|---------|
| A1 | Inspector only reads a file you write. Nothing collects from a server: the collectors in `inspection/` exist, but the only command runner replays recordings. |
| A2 | The adaptive loop is not connected. The analyzer asks for follow-up checks and `app/services/team.py` drops them. `inspection/followup.py` is unused. |
| A3 | Dependency and secret checks are not connected. They evaluate recorded input, so they also need something real to produce it. |
| A4 | "Correlate" only stores app and server findings side by side. |
| A5 | Infra agents cannot run on the bundled sample, so there is no quick demo of all seven. |

### Risks in the app itself

| ID | Problem | Evidence |
|----|---------|----------|
| S1 | Any GitHub account can sign in and scan when remote runs are on. | Code |
| S2 | Guest sessions are unlimited and expired ones stay in memory until looked up again. | Code. `app/api/auth.py:110`, `app/security/sessions.py` |
| S3 | Sign-in asks for the `repo` scope: full access to all of the user's repositories. | Code |
| S4 | Clone and Semgrep run on the host, not in a container. | Code |
| S5 | Without Postgres and Redis, a backend restart loses sessions and run history. | Code |

## 2. Plan

Order matters: phase 1 makes runs work, phase 2 makes the result trustworthy. Each item gets a failing test first.

### Phase 1: the code agents work on real repos

1. **F1** Mask secret *values*, not whole lines. Swap them for numbered placeholders before the call and put them back in the reply. Reject a reply that invents or drops one.
   Done when: a fix to a line containing `password` applies, and no secret value leaves the machine.
2. **F2** Pick the test runner from manifests (`package.json` first for Node), not from a folder name.
3. **F6, F7** Patch per file and keep the ones that succeed. Report skipped files and parse errors as limitations instead of failing.
4. **F8, F9** No line numbers in editable context. Show the reviewer the changed parts. Raise the reply limit.
5. **F3** Add a dependency step: a separate container with network, install scripts disabled, lockfile only. Tests still run with no network.
   Done when: a Node and a Python repo with dependencies run their tests.
6. **F4** Run tests before patching and compare. Only new failures count.

### Phase 2: "verified" is honest

7. **V1** Rescan with `--disable-nosem` and reject diffs that add suppression comments or ignore files.
8. **V2** Allow new test files only. Existing tests are read-only.
9. **F5** Add a "partially fixed" result: a draft pull request listing what was fixed and what remains. Never label it verified.
10. **V3** Record the model that answered and show it in the report.

### Phase 3: what the PDFs promise

11. **A1** A read-only collector you run on your server. It reuses the existing collectors with a real command runner and writes the observations file.
12. **A2** Connect the follow-up loop with its existing limits (12 steps, 3 loops). On a live collector it runs the next check. On a file it reports what is missing.
13. **A3** Secrets: a real detector (Semgrep secret rules or gitleaks). Dependencies: an OSV lookup from lockfiles. This sends package names and versions to OSV.
14. **A4** Link findings only on a stated match, such as the same port or service. No guessed links.
15. **A5** A clearly labelled sample server for the bundled fixture.

### Phase 4: before anyone else uses it

16. **S1** A list of allowed GitHub usernames.
17. **S2** Rate limit guest sign-in and clear expired sessions.
18. **S5** Run the home lab deployment with Postgres and Redis.
19. **S4** Run clone and Semgrep in a container.
20. **S3** Move to a GitHub App with per-repository access. Larger change; only needed for outside users.

## 3. How we check it

- A test per item, then the full backend and UI tests.
- Two or three of your own repos (one Node, one Python) scanned from start to finish. This is the real acceptance test.
- The collector run once on the home lab server.

## 4. Decisions for you

| Question | My recommendation |
|----------|-------------------|
| Allow partial pull requests (item 9)? | Yes, as drafts |
| Allow network while installing dependencies (item 5)? | Yes, for trusted repos only |
| How far for the hackathon? | Phases 1 and 2, then items 11, 12 and 15 |

## 5. Not covered

I did not review the frontend in detail, the Postgres/Redis worker path, or GitHub delivery against a real repo. This was a focused read, not a full security audit.
