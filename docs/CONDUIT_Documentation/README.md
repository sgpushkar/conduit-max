# CONDUIT

## Autonomous Multi-Agent Application & Infrastructure Security Platform

**Find the Flaw. Understand the Exposure. Prove the Fix.**

CONDUIT is an autonomous security remediation platform designed to investigate security weaknesses across application source code and deployed infrastructure. It combines repository analysis, authorized deployment inspection, specialized AI agents, independent review, and evidence-based verification.

> **Current implementation note:** The existing system is a working repository-based remediation engine. Deployment-level inspection and the expanded infrastructure-security capabilities described in these documents are proposed extensions unless explicitly marked as implemented.

## Core capabilities

### Existing application-remediation engine
- GitHub repository selection and cloning.
- Semgrep-based static application security analysis.
- LLM-assisted code remediation.
- Independent review of proposed diffs.
- Patch-integrity and syntax checks.
- Whole-repository Semgrep rescan.
- Project test-suite execution where supported.
- Bounded remediation loop, currently configured for up to six attempts.
- Live run telemetry using Server-Sent Events.
- Local patch retention, branch publishing, and optional GitHub Pull Request creation.
- Guest, demo, GitHub OAuth, and Personal Access Token authentication paths.

### Proposed infrastructure-security extension
- Authorized inspection of Linux deployment machines.
- Listening-port and service discovery.
- Network-interface and firewall inspection.
- Reverse-proxy configuration analysis.
- Rate-limiting configuration assessment.
- DNS and domain-configuration assessment.
- Container runtime and configuration inspection.
- Infrastructure-specific remediation and validation.

## Architecture at a glance

```text
                         CONDUIT CONTROL PLANE
                    FastAPI · LangGraph · Shared State
                                  |
                   +--------------+--------------+
                   |                             |
           APPLICATION SECURITY          INFRASTRUCTURE SECURITY
             Existing engine                Proposed extension
                   |                             |
          Repository analysis             Deployment inspection
          Semgrep scanner                 Network / ports
          Coder agent                     Proxy / reverse proxy
          Reviewer agent                  DNS / rate limiting
          Tester agent                    Containers / services
                   |                             |
                   +--------------+--------------+
                                  |
                     UNIFIED SECURITY FINDINGS
                                  |
                Remediation → Review → Verification
                                  |
                    User approval and delivery
```

## Repository structure

```text
conduit/
├── viewr/                 # React + TypeScript frontend
├── orchestr/              # FastAPI + Python backend
├── README.md
├── PROJECT_OVERVIEW.md
├── ARCHITECTURE.md
├── AGENT_WORKFLOWS.md
├── INFRASTRUCTURE_INSPECTION.md
└── SECURITY_MODEL.md
```

## Existing technology stack

| Layer | Technology |
|---|---|
| Frontend | React 18, TypeScript, Vite |
| Visualization | Three.js (the 3D view of the agents at work, loaded when a run is opened) |
| Backend | Python, FastAPI |
| Static analysis | Semgrep |
| Agent model integration | Gemini, Anthropic, OpenAI-compatible APIs |
| Repository integration | Git and GitHub APIs |
| Live updates | Server-Sent Events |
| Optional persistence | PostgreSQL |
| Optional queue and cache | Redis and arq |
| Frontend tests | Vitest, Testing Library |
| Backend tests | pytest |

## Current workflow

1. User starts a run using a repository URL, repository browser, or benchmark.
2. CONDUIT clones the repository into an isolated workspace.
3. Scanner Agent runs Semgrep and produces findings.
4. Coder Agent proposes and applies targeted changes in the workspace.
5. Reviewer Agent independently audits the diff.
6. Tester Agent checks patch integrity, syntax, performs a Semgrep rescan, and runs supported tests.
7. Failed review or validation can route the run back to the Coder Agent, up to the configured attempt limit.
8. Verified changes can be retained locally or published through a dedicated `conduit/*` branch and optional pull request.

## Documentation

- [Project overview](PROJECT_OVERVIEW.md)
- [System architecture](ARCHITECTURE.md)
- [Agent workflows](AGENT_WORKFLOWS.md)
- [Infrastructure inspection design](INFRASTRUCTURE_INSPECTION.md)
- [Security model](SECURITY_MODEL.md)
- [Implementation roadmap](../../IMPLEMENTATION_ROADMAP.md)

## Important security principles

- Repository contents are untrusted input.
- Deployment inspection requires explicit authorization.
- Inspection should begin with read-only operations.
- Commands must be allowlisted, validated, logged, and bounded.
- GitHub authentication does not imply permission to inspect or modify a VPS.
- A generated patch is not a verified fix.
- Failed, skipped, unavailable, and inconclusive checks must remain distinct.
- Production changes require explicit authorization and a safe rollback strategy.
