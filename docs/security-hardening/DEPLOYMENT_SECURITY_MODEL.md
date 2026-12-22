# Deployment security model
22 December 2026 • Local validation only

## Who may do what

The API owns session and admission decisions. Authenticated and guest users can request the bundled fixture during the release hold. A demo never receives a GitHub credential or a deployment target. Manual delivery for eligible pre-existing candidates remains a separate owner-authorized action. No production provider operation was tested. Do not expose the application publicly.

The repository worker and deployment agent are distinct security principals. Only a dedicated, isolated repository test worker may invoke its sandbox runtime. Never grant the deployment agent a Docker socket, Docker group membership, general sudo, a shell or host write access. This milestone does not provision any host agent.

## Repository execution

- Apply the same release revision to API and workers. Stop older worker versions before resuming queued work. Keep both release holds in force. Do not bypass them using a previous build.
- Use an operator-controlled executable search path, private scratch storage and a protected workspace root. Child processes receive platform bootstrap variables and a fresh home. A clone or push has a destination-scoped credential exception. Static analysis and model calls are separate trust boundaries.
- Preinstall reviewed images and dependencies outside any run. The suite has no external network, automatic image pulls or installation phase. A fixed container entry point copies a read-only tracked snapshot into memory. Scripts only run as an unprivileged user in that container.
- Resource limits are one CPU, 1 GiB RAM, 256 processes, 192 MiB workspace and 64 MiB temporary storage. Snapshot limits are 10,000 files, 8 MiB each, 64 MiB total and depth 32. Exceeding limits must prevent verification.
- Do not put secrets in tracked files. Temporary test data is removed on normal exit. Retained application workspaces and model transmissions require separate A11 review. Do not send private source to providers during this hold.

## Infrastructure boundary

Existing operator-provided recordings bind the owner, target, repository, base commit, scope, revision and expiry. New fixture runs cannot select targets. Host evidence is read-only. Recommendations require impact, pre-checks, rollback and manual verification. No live collection, network probing, host remediation or new enrollment authority is introduced.

## Incident and rollback

On unexpected execution, disable admission, stop queue consumers and preserve restricted logs. Reconcile pending GitHub state before considering a retry. Revoke potentially exposed credentials through the provider. Roll back only in an isolated environment with external admission and publication disabled. A rollback must not restore the old host fallback on an exposed worker.

## Outbound network policy

Keep repository workers isolated by default. Before enabling remote access, enforce an operator-managed outbound allowlist for GitHub HTTPS and the designated resolver. Deny internal and metadata networks, record denied connections and verify the policy from the deployed worker. Restrict model traffic separately. Application checks in `security/egress.py` and `services/proc.py` do not configure the host firewall. Validate certificate names and address pinning with the actual Git and TLS builds before enabling remote runs.

## Model disclosure and source retention

Only controlled fixtures are approved during the hold. Keep model credentials unset unless the endpoint and source have explicit approval. Configured endpoints must be trusted HTTPS providers. The application permits up to 65,536 combined prompt characters including finding context, diffs and feedback. It masks recognized credentials and denies common key and environment files. Pattern matching cannot recognize every sensitive value.

Do not persist raw prompts, responses or debug request bodies in logs. Disable provider training and require documented zero retention before approving private source. Keep raw artifacts in the authorized workspace and run store only. Target a maximum of 24 hours for source and diffs, then purge copies and backups under the same policy. Workspace pruning defaults to 24 hours and 25 workspaces. It is opportunistic. Database expiry, backups and provider deletion still require operational evidence. SSE filtering leaves the underlying record intact. Do not treat it as storage sanitization.


## Worker checkpoints

Production ARQ startup requires CONDUIT_CHECKPOINT_DB and CONDUIT_CHECKPOINT_PASSWORD. The former is a JSON object with host, port, database, runtime, migrator and ca_file. Use a direct PostgreSQL endpoint, separate runtime and migrator roles, a trusted CA and verified hostnames. Supply the password through secret management. Do not put secrets in the JSON object. Before deploying, provision tables with coordination.checkpoints.provision under the migration role and grant runtime access to checkpoint data. Do not grant the runtime role schema management rights. The service test uses an ephemeral loopback database and does not validate deployed TLS or grants.

Only routing stage and attempt number enter graph state. Run data, source and evidence stay outside the checkpoint channels. In local development the row-level fixture checkpoints can operate without a graph saver. Drain old workers before rollout. On rollback, stop consumers first and reconcile in-flight claims manually. Do not downgrade workers against active claims.

Recovery requires a trusted run store and the same private worker checkout. The candidate binding is a consistency check, not a signature. Protect the database from unauthorized writes and do not accept checkpoint records from clients. The replacement verifies the base commit, exact tracked diff, checkout fingerprint and persisted run evidence. Unexpected files, changed records or an inconsistent graph stop the run. A passing test checkpoint alone does not grant approval. A local candidate commit must be established before the run can enter manual approval.


## Local agent channel

CONDUIT_AGENT_PREVIEW defaults to false. The preview rejects production and distributed modes. In local single-process mode it accepts only unexpired owner records supplied by the operator. Enrollment requires owner confirmation, a pinned installation ID and a one-time token. Machine credentials use the authorization header. The route rechecks the current record and policy revision. Rotation invalidates the old credential. A stale machine needs owner-assisted rotation. Credentials and registry state are ephemeral. Stop the preview by unsetting the flag and restarting. No host operation is dispatched. Removing a recorded observation grant is separate from revoking a machine credential.


## Local fixture commit recovery

For durable demo runs the worker stages the reviewed paths and creates a Git commit object with the recorded base as its only parent. It saves the object ID with the passing test checkpoint before advancing the candidate branch. Preserve the private checkout, including unreachable objects, through the recovery window.

The replacement checks the saved identity, branch, parent, diff, index and working files. It checks worker ownership and cancellation before updating the branch from the recorded base. If the branch already points to that object, the replacement confirms it without another update. Missing objects or conflicting evidence stop recovery. Success returns the run to manual approval. This procedure grants no permission to publish.
