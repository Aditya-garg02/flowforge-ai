# Engineering interview guide

## Why a custom DAG engine?

A workflow is a directed acyclic graph of typed nodes. This gives the platform explicit guarantees for compatible ports, deterministic joins, conditionally active edges, and reproducible, immutable execution inputs. Celery handles asynchronous delivery. FlowForge owns the graph, eligibility, retry and state decisions.

## How do sorting and cycle detection work?

Kahn’s algorithm counts incoming edges, visits zero-in-degree nodes, and decrements their outgoing neighbors. It gives a topological sequence when it visits every node. If nodes remain, DFS tracks the active path and reports the closing back edge. Both traversals use O(V + E) time and space with adjacency lists. A topological order describes safe ordering. It does not require tasks on independent branches to run serially.

## What happens at a conditional join?

Wait until all predecessors are terminal. Apply the edge conditions to each successful predecessor’s output and pass the active values in declaration order. A task with parents and no active successful inputs is skipped. A failed task remains part of the workflow outcome even if other branches continue and a join can use their data.

## Where do concurrency and throttling live?

The scheduler persists eligible attempts and relays their IDs through capability queues. Celery workers use configurable prefork concurrency, priority, and bounded prefetch. Queue depth measures open durable dispatches awaiting claim, including the outbox. A run lock serializes updates to a run. Workers can execute independent nodes concurrently outside that lock. Increasing the worker count eventually shifts the bottleneck to relay throughput, database contention, or connector limits.

## How does a worker crash recover?

A worker records a lease in PostgreSQL when it claims an open dispatch. When the lease expires, the scheduler can enqueue the next attempt for a retryable, replay-safe node with remaining budget. Retries apply persisted exponential backoff and jitter. A stale worker’s outcome fails the attempt and lease checks. Service restarts retain progress in PostgreSQL. Lost broker messages can be redriven from the outbox.

## What is idempotent?

An API start key deduplicates equivalent workflow requests within a workflow and workspace, while a conflicting request returns `409`. The outbox message carries a durable dispatch ID. Redelivering it cannot claim the same attempt twice. Worker commits use transactional fencing. Side effects on a remote service require that service’s own duplicate-detection guarantees. A timeout after an external mutation can leave its result unknown.

## What happens inside a transaction?

Publishing locks the workflow row and inserts a new version number. Enqueue writes a run and its pending tasks together. Reconciliation moves a task to ready and inserts its dispatch intent in the same transaction. A successful attempt closes its dispatch and commits the checkpoint, task output, and any generated artifact together. Outbox publication and PostgreSQL cannot commit atomically with Redis. The application handles the gap with redrive, stable IDs, and claim fencing.

## How would the system scale or fail over?

Start with metrics that distinguish queue wait, work time, worker health, and database connection usage. Compare identical workloads before increasing worker counts. A horizontally scalable worker fleet helps when work dominates. If relay or PostgreSQL dominates, profile claim and reconciliation transactions and reduce lock hot spots before adding orchestration complexity. A multi-host design would require replicated PostgreSQL, a highly available broker, shared observability, deployment coordination, capacity limits, and rehearsed backup recovery. The supplied single-host deployment has not been validated for those guarantees.

## What can you demonstrate?

Publish the [parallel workflow](../frontend/public/examples/parallel-summary.json), inspect its checkpoints and execution timeline, and run the isolated lab’s worker-loss scenario. Explain why the measured 7.86, 15.54, and 17.91 successful tasks per second show diminishing gains on this workload. [Verified benchmark reports](BENCHMARKS.md)
