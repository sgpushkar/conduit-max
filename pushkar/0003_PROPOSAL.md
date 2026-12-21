# P06 · Proposed additive migration 0003

Review only. Confirm [0002](0002_PROPOSAL.md) and the Alembic head before creating orchestr/migrations/versions/0003_job_claims.py. The SQLite fixture is disposable. Production uses the existing runs table, revision and run_events.

## PostgreSQL design

* Add nullable cancel_requested_at and automation_revoked_at (timestamptz) to runs. Only authorized policy operations may set these fields. Preserve both across document saves.
* Add job_claims keyed by (user_id, run_id) referencing runs(user_id, id). Include unique job_key, dispatch_due_at, worker_id, lease_until, epoch bigint default 0, and released_at. Use timezone-aware timestamps. Require nonnegative epoch, paired worker and lease values and no active lease after release. Index unreleased dispatch_due_at and lease_until separately. Restrict access to internal services.
* Insert run, first event and job intent together. Dispatch after commit with bounded retry backoff. Keep intent until claim. Reconcile retained arq job keys after crashes and ensure an expired key can be enqueued again. Never use successful enqueue as proof of execution.
* Lock the run then its claim in a consistent order. Check ownership and state against database time, advance epoch on every acquisition and reject live competitors. Require matching epoch, worker, unexpired lease and revision for progress. Renew without changing event order. Commit new state, incremented revision and event together. Allocate event sequence per run under the lock, independent of any historical revision offset.
* Fence saves on cancellation or revocation. Acknowledge cancellation after work stops or reconcile after lease expiry. Release claims at approval waits and terminal states. On recovery check policy, checkpoints and P05 effect receipts before resuming. Never retry ambiguous delivery automatically.

## Rollout and rollback

Drain old writers before enabling claims. Backfill only confirmed queued work under lock. Quarantine ambiguous running jobs for reconciliation. Preserve existing event IDs, terminal history and pending approvals. Validate owner joins, sequence continuity, cancellation and crash recovery with concurrent PostgreSQL sessions and real arq and Redis workers in staging. Enable consumers before producers. For rollback pause dispatch and drain workers, retain rows and policy flags, then resume only with a compatible writer. Avoid destructive downgrade while claims or audit records remain.
