# Roadmap

| Phase | Planned scope |
| --- | --- |
| **1 · Foundation** | Identity and sessions, personal workspaces, workspace-scoped draft CRUD, audit events, dashboard, migrations, and local infrastructure |
| **2 · Local workflow execution** | Delivered DAG validation, typed node registry, immutable versions, bounded local execution, conditional and parallel paths, persisted state and logs, cancellation, and a JSON definition and execution console |
| **3 · Distributed execution** | Delivered Celery and Redis dispatch, durable outbox, worker leases and recovery, distributed retries, pause/resume and checkpoint repair, and operations views |
| **4 · Visual builder and node library** | Delivered the React Flow canvas, schema-based editing, draft revisioning, JSON interchange, node tests, run inspection, new node connectors, and durable webhook and interval triggers |
| **5 · Monitoring and operations** | Delivered execution WebSockets and timeline, cron deployments, mapped asynchronous webhooks, trigger history, and an operational dashboard |
| **6 · AI assistance** | Delivered optional OpenAI-compatible and Ollama providers, enabled AI nodes, schema-validated proposals, versioned agents with scoped approved tools, error diagnosis, and graph optimization |
| **7 · Integration and developer platform** | Delivered encrypted workspace connections, team membership and invitations, approval nodes, a curated template gallery, scoped API keys, audit and usage views, and SDKs |
| **8 · Observability and systems lab** | Delivered Prometheus metrics and alerts, Jaeger execution tracing, structured service logs, isolated synthetic workload experiments, benchmark artifacts, and extended test automation. Grafana was retired during release security review. |
| **v1.0 release candidate** | Audited the eight phases, tightened worker and webhook controls, added single-host HTTPS deployment with separate database roles, and passed the edge and distributed verification gates. The release retains source-built Prometheus and Jaeger. The public portfolio demo runs on free Render and Neon services. [Release audit](RELEASE_AUDIT.md) |

Future work includes identity providers, account recovery, notification delivery for invitations, hosted telemetry retention, sustained performance tests, and target-environment availability and recovery qualification.

The execution engine consumes validated, versioned definitions. AI providers will propose or explain workflows through explicit interfaces. Each phase should ship tested vertical slices with migrations, UI and API integration, and an updated [implementation status](IMPLEMENTATION_STATUS.md).
