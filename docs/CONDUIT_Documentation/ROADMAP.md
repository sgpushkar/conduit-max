# CONDUIT — Development Roadmap

## Guiding principle

Extend the existing repository-remediation engine rather than replacing working components. The next major milestone is to establish a safe, useful deployment-inspection capability and integrate it with explicit stateful orchestration.

## Phase 0 — Baseline and architecture verification

**Goal:** Establish exactly what is implemented today.

Tasks:
- Confirm current repository and backend behavior.
- Map the existing Orchestrator pipeline.
- Identify which state transitions are already implemented.
- Confirm whether LangGraph is currently present; do not assume it is.
- Record existing tests and runtime configuration.
- Separate implemented features from planned capabilities.

Exit criteria:
- Current architecture diagram matches the code.
- Existing tests pass.
- Known gaps are documented.

## Phase 1 — Deployment inspection proof of concept

**Goal:** Collect useful read-only information from one authorized Linux VPS.

Tasks:
- Define deployment target registration.
- Establish target identity and authorization.
- Design the restricted inspection agent.
- Create a typed command/operation registry.
- Collect OS and runtime information.
- Collect network interface and listening-port information.
- Identify processes associated with listening ports.
- Redact sensitive output.
- Store structured observations.

Exit criteria:
- Inspection is limited to an explicitly authorized test machine.
- Commands are allowlisted and bounded.
- Results are structured and auditable.
- No configuration is modified.

## Phase 2 — Network and service analysis

**Goal:** Turn raw observations into contextual findings.

Tasks:
- Correlate ports with processes and services.
- Identify bind addresses.
- Inspect relevant firewall configuration.
- Distinguish local, private, and public exposure where evidence permits.
- Record intended exposure from user-provided context.
- Produce findings with evidence, severity, and confidence.

Exit criteria:
- The system can explain why an observed configuration may be risky.
- It does not automatically label every listening port as a vulnerability.
- Missing evidence is clearly reported.

## Phase 3 — Proxy, rate-limit, DNS, and container inspection

**Goal:** Expand the inspection catalogue.

Tasks:
- Detect supported reverse-proxy software.
- Retrieve and parse relevant proxy configuration.
- Inspect applicable rate-limit policies.
- Add DNS inspection through suitable external queries or provider integrations.
- Inspect container runtime and security settings.
- Add tests for parsing and interpretation.

Exit criteria:
- Each inspection domain has documented evidence requirements.
- Unsupported environments are reported clearly.
- No destructive testing is performed.

## Phase 4 — Stateful graph orchestration

**Goal:** Introduce explicit conditional agent routing.

Tasks:
- Define typed shared workflow state.
- Model inspection, analysis, remediation, review, and validation as graph nodes.
- Add conditional edges for missing evidence.
- Add bounded investigation loops.
- Add bounded remediation loops.
- Persist checkpoints and attempt history.
- Define cancellation and failure behavior.

Exit criteria:
- The graph can request additional inspection based on results.
- Reviewer rejection can route to remediation.
- Failed validation can route to a bounded retry.
- Terminal states are deterministic and auditable.

## Phase 5 — Infrastructure remediation

**Goal:** Propose safe configuration changes.

Tasks:
- Select a limited set of supported remediation types.
- Generate configuration diffs.
- Validate syntax and semantics.
- Review changes independently.
- Require user approval before application.
- Add rollback or recovery procedures.

Exit criteria:
- Changes are not applied automatically to production.
- Every proposed change has a clear rationale.
- Review and validation evidence are recorded.

## Phase 6 — Unified dashboard

**Goal:** Present application and infrastructure security in one interface.

Tasks:
- Add deployment target management.
- Display infrastructure inventory.
- Display network, proxy, DNS, and container findings.
- Show command evidence with secrets redacted.
- Add infrastructure configuration diffs.
- Add unified findings and remediation status.
- Preserve live telemetry and run history.

Exit criteria:
- Users can understand the evidence, proposed fix, review, and validation status for each finding.

## Phase 7 — Broader platform support

Potential future work:
- Additional Linux distributions.
- Cloud provider integrations.
- Kubernetes inspection.
- More reverse proxies and container runtimes.
- CI/CD integrations.
- Continuous security posture monitoring.
- Multi-deployment inventory and historical trends.

## Prioritization rule

Do not expand the number of agents simply to make the system appear more agentic. Add an agent only when it has a distinct responsibility, a defined input/output contract, and a meaningful decision or operation that cannot be cleanly represented as a deterministic service.
