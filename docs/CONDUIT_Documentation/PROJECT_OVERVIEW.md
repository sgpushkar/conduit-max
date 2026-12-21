# CONDUIT — Project Overview

## 1. Project identity

**Name:** CONDUIT  
**Category:** Application Security · Infrastructure Security · Agentic AI · DevSecOps  
**Project type:** Autonomous multi-agent security investigation and remediation platform  
**Tagline:** Find the Flaw. Understand the Exposure. Prove the Fix.

## 2. Overview

Modern applications depend on more than their source code. Their security posture is also shaped by operating systems, network interfaces, exposed ports, firewalls, reverse proxies, DNS services, containers, runtime permissions, and deployment configurations.

A source-code scanner cannot independently establish whether a deployed application is exposed through an unintended network path or whether its infrastructure is configured safely. Likewise, detecting a potential weakness does not establish that an appropriate fix has been implemented or that the fix works.

CONDUIT aims to connect these activities in one coordinated workflow. It analyzes application repositories, and its proposed expanded architecture adds authorized inspection of deployment environments. Specialized agents investigate findings, collect additional evidence, propose remediation, independently review changes, and validate outcomes.

The system is designed around stateful graph-based orchestration. Rather than forcing every task through a fixed sequence, the workflow can route conditionally, request more information, retry remediation after review or test failures, and stop safely when evidence is insufficient.

## 3. Problem statement

Application security is fragmented across source-code scanners, dependency tools, infrastructure scanners, manual server inspection, and developer remediation workflows.

This fragmentation creates several problems:

1. **Incomplete visibility:** Source-code analysis does not reveal every deployment-level weakness.
2. **Context gaps:** An observed setting, such as a listening port, cannot be classified correctly without understanding its process, network binding, intended exposure, and access controls.
3. **Disconnected remediation:** Findings often require developers to move between tools to investigate and fix them.
4. **Unverified fixes:** A generated patch can be incomplete, incorrect, or introduce regressions.
5. **Limited workflow adaptability:** Fixed pipelines do not naturally handle missing evidence, rejected changes, or failed validation.

CONDUIT addresses these gaps by combining application analysis with a proposed deployment-inspection subsystem and a stateful remediation workflow.

## 4. Objectives

- Detect potential application vulnerabilities in source code and dependencies.
- Gather security-relevant information from authorized deployment environments.
- Interpret infrastructure observations in their deployment context.
- Coordinate specialized agents through shared state and conditional routing.
- Generate targeted code or configuration remediation proposals.
- Independently review proposed changes.
- Validate remediation using relevant tests and security checks.
- Preserve execution history and evidence for user review.
- Require appropriate user authorization before publishing or applying changes.

## 5. Scope

### Existing implementation

The current codebase already documents and implements a repository-based remediation workflow:

- GitHub repository access and cloning.
- Semgrep static analysis.
- LLM-assisted code changes.
- Independent diff review.
- Syntax, patch-integrity, security-rescan, and project-test checks.
- Bounded remediation retries.
- Live execution telemetry.
- Local patch and GitHub branch / pull-request delivery options.

### Proposed extension

The expanded project direction includes:

- Deployment agent registration and authorization.
- Linux machine discovery.
- Listening ports and service ownership inspection.
- Network-interface and firewall inspection.
- Reverse-proxy discovery and configuration analysis.
- Rate-limiting configuration assessment.
- DNS configuration assessment.
- Container security inspection.
- Infrastructure-specific remediation and validation.

These proposed capabilities must not be presented as already implemented until they are built and tested.

## 6. Main users

- Developers maintaining application repositories.
- DevOps and platform engineers managing deployments.
- Security engineers investigating application and infrastructure risks.
- Small teams that need a consolidated remediation workflow.

## 7. Expected outputs

A CONDUIT run should produce:

- Application findings with file and line references.
- Infrastructure observations and evidence.
- Risk and confidence assessments.
- Root-cause explanations.
- Proposed code or configuration diffs.
- Independent reviewer decisions.
- Test and validation results.
- Execution history and command audit records.
- A final status that distinguishes verified, unresolved, inconclusive, and untested findings.

## 8. Core differentiator

CONDUIT is not intended to be just another scanner or code-generation agent. Its differentiator is the coordinated process connecting detection, contextual investigation, remediation, independent review, and validation.

The platform should only claim a fix is verified when the relevant validation evidence supports that conclusion.
