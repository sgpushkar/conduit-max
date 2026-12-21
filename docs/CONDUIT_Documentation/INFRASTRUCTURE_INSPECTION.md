# CONDUIT — Deployment and Infrastructure Inspection

## 1. Purpose

This document describes the proposed deployment-inspection subsystem motivated by the need to analyze security beyond application source code.

It is an extension design. The current project documentation establishes repository-based scanning and remediation; it does not establish that the deployment inspection subsystem is already implemented.

## 2. Operating model

An explicitly authorized inspection component runs on or communicates with a target deployment machine. It gathers system information through restricted operating-system utilities and approved APIs.

The process is iterative:

```text
Identify information gap
        |
Select approved operation
        |
Validate operation and arguments
        |
Execute on authorized target
        |
Capture and redact output
        |
Interpret result
        |
Update investigation state
        |
Decide next inspection step
```

The model should not expose unrestricted shell execution to an LLM.

## 3. Inspection domains

### 3.1 Operating system and host inventory

Information to collect:
- Operating-system family and version.
- Kernel and architecture information where relevant.
- Host identity using a non-sensitive identifier.
- Running services.
- Process inventory relevant to the application.
- Service execution users and permissions.

Security questions:
- Are unnecessary services running?
- Do services operate with excessive privileges?
- Are service permissions appropriate?
- Is the operating system version within its support and patching lifecycle?

### 3.2 Network interfaces and ports

Information to collect:
- Network interfaces and addresses.
- Listening TCP and UDP sockets.
- Process or service owning each listening socket.
- Bind address and port.
- Relevant host firewall rules.

Security questions:
- Which services are listening?
- Are they bound to loopback, private, or public-facing interfaces?
- Is the exposure expected?
- Do firewall rules restrict access appropriately?
- Does an exposed service have appropriate authentication and protections?

Important: A listening port is not automatically a vulnerability. Its owner, bind address, intended purpose, reachability, and access controls must be considered.

### 3.3 Proxy and reverse proxy

Information to collect:
- Detected proxy software and version where available.
- Relevant enabled configuration files.
- Listener and virtual-host configuration.
- Upstream definitions.
- TLS-related configuration.
- Header forwarding and access-control configuration.

Potential concerns:
- Unintended upstream exposure.
- Insecure routing.
- Weak or missing transport security.
- Incorrect trust of forwarded headers.
- Inadequate access restrictions.

### 3.4 Rate limiting

Information to collect:
- Which component handles incoming requests.
- Relevant rate-limit directives or policies.
- Scope of policy: global, route-specific, identity-based, or IP-based.
- Storage or coordination mechanism for distributed limits, if applicable.

Validation:
- Inspect effective configuration where possible.
- Use controlled requests against authorized test endpoints.
- Observe status codes and response behavior.
- Avoid load or denial-of-service testing.

A missing rate-limit directive is not automatically a vulnerability for every endpoint. The endpoint's purpose, authentication, exposure, and abuse impact matter.

### 3.5 DNS and domain configuration

Information to collect:
- Relevant domain names supplied by the user.
- DNS records and answers.
- Relevant authoritative DNS information where available.
- DNSSEC status where applicable.
- Domain-to-service mapping information.

Potential concerns:
- Unexpected records.
- Incorrect or stale routing.
- Missing protections where required by the threat model.
- Misconfiguration that exposes unintended services.

DNS analysis may require external DNS queries or provider APIs. It cannot always be completed from a VPS alone.

### 3.6 Container security

Information to collect:
- Container runtime and version.
- Running containers and images.
- Published ports.
- Privileged mode.
- Linux capabilities.
- User identity.
- Mounted volumes.
- Namespace and security options.
- Restart and network configuration.

Potential concerns:
- Privileged containers without a justified need.
- Excessive capabilities.
- Sensitive host mounts.
- Unnecessary public port publishing.
- Containers running as root where avoidable.
- Weak isolation or unsafe runtime options.

### 3.7 Deployment configuration

Information to collect:
- Service definitions.
- Container orchestration files.
- Relevant environment variable names, not secret values.
- File permissions.
- Deployment topology.
- Application-to-proxy relationships.

Secrets must be redacted. The inspection agent should not return private keys, tokens, passwords, or complete secret-bearing environment files.

## 4. Evidence model

Each observation should contain:

```json
{
  "observation_id": "obs_example",
  "category": "network",
  "target_id": "deployment_example",
  "source": "approved_inspection_operation",
  "observed_at": "timestamp",
  "summary": "A service is listening on a network interface",
  "details_redacted": {},
  "limitations": []
}
```

Each finding should reference one or more observations and include:

- Finding identifier.
- Category.
- Affected asset.
- Description.
- Evidence references.
- Severity.
- Confidence.
- Potential impact.
- Whether further investigation is required.
- Suggested remediation.
- Verification procedure.

## 5. Inspection command policy

The inspection agent should use a controlled command catalogue.

Each operation should define:
- Operation identifier.
- Allowed executable or API.
- Validated argument schema.
- Required permissions.
- Timeout.
- Output size limit.
- Data-redaction rules.
- Whether network access is required.
- Risk classification.

Avoid accepting arbitrary shell strings from an LLM. Prefer predefined operations with typed arguments.

## 6. Target authorization

Before inspection:
- The user must demonstrate authority over the target.
- The target identity must be verified.
- The allowed inspection scope must be recorded.
- The agent's permissions must be limited.
- The user must be able to revoke access.
- All actions must be attributable to a run and user.

GitHub authentication alone is not deployment authorization.

## 7. Safe execution

- Start with read-only inspection.
- Use a dedicated low-privilege account where possible.
- Restrict filesystem visibility.
- Apply command and execution timeouts.
- Limit output size.
- Redact secrets before data leaves the target.
- Log operation metadata and outcomes.
- Do not perform destructive tests.
- Do not change production configuration without explicit approval.

## 8. Validation after remediation

Infrastructure remediation should be validated using the same relevant evidence source where possible.

Examples:
- Reinspect the service's bind address after a port-exposure change.
- Reinspect effective proxy configuration after a proxy change.
- Perform controlled endpoint checks after rate-limit changes.
- Reinspect container configuration after privilege changes.
- Recheck relevant DNS answers after DNS changes.

If the system cannot perform the required check, the result must be marked unverified or inconclusive, not passed.
