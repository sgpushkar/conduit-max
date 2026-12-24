# CONDUIT — Agent Workflows

## 1. Purpose

This document describes the current repository-remediation agents and the proposed expanded graph workflow.

## 2. Current agents

### Scanner Agent

**Implemented role:** Runs Semgrep static analysis and converts results into structured findings.

Responsibilities:
- Execute configured Semgrep rules.
- Parse JSON findings.
- Map scanner severity to CONDUIT severity levels.
- Preserve rule identifiers, messages, and file locations.

### Coder Agent

**Implemented role:** Uses an LLM to generate targeted repository edits.

Responsibilities:
- Build context around relevant findings.
- Generate patch instructions.
- Apply changes to the run workspace.
- Track before/after file changes.
- Reject invalid or unsafe patch application.
- Preserve valid earlier batches if a later batch fails.

### Reviewer Agent

**Implemented role:** Independently audits the proposed diff.

Responsibilities:
- Review original findings and changed-file context.
- Inspect the proposed diff.
- Return a structured verdict: `approved`, `changes_requested`, or `rejected`.
- Explain issues requiring correction.

The reviewer should not rely on hidden coder reasoning as proof that a change is correct.

### Tester Agent

**Implemented role:** Validates patch integrity and tests the repository.

Checks include:
- Patch integrity.
- Language syntax checks.
- Whole-repository Semgrep rescan.
- Project test-suite execution where supported.

**Attack replay** (`app/agents/attacker.py`), for Python findings of SQL injection, command injection and path traversal:
1. Before the Coder's first attempt, the model writes up to three attacks, each with a normal-use check.
2. They run in the sandbox on the original code. Only attacks that really succeed through the flagged file are kept.
3. After each tested patch the same attacks run again. The Tester adds an `attack replay` check that passes only if every attack is blocked and normal use still works. A crash is "could not confirm", never "blocked".
4. A failed replay goes back to the Coder without the attack's code. If no attack worked, the check is left out and the report says so.

Limits: scanned code runs in the same process as the attack and could forge a result, as it could forge a test count. Outside Flask, an app that turns a crash into an HTTP error can look like a refusal.

The current implementation uses Docker-based test isolation with restricted capabilities and resource limits. Host-test fallback is disabled (`ALLOW_HOST_TESTS = False` in `orchestr/app/config.py`).

## 3. Proposed infrastructure agents

### Deployment Inspection Agent

Purpose: Collect relevant system-level information from an explicitly authorized deployment target.

Responsibilities:
- Identify operating-system and runtime context.
- Discover network interfaces.
- Discover listening ports and associated processes.
- Inspect relevant firewall information.
- Identify proxy and reverse-proxy software.
- Retrieve approved configuration evidence.
- Identify container runtime and running containers.
- Return structured observations and limitations.

The agent should use a command-policy layer. The LLM may select from approved inspection operations, but should not have unrestricted authority to generate and execute arbitrary shell commands.

### Infrastructure Analysis Agent

Purpose: Interpret inspection observations in context.

Responsibilities:
- Correlate port, process, interface, and firewall observations.
- Analyze reverse-proxy configuration.
- Evaluate rate-limiting configuration.
- Assess DNS information available to the system.
- Analyze container privileges and exposure.
- Identify missing evidence.
- Produce findings with confidence and impact.

## 4. Shared state

A shared state may contain:

```python
class ConduitState:
    run_id: str
    user_id: str
    repository: dict
    base_sha: str | None
    deployment_target: dict | None

    application_findings: list
    infrastructure_observations: list
    infrastructure_findings: list

    command_history: list
    evidence_refs: list

    current_patch: dict | None
    patch_attempts: list
    reviewer_result: dict | None
    test_results: list

    retry_count: int
    max_attempts: int
    approval_status: str
    workflow_status: str
    errors: list
```

This is an illustrative schema. The production schema should use validated models, typed fields, explicit reducers where needed, and careful handling of sensitive information.

## 5. Application remediation loop

```mermaid
flowchart TD
    A[Clone repository] --> B[Run Semgrep Scanner]
    B --> C{Findings to remediate?}
    C -->|No| Z[Report scan result]
    C -->|Yes| D[Coder generates patch]
    D --> E[Reviewer audits diff]
    E --> F{Review approved?}
    F -->|No| R{Attempts remaining?}
    F -->|Yes| G[Tester validates patch]
    G --> H{Required checks passed?}
    H -->|Yes| I[Await user approval]
    H -->|No| R
    R -->|Yes| D
    R -->|No| X[Stop with unresolved status]
```

## 6. Infrastructure investigation loop

```mermaid
flowchart TD
    A[Authorized target] --> B[Collect initial inventory]
    B --> C[Evaluate information gaps]
    C --> D[Select approved inspection operation]
    D --> E[Execute with limits]
    E --> F[Redact and parse output]
    F --> G[Update shared state]
    G --> H{Evidence sufficient?}
    H -->|No| C
    H -->|Yes| I[Infrastructure analysis]
    I --> J[Create evidence-backed findings]
```

## 7. Unified remediation loop

```mermaid
flowchart TD
    A[Application and infrastructure findings] --> B[Prioritize and group findings]
    B --> C[Generate remediation proposal]
    C --> D[Independent review]
    D --> E{Review accepted?}
    E -->|No| F[Return review feedback]
    F --> C
    E -->|Yes| G[Run relevant validation]
    G --> H{Validation sufficient and passed?}
    H -->|No| I{Retry budget remains?}
    I -->|Yes| C
    I -->|No| J[Mark unresolved or inconclusive]
    H -->|Yes| K[Request user approval]
    K --> L[Deliver approved changes]
```

## 8. Agent output contract

Every agent should return structured output containing:

- Agent name and version.
- Run identifier.
- Input evidence references.
- Findings or actions.
- Confidence and limitations.
- Execution status.
- Errors, if any.
- Next-action recommendation.

Agents should not silently treat missing information as a negative result.

## 9. Retry policy

- Set a maximum attempt count.
- Preserve each attempt and its diff.
- Feed reviewer feedback and test failures into the next attempt.
- Avoid retrying unchanged actions without new evidence.
- Stop when the retry budget is exhausted.
- Report unresolved findings honestly.

## 10. Separation of duties

The scanner identifies issues. The coder proposes changes. The reviewer independently audits them. The tester validates them. The deployment inspection agent collects evidence, while the infrastructure analysis agent interprets it.

No single agent should be allowed to declare its own remediation verified without independent checks.
