# CONDUIT — System Architecture

## 1. Architecture principles

CONDUIT is organized around a control plane, specialized analysis and remediation agents, and isolated execution environments.

The current implementation is centered on repository-based code remediation. The infrastructure inspection architecture in this document is an extension design.

Principles:

- Separation of duties between scanning, coding, reviewing, and testing.
- Shared, structured workflow state.
- Conditional graph routing rather than a rigid linear chain.
- Isolation of untrusted repositories and deployment command execution.
- Evidence-backed findings and verification.
- Explicit authorization for external actions.
- Bounded retries, timeouts, and resource limits.

## 2. High-level architecture

```mermaid
flowchart TD
    UI[React Frontend: viewr] --> API[FastAPI Backend: orchestr]
    API --> AUTH[Authentication and Authorization]
    API --> RUN[Run Manager]
    RUN --> GRAPH[LangGraph Workflow / Orchestration]
    GRAPH --> APP[Application Security Subgraph]
    GRAPH --> INFRA[Infrastructure Inspection Subgraph]
    APP --> SCAN[Semgrep Scanner]
    APP --> CODE[Coder Agent]
    APP --> REVIEW[Reviewer Agent]
    APP --> TEST[Tester Agent]
    INFRA --> INSPECT[Deployment Inspection Agent]
    INFRA --> ANALYZE[Infrastructure Analysis Agent]
    INSPECT --> TARGET[Authorized Deployment Agent / Host]
    REVIEW --> GRAPH
    TEST --> GRAPH
    ANALYZE --> GRAPH
    GRAPH --> STORE[(Run State and Evidence)]
    GRAPH --> DELIVERY[Approval / Branch / Pull Request]
    STORE --> UI
```

## 3. Frontend layer — `viewr/`

The React and TypeScript frontend provides:

- Authentication and session initialization.
- Repository selection and launch configuration.
- Run history.
- Live agent status and telemetry.
- Findings and severity display.
- Before/after code comparison.
- Reviewer audit results.
- Sandbox test output.
- Approval, rejection, cancellation, and publishing actions.

The current UI uses Server-Sent Events for live run updates and polling as a fallback.

The expanded UI may add:

- Deployment target registration.
- Machine connectivity status.
- Infrastructure inventory.
- Network and port findings.
- Proxy, DNS, rate-limit, and container findings.
- Command execution evidence.
- Infrastructure configuration diffs.
- Infrastructure-specific validation status.

## 4. Backend layer — `orchestr/`

The FastAPI backend manages:

- Authentication and session security.
- GitHub integration.
- Repository validation and cloning.
- Run lifecycle and state transitions.
- Agent execution.
- Workflow orchestration.
- Event streaming.
- Persistence and background workers.
- Approval and publishing actions.

The current backend supports in-memory execution and an optional PostgreSQL plus Redis/arq worker mode.

## 5. Orchestration layer

LangGraph is the proposed explicit orchestration framework for the expanded workflow.

The graph should represent:

- Nodes: agents or deterministic operations.
- Edges: transitions between operations.
- Conditional edges: decisions based on structured state.
- Cycles: controlled investigation and remediation retries.
- Checkpoints: recoverable workflow state and attempt history.

A graph workflow is not automatically safe merely because it uses LangGraph. Retry limits, permissions, command validation, and execution isolation remain necessary.

## 6. Execution environments

### Repository workspace

The current system clones a repository into a run-specific workspace and records the base commit SHA. Changes are isolated from the user's original branch until publishing is approved or configured.

### Deployment inspection environment

The proposed infrastructure extension requires an explicitly authorized deployment target. A restricted inspection agent or equivalent remote execution mechanism gathers system information.

The control plane should not receive unrestricted shell access to production machines. The deployment-side component should enforce command policy and return structured, redacted results.

## 7. Persistence and events

Run state should record:

- Run and user identifiers.
- Repository and base commit SHA.
- Deployment target identifier, where applicable.
- Current workflow node and status.
- Findings and evidence references.
- Agent outputs and reviewer decisions.
- Command metadata and execution outcomes.
- Patch attempts and test results.
- Approval and publishing actions.

Sensitive values such as credentials, tokens, private keys, and secrets must not be stored in ordinary run events or exposed in frontend telemetry.

## 8. Workflow states

Suggested lifecycle:

```text
queued
  -> cloning
  -> inspecting
  -> scanning
  -> analyzing
  -> patching
  -> reviewing
  -> testing
  -> awaiting_approval
  -> publishing
  -> completed
```

Alternative terminal or control states:

```text
failed
rejected
cancelled
inconclusive
```

The actual state model should be defined centrally and transitions validated by the backend.

## 9. API design considerations

Existing API families include authentication, repository, and run endpoints.

Potential future deployment endpoints:

```text
POST /api/deployments
GET  /api/deployments
GET  /api/deployments/{deployment_id}
POST /api/deployments/{deployment_id}/verify
POST /api/deployments/{deployment_id}/inspect
GET  /api/deployments/{deployment_id}/inventory
```

These are proposed endpoints, not claims about the current implementation. The API must enforce ownership, authorization, target scope, and rate limits.

## 10. Trust boundaries

- Browser to backend.
- Backend to GitHub.
- Backend to LLM provider.
- Backend to repository workspace.
- Control plane to deployment inspection agent.
- Inspection agent to operating system.
- Remediation system to GitHub publishing or deployment systems.

Each boundary needs explicit authentication, authorization, input validation, logging, and secret-handling rules.
