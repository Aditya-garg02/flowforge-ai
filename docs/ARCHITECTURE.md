# Architecture

```mermaid
flowchart LR
    Browser[React console] -->|Same-origin /api/v1| Proxy[Nginx HTTPS or Vite]
    Proxy --> API[FastAPI routes and dependencies]
    API --> Services[Account and workflow services]
    Services --> Repositories[SQLAlchemy repositories]
    Repositories --> PG[(PostgreSQL)]
    API -->|Auth throttling and readiness| Redis[(Redis)]
    Alembic -->|Schema migration| PG
    PG -->|Runs, checkpoints and dispatch intents| Scheduler[Orchestrator and outbox relay]
    Scheduler -->|Dispatch keys| Redis
    Redis -->|Celery deliveries| Worker[Scalable Celery workers]
    Worker -->|Leases, outcomes, logs and heartbeats| PG
    Worker -->|Allowlisted HTTPS| External[External APIs]
```

## Boundaries and data ownership

- `backend/app/api` defines the HTTP surface, parses requests, and resolves identity, workspace membership, and write permissions. Pydantic schemas define the API contract. Structured error responses carry a request ID and omit submitted values.
- `backend/app/services` implements business rules and transaction boundaries. `backend/app/repositories` holds scoped storage queries. `backend/app/models.py` declares the SQLAlchemy mappings, and `backend/migrations` owns database changes.
- `frontend/src` uses React Router for pages, TanStack Query for API state, Zustand for layout and toasts, and Recharts for daily activity. The browser uses a relative `/api/v1` path and a server-managed session cookie.
- PostgreSQL stores users, memberships, sessions, workflow drafts, immutable definitions, run and task state, node logs, and workflow audit events. Execution foreign keys bind the run to both its workspace workflow and its specific published version.
- Redis maintains transient authentication counters and carries Celery task messages. Compose keeps Redis and PostgreSQL on the application network. In development Nginx and the API publish on host loopback. The production overlay publishes only Nginx on the selected interface, mounts TLS certificates read-only, and uses a separate ingress network.

