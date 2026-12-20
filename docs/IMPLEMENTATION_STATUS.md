# Implementation status

## Phase 1

| Area | Delivered behavior |
| --- | --- |
| Accounts | Email and password registration, sign-in, sign-out, and session lookup. Registration provisions a personal workspace. |
| Workspace isolation | Membership-gated resource access. Owners and editors can update drafts, and viewers have read access. |
| Workflow management | Searchable, paginated listing, draft detail, create, edit, and confirmed soft delete. |
| Dashboard | Current draft count, seven UTC dates of create/update/delete activity, and recent workflow audit entries. |
| UI | Responsive dark console, collapsible sidebar, keyboard command palette, accessible form controls, busy and empty states, and feedback toasts. |
| Persistence | Initial Alembic revision for identity, sessions, workspaces, workflow drafts and versions, executions, tasks, and audit events. |
| Local infrastructure | Docker Compose, PostgreSQL, Redis, Nginx, health checks, development environment setup, and build and test automation. |

## Phase 2

| Area | Delivered behavior |
| --- | --- |
| DAG | Adjacency lists, topological ordering, cycle paths, dependency and port validation, multiple roots, deterministic join ordering, and conditional skip propagation. |
| Runtime | Separate local worker, bounded concurrency, priority and timeout controls, configurable retries for transient failures, checked run and task transitions, and cooperative cancellation. |
| Versions and data | Append-only versions protected in PostgreSQL, typed workflow input and output contracts, and persisted run and task data and structured logs. |
| Nodes | Manual trigger, HTTPS request, data transformation, conditional branch, filter, merge, delay, JSON transformation, aggregation, and logging. |
| Console | Publish JSON definitions, load sample workflows, inspect versions, start runs, view history and task logs, and cancel active executions. |

## Phase 3

| Area | Delivered behavior |
| --- | --- |
| Distributed runtime | Redis-backed Celery broker, scalable prefork workers, capability routing, worker concurrency limits, and best-effort priority within each queue. |
| Durable dispatch | Transactional outbox, redrive of unclaimed messages, dispatch idempotency keys, optional API start keys, and atomic claim and result transitions. |
| Recovery | Per-attempt leases, stale-result fencing, jittered retries, PostgreSQL dead letters, and safe recovery after worker or scheduler loss. |
| Run control | Pause and resume, cancellation, manual task and section retry, and reuse of unaffected output checkpoints. |
| Operations | Worker registration and heartbeats, operator drain and resume, queue and dead-letter views, attempt assignments, and workspace execution history. |

## Phase 4

| Area | Delivered behavior |
| --- | --- |
| Canvas | React Flow editing with a searchable library, handles, branch labels, editable connections, selection, duplication, copy/paste, undo/redo, shortcuts, minimap, zoom, and Dagre layout. |
| Workflow editing | Schema-based configuration, incomplete drafts with optimistic autosave, manual save, immutable version history and restoration, draft duplication, and JSON import/export. |
| Validation and runs | Immediate graph checks, authoritative server compilation, local node tests, run controls, polling-based node status, saved node inputs and outputs, and downloadable artifacts. |
| Triggers | Scoped webhook deployments with token rotation and optional idempotency, plus persisted fixed-interval schedules with missed-interval coalescing. |
| Library | Manual, webhook, schedule, logic, data, HTTP, database, file, and communication handlers. [Node catalog and setup](NODE_LIBRARY.md) |

## Phase 5

| Area | Delivered behavior |
| --- | --- |
| Monitoring | Authenticated workspace-scoped WebSockets, ordered snapshots, reconnect and REST recovery, run progress, node status, worker attempts, logs, timelines, and execution controls. |
| Scheduling | Five-field cron, daily/weekly/monthly presets, time zones and date windows, previews, enablement, missed and overlap policies, and persisted occurrence history. |
| Webhooks | Versioned URLs, configurable methods and mapping, bearer secrets, Redis limits, durable idempotency and delivery history, and asynchronous responses. |
| Operations | Scoped PostgreSQL metrics for executions, percentiles, retries and work in progress, plus deployment worker availability, date filters and execution trends. [Operations guide](OPERATIONS.md) |

