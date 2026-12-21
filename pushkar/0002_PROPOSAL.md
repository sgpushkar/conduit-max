# P04 · Proposed additive migration 0002

**Design for review only.** No Alembic revision has been created or applied. Confirm that 0001 is still the head before reserving a revision. The existing [runs migration](../orchestr/migrations/versions/0001_runs.py) stores the complete Run in JSONB. [PgStore](../orchestr/app/db/store.py) validates that document on load. Replacing it with the P04 display projection would break active jobs.

## Proposed PostgreSQL changes

| Relation | Additions and constraints |
|---|---|
| runs | Retain id, user_id, state, data and both timestamps. Add revision bigint initially 0 with a nonnegative check, nullable projection_version, display_data JSONB, base_sha, artifact_digest and target_id. Preserve the existing generated commit_sha meaning in Run.data. Add unique (user_id, id) for tenant-bound references. Index (user_id, created_at) and (user_id, target_id). |
| targets | id primary key, user_id, host_label, scope JSONB, scope_revision, permission_mode restricted to read_only, status, credential_hash, capabilities JSONB, confirmed_at, expires_at, revoked_at and last_seen_at. Unique (user_id, id). Reference this pair from runs. Keep revoked rows for audit. Pending registration grants no access. |
| command_logs | user_id, run_id, target_id, request_id, operation_id, policy_revision, status, issued_at, expires_at, finished_at, exit_code, redaction_count and approved evidence references only. Unique (user_id, run_id, request_id). Use a composite foreign key to a unique (user_id, id, target_id) on runs so the operation cannot reference a different target. Require non-null target_id for every operation. Index pending requests by target and expiry. |
| approval_audit | id primary key, user_id, run_id, actor_id, attempt, base_sha, artifact_digest, action, destination, decision, request_id and recorded_at. Unique (user_id, run_id, request_id). Append a separate record for each decision and effect. P05 must claim the intended effect atomically before publication. |
| run_events | user_id, run_id, seq bigint positive, revision, recorded_at, event_type, node, request_id and an allowlisted JSONB projection. Primary key (user_id, run_id, seq). Allocate sequence and save the state revision in one transaction. Use the committed sequence for replay. |

All run children reference runs by owner and run ID. Use matching key types, timezone-aware timestamps and restricted service roles. Foreign keys supplement caller authorization. Restrict audit updates and deletion. Define retention and access for each relation before backfill.

## Protected data boundary

Keep immutable patch bytes encrypted outside display_data, events, logs, reports and prompts. Store only a scoped reference and expiry in display_data. The P04 opaque patch ID is a lookup key. It does not bind proposal content or confer approval. P05 must separately bind the candidate tree, canonical proposal bundle and approval. The artifact service must verify current owner authorization on every read, enforce expiry and support independent key rotation and deletion.

The P04 reader is a display adapter. It cannot reconstruct a private Run or resume graph work. Before production cutover, provide protected storage for all private execution data and remove sensitive fields from ordinary writes. Restrict access to old snapshots and their backups during migration. Adding a safe display column alone leaves the existing raw data risk open.

## Deployment and rollback rehearsal

1. Rehearse against fresh and populated disposable PostgreSQL databases using the direct migration connection from [env.py](../orchestr/migrations/env.py). Record backup restore results, row counts and the current head before changes.
2. Deploy dual readers before enabling new writes. Read versioned display_data when present. For older rows, authorize using the trusted row owner and ID, then pass Run.model_validate to read_history. Only absent schema_version identifies a legacy row. Quarantine malformed or unsupported data without falling back to a weaker interpretation.
3. Backfill by small owner-scoped batches with revision comparisons. Retry a concurrently updated row from a fresh read. Store sanitized failure codes and opaque row identifiers only. Compare state, check counts, limitations and evidence links across old and new views. Never invent timestamps, historical approval or verification proof.
4. Test duplicate requests, foreign-owner links, mismatched targets, revocation, interrupted backfill, event replay and secret canaries across actual database, worker and API connections. Require no raw canaries outside protected storage. Repeat with memory mode and legacy GET clients.
5. Stop new writers before rollback. Drain or isolate incompatible jobs. Retain audit rows and recover compatible readers using the verified backup if necessary. Do not drop evidence tables or re-enable unsafe raw output. Defer any destructive schema cleanup to a separately reviewed decision.

Production acceptance requires review by Pushkar and the affected module owners, migration and restore evidence, storage/key decisions and successful integration tests. Local P04 tests do not exercise PostgreSQL.