The hosted portfolio profile retains the same data ownership and execution engine. A single free Render web instance runs Nginx, the API, scheduler, one Celery worker and a loopback Redis broker. Neon PostgreSQL owns durable state through a direct certificate-verified TLS connection. The scheduler polls every two seconds in that profile. The distributed Compose defaults and optional private telemetry remain available for self-hosted deployments. [Hosted deployment](DEPLOYMENT.md#cloud-hosted-demo)

## Authorization and mutations

Registration writes the user, personal workspace, owner membership, and initial session in one transaction. Login issues a fresh random token and revokes the prior browser token when present. The database stores the SHA-256 digest and an absolute UTC expiry. See [security](SECURITY.md) for the cookie and origin controls.

Workspace membership checks gate each workspace request. Owners and editors can mutate drafts. Viewers can read them. Queries match both workspace and workflow IDs and filter out deleted drafts. Patch and delete lock the matching PostgreSQL row. Each effective create, update, and delete commits with its audit event. Deletion marks the draft removed and preserves its identifier for history and future execution references.

## Dashboard and startup

The dashboard combines PostgreSQL workflows, executions, retries, duration percentiles, recent activity, and worker availability with a selected UTC date window. Compose starts PostgreSQL and Redis, applies reviewed Alembic revisions, and then starts the API, workers and console. Liveness checks the process independently of dependencies. API readiness requires the exact Alembic head shipped with the application and a Redis ping.

## Shared DAG engine

`backend/app/engine` holds the contracts, adjacency-list graph, state machines, node registry, and HTTPS transport. The Phase 2 local executor remains available in the codebase for regression tests. The default stack uses the same graph compiler, dependency value resolver, and node-attempt evaluator in its scheduler and workers.

Publishing locks the parent workflow while allocating the next version number. The API provides new versions and reads, and a database trigger protects published rows from mutation and removal. Version selection and workflow inputs are persisted at enqueue time. The console polls execution details while the run is active and shows task logs and outputs. Workspace memberships govern reads, and editor or owner access governs publishing, starting and cancelling.

### Dependencies, state, and ordering

- Definitions can have multiple roots and sinks in one weakly connected graph. Kahn’s algorithm produces a topological order. If ordering stalls, DFS returns a cycle path that includes the closing edge. Compilation checks endpoints, output ports, branch selectors, incoming connection counts and named workflow output bindings.
- A node becomes eligible once every incoming edge’s predecessor has reached a terminal state. Successful predecessors contribute values from the named output port. A `conditional` contributes only on edges whose `when` value matches its result. A dependent task with zero active successful inputs becomes skipped. A `merge` reads all available inputs in edge declaration order. On an object merge, the last edge wins for duplicate keys. A task failure makes the run fail even when independent tasks or a join with other successful inputs can finish.
- Higher priority values dispatch first when waiting work is eligible. Configured timeouts cover each node attempt. Outputs depend on edge order and values, while completion times depend on runtime effects.
- Runs move through pending, running, and paused states and finish as succeeded, failed, or cancelled. Tasks move through pending, ready, running, and retrying to succeeded, failed, skipped, or cancelled. A retry increments the logical attempt number. Explicit repair may reopen a failed run and reset eligible terminal tasks. Regular state transitions leave terminal states intact.

### Complexity

With `V` nodes and `E` edges, graph construction, Kahn sorting, DFS cycle detection, and connectivity checking take **O(V + E)** time and space. DFS uses **O(V)** stack space, with a 150-node graph limit. Each distributed reconciliation pass scans the graph and task state in **O(V + E)** time and uses **O(V + E)** space plus JSON data. Indexed database queries page due runs and select dispatch rows by priority. Prerequisite values come from durable checkpoints in edge declaration order.

## Phase 3 distributed execution

1. The API inserts the run and pending logical tasks together. The scheduler reconciles due runs under PostgreSQL row locks. For each newly ready task it inserts a `task_dispatches` row in the same transaction. The row ID is the stable message idempotency key for that attempt. [PostgreSQL row locking](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE)
2. The outbox relay publishes only current, unclaimed attempts for running executions and records a successful publish afterward. A crash before commit can publish the same key again. An unclaimed attempt is republished after `ENGINE_REPUBLISH_SECONDS`, including when Redis loses a previously published message. Redis holds transport state and discards Celery results. [Celery Redis transport](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html)
3. A worker receives the dispatch key and atomically claims the matching ready attempt, records its worker incarnation and lease, and loads input from that run's committed checkpoints. Duplicate deliveries cannot claim a second time. Workers acknowledge deliveries after the task function returns. The broker uses capability queues for compute and HTTP, ten priority levels within a queue, and a prefetch multiplier of one. [Celery routing and Redis priorities](https://docs.celeryq.dev/en/stable/userguide/routing.html#redis-message-priorities)
4. The worker renews the lease during execution. Logging and result commits verify the current attempt, worker incarnation, unexpired lease and run state. The run lock serializes competing state changes. On success the same transaction saves the output checkpoint, closes the dispatch, and wakes the scheduler. A stale worker cannot overwrite a newer attempt or a cancellation.
5. The scheduler reaps expired leases and applies the same retry budget used for transient node failures. Retry eligibility and jittered exponential backoff persist in PostgreSQL. Exhausted or permanent failures close the attempt and record a dead letter. Independent paths can continue, and failed-only dependents become skipped. A new worker receives a new attempt key after recovery.

Pause prevents new claims and lets already leased tasks finish or expire. Resume makes unclaimed intents publishable again. Cancel atomically closes open dispatches and marks unfinished tasks cancelled. Workers notice the lease revocation and stop cooperative tasks. **Exactly-once external side effects cannot be guaranteed without cooperation from the external service.** Started HTTP mutations and communication tasks are treated as non-replayable, including during manual repair. Manual retry reuses unaffected checkpoints and resets the failed nodes and their downstream closure so joins consume fresh outputs.

Worker heartbeats and queue capabilities are persisted per process incarnation. A heartbeat deadline determines availability independently of task leases. Deployment operators with an owner or admin role in the selected workspace can drain assignments through a durable audited flag. The worker stops consuming its queues while its existing leases finish. The queue console counts workspace dispatch records. The stack uses one scheduler service by default. It can restart without losing its scheduling or dispatch state.

## Phase 4 visual authoring and connectors

The React Flow canvas projects the revisioned draft into interactive nodes and edges. Position and label metadata travel with exported JSON and published snapshots. PostgreSQL serializes the compare-and-set draft update against its workflow row. A stale revision returns HTTP 409. Published versions still use the immutable Phase 2 table. The inspector consumes configuration, input, output, category, trigger, and testability metadata from the Python registry. [React Flow TypeScript guide](https://reactflow.dev/learn/advanced-use/typescript)

Local graph validation checks node availability, connections, configured ports and branches, arity, required configuration, connectivity, cycles, and output bindings. The API compiles the graph at validation, publish, and enqueue. The structural passes traverse adjacency lists in **O(V + E)** time and space. Configuration inspection also depends on the number and size of fields. Browser history keeps up to 70 prior draft snapshots. Dagre runs layered layout separately from the engine’s topological scheduling.

A named Switch contributes values only on edges whose branch equals its result. Join behavior follows the same successful-input rules as boolean conditionals. Manual execution activates manual and general roots. A version-pinned webhook or schedule activates its deployed trigger and general roots, and other trigger roots become skipped. The scheduler advances due schedule timestamps in the enqueue transaction. Missed intervals coalesce into one run.

The worker records the values delivered to each claimed node, alongside its outcome and logs. Generated files stage in the attempt and commit with its fenced checkpoint. Workspace file entries and uploads are scoped to the workspace and stored in PostgreSQL. Version definitions store a credential alias. The worker resolves its secret at execution time. See the [node library](NODE_LIBRARY.md) and [security controls](SECURITY.md).

## Phase 5 live and operational projections

An authenticated WebSocket projects PostgreSQL run, task, dispatch, and recent log state at one-second intervals. Each connection carries a monotonic frame sequence and refreshes workspace authorization with each read. Browser reconnection restores the baseline via REST. The projection leaves the existing authoritative state transitions and transactional outbox in place. The dashboard aggregates durable executions and uses the existing worker heartbeat store for current worker availability.

For each schedule, a persisted UTC cursor records the next occurrence. Cron evaluation uses the configured local time zone. The scheduler acquires the workflow row and then the trigger row, rechecks eligibility, inserts the unique occurrence receipt, advances the cursor, and writes the execution in one transaction. Webhook requests use the same lock order and the existing idempotent enqueue path. [Operational controls](OPERATIONS.md)

## Phase 6 advisory AI and bounded agents

The provider interface unifies JSON outputs, token usage, deadlines, health, and tool calls. The API resolves provider and credential aliases from deployment configuration. Workers use the same resolver for AI nodes. Neither workflow graphs nor browser settings can choose arbitrary outbound endpoints.

Generation passes the model the actual registered node contracts and validates the completed proposal with Pydantic and the DAG compiler. Draft saving is a separate authorized action. Diagnosis supplies redacted inputs and returns a reviewable diff. Deterministic optimization examines dependency layers and reachability plus observed task durations. Reachability sets can use **O(V²)** space and take **O(VE)** time in the worst case. The 150-node workflow limit bounds this analysis.

Agent versions are protected from updates in PostgreSQL. A run pins a version and persists its approved tool state and usage. An approval transitions a waiting run under a row lock. A tool call can only invoke a predefined, scoped read operation after argument validation and approval when required. Workflow generation and model-assisted decisions are separate from scheduler authority. [AI Studio guide](AI_STUDIO.md)

## Phase 7 workspace and integration platform

Team memberships extend the existing workspace predicate into owner, admin, editor, operator, and viewer permissions. Invitations bind a hashed one-time code to a workspace, email, role, and expiry. Accepting an invitation locks the workspace and invitation row before changing membership. Workspace-issued API keys store only digests. The dependency intersects a key's explicit method-and-route scope with its issuer's current membership. Redis provides bounded admission and PostgreSQL records request metadata.

The vault stores opaque AES-GCM payloads scoped to an alias and revision. The API and workers resolve the key ring from deploy-time settings. HTTP integrations pass through the guarded public resolver, and workspace database connections are restricted to operator-approved host and port pairs. Existing deployment aliases remain available when the workspace has no vault entry of that name. A revoked row blocks fallback.

A human gate writes one approval per task and attempt while holding the existing run lock. The scheduler waits at the gate without creating a worker dispatch and releases only successful approved checkpoints. Cancellations and retries share the same run lock, and a retry uses a different attempt. The curated marketplace compiles templates through the normal registry and saves imported graphs as new drafts. [Platform guide](PLATFORM.md)

## Phase 8 telemetry and isolation

The API records counters and latency histograms by route template. Indexed PostgreSQL projections expose current queue, worker, database, and recent outcome and duration gauges without adding a new authority for execution state. The API stores request correlation and a sampled W3C trace parent with a run. Workers attach the parent to their attempt spans after the normal fenced claim. JSON access records and spans exclude submitted values. [Telemetry setup](OBSERVABILITY.md)

The Compose proxy re-resolves the API through Docker's internal DNS after container replacement. Its readiness check traverses the same upstream network path as console requests. [Nginx upstream name resolution](https://nginx.org/en/docs/http/ngx_http_upstream_module.html)

The lab runs the same API, scheduler, and workers in a separate Compose project and database. PostgreSQL persists experiments and their linked executions. A transaction advisory lock admits one active experiment, and the scheduler submits bounded batches under the experiment row lock. Cancellation uses the existing execution lock and marks durable attempts as cancelled. Docker fault injection is a host-side operation with an explicit lab designation check. [Lab boundaries](OBSERVABILITY.md)