## Phase 6

| Area | Delivered behavior |
| --- | --- |
| Providers | Optional OpenAI-compatible and Ollama adapters, operator credential aliases, model selection and health, streamed provider responses, typed validation, token usage and configurable estimates. |
| Workflow Studio | Registry-based proposals, graph validation, bounded repair, preview and editing, draft-only saving, deterministic optimization and optional AI explanations. |
| Agent Studio | Immutable agent versions, scoped tool allowlists, structured output, budgets, explicit approval and rejection, history, and decision logs. |
| Execution AI | Five provider-backed workflow nodes and failure diagnosis with redacted excerpts and a reviewable diff. [AI configuration and limitations](AI_STUDIO.md) |

## Phase 7

| Area | Delivered behavior |
| --- | --- |
| Integrations | Setup and connection checks, reusable GitHub, Gmail, Slack, Discord, Sheets, SQL, REST and AI connectors, and optional portfolio adapters mapped to locally inspected contracts. |
| Vault | Workspace-bound AES-GCM ciphertext, operator-managed keys, rotation and re-encryption, revocation, aliases, and redacted exports, logs, and AI input. |
| Workspaces | Personal and team workspaces, five roles, email-bound invitations, administrative audit history, and session revocation. |
| Approvals | Persisted workflow gates with approver role checks and checkpoints scoped to each attempt. |
| Templates | Twelve curated executable definitions with preview, search, categories, required setup, and import as draft. |
| Developer platform | Swagger and OpenAPI, scope-checked expiring API keys, Redis limits, usage history, webhook signing and built-in Python and TypeScript clients. [Platform guide](PLATFORM.md) |

Phase 7 verification covered 60 PostgreSQL and Redis tests, 10 isolated distributed-execution tests, and 11 Chromium tests. Both SDKs exercised the running REST API. Live workers ran CSV cleaning, PDF extraction, aggregation, the inactive conditional alert branch, and scheduled PDF generation. The optional live Ollama test requires a configured model and was skipped.

## Phase 8

| Area | Delivered behavior |
| --- | --- |
| Metrics | Bounded Prometheus HTTP metrics and cached PostgreSQL runtime gauges, native metric queries and alerts, and workspace-scoped FlowForge dashboards. |
| Correlation | Structured API, proxy, scheduler, and worker logs. Request IDs and sampled OTLP traces connect initiating API calls to durable worker attempts. |
| Lab | A separately deployed, administrator-only synthetic lab with persisted progress and results, bounded workload admission, cancellation, and host-side worker and scheduler fault injection. |
| Benchmarks | Reproducible Locust traffic and Python workload comparisons, recorded observations, percentile and recovery measurements, Markdown reports, and charts. |
| Test coverage | PostgreSQL lab authorization and lifecycle checks, redaction and correlation tests, frontend component tests, independent lab browser tests, and expanded GitHub Actions checks. [Operations and verification](OBSERVABILITY.md) |

The local verification passed 65 PostgreSQL and Redis tests, 10 isolated distributed-execution tests, 12 main-stack Chromium tests, one isolated lab Chromium test, and two frontend component tests. The running telemetry stack showed Prometheus scrapes, two provisioned Grafana dashboards, and an API-to-worker Jaeger trace. Verification caught a missing metric prefix, a stale Nginx upstream after API replacement, and a UUID conversion failure in the lab grant command. The final suites passed after those fixes. The optional live Ollama test was skipped because no model was configured.

The isolated lab completed the 1,000-task and 10,000-task backlog trials with zero task failures. Separate trials verified worker termination and recovery, scheduler restart, and sequential retry exhaustion. Locust recorded 603 requests and zero failures on the designated lab API. [Benchmarks and raw measurements](../benchmarks/results/README.md)

