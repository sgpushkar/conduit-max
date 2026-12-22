# CONDUIT: plan for easy install and one-script server checks (23 Dec 2026)

Status: steps 1 to 6 are built and tested in containers, but not yet tried on a real server or with a real systemd. Step 7 (publishing) is not started. The gaps below describe the code before this work.

## Goal

On a Linux server with Docker and Node, a user runs:

```bash
npx <package> init           # asks a few questions, starts CONDUIT with its UI
npx <package> check-server   # runs one read-only script and hands the result to CONDUIT
```

Then they open one address, pick their repository and server, and see open ports, exposed ports and proxy problems in the report.

## What each point needs

| Mentor's point | Gap today | Covered by |
|---|---|---|
| One fixed bash script | The collector is Python and needs CONDUIT's code on the server | Step 2 |
| Show open ports | Ports you did not list are dropped | Step 1 |
| Show exposed ports | Some exposed ports are missed or rated too low | Step 1 |
| Find the proxy | You must give one nginx file path; forwarding is not recorded | Step 3 |
| Clear output for the agent | Works, but the file is tied to one commit | Step 4 |
| Runs without manual work | A person runs it and edits a setting | Steps 4 and 6 |
| npm-style install | Clone, build, edit `.env`, start the UI separately | Steps 5 and 6 |

## Design decisions

- **The script only collects. Python still judges.** Bash prints facts; the existing parsers and `inspection/analyzer.py` read them. No second set of rules.
- **The AI never runs commands on the server.** `check-server` runs the script on the host. CONDUIT stays in its container and only reads the result. This gives the speed the mentor described and keeps the "no shell for the model" rule.
- **The npm package is a launcher.** The backend stays Python in Docker.

## Part A: server check

### Step 1. Report every open port

Files: `inspection/network.py`, `inspection/policy.py`, `inspection/collect.py`, `inspection/analyzer.py`, `app/services/team.py`

- Add an explicit "all ports" permission to the scope, and have the collector use it. An empty port list must keep meaning "nothing allowed".
- Replace `--port` (what may be reported) with `--expected-port` (what you meant to open). Carry that list through to the analysis inside a run. Today `--declared-port` is not saved in the file, so the run cannot see it.
- Flag listeners bound directly to a public IP. Today only wildcard addresses such as `0.0.0.0` are flagged.
- Do not lower the severity of a Docker-published port because the firewall's input policy is "drop". Docker traffic normally bypasses that rule.
- Treat SSH on 22 as "review this", not a confirmed high finding. Otherwise every normal server gets a false alarm.
- Raise or summarise past the 64-observation limit, and say so when anything is cut.

**Done when:** a fixture with an unlisted Redis on 6379 produces a finding, the same port on `127.0.0.1` does not, and an expected port does not.

### Step 2. The bash script

New: `inspection/server_check.sh`. Changed: `inspection/collect.py`

- Runs the same read-only commands as `COMMAND_SPECS`: `uname`, `ss`, `nft`, `systemctl`. No installs, no writes, no network calls.
- Prints a version, a UTC time, and one marked section per check with its exit code. A missing tool or refused permission is reported as "unavailable", never as "clean".
- Works without root. With `sudo` it also gets firewall rules and the owner of each port. The user decides; the script never calls `sudo` itself.
- A new runner replays the sections through the existing collectors, the way `SampleRunner` replays the sample server. Limits on size and format apply, because the file is untrusted input.

**Done when:** the script's output and the Python collector give the same findings on the same container.

### Step 3. Find the proxy

Files: `inspection/server_check.sh`, `inspection/proxy.py`, `inspection/policy.py`, `inspection/analyzer.py`

- Detect nginx, Caddy, Traefik, HAProxy and Apache from running processes and services.
- Read configuration for nginx only, using `nginx -T`, which expands included files. It usually needs root. For the others, report "found, configuration not read".
- **Secrets stay on the server.** The script prints only an allowed list of directives: `listen`, `server_name`, `location`, `proxy_pass`, `ssl_protocols`, `limit_req` and `limit_req_zone`. Credentials inside a `proxy_pass` address are removed. Everything else is never printed.
- Record where each route forwards, then add one finding: a service behind the proxy that is also open to the internet directly.

