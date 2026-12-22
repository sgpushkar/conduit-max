# CONDUIT
**Find the Flaw. Prove the Fix.**

See [team integration and test results](docs/security-hardening/INTEGRATION_STATUS.md) for the workspace install, API changes and remaining release gates.

**V1 security hold.** Only the bundled fixture is admitted for new runs. Remote execution, remote branch discovery and automated publication are paused. [Hardening status](docs/security-hardening/SECURITY_HARDENING_STATUS.md) · [Release checklist](docs/security-hardening/RELEASE_READINESS_CHECKLIST.md)

## Using the security console

Start the API and Vite from the same checkout. Open the [local workspace](http://localhost:5173). Use `npm run dev -- --strictPort` in `viewr/` to catch a second server holding that port.

- **Run workspace** opens the repository form. The fixture cannot select deployment targets. Signed-in owners can view their recordings through **Manage Targets**. Provisioning and revocation remain operator-managed.
- Select a run to see the seven-agent pipeline or the pipeline map. These views use run snapshots. The map uses Sukant's scene adapter with a reduced-motion fallback.
- After a run finishes or reaches approval, open **Evidence**, **Inspection**, **Verification** or **View security reports**. Inspection displays recorded evidence summaries. Host proposals are manual only. The existing diff and test tabs remain below these controls.
- The approval panel binds a decision to the current attempt, base commit and artifact. A rejected approval requires a fresh decision. The local and discard actions do not publish.
- **Evaluation dashboard** shows labeled synthetic benchmark datasets from `sukant/fixtures/outcomes.json`. These scores do not measure your current repository.

## Problem
Scanners produce findings, not fixes, and AI-generated fixes are often accepted without anyone checking them. CONDUIT runs a vulnerable repository through four agents and only marks a patch verified when an independent review and isolated tests both back it up.

## Architecture
```
Clone -> Inventory -> Scan -> Optional recorded inspection -> Patch -> Review -> Test -> Approval
```
The Scanner must finish before the Coder starts, because the Coder needs the findings. Review and testing are separate stages over the same diff.

| Agent | Responsibility |
|---|---|
| Scanner | Clones the repo, runs Semgrep, returns structured findings. Reports `unavailable` if Semgrep is missing. |
| Coder | Asks the configured LLM for a minimal unified diff and checks it with `git apply --check`. |
| Reviewer | Separate LLM call with findings + diff only. Can reject. |
| Tester | Applies the diff and runs pytest or `npm test` in a Docker container with no network. If Docker is unavailable, nothing is executed and the check is `unavailable`. |

The bounded LangGraph workflow requires an approved review, patch integrity, a clean security rescan and a passing supported test suite for verification. Skipped, failed or unavailable checks prevent verification.

## Implemented (v2)
- GitHub OAuth, server-side: state check (single use), PKCE S256, token kept in server memory only, HTTP-only SameSite=Lax session cookie (Secure when `ENV=production`), CSRF header on every state-changing call, sign-out, session expiry
- Repo picker (search, branch select), access verified against GitHub before a run starts; runs are visible only to their owner
- States: `queued, cloning, scanning, patching, reviewing, testing, awaiting_approval, completed, rejected, failed, cancelled`
- Bounded correction loop (`MAX_ATTEMPTS`, default 2): reviewer `changes_requested` or failing tests feed back to the Coder
- Reviewer verdicts: `approved | changes_requested | rejected`
- Manual approval binds the current attempt, base SHA and reviewed artifact digest. Remote delivery checks the branch and candidate before pushing.
- Automated publication remains paused even for existing jobs. The API rejects new automatic delivery requests.
- The fixture uses a local repository and no GitHub credentials. Existing eligible runs retain manual approval.
- Frontend: landing scene, sign-in, repo and branch selection, live monitor, findings, diff, review, tests, approval panel, PR result
- Account-scoped report tabs, JSON export and optional selection of authorized target recordings

## GitHub setup and permissions
Create an OAuth App, callback `http://localhost:8000/auth/github/callback`, and put the id/secret in `orchestr/.env`. Scopes requested: `repo` (clone private repos, push a branch, open PRs) and `read:user`. `repo` is broader than ideal; a GitHub App with per-repo contents + pull-requests write is the better production choice and is not implemented.

## Postgres + Redis + queue mode (v3)
Optional. Set both `DATABASE_URL` and `REDIS_URL` in `orchestr/.env` and runs persist in Postgres 16 (via PgBouncer, transaction mode) while the pipeline runs in an `arq` worker on Redis 7. Leave them unset and everything stays in memory as before.
```
# conduit/ : copy .env.example to .env, set POSTGRES_PASSWORD and REDIS_PASSWORD
docker compose up -d
# conduit/orchestr/ : fill DATABASE_URL, MIGRATION_DATABASE_URL, REDIS_URL, TOKEN_ENCRYPTION_KEY in .env
alembic upgrade head
uvicorn app.main:app --port 8000      # API (.env is auto-loaded)
arq app.worker.WorkerSettings         # worker, second terminal
```
GitHub tokens are Fernet-encrypted before they enter a Redis job. Cancel works through a Redis flag checked at each stage boundary. `/ready` checks Postgres and Redis. The worker must run on a host with Docker, because tests run in sandbox containers.
Note: this uses Python equivalents (SQLAlchemy 2 + asyncpg + Alembic, arq) rather than Drizzle/BullMQ, which are Node libraries.

## Not implemented
GitHub App installation flow, automatic recovery of interrupted delivery, live target enrollment and per-run workspace quotas beyond Docker limits.

## Structure
`viewr/` frontend and `orchestr/` backend share modules from `sukant/`, `pushkar/`, `yash/` and `soham/`. Keep these directories together.

## Prerequisites
Python 3.11+, Node 18+, git, Docker (for sandboxed tests and optional Postgres/Redis). Optional but needed for real runs: Semgrep, Docker, an LLM API key.

## Setup
Backend, from `conduit/orchestr`:
```
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in LLM_API_KEY and LLM_MODEL
uvicorn app.main:app --reload --port 8000
pytest
```
Frontend, from `conduit/viewr`:
```
npm install
npm run dev      # http://localhost:5173
npm run build
```
Set `VITE_API_URL` if the backend isn't at `http://localhost:8000`.

## Environment variables (`orchestr/.env`)
`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `OAUTH_REDIRECT_URI`, `FRONTEND_URL`, `ENV`, `SESSION_TTL_SECONDS`, `MAX_ATTEMPTS`, `CORS_ORIGINS`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_API_URL`, `SEMGREP_CONFIG`, `ALLOW_DOCKER_TESTS`, `STEP_TIMEOUT_SECONDS`. See `.env.example`.

## API (docs at `/docs`)
`/auth/github/login|callback`, `/auth/demo`, `/auth/logout`, `/api/me`, `/api/repositories[/{owner}/{repo}/branches]`, `POST /api/runs`, `/api/runs/{id}` + `/report|/diff|/approve|/reject|/cancel|/revoke-automation|/pull-request`, `/health`

## Demo
Start the API and UI from the same version. Use the bundled fixture in the run workspace. Local Git history is created from fixture files. Semgrep and the configured model may require external services. A successful sandbox run requires a preinstalled image with a compatible runner. Missing verification is reported as unavailable.

## Security notes
Treat repository content as untrusted. Keep `ALLOW_HOST_TESTS=false`. Docker test containers use `--network none`, dropped capabilities and resource limits. Semgrep runs on the worker host. Prompt injection remains a risk and tests requiring network installs may be unavailable. Keep the deployment agent separate from Docker permissions. Host proposals require independent review and have no execution route.