## v1.0 release candidate

The release-preparation pass completed a frontend visual-system refinement across the shell, dashboards, builder, studios, operations pages, and responsive states. The redesign is tokenized in the existing stylesheets and preserves route/API behavior. TypeScript, ESLint, component tests, production build, PostgreSQL/Redis tests, and live screenshot capture passed. The rebuilt-container browser run passed 13 tests, the isolated analytics rerun passed after hardening its asynchronous aggregate wait, and a later run was interrupted by Docker Desktop becoming unavailable. Those results are recorded in the release audit without presenting the interrupted run as clean.

The release audit hardened worker control, webhook authentication, upload handling, secret redaction, and state freshness under competing transactions. It also added exact migration readiness, self-service signup configuration, and a consistent light theme with persisted workspace context. The production Compose overlay serves HTTPS through Nginx and isolates runtime database permissions from migration ownership. Operators provision the certificate chain and private key through a read-only mount. The release evidence includes real console screenshots and a single-host validation report. [Release audit](RELEASE_AUDIT.md) · [Deployment](DEPLOYMENT.md)

The owner approved retirement of Grafana and its bundled datasource plugins during release security review. The source-built Prometheus query and alert console, Jaeger trace search through its UI and stable v3 API, and FlowForge application dashboards remain part of the delivery. Production settings enforce HTTPS origins, secure cookies and separate generated database/broker passwords. API documentation uses pinned local Swagger assets. [Step 1 security review](PUBLICATION_SECURITY_REVIEW.md) · [Observability](OBSERVABILITY.md)

## Hosted portfolio demo

The source repository was published and the Render free-tier demo deployed on 2026-12-20. The hosted console, authentication and actual nine-task workflow execution were verified through its public HTTPS endpoint. The profile uses a single Render web instance with the existing API, scheduler, one Celery worker and loopback Redis, backed by a free Neon PostgreSQL 17 database with a verified TLS runtime connection. The original Render database was migrated with matching signatures for all 27 tables and 142 rows, and its connection was cleared from the service. Existing-account login, original execution inspection, new real execution, visual builder, webhook and interval scheduling all passed on the final Neon-only deployment. External integrations, AI providers, and the systems lab are intentionally unconfigured or disabled in the demo. [Live demo](https://flowforge-ai-demo-icmd.onrender.com) · [Deployment limitations](DEPLOYMENT.md#cloud-hosted-demo)

## Current limits

- Workflow input and output contracts use top-level named fields and JSON types. Draft conflicts surface at save time. Live streams carry a bounded recent window and resynchronize current state after interruption.
- External webhook senders need separately configured HTTPS ingress. Webhook delivery history records accepted and duplicate requests. Cron catch-up is bounded to 24 hours.
- Dispatch is at least once. Exactly-once external side effects require cooperation from the external service. Started HTTP mutations and communication tasks are protected from replay.
- HTTP nodes require allowlisted public HTTPS hosts on port 443. Workspace database connections require an operator-approved destination. Legacy environment aliases remain supported.
- Workspace file storage has a 50 MiB quota and the console lists its 100 most recent files. Retention and deletion controls remain future work.
- All new accounts receive one personal workspace and may create teams. Invitation codes are shared by the inviter. Account recovery, email verification, and external identity providers remain future work.
- External AI availability depends on configured models. AI output is validated, and diagnosis and optimization are advisory.
- The lab simulates network delay with bounded task sleeps. Local traces are ephemeral. Prometheus counters reset when the API restarts, and local benchmark rates depend on host capacity and active services.
- External connectors need real credentials, authorization, and endpoint configuration. The portfolio adapters follow local contracts and require verification against an actual deployment.
- The development Compose file supports local verification. The HTTPS overlay is a single-host candidate with external operational acceptance still pending. [Security and deployment boundaries](SECURITY.md)

See the [development guide](DEVELOPMENT.md) for repeatable verification and the [roadmap](ROADMAP.md) for future scope.
