# FlowForge AI

## Project status

This repository publishes the `v1.0.0-rc.1` release candidate and its free hosted portfolio demo. The full self-hosted stack passed PostgreSQL/Redis integration tests, distributed worker recovery tests, frontend checks, and browser verification. All eight scanned production and laboratory image references and the combined demo image reported zero known vulnerability findings at the release review. The self-hosted observability stack uses source-built Prometheus and Jaeger. [Full release audit](docs/RELEASE_AUDIT.md) · [Publication security review](docs/PUBLICATION_SECURITY_REVIEW.md)

FlowForge AI is a self-hosted workflow orchestration platform with a custom Python DAG engine, a React console, and PostgreSQL-backed execution state. Build routine automations, review workflow changes before publication, and inspect the checkpoints, retries, and outputs of each run. AI takes an optional advisory role.

**Live demo — [Open FlowForge AI](https://flowforge-ai-demo-icmd.onrender.com)**

Create a free demo account and try the workflow builder. The public HTTPS deployment uses a Render free web service and a Neon free PostgreSQL database. Both run independently of the developer's computer. The existing data was migrated to Neon and verified against the original database, preserving accounts, workflows and execution history. A synthetic account created before the migration signed in afterward and completed a new nine-node workflow with the expected positive total of `19` and count of `4`. The hosted visual-builder, webhook and interval-schedule checks also passed on the Neon-only deployment.

The free demo sleeps after 15 minutes of inactivity and may take a few minutes to wake. It runs one Celery worker slot, so scheduled work pauses while the service sleeps. Neon Free has no fixed 30-day database expiration. Its current limits include 1 GB of storage per project and monthly allowances of 100 compute-unit hours and 5 GB of public network transfer. Free usage limits can temporarily interrupt service, and local broker data is transient. External integrations and AI providers are unconfigured, and the testing lab is disabled. Use synthetic, non-sensitive data for this demonstration. The full Compose quick start below supports independent distributed workers and the additional infrastructure. [Deployment details](docs/DEPLOYMENT.md) · [Render free-tier limits](https://render.com/docs/free) · [Neon free-tier limits](https://neon.com/docs/introduction/plans)

![FlowForge executive dashboard with synthetic workflow runs](docs/screenshots/dashboard.png)

![FlowForge visual workflow builder showing two parallel branches](docs/screenshots/workflow-builder.png)

Screenshots were captured in the running console using an isolated release stack and generated sample data.

| Execution monitor | AI Workflow Studio |
| --- | --- |
| ![Live task timeline and attempt inspection](docs/screenshots/execution-monitor.png) | ![AI workflow generation and provider settings](docs/screenshots/ai-studio.png) |
| **Template marketplace** | **Responsive light theme** |
| ![Curated workflow template gallery](docs/screenshots/template-marketplace.png) | ![Mobile dashboard in the light theme](docs/screenshots/dashboard-light-mobile.png) |

[Screenshot capture details](docs/screenshots/README.md)

## What you can do

| Area | Capabilities |
| --- | --- |
| Design and publish | Drag and connect typed nodes, validate graphs, import and export JSON, branch and join, version definitions, and reuse 12 curated templates. |
| Execute and operate | Run manually, by cron or interval, or from a webhook. Inspect live WebSocket snapshots, attempt timelines, task logs, output files, queues, and worker heartbeats. Pause, resume, cancel, or retry eligible work. |
| Connect services | Configure scoped database, HTTP, file, and messaging integrations. Store connector credentials in the encrypted vault and approve sensitive workflow steps. |
| Collaborate and extend | Use personal and team workspaces, five roles, invitations, audit events, scoped API keys, OpenAPI, and local Python and TypeScript SDKs. |
| Use AI when configured | Generate draft graphs, get advisory diagnostics, explain optimization findings, and run versioned agents with bounded tools and approvals. |
| Measure and test | Query Prometheus metrics and alerts, inspect Jaeger traces, and run recovery and scaling experiments in a separate administrator-only lab. |

## Architecture

```mermaid
flowchart LR
    User[Browser] --> Edge[Nginx HTTPS]
    Edge --> API[FastAPI]
    API --> PG[(PostgreSQL)]
    API --> Redis[(Redis)]
    PG --> Scheduler[Scheduler and outbox]
    Scheduler --> Redis
    Redis --> Workers[Celery workers]
    Workers --> PG
    Workers --> Connectors[Approved integrations]
    API --> Metrics[Prometheus]
    API -. OTLP .-> Trace[Jaeger]
    Workers -. OTLP .-> Trace
```

The stack uses React, TypeScript, React Flow, Dagre, TanStack Query, Zustand, Recharts, Vite, Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL 17, Redis 7, Celery, Docker Compose, Prometheus, Jaeger, and OpenTelemetry. [System design](docs/SYSTEM_DESIGN.md) · [Database schema](docs/DATABASE_SCHEMA.md)

## Quick start

Install Docker Desktop or Docker Engine with the Compose plugin and use Linux containers. Run commands from the repository root.

**Windows PowerShell**

```powershell
& .\infra\Initialize-DevEnvironment.ps1
docker compose up --build --detach --wait --scale worker=2
```

**Linux or macOS**

```sh
cp -n .env.example .env
chmod 600 .env
# Edit .env and set POSTGRES_PASSWORD and REDIS_PASSWORD to separate random values.
# Use openssl rand -hex 32 to generate each value.
docker compose up --build --detach --wait --scale worker=2
```

Open the [console on port 3000](http://127.0.0.1:3000), select **Create an account**, and enter an email and a password of at least 12 characters. The account starts with a personal workspace. Use `docker compose down` to stop the development stack and keep the database volume. If a port is occupied, update the corresponding `FLOWFORGE_WEB_PORT` or `FLOWFORGE_API_PORT` before starting.

| Settings | Purpose |
| --- | --- |
| `POSTGRES_*`, `REDIS_PASSWORD` | Deployment storage and broker credentials. Keep the values in an ignored environment file or a secret manager. |
| `FLOWFORGE_WEB_PORT`, `FLOWFORGE_API_PORT` | Development loopback ports. Production publishes only the HTTPS edge. |
| `FLOWFORGE_DOMAIN`, `FLOWFORGE_TLS_CERT_DIR` | Production hostname and protected directory containing the matching certificate chain and private key. |
| `SESSION_COOKIE_SECURE`, `SESSION_TTL_SECONDS`, `ALLOWED_ORIGINS`, `REGISTRATION_ENABLED` | Session transport, lifetime, browser origin trust, and signup policy. |
| `ENGINE_WORKER_CONCURRENCY`, `ENGINE_WORKER_QUEUES`, `ENGINE_OPERATOR_IDS` | Worker parallelism and capabilities, with explicit deployment operator identities. |
| `ENGINE_HTTP_HOSTS`, `INTEGRATION_DB_HOSTS`, `VAULT_KEYS`, `VAULT_PRIMARY_KEY` | Connector network allowlists and vault key material. |
| `AI_PROVIDERS`, `AI_CREDENTIALS` | Optional provider configuration and credential references for studios and AI workflow nodes. |

[Development environment example](.env.example) · [Production environment example](.env.production.example) · [Deployment, TLS, migrations, and recovery](docs/DEPLOYMENT.md)

## Run a workflow

1. Create a workflow and choose **Open builder**.
2. Use **Import JSON** with [Parallel summary](frontend/public/examples/parallel-summary.json).
3. Publish a version, then choose **Run** with `{"amounts":[12,-4,7,0]}`.
4. Inspect the two branches and their outputs. This run yields a positive total of `19` and a count of `4`.

Use the [triage example](examples/triage-report.json) for conditional routing and a generated JSON file, or [scheduled totals](examples/scheduled-totals.json) for a schedule and PDF report. [More examples and a PowerShell API walkthrough](examples/README.md) · [Node and connector reference](docs/NODE_LIBRARY.md)

## AI providers and agents

Leave provider settings empty to use the core platform without model access. Configure a reachable Ollama instance or an OpenAI-compatible provider using a vault connection or operator-managed settings. Select a model that supports the operation you need. Review generated graphs before committing them. Agent workflow tools require explicit approval, and agents cannot publish or start workflows. [Provider configuration and AI limitations](docs/AI_STUDIO.md)

## Execution guarantees

PostgreSQL stores the graph version, checkpoints, and transactional outbox. Redis carries dispatch IDs. Workers claim and renew fenced attempts before committing outcomes. The scheduler retries eligible failures with backoff, reconciles stale leases, and redrives lost messages. Queue delivery is at least once. Exactly-once external effects depend on the external system, and started actions with unsafe replay policies require review after an unknown outcome. [Reliability and trade-offs](docs/SYSTEM_DESIGN.md#invariants-and-failure-modes)

## Testing and measured performance

```sh
docker compose --profile test run --rm --build tests
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test:components
npm --prefix frontend run build
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend run test:e2e
```

Start the development stack on the configured port before Playwright. Set `FLOWFORGE_BASE_URL` when it differs from port 3000. [Full verification commands and isolated worker tests](docs/DEVELOPMENT.md)

The release candidate measured **8.54, 15.13, and 22.86 successful tasks per second** on the same 100-task workload with one, two, and four workers. A separate Phase 8 trial with four workers completed **10,000 tasks in 361.83 seconds** with zero task failures. The benchmark record includes Docker Desktop hardware, task settings, timing and resource samples. [Benchmark methodology, charts, and raw data](docs/BENCHMARKS.md)

## API, security, and contribution

- [Swagger UI](http://127.0.0.1:3000/api/docs) and [OpenAPI JSON](http://127.0.0.1:3000/api/openapi.json) on the running development console. The [API reference](docs/API_REFERENCE.md) covers authentication, scopes, errors, WebSockets, and route families.
- [Security reporting](SECURITY.md), [credential and network controls](docs/SECURITY.md), and [local release audit](docs/RELEASE_AUDIT.md).
- [Implementation status](docs/IMPLEMENTATION_STATUS.md), [roadmap](docs/ROADMAP.md), [changelog](CHANGELOG.md), [contribution instructions](CONTRIBUTING.md), and [interview guide](docs/INTERVIEW_GUIDE.md).

The original FlowForge AI code is licensed under the [MIT license](LICENSE), approved by the project owner.