**Done when:** a fake secret placed in the nginx test configuration never appears in the output, and the "bypasses the proxy" case is found.

### Step 4. Use the result without editing files

Files: `app/services/team.py`, `app/config.py`, `app/api/runs.py`, `viewr/src/console/TargetSelector.tsx`

- CONDUIT reads results from one mounted, read-only folder and lists them as servers in the UI.
- The result is tied to the repository and commit when the run starts, as `team.sample()` already does. Today a new commit makes the file unusable.
- Keep the existing protections: the owner's GitHub ID, a 24-hour expiry based on the script's time, and the content fingerprint. Guests and other accounts cannot see it.
- The UI shows how old the result is and which checks were unavailable.

**Done when:** one result works for two different commits, and is refused after expiry, after being edited mid-run, and for another account.

## Part B: easy install

### Step 5. One container with the UI

Files: `orchestr/sandbox/Dockerfile`, `orchestr/.dockerignore`, `docker-compose.sandbox.yml`, `app/main.py`, `viewr/src/lib/api.ts`

- Build the UI in the image and serve it from FastAPI on the same port. The build context moves to the project root, so a root `.dockerignore` must exclude `.env`, `.git` and `workspaces`.
- The UI calls its own address in this build, instead of `http://localhost:8000`. `npm run dev` keeps working as it does now.
- Stay on `127.0.0.1`. On a remote server the user opens it through an SSH tunnel.

**Done when:** one `docker compose` command gives a working UI, sign-in works, and `check_code_layer.sh` still passes.

### Step 6. The npm command

New: `cli/` (one JavaScript file, no dependencies, plus a compose file and the script)

| Command | What it does |
|---|---|
| `init` | Checks Docker, asks for the model provider, key and GitHub user ID, writes `.env` readable only by the user, starts the container, waits for `/health`, prints the address |
| `check-server` | Shows what will be read, runs `server_check.sh`, saves the result to the mounted folder |
| `status`, `stop` | Shows or stops the container |

- `init` never overwrites an existing `.env` without asking, and never prints the key.
- Sign-in uses a GitHub token pasted in the UI, which already works. This avoids making every user create an OAuth app.
- `check-server` is Linux only and says so on Windows and macOS. `init` works on all three.

**Done when:** on a clean machine, `npm pack` plus `init` reaches the UI with no other steps.

### Step 7. Publish

- Build the image in GitHub Actions for amd64 and arm64, and pin the npm package to that exact image version.
- Check that the image and the package contain no `.env`, keys or run data.
- Rewrite the README's setup section around the two commands.

**Publishing is public and hard to undo, so it needs your go-ahead.** Until then, `npm pack` and a locally built image are enough for a demo.

## Order

| Order | Steps | Why |
|---|---|---|
| 1 | 1, 2 | Fixes the real blind spot and gives the strongest demo |
| 2 | 4 | Makes the result usable in the UI |
| 3 | 5, 6 | Gives the two-command install |
| 4 | 3 | Adds proxy discovery on top of a working script |
| 5 | 7 | Only after the rest has been tried on a clean machine |

If time is short, steps 1, 2, 5 and 6 still show both of the mentor's ideas. Step 4 can then be the existing file setting.

## How we check it

- Tests per step, then the full backend and UI suites.
- A throwaway container with nginx, an exposed Redis, a loopback-only service and a fake secret. The script runs there with and without root. **No live server is used.**
- One full run on a clean machine: `init`, `check-server`, scan, report.

A trial on a real server you own comes later and is your decision.

## Not included

- An agent that stays on the server, or one that connects over SSH.
- Automatic fixes on the server. Proposals stay manual.
- Container checks, which need the Docker socket.
- Cloud firewalls such as AWS security groups. The script cannot see them, and the report must say so.

Before strangers use it, items 16 to 20 in `AGENT_FIX_PLAN.md` still apply.

## Decisions for you

| Question | My recommendation |
|---|---|
| npm package name? | Pick one and check it is free before step 6 |
| Public or private image and package? | Private until step 7 is checked |
| Which licence? The repository has none | Choose before publishing |
