# Development

## Prerequisites

For the complete stack, use Docker Desktop with the Linux engine and Docker Compose v2 or later. For host tooling, use Python 3.12, Node 24 with npm, and Git. The examples below run in PowerShell from the repository root. `npm.cmd` works with Windows execution policies that restrict PowerShell shims.

```powershell
python --version
node --version
npm.cmd --version
docker compose version
docker info --format '{{.ServerVersion}}'
```

## Start the stack

```powershell
& .\infra\Initialize-DevEnvironment.ps1
docker compose up --build --detach --wait --scale worker=2
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/readyz
```

The initializer creates `.env` from `.env.example` with independent random passwords. It preserves an existing `.env`. If script execution is disabled, run the initializer using `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\infra\Initialize-DevEnvironment.ps1` for that process. For another shell, copy `.env.example` to `.env` and fill both password fields with independently generated values before starting Compose. The local console is available at [port 3000](http://127.0.0.1:3000). For startup errors inspect `docker compose logs migrate api web`. Avoid publishing `docker compose config` output because it expands the local secrets.

If port 3000 or 8000 is occupied, set `FLOWFORGE_WEB_PORT` or `FLOWFORGE_API_PORT` in `.env` before starting Compose. The default origin policy follows those ports. For custom console ports, set `FLOWFORGE_BASE_URL` before running Playwright. For custom API ports, set `FLOWFORGE_API_TARGET` before running Vite.

## Frontend hot reload

Leave Compose running for the API, database, and Redis. In a second terminal, run

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

Open [Vite](http://127.0.0.1:5173). It proxies API requests to [FastAPI](http://127.0.0.1:8000). `FLOWFORGE_API_TARGET` overrides the proxy destination. For builds with a separately hosted API, provide a same-origin reverse proxy and configure the matching `ALLOWED_ORIGINS`.

## Backend checks on Windows

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
Push-Location backend
& ..\.venv\Scripts\python.exe -m pytest -q
& ..\.venv\Scripts\python.exe -m ruff check .
& ..\.venv\Scripts\python.exe -m ruff format --check .
Pop-Location
```

The host suite uses a temporary SQLite file for API and migration checks and overrides the auth throttle dependency. Run the Compose suite for PostgreSQL schema behavior and Redis-backed throttling. Each integration test uses its own temporary PostgreSQL schema.

```powershell
docker compose --profile test run --rm --build tests
```

## Frontend checks and browser tests

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
Push-Location frontend
npx.cmd playwright install chromium
npm.cmd run test:e2e
Pop-Location
```

The browser suite expects the running Compose console at `http://127.0.0.1:3000` by default. `FLOWFORGE_BASE_URL` selects a different running console. Browser tests register separate throwaway accounts. The GitHub Actions workflow runs the same checks on Linux against Compose.

## Schema and dependencies

Compose runs `alembic upgrade head` through its one-shot `migrate` service. Inspect the current revision with `docker compose exec api alembic current`. Review generated revisions before running them on shared data. Test rewinds against a disposable schema.

After migration Compose starts the scheduler and two Celery workers. Inspect them with `docker compose logs --tail 50 scheduler worker`. To increase capacity, run `docker compose up --detach --scale worker=3 worker`. Celery runs on the Linux containers in this setup.

| Setting | Default | Purpose |
| --- | --- | --- |
| `ENGINE_WORKER_CONCURRENCY` | `2` | Prefork process count per worker container |
| `ENGINE_WORKER_QUEUES` | `compute,http` | Capability queues consumed by that worker |
| `ENGINE_WORKER_TIMEOUT` | `10` | Heartbeat age in seconds before a worker is treated as offline |
| `ENGINE_LEASE_SECONDS` | `12` | Task lease duration in seconds, renewed during execution |
| `ENGINE_REPUBLISH_SECONDS` | `30` | Minimum interval for redriving an unclaimed publication |
| `ENGINE_RETRY_BASE` | `1` | Base seconds for persistent exponential backoff with jitter |
| `ENGINE_OPERATOR_IDS` | `[]` | JSON array of existing user UUIDs with deployment-wide drain controls |
| `ENGINE_BROKER_URL` | Compose Redis, database 1 | Optional private Redis or TLS Redis connection |
| `ENGINE_HTTP_HOSTS` | `[]` | JSON array of exact HTTPS hostname allowlist entries |
| `ENGINE_NODE_CREDENTIALS` | Empty | Worker-only JSON credentials keyed by workspace UUID and alias |

Use a dedicated worker with `ENGINE_WORKER_QUEUES=http` or `compute` when you need separate capacity. Keep at least one online worker subscribed to every queue in use. To change the worker environment or HTTPS allowlist, run `docker compose up --detach --scale worker=2 worker`. The **Workers** console shows readiness and assignments. To enable its controls, copy your existing user UUID from `/api/v1/auth/me` into `ENGINE_OPERATOR_IDS` and recreate `api`. Workspace membership controls access to the workspace data shown alongside shared worker metadata.

## Isolated distributed verification

The opt-in suite generates an isolated Compose project, starts PostgreSQL, Redis, the API, the scheduler and two independent workers, and removes its disposable volumes when complete. It sends duplicate messages and kills one worker inside that project to exercise fencing and recovery. The development stack can remain running.

```powershell
$env:FLOWFORGE_TEST_CLUSTER = '1'
Push-Location backend
& ..\.venv\Scripts\python.exe -m pytest -q tests/test_distributed_cluster.py
Pop-Location
Remove-Item Env:FLOWFORGE_TEST_CLUSTER
```

The regular backend test profile uses temporary schemas and skips this host-driven cluster suite. Workspace browser tests run against the development stack.

## Phase 4 verification

The visual-editor browser tests cover drag-and-drop and connections, testing a parser, undo and redo, persisted drafts, JSON import and export, publishing, inspecting node inputs and outputs, artifact downloads, and draft duplication. A separate browser test deploys a webhook and an interval schedule, then verifies both runs finish on workers. Use the running Compose URL for `FLOWFORGE_BASE_URL`. The backend test service exercises PostgreSQL draft and file persistence, Redis-backed webhook delivery, due schedule enqueue, real PostgreSQL queries, SQLite, Excel, PDF and CSV round trips, and uses controlled transports for external messaging.

To add a built-in node, define its Pydantic contracts and async handler under `backend/app/engine/library`. Register its `NodeKind` with a label, category, description, routing, testability, and replay policy. Its schema becomes an inspector form through `GET /api/v1/node-types`. Add representative valid and invalid input tests. Connector provisioning and format limits are documented in the [node library](NODE_LIBRARY.md).

## Phase 5 and 6 verification

The test profile checks workspace isolation, WebSocket reconnection and REST resynchronization, cron preview and concurrent scheduler claims, webhook method/mapping/authentication/idempotency, database-backed durations, mocked model responses, human approvals, and unchanged published versions. Playwright exercises live monitoring with a forced reconnect, cron deployment, and the AI studio with a mocked provider. Run the optional local model smoke test only with a configured model. [Operational guide](OPERATIONS.md) · [Provider configuration](AI_STUDIO.md)

## Phase 7 verification

The backend tests exercise vault encryption, authenticated ciphertext context, revisioned rotation, scoped keys, Redis admission, team invitation redemption, approvals, template compilation, redacted export, and GitHub HMAC verification. Browser tests create a team, import and run a template, exercise key usage, and verify an approval gate in the distributed stack. With a development vault configured, they also check that saved secret values stay out of connection metadata. SDK example commands and external connector setup are in the [platform guide](PLATFORM.md).

## Phase 8 verification

The backend suites cover request correlation, bounded metric labels, JSON log redaction, PostgreSQL lab admission, workspace isolation, workload limits, cancellation, and durable reporting. Run `npm run test:components` in `frontend` for workload form validation. The CI workflow also starts the separate lab project and runs Playwright against real lab authorization and cancellation. Run benchmarks separately from the browser and cluster suites to avoid competing for local CPU and memory. [Observability and lab commands](OBSERVABILITY.md)

Change backend direct dependencies in `backend/requirements.in` or `backend/requirements-dev.in`. On Python 3.12, install `pip-tools==7.7.0` and run `pip-compile --strip-extras -o requirements.txt requirements.in` and `pip-compile --strip-extras -o requirements-dev.txt requirements-dev.in` from `backend`. Review both locks and run the containers after updates. Use `npm install --save-exact` in `frontend` for intentional updates, and commit the resulting lockfile. The Docker images are pinned by digest.

## Release verification

Run `python infra/check_release_files.py` from the root to inspect Git-eligible files. Use `--staged` to inspect the exact index. Generate six console screenshots with the loopback capture script against synthetic data. Use a separate project, ingress subnet, and data volumes for the HTTPS and backup verification. [Deployment and restore commands](DEPLOYMENT.md) · [Screenshot procedure](screenshots/README.md)
