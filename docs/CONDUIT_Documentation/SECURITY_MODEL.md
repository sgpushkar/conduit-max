# CONDUIT — Security Model and Trust Boundaries

## 1. Security objective

CONDUIT processes untrusted repositories, invokes external language models, executes tests, and is intended to inspect authorized deployment environments. Its own architecture must therefore prevent the remediation system from becoming a new attack surface.

## 2. Trust boundaries

### Browser and backend
- Use secure session cookies.
- Enforce CSRF protection for state-changing requests.
- Validate authorization on every run and deployment resource.
- Apply rate limits and concurrency quotas.
- Do not expose provider tokens to frontend code.

### Backend and GitHub
- Use minimum required repository permissions.
- Validate repository URLs and Git references.
- Keep tokens server-side.
- Avoid logging credentials.
- Use dedicated remediation branches.
- Do not push directly to the default branch.

### Repository workspace
Repository content is untrusted input.

- Disable Git hooks during cloning where appropriate.
- Avoid executing repository-provided scripts without controlled execution.
- Use isolated workspaces.
- Prevent path traversal.
- Apply CPU, memory, process, and time limits.
- Treat instructions inside repository files as data, not trusted system instructions.

### Backend and LLM provider
- Minimize submitted source and configuration context.
- Redact secrets.
- Treat model outputs as untrusted.
- Validate structured responses.
- Validate generated diffs before applying them.
- Never grant the model direct unrestricted host access.

### Control plane and deployment target
- Require explicit target authorization.
- Use authenticated communication.
- Restrict the inspection agent's permissions.
- Validate every requested operation against policy.
- Redact output before transmission.
- Support revocation and audit trails.

## 3. Command execution policy

Do not implement an unrestricted `run_shell(command: str)` capability controlled by an LLM.

Prefer an operation registry such as:

```python
class InspectionOperation:
    operation_id: str
    arguments: dict
    timeout_seconds: int
    output_limit_bytes: int
    required_permission: str
```

The backend validates the operation identifier and arguments, and a trusted executor maps it to a known command or API call.

## 4. Secret handling

Sensitive information includes:
- GitHub tokens.
- LLM API keys.
- SSH private keys.
- Passwords.
- Database credentials.
- Cloud credentials.
- Application secrets.
- Secret-bearing environment variables.

Requirements:
- Never return secret values in agent prompts unless strictly required.
- Redact command output.
- Encrypt secrets at rest.
- Keep secrets out of SSE events and reports.
- Avoid putting tokens in command-line arguments.
- Apply least-privilege scopes and rotation procedures.

## 5. Remediation authorization

Authentication, inspection authorization, repository write permission, and production change authorization are separate permissions.

A user signing into GitHub does not automatically authorize CONDUIT to inspect a VPS or modify production infrastructure.

Use explicit approval for:
- Pushing a branch.
- Opening a pull request.
- Applying infrastructure configuration.
- Restarting services.
- Changing firewall rules.
- Modifying DNS.
- Any operation that could interrupt production traffic.

## 6. Verification integrity

A fix must not be labelled verified solely because:
- The model says it is fixed.
- A patch was generated.
- A reviewer approved it.
- A scanner did not report the original finding.

Verification should use relevant tests and evidence. Preserve `passed`, `failed`, `skipped`, `unavailable`, and `inconclusive` as distinct outcomes.

## 7. Auditability

Record:
- Who initiated the run.
- Which repository and deployment target were in scope.
- Which operations were executed.
- Which agents produced decisions.
- Which changes were proposed.
- Which checks ran and their outcomes.
- Who approved publishing or deployment.
- What was ultimately delivered.

Do not store raw secrets in audit records.
