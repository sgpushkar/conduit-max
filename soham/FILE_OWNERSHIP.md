# Soham · File ownership

The [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) applies even when a protected path is absent. Naming a destination grants no write permission. Keep one production implementation and coordinate all edits with Pushkar after independent tests and review.

## Independent writes

Own the eight planning files in `soham/` except for coordinated contract edits, and after approval the proposed `soham/inspection/`, local tests, fixtures, setup files and handoff notes in the plan. Local dependency manifests and locks require review before dependency changes. Work on deployment and infrastructure inspection only.

## Read-only and coordinated work

Read project documentation and tracked sources as needed. Protected areas are orchestr/, viewr/, future agent/, docs/, root files, dependency manifests, lockfiles, migrations, CI, entry points and shared contracts. Do not edit them independently. Ask Pushkar to record a specific path, single writer, review window and rollback plan before integration. Pushkar coordinates canonical contract updates with every affected owner. Nobody may change another folder without permission.

**Production integration coordinated by Pushkar** — proposed agent/conduit_agent/, agent/deploy/, orchestr/app/api/targets.py, orchestr/app/services/agent_broker.py, orchestr/app/security/allowlist.py, orchestr/app/agents/{inspector,infra_analyzer}.py and shared orchestr/app/{main.py,db/store.py,models/schemas.py}. Proposed destinations do not imply present files or independent edit rights.

## Other owners

- [pushkar/](../pushkar/README.md) belongs to Pushkar for agent orchestration and integration.
- [yash/](../yash/README.md) belongs to Yash for repository analysis and security scanning.
- [sukant/](../sukant/README.md) belongs to Sukant for frontend, reports and evaluation.

## Same-branch protocol

All four developers use main. Check `git status -sb` and pull latest with `git pull --ff-only origin main` before work. Stop on a dirty shared path or divergence and coordinate with its owner. Take the team's single push slot, stage individual owned paths only, review `git diff --cached --name-only` and the staged diff, commit your own changes, then pull main again before pushing. If the remote advanced and fast-forward fails, preserve both histories and coordinate reconciliation. Never use blind `git add .`, force-push, overwrite another person's edits or commit .env, secrets, tokens, credentials, virtual environments or generated dependencies. Release the slot after confirming the push. No developer branches or personal branch merge step. Pushkar coordinates production wiring, review and tests.
