# System design

FlowForge executes versioned, typed workflow graphs across independently running workers. Interactive authoring and operations run through the same-origin API. The execution engine remains usable with an empty AI provider configuration.

```mermaid
flowchart LR
    User[Browser] --> Edge[Nginx development or HTTPS]
    Edge --> API[FastAPI]
    API --> PG[(PostgreSQL)]
    API --> Redis[(Redis)]
    PG --> Scheduler[Scheduler and outbox relay]
    Scheduler --> Redis
    Redis --> Worker[Celery workers]
    Worker --> PG
    Worker --> External[Allowlisted services]
    API --> Prometheus[Prometheus]
    Prometheus --> MetricsUI[Prometheus query and alerts]
    API -. OTLP .-> Jaeger[Jaeger]
    Worker -. OTLP .-> Jaeger
    Lab[Dedicated lab] --> LabData[(Separate database and broker)]
```

## End-to-end sequence

1. An authenticated editor saves a draft using its revision. Publishing checks the graph and acquires a lock on the workflow before allocating an immutable version number.
2. An operator, webhook, or schedule enqueues a run and logical tasks in PostgreSQL. A caller may supply an idempotency key. A schedule records its occurrence alongside the run.
3. The scheduler reconciles ready nodes with the graph and committed checkpoints. It writes dispatch intents transactionally. The relay publishes a dispatch identifier to Redis and records when it sent it.
4. A worker atomically claims the current attempt, reads inputs, and starts a lease. Before writing logs, outputs, or files it proves that it still owns the attempt. It renews leases while the task is active.
5. PostgreSQL stores attempt outcomes and closed delivery records. The scheduler releases successors, persists terminal outcomes, or creates a retry after an eligible failure. The monitor projects those records over REST and authenticated WebSockets.

## Invariants and failure modes

| Invariant | Consequence |
| --- | --- |
| A run pins one workflow version | Draft edits and later publishes cannot alter a running graph. |
| PostgreSQL owns progress and dispatch intent | Redis loss can delay work. The relay resends open, unclaimed intents after the redrive interval. |
| Each worker write checks the current attempt and lease | A delayed or restarted worker cannot overwrite a newer result or a cancellation. |
| A join waits for terminal predecessors | Only active successful outputs participate, in edge order. Independent runnable branches can finish after another branch fails. |
| Role and workspace checks occur on the server | Client navigation, names, workspaces, or resource UUIDs cannot confer mutation authority. |
| External actions follow node replay policy | A timeout or crash can leave an external effect whose result is unknown. FlowForge withholds automatic replay for unsafe started operations. |

Delivery is at least once. An operator can pause new claims, resume from checkpoints, cancel remaining work, or retry an eligible failed section. A PostgreSQL lease and an application attempt fence govern local commits. Exactly-once effects on third-party systems require a contract with those systems.

## Capacity and trade-offs

The graph compiler validates typed ports, builds forward and reverse adjacency lists, and applies Kahn’s topological ordering. Construction and traversal take O(V + E) time and space. Cycle diagnosis uses DFS over unresolved graph nodes. A graph is limited to 150 nodes and 512 edges. The scheduler adds database queries and checkpoint processing to these graph costs.

One scheduler is the default. Row locking and durable keys protect concurrent reconciliation, while a single PostgreSQL writer remains the main throughput and availability dependency. Redis priorities are best effort. Logs, outputs, uploads, and file artifacts kept in PostgreSQL simplify recovery and consume database storage. WebSocket snapshots favor reconnectability and clear scope at the cost of periodic database reads. The supplied HTTPS Compose configuration runs on one host. [Architecture details](ARCHITECTURE.md) · [Benchmarks](BENCHMARKS.md) · [Deployment](DEPLOYMENT.md)
