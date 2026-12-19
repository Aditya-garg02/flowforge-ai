# Database schema

PostgreSQL 17 owns durable state. SQLite supports individual unit tests. Features that depend on row locks, advisory locks, or PostgreSQL-specific queries are verified in PostgreSQL. Alembic manages schema history. The candidate uses `20261216_0008` and readiness checks the exact revision.

| Table | Responsibility |
| --- | --- |
| `users`, `user_sessions` | Canonical accounts, Argon2id hashes, expiring sessions, and session-token digests. |
| `workspaces`, `memberships`, `workspace_invitations` | Personal and team workspaces, unique workspace-member pairs, roles, and expiring hashed invitations. |
| `workflows`, `workflow_versions` | Scoped workflow metadata, logical deletion, revisioned drafts and append-only published graph snapshots. |
| `executions`, `task_executions` | Version-pinned runs, start idempotency, request and trace correlation, task state, retries, checkpoints, inputs and outputs. |
| `task_dispatches`, `task_logs`, `worker_presence` | Per-attempt outbox and delivery state, lease fences, dead letters, structured node logs, and worker heartbeats. |
| `workflow_triggers`, `trigger_receipts`, `workflow_approvals` | Version-pinned webhook and schedule deployments, occurrence deduplication, and approval decisions bound to a task attempt. |
| `vault_entries`, `workspace_files` | Versioned encrypted credential envelopes and binary workspace artifacts. |
| `api_keys`, `api_usage`, `audit_events` | Scoped key digests and expiry, route-level request metadata, and administrative changes. |
| `agents`, `agent_versions`, `ai_records` | Scoped agent identities and immutable versions, proposal and agent history, traceable tool decisions, and reported AI usage. |
| `lab_operators`, `lab_experiments`, `lab_executions` | Host-issued lab grants and durable references between synthetic experiments and their workflow runs. |

## Relationship and migration invariants

- Composite foreign keys bind executions and trigger deployments to the correct workflow and version. The start-key uniqueness constraint scopes deduplication to a workflow and workspace.
- Logical task state and individual dispatch attempts are separate. The outbox and lease indexes support redrive, worker lookups, and stale-outcome detection. Foreign keys link approvals, logs, and attempts to their task.
- PostgreSQL triggers protect published workflow and agent versions. The application keeps prior workflow revisions available for pinned runs. A workflow soft delete retains its history.
- Activity and observability queries use scoped timestamps and recent aggregates. PostgreSQL file blobs, execution data, and credential ciphertext are part of backups. Redis transport queues and counters are transient.
- Deployment backups require the matching vault key ring, which lives outside the database. A restore uses the migrator role and recreates application table privileges. [Backup and restore](DEPLOYMENT.md)

The authoritative declarations are in [models.py](../backend/app/models.py) and the [Alembic revisions](../backend/migrations/versions).
