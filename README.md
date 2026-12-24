# CONDUIT
**Find the Flaw. Prove the Fix.**

See [team integration and test results](docs/security-hardening/INTEGRATION_STATUS.md) for the workspace install, API changes and remaining release gates.

**V1 security hold.** Real GitHub repositories are on a security hold by default: only the bundled fixture runs. Setting `CONDUIT_ALLOW_REMOTE_RUNS=1` in `orchestr/.env` lets signed-in GitHub users scan real repositories and open PRs after manual approval. Do this only for repositories you trust. Automated publication stays paused. [Hardening status](docs/security-hardening/SECURITY_HARDENING_STATUS.md) · [Release checklist](docs/security-hardening/RELEASE_READINESS_CHECKLIST.md)

## Using the security console

Start the API and Vite from the same checkout. Open the [local workspace](http://localhost:5173). Use `npm run dev -- --strictPort` in `viewr/` to catch a second server holding that port.

- **Run workspace** opens the repository form. The fixture cannot select deployment targets. Signed-in owners can view their recordings through **Server details**. Provisioning and revocation remain operator-managed.
- Select a run to see the seven-stage pipeline (`repo_analyzer`, `scanner`, `inspector`, `infra_analyzer`, `coder`, `reviewer`, `tester`) at work in 3D. Each agent has a station with a screen showing what the run recorded: the findings, the patch, the review and the checks. The camera follows the agent that is working. Zoom with the buttons, Ctrl + scroll or a pinch. It builds on Sukant's scene adapter. Without WebGL, or with reduced motion on, the same work is shown as a list. A second tab shows the stages side by side. Both use run snapshots.
- After a run finishes or reaches approval, open **Evidence**, **Inspection**, **Verification** or **View security reports**. Inspection displays recorded evidence summaries. Host proposals are manual only. The existing diff and test tabs remain below these controls.
- The approval panel binds a decision to the current attempt, base commit and artifact. A rejected approval requires a fresh decision. The local and discard actions do not publish.
- **Evaluation dashboard** shows sample labeled benchmark datasets from `viewr/src/fixtures/outcomes.json`. These scores do not measure your current repository.

## Problem
Scanners produce findings, not fixes, and AI-generated fixes are often accepted without anyone checking them. CONDUIT runs a vulnerable repository through a seven-stage pipeline (`repo_analyzer`, `scanner`, `inspector`, `infra_analyzer`, `coder`, `reviewer`, `tester`) and only marks a patch verified when an independent review and isolated tests both back it up.

## Architecture
```
Clone -> Inventory -> Scan -> Optional recorded inspection -> Patch -> Review -> Test -> Approval
```
The Scanner must finish before the Coder starts, because the Coder needs the findings. Review and testing are separate stages over the same diff.

| Stage | Responsibility |
|---|---|
| `repo_analyzer` | Inventories tracked repository files without executing project code. |
| `scanner` | Clones the repo, runs Semgrep, returns structured findings. Lists source files Semgrep skipped, so a partial scan is never shown as clean. Reports `unavailable` if Semgrep is missing. |
| `inspector` / `infra_analyzer` | Optional stage that evaluates operator-provisioned target recordings (`CONDUIT_TARGET_RECORDS`); skipped for code-only runs. |
| `coder` | Asks the configured LLM for a minimal unified diff and checks it with `git apply --check`. |
| `reviewer` | Separate LLM call with findings + diff only. Can reject. |
| `tester` | Applies the diff and runs pytest or `npm test` in a Docker container with no network. If Docker or the sandbox image is unavailable, nothing is executed and the check is `unavailable`. The output must show that at least one test passed; a successful exit alone is not enough. |

The bounded LangGraph workflow requires an approved review, patch integrity, a clean security rescan and a passing supported test suite for verification. Skipped, failed or unavailable checks prevent verification.

## Implemented (v2)
- GitHub OAuth, server-side: state check (single use), PKCE S256, token kept in server memory only, HTTP-only SameSite=Lax session cookie (Secure when `ENV=production`), CSRF header on every state-changing call, sign-out, session expiry
- Repo picker (search, branch select), access verified against GitHub before a run starts (paused during V1 hold); runs are visible only to their owner
- States: `queued, cloning, scanning, patching, reviewing, testing, awaiting_approval, completed, rejected, failed, cancelled`
- Bounded correction loop (`MAX_ATTEMPTS`, default 6): reviewer `changes_requested` or failing tests feed back to the Coder
- Attack replay (Python; SQL injection, command injection, path traversal): the model writes an attack before any fix exists, it must break the original code in the sandbox, and the same attack must then fail on the patch while normal use still works. Otherwise the fix goes back to the Coder. An attack that never worked is dropped and shown as unavailable, and the other checks still apply
- Reviewer verdicts: `approved | changes_requested | rejected`
- Manual approval binds the current attempt, base SHA and reviewed artifact digest. Remote delivery checks the branch and candidate before pushing.
- Automated publication remains paused even for existing jobs. The API rejects new automatic delivery requests.
- The fixture uses a local repository and no GitHub credentials. Existing eligible runs retain manual approval.
- Frontend: landing page, login page, repo and branch selection, live monitor, findings, diff, review, tests, approval panel, PR result
- Account-scoped report tabs, JSON export and optional selection of authorized target recordings

## GitHub setup and permissions
Create an OAuth App, callback `http://localhost:8000/auth/github/callback`, and put the id/secret in `orchestr/.env`. Scopes requested: `repo` (clone private repos, push a branch, open PRs) and `read:user`. `repo` is broader than ideal; a GitHub App with per-repo contents + pull-requests write is the better production choice and is not implemented.

## Postgres + Redis + queue mode (v3)
Optional. Set both `DATABASE_URL` and `REDIS_URL` in `orchestr/.env` and runs persist in Postgres 16 (via PgBouncer, transaction mode) while the pipeline runs in an `arq` worker on Redis 7. Leave them unset and runs stay in memory, or set `RUNS_DIR` to a folder to save the runs of signed-in GitHub users there. The sandbox does this, so runs survive a restart or rebuild.

Host ports in `docker-compose.yml` are configurable with `POSTGRES_PORT` (default `5432`), `PGBOUNCER_PORT` (default `6432`) and `REDIS_PORT` (default `6379`).

Linux / macOS:
```bash
# conduit/ : copy .env.example to .env, set POSTGRES_PASSWORD and REDIS_PASSWORD
cp .env.example .env
docker compose up -d
# conduit/orchestr/ : fill DATABASE_URL, MIGRATION_DATABASE_URL, REDIS_URL, TOKEN_ENCRYPTION_KEY in .env
alembic upgrade head
uvicorn app.main:app --port 8000      # API (.env is auto-loaded)
arq app.worker.WorkerSettings         # worker, second terminal
```

Windows (PowerShell):
```powershell
# conduit/ : copy .env.example to .env, set POSTGRES_PASSWORD and REDIS_PASSWORD
Copy-Item .env.example .env
docker compose up -d
# conduit/orchestr/ : fill DATABASE_URL, MIGRATION_DATABASE_URL, REDIS_URL, TOKEN_ENCRYPTION_KEY in .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
.\.venv\Scripts\python.exe -m arq app.worker.WorkerSettings
```

GitHub tokens are Fernet-encrypted before they enter a Redis job. Cancel works through a Redis flag checked at each stage boundary. `/ready` checks Postgres and Redis. The worker must run on a host with Docker, because tests run in sandbox containers.
Note: this uses Python equivalents (SQLAlchemy 2 + asyncpg + Alembic, arq) rather than Drizzle/BullMQ, which are Node libraries.

## Not implemented
GitHub App installation flow, automatic recovery of interrupted delivery, live target enrollment, database migrations `0002`/`0003` (proposals only), and full wiring of Yash's dependency/secret/config scanning and normalized rescan.

## Structure
- `orchestr/`: FastAPI backend, agents, and the `coordination/`, `repository_analysis/` and `inspection/` packages. Tests and fixtures are under `orchestr/tests/` and `orchestr/fixtures/`.
- `viewr/`: React frontend. The console components are in `viewr/src/console/`.

## Prerequisites
Python 3.10+, Node 18+, git, Docker (for sandboxed tests and optional Postgres/Redis). Optional but needed for real runs: Semgrep, Docker, an LLM API key.

## Demo sandbox (recommended)

One container runs the whole backend. It serves one user, runs one scan at a time and one agent at a time, and needs no Postgres or Redis.

```powershell
docker compose -f docker-compose.sandbox.yml up --build -d
```

Then open http://localhost:8000: the container serves the UI too. Stop any other backend on port 8000 first, or set `SANDBOX_PORT`. For UI development, `npm run dev` in `viewr/` still works.

| Layer | What is in it | What it can reach |
|---|---|---|
| Agent (`/agent`) | API, agents, Semgrep, model key, GitHub token | The code layer, and HTTPS to GitHub, Semgrep and your model provider only |
| Code (`/code`) | The scanned repository's code and tests | Its own files. No internet, no DNS, no API, nothing in the agent layer |

- Limits: 2 CPUs and 3 GB of memory, no swap, 256 processes. Change them with `SANDBOX_CPUS` and `SANDBOX_MEMORY`. If tests use too much memory, they are killed before the agents.
- Dependencies install from npm (`package-lock.json` required) or PyPI (`requirements.txt`, prebuilt packages only) for every npm project in the repository, with install scripts off. The one exception: `prebuild-install` packages may download their ready-made binary from GitHub releases, using CONDUIT's own copy of that tool. Packages that come straight from a git repository are not installed. Only Node and Python tests run in this sandbox.
- Both layers share one Linux kernel. This is strong separation for a demo, not a virtual machine. Scan repositories you trust.

Check the walls and the test runner while it is up (the first line in Git Bash):

```bash
docker exec -i conduit-sandbox bash -s < orchestr/scripts/check_code_layer.sh
```

`orchestr/scripts/check_code_jobs.py` has its own command at the top of the file.

### Infrastructure facts

- Demo: tick "Also inspect the sample server" on the bundled fixture. Its data is made up and labelled so.
- Your own server: copy `orchestr/inspection/server_check.sh` there and run `sudo bash server_check.sh --expected-port 8000 nginx.service > my-server.txt`. It needs no Python, only reads, and reports every open port, the firewall and the web proxy. Name each port you meant to open with `--expected-port`; 80 and 443 are never flagged. Add `--app /srv/my-app`, the folder your app was cloned into, and each run says if that server has the repository and commit you scanned. It reads only the GitHub name and commit. Without `sudo`, firewall rules, port owners and the proxy configuration are usually unavailable.
- Put that file in `server-checks/`, set `CONDUIT_OWNER_ID` in `orchestr/.env` to your numeric GitHub user id, and choose the server under "Server to check". It works for any of your repositories for 24 hours. Replacing or deleting the file also hides the runs that used it, so give a new check a new name to keep them.
- `python -m inspection.collect --help` is the older way: it writes a file for one exact commit, which `CONDUIT_TARGET_RECORDS` points to.

### The `conduit` command (not published yet)

`cli/` is an npm package that installs all this with `conduit init` and runs the check with `conduit check-server`. To try it before it is published:

```powershell
docker compose -f docker-compose.sandbox.yml build
cd cli; npm pack
npm install -g ./conduit-local-0.1.0.tgz
conduit init
```

It uses the same container name as the sandbox above, so stop that one first. Settings go to `~/.conduit`.

## Setup without the sandbox
Note: Semgrep crashes when started from the Claude desktop app's own shell; run the API from a normal terminal.

### Sandbox image (required for test verification)
From `conduit/orchestr`:
```bash
docker build -t conduit-python:3.12 -f sandbox/python.Dockerfile sandbox
```
Without this image, test checks are reported `"unavailable"` and no run can be verified.

### Backend
From `conduit/orchestr`:

Linux / macOS:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in LLM_API_KEY and LLM_MODEL
uvicorn app.main:app --reload --port 8000
pytest
```

Windows (PowerShell):
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # fill in LLM_API_KEY and LLM_MODEL
uvicorn app.main:app --reload --port 8000
pytest
```

### Frontend
From `conduit/viewr`:
```bash
npm install
npm run dev      # http://localhost:5173
npm run build
```
Set `VITE_API_URL` if the backend isn't at `http://localhost:8000`.

## Environment variables (`orchestr/.env`)
`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `OAUTH_REDIRECT_URI`, `FRONTEND_URL`, `ENV`, `SESSION_TTL_SECONDS`, `MAX_ATTEMPTS`, `CORS_ORIGINS`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_API_URL`, `SEMGREP_CONFIG`, `ALLOW_DOCKER_TESTS`, `STEP_TIMEOUT_SECONDS`. See `.env.example`.

## API (docs at `/docs`)
- System: `GET /health`, `GET /ready`, `GET /api/runtime`
- Auth: `GET /auth/github/login`, `GET /auth/github/callback`, `POST /auth/token`, `POST /auth/guest`, `POST /auth/demo`, `POST /auth/logout`, `GET /api/me`, `GET /api/auth-config`
- Repositories: `GET /api/repositories`, `GET /api/repositories/branches-by-url`, `GET /api/repositories/{owner}/{repo}/branches`
- Runs: `GET /api/runs/targets`, `GET /api/runs`, `POST /api/runs`, `GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/events`, `GET /api/runs/{run_id}/report`, `GET /api/runs/{run_id}/diff`, `POST /api/runs/{run_id}/approve`, `POST /api/runs/{run_id}/approval`, `POST /api/runs/{run_id}/reconcile`, `POST /api/runs/{run_id}/reject`, `POST /api/runs/{run_id}/revoke-automation`, `POST /api/runs/{run_id}/cancel`, `GET /api/runs/{run_id}/pull-request`
- Agent preview (local single-process fixture only): `POST /api/agent/targets/{target}/register`, `POST /api/agent/targets/{target}/confirm`, `POST /api/agent/enroll`, `GET /api/agent/targets/{target}`, `POST /api/agent/targets/{target}/rotate`, `POST /api/agent/targets/{target}/revoke`, `POST /api/agent/heartbeat`, `POST /api/agent/poll`

## Demo
Start the API and UI from the same version. Use the bundled fixture in the run workspace. Local Git history is created from fixture files. Semgrep and the configured model may require external services. A successful sandbox run requires the `conduit-python:3.12` image built above. Missing verification is reported as unavailable.

## Security notes
Treat repository content as untrusted. `ALLOW_HOST_TESTS` is `False` in `orchestr/app/config.py`. Docker test containers use `--network none`, dropped capabilities and resource limits. Semgrep runs on the worker host. Prompt injection remains a risk and tests requiring network installs may be unavailable. Keep the deployment agent separate from Docker permissions. Host proposals require independent review and have no execution route.
