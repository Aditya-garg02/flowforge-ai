# FlowForge AI v1.0 release audit

`1.0.0-rc.1` is a published release candidate. Development and single-host HTTPS deployment were exercised with synthetic data. The owner-approved free Render and Neon demo is live and verified with a synthetic account and workflow. This is a bounded portfolio deployment subject to free-service availability and resource quotas. [Deployment guide](DEPLOYMENT.md) · [Live demo](https://flowforge-ai-demo-icmd.onrender.com)

## Neon migration (2026-12-20)

The owner approved replacing the original expiring Render PostgreSQL database with a dedicated Neon Free project in the same region. The migration was rehearsed locally on a TLS-enabled PostgreSQL database, verifying 27 tables and 111 rows plus an idempotent retry. The local maintenance proxy returned HTTP 200 for readiness and HTTP 503 for visitors while it accepted no database writes. The cloud transfer validated 27 tables and 142 rows against the original, and a Neon snapshot was created. The same synthetic account logged in after the migration, retained its pre-migration workflow and completed execution, and ran a new nine-task graph successfully. The subsequent Neon-only redeployment cleared the old connection, verified restricted-role TLS, and passed the old-account and new-account execution checks again. The original database is retained until its free-plan expiry and the public Render URL is unchanged. The local backend suite passed 81 tests with 22 skips, the PostgreSQL/Redis suite passed 92 with 11 skips, and the frontend type check, lint, component tests (2), and production build passed. The final public Chromium run passed both the visual-builder and webhook/interval-schedule tests (2 passed in 1.2 minutes). The migration commit's full GitHub CI run succeeded. Both migration and final Neon-only images reported zero Docker Scout findings. Source and destination connection strings were kept out of the repository and logs.

## Publication and hosted demonstration (2026-12-20)

The approved initial GitHub commit contained 272 eligible files, six real screenshots, the MIT license, and zero Gitleaks findings. The deployment profile added a separate restricted database role, private database networking, secure HTTPS session configuration, and a supervised single worker. Its local combined image scan returned zero findings. Render provisioned only free web and PostgreSQL resources. The cloud database migrations and readiness checks passed, and the live HTTPS smoke test verified account creation, session attributes, origin protections, hidden internal endpoints, API documentation assets, and all nine real tasks in the summary workflow. The observed output was a positive total of 19 and count of 4. The hosted Chromium visual builder regression test passed in 34.9 seconds (one test). The hosted demo is independent of the local Docker stack. Free service sleep and database expiration prevent an always-on guarantee.

## Production-readiness gate review (2026-12-18)

**Step 1 container security passed, publication requires owner approval.** The previous isolated production and recovery checks passed. The edge remediation and distributed verification passed on December 19. The owner approved removing Grafana to eliminate the seven remaining linked signed-plugin findings. The monitoring overlay retains Prometheus and Jaeger. All eight freshly scanned production and lab image references returned zero findings. The database and Redis integration suite and the production browser suite passed again. The original working repository has no staged files, commit, release tag or remote. The final Step 1 evidence is in the [security review](PUBLICATION_SECURITY_REVIEW.md). The earlier checkpoints below preserve the recorded outcomes of their respective runs.

### Historical publication Step 1 checkpoint (2026-12-19, before Grafana retirement)

| Check | Latest evidence |
| --- | --- |
| Security settings | Production rejects insecure cookies, non-HTTPS origins, the lab flag, short secrets and reused database/Redis secrets. Swagger UI uses pinned local assets with no cross-origin network requests. Default framework docs routes are disabled. |
| Tests and build | Backend 81 passed, 22 environment-specific skips. PostgreSQL/Redis 92 passed, 11 opt-in skips. Ruff, TypeScript, ESLint, Vitest 2 passed and the production Docker/Vite builds succeeded. Production browser tests 15 passed, one lab-only skip. The lab test passed using the project's virtual environment. |
| Live security and observability | Cookie transport, unauthorized mutation rejection, hidden internal endpoints, worker execution, both Grafana dashboards, Prometheus metrics and a linked Jaeger trace verified. No synthetic test credential appeared in five service logs. |
| Dependency and secret scans | Python audits 74 runtime and 82 development entries, zero known vulnerabilities. Both npm audits zero findings. Gitleaks directory scan of 277 Git-eligible files and the empty Git history returned zero findings. Full working-directory scan included 703 ignored local matches and zero Git-eligible matches. Secret report values redacted. |
| Container security | All core and lab images, source-built Prometheus and source-built Jaeger report zero findings. Grafana's reduced signed-payload image reports nine advisories, four HIGH. The official Grafana and required plugin versions still do not contain the available Go fixes. |
| Gate decision | Step 1 recorded with remaining findings. No acceptance, upload or deployment. Step 2 awaits owner authorization. |

The follow-on review rebuilt Grafana's server core, proved the two AWS S3 crypto advisories non-applicable to the compiled server, and independently confirmed that the seven remaining advisories are present in the latest signed data-source plugins. The updated HTTPS telemetry smoke test passed. The 703 historical Gitleaks matches were classified and compared against 19 generated credentials, with no exposure in publication candidates or 32 retained FlowForge container logs. Dependency audits remained clean. The owner authorized preparation of a separate clean local Git export with no commit history and explicitly kept Step 2 on hold. [Follow-on checkpoint and file-level dispositions](PUBLICATION_SECURITY_REVIEW.md)

### Historical sequential release gates (2026-12-19, before final observability remediation)

| Gate | Command/check | Result |
| --- | --- | --- |
| A — Edge image | Official Caddy pull and scan, patched xcaddy build and scan, Nginx 1.30.9 build and scan | **Passed.** Official Caddy remained at seven HIGH; source build reduced this to one HIGH. Nginx on updated Alpine 3.25.1 reported zero vulnerabilities. [Advisories and build evidence](CONTAINER_SECURITY_FINDINGS.md) |
| A — HTTPS boundary | `curl --ssl-no-revoke --cacert .flowforge-runtime/production-ca.crt -I https://localhost:18444/`; `curl -I http://localhost:18081/` | **Passed.** HTTP 200 with local CA verification, 308 redirect to configured HTTPS port, all required headers, private endpoints 404, Swagger GET 200, secure cookie and CSRF checks passed. Host ports 8000, 5432 and 6379 unreachable; only 18081 and 18444 reachable for the production project. UID 10001. |
| A — Browser, lab and throttling | Production `npm run test:e2e`; dedicated lab test; synthetic HTTPS login attempts | **Passed.** 14 passed, one lab-only skip in 55.9s. Lab-only test passed in 20.4s. The production run verified WebSocket reconnects and live monitoring. Live throttling returned twenty HTTP 401 responses and one HTTP 429 with a positive Retry-After. |
| B — Integration skips | `FLOWFORGE_TEST_CLUSTER=1 pytest -q tests/test_distributed_cluster.py`; `pytest -q tests/test_ai_studio.py -k optional_local_ollama -rs` | **Passed with documented optional provider skip.** All ten distributed scenarios passed in 147.56s. The separate live Ollama test reported one skip, seven deselected. No Ollama executable, selected model or reachable loopback provider. |
| C — Clean-stack verification | `docker compose -p ffprodverify --env-file .env.production-verification -f compose.yaml -f compose.production.yaml -f compose.observability.yaml down -v --remove-orphans`, then `build --no-cache` and `up --detach --wait --scale worker=2` | Clean disposable production database, Redis, API, scheduler, two workers, Nginx and telemetry startup succeeded; migration exited 0. The repeat after image remediation also succeeded. |
| C — Backend and integration | `pytest -q --tb=short -p no:cacheprovider`; `docker compose -p ffreleasecheck --env-file .env.release-check --profile test run --rm tests pytest -q --tb=short -p no:cacheprovider` | Local **71 passed, 22 skipped** in 37.90s. The first cached integration image collected zero tests because its copied source files were zero bytes after the disk-full incident. Rebuilding the test target with `--no-cache` restored all 93 cases and the integration run returned **82 passed, 11 skipped** in 49.41s. |
| C — Static checks and production build | `npm run typecheck`, `npm run lint`, `ruff check .`, `ruff format --check .`, `python -m pip check`, `npm run test:components`, `npm run build` | All passed. Ruff reported 93 files already formatted; Vitest reported **2 passed**; Vite compiled 2,921 modules. |
| C — Playwright | Production browser suite and designated lab test | **14 passed, 1 lab-only skip** in 57.9s; lab **1 passed** in 19.1s. |
| C — Dependency and repository checks | pip-audit (production and dev), npm audit (production and all), Python runtime and npm lock license metadata, `python infra/check_release_files.py --compare-local` | Python reported zero known vulnerabilities (74 runtime, 82 dev audit entries) and npm reported zero vulnerabilities in both audits. Python runtime 81 packages and npm 332 lock entries (68 runtime) had license metadata; MPL-2.0 and LGPL-3.0-only entries need redistribution review. Secrets scan checked 265 candidates and reported zero hits. |
| C — Container security | Docker Scout 1.28.0, all running production and laboratory image IDs; latest stable upstream comparison | **Blocked.** API/worker/scheduler/migrator, Nginx, PostgreSQL and Redis have zero findings after remediations. Prometheus 3.17.0 has 11 (5 HIGH); patched-runtime Grafana 13.4.0 has 14 (6 HIGH); patched-runtime Jaeger 2.23.0 has 14 (1 CRITICAL, 6 HIGH). The registry latest digests match the pinned upstream artifacts. No unverified HIGH or CRITICAL finding is accepted. [Complete current advisory list](CONTAINER_SECURITY_FINDINGS.md) |
| C — Remediated runtime compatibility | Recreated the isolated production database and telemetry services and restarted the lab with the shared non-root database and Redis images. | Existing disposable PostgreSQL volume reopened with UID 70; Redis returned PONG as UID 999. Updated Prometheus target up, Grafana 13.4.0 healthy with two dashboards and Prometheus/Jaeger data sources, Jaeger UI HTTP 200. Clean startup and functional regression testing repeated successfully, with the Grafana Jaeger search limitation detailed below. |
| D — Publication hygiene | Held at Gate C | Temporary drill artifact removal and final hygiene review await a clean security gate. |
| E — Local commits and tag | Held at Gate C | Unborn main branch, no commits, no tag, no remote. |

Docker storage was relocated after a verified disk copy, and the relocated engine retained all prior container, volume and image IDs. The production Compose target is now the non-root Nginx edge. Existing historical test counts and benchmark measurements below refer to their original runs.

#### Repeat after database and observability image remediation

| Check | Actual observation |
| --- | --- |
| Clean production startup | Second `down -v` and no-cache build. The initial retry encountered a truncated PyPI JSON index; separate no-cache backend and remaining service builds succeeded. A fresh PostgreSQL volume initialized, migrations exited 0, and all ten running services passed their health checks. |
| Backend | 71 passed, 22 documented environment-specific skips in 36.75s. |
| PostgreSQL/Redis | 82 passed, 11 documented skips in 51.66s, using the patched non-root images. |
| Frontend and lint | TypeScript, ESLint, Ruff checks and formatting, and pip check passed. Vitest 2 passed in 1.75s. Production build succeeded. The updated observability verifier passed Ruff lint and formatting separately. |
| Production and lab browser | 14 passed, one isolated-lab skip in 58.9s. Lab-only test passed in 20.4s. |
| Distributed recovery | The first recheck returned 9 passed and one HTTP read timeout in the worker-termination scenario. After stopping only the dedicated verification stacks, the complete unchanged suite returned 10 passed in 222.67s, including worker termination and lease recovery. |
| Telemetry and trace compatibility | Prometheus runtime metric collection, Grafana dashboard panel counts (17 and 9), and a linked API/worker trace were verified. Jaeger v3 search returned HTTP 200, the unused OTLP gRPC listener was unreachable from the API container, and zstd encoding was rejected (HTTP 400). Grafana's Jaeger plugin 13.0.9 returned HTTP 400 for health because its legacy search path returns 404; both Jaeger and Grafana's proxied direct trace-by-ID lookup returned HTTP 200. The benchmark verifier now uses the v3 API and matched the live linked trace. [Known compatibility limitation](OBSERVABILITY.md) |
| Final dependency and secret scans | `pip-audit` runtime and development locks returned zero known vulnerabilities across 74 and 82 entries respectively. Both `npm audit` modes returned zero vulnerabilities. The final `python infra/check_release_files.py --compare-local` checked 268 publication candidates with zero hits. Raw dependency audit JSON is retained in the ignored `.flowforge-runtime` directory. |
| Final exact image scans | Nine SARIF reports for distinct active production and lab image references confirmed zero findings for the API, Nginx, PostgreSQL and Redis images, including both lab application images. The three observability images retain 39 image-level advisories, including one CRITICAL and 17 HIGH. Repeated affected package locations within each report are counted once per advisory. [Current findings and evidence](CONTAINER_SECURITY_FINDINGS.md) |
| Final running stack | `docker ps` and CA-validated `curl` after restoring the isolated verification stacks confirmed ten healthy production services, seven healthy lab services, HTTP 200 over HTTPS and HTTP 308 redirection. Production and observability host bindings were loopback-only. |

No release gate is advanced past C while the observability advisories remain unresolved.

Observed final HTTPS and redirect output (relevant response headers):

```http
HTTP/1.1 200 OK
Date: Sat, 19 Dec 2026 04:11:33 GMT
Content-Type: text/html
Strict-Transport-Security: max-age=31536000
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: same-origin
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'

HTTP/1.1 308 Permanent Redirect
Location: https://localhost:18444/
```

#### Integration skip inventory (Gate B passed)

The ten tests in `backend/tests/test_distributed_cluster.py` share a module-level opt-in guard requiring `FLOWFORGE_TEST_CLUSTER=1`. The suite creates its own isolated Compose project and controls real worker, scheduler and broker containers. All ten are legitimate environment-specific skips in the ordinary PostgreSQL/Redis API suite. The eleventh test requires a real local Ollama model.

| Test | Environment dependency or scenario |
| --- | --- |
| `test_independent_tasks_use_multiple_workers_and_safely_join` | Isolated Docker cluster with multiple workers. |
| `test_duplicate_delivery_and_idempotent_start` | Real message delivery and durable task claims. |
| `test_scheduler_restart_and_durable_checkpoints` | Controlled scheduler interruption. |
| `test_killed_worker_lease_recovers_on_other_worker` | Worker termination and reassignment. |
| `test_graceful_shutdown_finishes_a_leased_task` | Controlled worker shutdown. |
| `test_retry_exhaustion_dead_letter_and_failed_dependency_propagation` | Real retry and dead-letter handling. |
| `test_pause_resume_and_cancellation_fences_results` | Concurrent distributed task control. |
| `test_operator_can_drain_and_restore_worker` | Live worker lifecycle management. |
| `test_post_side_effect_is_never_manually_replayed` | Real distributed replay safety policy. |
| `test_broker_restart_redrives_an_unclaimed_outbox_message` | Controlled Redis restart with durable dispatch state. |
| `test_optional_local_ollama` | Explicit `FLOWFORGE_TEST_OLLAMA=1` and installed `FLOWFORGE_OLLAMA_MODEL`. This is a live-provider acceptance check. Mocked provider coverage remains active. |

The fresh cluster suite recorded ten passing tests in 147.56 seconds after Gate A. The Ollama executable and local endpoint were unavailable and no model was selected, so its explicit environment guard remains appropriate. Reproduction commands are documented in [Development](DEVELOPMENT.md) and the [AI Studio guide](AI_STUDIO.md).

### Review of the preceding 22-file pass

`git status` reported an unborn `main` branch with all publication candidates untracked. `git diff --stat` was empty because there is no indexed or committed baseline. The following change inventory is reconstructed from the preceding edits and reviewed source rather than an unavailable Git diff:

| Files | Reviewed behavior |
| --- | --- |
| `backend/app/core/config.py`, `backend/tests/test_release.py`, `compose.production.yaml`, `docs/PRODUCTION_CHECKLIST.md` | Production database, Redis and vault validation and least-privilege runtime settings. |
| `frontend/e2e/workspace.spec.ts` | Exact heading selector for the mobile navigation test and asynchronous analytics wait. The assertions still require the correct heading and 100% observed success rate. |
| `backend/app/services/metrics.py`, `infra/observability/prometheus.yml`, `infra/observability/alerts.yml`, `compose.observability.yaml` | Database-backed alert projections and rule mounting. This pass corrected the dead-letter count to include closed dead-lettered dispatches. |
| `infra/postgres/backup.ps1`, `infra/postgres/restore.ps1`, `docs/OPERATIONS.md`, `docs/DEPLOYMENT.md` | Explicit backup, restore and rollback procedures. Both recovery scripts were hardened and exercised during this pass. |
| `.gitattributes`, `CODE_OF_CONDUCT.md`, `.github/ISSUE_TEMPLATE/bug.yml`, `.github/ISSUE_TEMPLATE/feature.yml`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/CODEOWNERS`, `.github/dependabot.yml`, `README.md`, `SECURITY.md` | Line-ending rules and repository publication metadata. The owner must replace publication placeholders. |

The preceding edits did not change worker claim, lease, dispatch, attempt fencing, or workflow transition code. Membership, CSRF and session controls were preserved. The new tests exercise all workspace HTTP route patterns and enforce viewer mutation roles (read-only POSTs for graph export, validation and schedule preview are intentional exceptions). The production validation now hides submitted input values in Pydantic errors, validates all vault keys, and tests both missing and placeholder values for each critical setting.

### Gate evidence

| Gate | Command/check | Result and evidence |
| --- | --- | --- |
| 1 — Production stack | `infra/Initialize-ProductionVerification.ps1`; `docker compose -p ffprodverify --env-file .env.production-verification -f compose.yaml -f compose.production.yaml up --build -d --wait --scale worker=2` | Healthy PostgreSQL, Redis, API, scheduler, two workers and web; migration exited 0. Checked each runtime PID UID (70, 999 or 10001), explicit `unless-stopped` restart policies and no host mappings for internal services. The only edge mappings were loopback HTTPS and its HTTP redirect. The separate development API keeps its own loopback host port. |
| 1 — TLS and secrets | `curl --ssl-no-revoke --cacert .flowforge-runtime/production-ca.crt -D - https://localhost:18444/`; `pytest -q tests/test_release.py -k production_settings` | HTTP 200 with local CA validation (Python `requests` also validated the certificate chain and hostname), HTTP redirect 308; 8 configuration tests passed. Certificate revocation was disabled for the disposable local CA only. |
| 1 — Browser | `FLOWFORGE_BASE_URL=https://localhost:18444 FLOWFORGE_TEST_LOCAL_CA=1 npm run test:e2e` (frontend directory) | 14 passed, 1 lab-only test skipped in 58.3s. After image remediation, another full run finished 14 passed, 1 skipped in 1.3m. The test setting allows a loopback self-signed browser certificate only. |
| 1 — Lab | `python benchmarks/cluster.py up --console --workers 2`; `FLOWFORGE_LAB_BROWSER=1 FLOWFORGE_BASE_URL=http://127.0.0.1:4408 npm run test:e2e -- --grep "authorized operator can launch"` | 1 passed in 16.1s on the designated lab. This test is intentionally skipped on the main stack, where lab admission is prohibited. |
| 1 — Measured edge load | `python -m locust -f benchmarks/locustfile.py ProductionEdgeTraffic --host https://localhost:18444 --headless --users 5 --spawn-rate 2 --run-time 30s --stop-timeout 3` | 573 requests, 0 failures, 19.63 requests/s, p95 10 ms. Local CA supplied via the explicit workload environment. [Benchmark methodology](BENCHMARKS.md) |
| 2 — Recovery | `python infra/production_restore_drill.py seed`; `infra/postgres/backup.ps1`; `docker volume rm ffprodverify_postgres_data`; `infra/postgres/restore.ps1`; `python infra/production_restore_drill.py verify` | 98,826-byte archive; verified zero public tables after recreating the volume. Sign-in, workspace, immutable version, two successful runs, audit history and vault decryption recovered. |
| 2 — Wrong vault key | Repeat the isolated restore using a fresh incorrect key; `python infra/production_restore_drill.py verify-wrong-key`; restart with original key and `verify` | Data recovered, vault returned `vault_unavailable`, correct key recovered decryption again. An audited failure was retained. [Exact procedure](OPERATIONS.md#executed-production-recovery-drill-2026-12-18) |
| 3 — Python dependencies | `pip-audit -r backend/requirements.txt --format json` | 0 known vulnerabilities in the locked requirements. |
| 3 — JavaScript dependencies | `npm audit --omit=dev --json` | 0 vulnerabilities; 68 production entries in npm dependency metadata. |
| 3 — Container images | `docker scout cves --format sarif --output <ignored-report-path> local://<image>` | API 137 → 0; Redis 19 → 0; Caddy 50 → 18 (seven high remain); PostgreSQL 66 lower-layer `gosu` findings (binary removed from runtime, all reported locations verified). [Every advisory and disposition](IMAGE_SECURITY_FINDINGS.md) |
| 3 — Authorization, SSRF and session tests | `pytest -q tests/test_release.py tests/test_engine.py tests/test_observability_lab.py`; `docker compose --profile test run --rm --build tests pytest -q` | Focused 40 passed, 2 PostgreSQL-only skips; Alpine integration 81 passed, 11 opt-in skips before the final database allowlist and cookie-log cases. A final integration container creation failed because Docker disconnected; it did not reach pytest. |
| 3 — Live cookie, CSRF, logs and headers | `python infra/production_restore_drill.py security`; CA-validated `curl -D -` | Secure, HttpOnly, SameSite=Lax, host-only prefix; missing marker and wrong origin returned 403. Synthetic session and password absent from five service logs. CSP, HSTS (`max-age=31536000`), nosniff, frame deny and same-origin referrer policy observed on the real edge. |
| 3 — Secrets and history | `python infra/check_release_files.py --compare-local`; generic long credential assignment review; `git check-ignore`; `git log --all --oneline` | 260 publication candidates checked at the time, zero matches; 12 generic assignment matches were dynamic secret accessor expressions in source, not literal values. Actual ignored `.env`, `.env.lab`, `.env.release-check`, temporary verification environment and runtime data excluded. No Git history or staged files. |
| 3 — Licenses | Installed Python distribution metadata matched to 81 locked runtime packages and npm lockfile license metadata | No missing Python distribution in the inspected lock. `psycopg` and `psycopg-binary` report LGPL-3.0-only; `python-dateutil` reports dual BSD/Apache metadata. No GPL or AGPL named license in the npm lock, including dev packages. Owner review of redistribution and notices is still required; existing untracked MIT license remains unchanged. |
| 4 — Hygiene | Held at security gate | No claim of completed link/screenshot/CI replay verification. |
| 5 — Commits | Held at security gate | No staging, commit, tag, clone smoke test, or push. |

The preceding security work updated the Python runtime to official pinned Alpine, applied available Caddy/Redis/PostgreSQL OS patches, removed unused pip tooling and the root-only `gosu` executable from production, preserved non-root UIDs, and validated the real production stack again. At that point Caddy v2.11.9 carried unresolved Go vulnerability findings. The subsequent Gate A replacement with Nginx eliminated those findings. The final whole-stack gate remains required before publication.

## Feature inventory

| Surface | Implemented capability | Release evidence and boundaries |
| --- | --- | --- |
| Accounts and workspace settings | Password accounts, personal and team workspaces, five roles, email-bound invitations, session revocation, audited membership, remembered workspace and theme | Isolated registration and browser role flows. Signup can be closed during deployment. Invitations use manually delivered codes. |
| Dashboard | Workflow counts, real execution rates, failure counts, durations, worker and queue state, retries, UTC filters, trends and activity | PostgreSQL analytics and a dashboard captured after real successful and failed runs. |
| Workflow library and builder | Draft CRUD and search, React Flow canvas, schema inspector, edge editing and validation, selection and history, layout, autosave, immutable versions, duplication, JSON and workspace files | Browser authoring and version tests plus backend validation, immutability, concurrent saves, and generated file coverage. |
| Execution engine | Adjacency lists, Kahn ordering, DFS cycle paths, typed input/output, branch-aware joins, timeouts, priorities, retries, logs and checkpoints | Local DAG tests and worker-driven run verification. Graphs are limited to 150 nodes and 512 edges. |
| Live monitor and history | Authenticated WebSockets, REST resynchronization, timeline, attempts, logs, input/output, pause, resume, cancel and safe failure replay | Browser reconnect and monitoring tests, workspace isolation, and concurrent attempt coverage. |
| Workers and task queues | Celery capability queues, live worker presence, outbox, leases, fencing, audited drain and resume, dead letters, per-workspace queue states | PostgreSQL and Redis tests plus the separately started cluster suite. Operator controls affect shared deployment infrastructure. |
| Trigger deployments | Timezone-aware interval and cron schedules, missed and overlap policies, version-pinned mapped webhooks, HMAC or bearer authentication, Redis throttles and durable idempotency | Concurrent schedule, webhook contract and authorization tests. Configure HTTPS ingress for remote senders. |
| Node library | 47 registered node types spanning manual, schedule and webhook triggers, approval and logic, transform and aggregation, HTTP, SQL, CSV, XLSX, PDF, JSON, messaging, connectors and AI | Registered schemas and documented activation. Local file and data handlers have working examples. Credential-backed actions require appropriate endpoints and permissions. [Node catalog](NODE_LIBRARY.md) |
| AI Workflow Studio | Provider health, configuration and token usage, validated workflow proposals, draft preview, prompt history, failure diagnosis, proposed diff, deterministic optimizer | Mocked provider tests. A configured model is required for live inference. Proposals require review before saving and separate authorization to execute. |
| Agent Studio | Agent versions, instructions and output constraints, bounded approved tools, approval gates, token budgets, history, logs and AI workflow nodes | Mocked approval and tool authorization coverage. Provider capabilities vary by model. |
| Integration Centre and vault | Encrypted workspace aliases, connection tests, rotation, revocation, audit, connectors for GitHub, Gmail, Slack, Discord, Google Sheets, database, REST and AI | Database and controlled-transport verification. PDF Studio, ModelForge AI and CommerceIQ Global adapters use inspected source contracts and require live acceptance by their service owners. [Connector status](PLATFORM.md) |
| Template and developer centres | Twelve curated starter definitions with requirement disclosures and draft import, REST/OpenAPI, scoped hashed keys, usage history, Python and TypeScript SDKs | Template compilation and browser execution of representative credential-free templates. [API reference](API_REFERENCE.md) |
| Observability and Systems Lab | Prometheus, Jaeger, correlated JSON logs and sampled traces. A separate admin-granted lab covers bounded synthetic tasks and host-side failure drills | Local metric and trace verification. Host-side experiment tooling uses a designated Compose project. The app has no Docker socket. Grafana retired during security review. |

## Architecture and operating guarantees

The React console uses the same-origin API through Nginx in development and the HTTPS stack. FastAPI handles membership, workflow definitions, controls and streaming. Celery workers consume Redis messages. PostgreSQL holds authoritative workflow versions, execution state, task attempts, outbox records, checkpoints and audit events. The scheduler locks due work and rebuilds eligible dispatches from durable state. Idempotency keys prevent duplicate logical starts and claims. Leases fence late worker writes. At-least-once dispatch cannot guarantee exactly-once external effects without external cooperation. The engine blocks replay of started operations with unsafe replay policies. [Architecture](ARCHITECTURE.md) · [System design](SYSTEM_DESIGN.md) · [Database schema](DATABASE_SCHEMA.md)

## Local verification

### Accuracy and redesign baseline (2026-12-18)

This is the pre-redesign baseline captured before frontend visual changes. The first repository-root pytest invocation failed during collection because the backend package is resolved from the `backend` working directory; the corrected invocation passed.

| Check | Baseline observation |
| --- | --- |
| Backend local suite | From `backend`, `python -m pytest -q --tb=short -p no:cacheprovider`: **60 passed, 22 skipped** in 68.66s. |
| Backend PostgreSQL/Redis suite | Docker test profile: **71 passed, 11 skipped** in 91.65s. |
| Frontend typecheck | Passed. |
| Frontend lint | Passed. |
| Frontend component tests | **2 passed**. |
| Frontend production build | Passed. Baseline CSS assets were 26.18 kB and 39.04 kB; the main JavaScript asset was 374.61 kB and dashboard JavaScript was 407.37 kB. |
| Playwright | **14 passed, 1 skipped** against the healthy Docker stack. An earlier attempt was invalid because Chromium was not installed and the stack was unavailable; it is excluded from product results. |
| Debug/cache review | `frontend/debug.log` was absent. `backend/.pytest_cache/v/cache/lastfailed` was empty (`{}`). |

### Redesign verification (2026-12-18)

The frontend visual system was refactored to neutral graphite surfaces with blue signal accents, compact navigation density, restrained borders, semantic status colors, responsive spacing, and matching React Flow node/canvas treatment. The existing route structure, API calls, keyboard navigation, focus styles, light theme, and builder interactions were preserved.

| Check | Observation |
| --- | --- |
| Frontend after redesign | TypeScript, ESLint, component tests (**2 passed**), and production build passed. CSS assets measured 26.98 kB and 41.35 kB; the main JavaScript asset remained 374.61 kB and dashboard JavaScript 407.37 kB. |
| Browser regression after rebuilt web image | **13 passed, 1 failed, 1 skipped**. The failure was an asynchronous analytics assertion and was hardened to poll the persisted aggregate. The isolated rerun passed (**1 passed**). |
| Browser rerun after hardening | Docker Desktop became unavailable mid-run. Ten tests had passed before API connection resets caused four environment failures. This run is not treated as a product result. |
| Release screenshots | Recaptured six views from the rebuilt web container, including the graphite dashboard, builder, monitor, AI studio, marketplace, and mobile light theme. |

| Check | Observation |
| --- | --- |
| Backend with PostgreSQL and Redis | 71 passed, 11 skipped. The skipped set includes the separately run cluster suite and the optional live Ollama check. |
| Backend with SQLite | 60 passed, 22 skipped. The additional skips require PostgreSQL or Redis. |
| Isolated Docker Celery cluster | 10 passed, including worker termination, scheduler interruption, duplicate messages, durable state, retry exhaustion, and cancellation fencing. |
| Frontend static and component checks | TypeScript, ESLint and production Vite compilation passed. Both component tests passed. |
| Chromium | 14 main-stack tests passed. The one designated-lab scenario was skipped in that run and passed separately. The visual editor test also passed three consecutive targeted runs. |
| Docker | Backend runtime and test container, Nginx development frontend, and Caddy HTTPS frontend built locally. The HTTPS API, database, Redis, scheduler and two workers were healthy. |
| HTTPS boundary | Loopback TLS validated against the local CA. Only Caddy published host ports. Internal liveness, readiness, metrics and lab URLs returned 404 through the edge. Swagger, the registration-status route, and an authenticated execution WebSocket worked. Closed signup rejected a valid registration request with 403. |
| Backup and restore | A PostgreSQL custom-format dump restored into a fresh isolated database. Alembic `20261216_0008` and 6 workflows, 6 versions, 6 executions, and 34 tasks matched. The runtime role could query the restore and lacked schema creation privileges. The migrator owned the schema objects. |
| SDKs | Python created and published a graph, deduplicated its execution request and read the result. TypeScript listed the workflow and inspected the task. Revoking the scoped key immediately returned 401 on reuse. |
| Observability | Verified private `/metrics`, a successful Prometheus scrape, both Grafana dashboards, and a linked API-to-worker Jaeger trace with local sampling set to 100% for the drill. Restored the prior sampling setting. |
| Dependency and static checks | `pip-audit` reported no known advisories for the runtime lock and `npm audit` reported zero vulnerabilities. Bandit reported two medium findings on SQL composed from fixed telemetry expressions and one low finding on non-secret retry jitter. Manual review confirmed these values are internally controlled. |
| Product screenshots | Captured six authenticated views after exercising live demo workflows. [Gallery and repeatable capture](screenshots/README.md) |

## Security and reliability findings

| Finding | Release change |
| --- | --- |
| The shared worker control required inconsistent checks between the UI and API. | Both require workspace owner/admin and deployment operator access. Drain and resume commit with an audit event. |
| Readiness could accept an older PostgreSQL schema. | Ready status requires the exact Alembic head and a working Redis connection. Production separates migration ownership from the runtime role. |
| Preloaded ORM rows could carry stale state into a transition, and trigger disable could race a due claim. | Locking lookups refresh the row. Trigger operations use the same workflow-then-trigger lock order. |
| GitHub deliveries could reach decoding before authentication, and a synchronous webhook handler could hold the API event loop. | Verification operates on the signed bytes first and accepts canonical delivery UUIDs. Request persistence runs off the event loop. |
| A slow file upload could hold a database connection, and nested JSON keys could carry secret values. | Upload reading releases the database connection and rechecks editor access before persistence. Redaction now covers JSON keys as well as values. |
| Log events with equal timestamps could show completion before a node message. | Task history and live monitoring use a deterministic attempt and lifecycle tie-breaker. |
| Live updates could clear a canvas node’s measured dimensions and leave it hidden. | The visual editor preserves dimensions between updates. The browser regression still verifies the live indicator, input/output inspection, and artifact download. |
| The runtime Python lock contained a `cryptography` advisory. | Updated both Python lockfiles to the patched 50.x series. |
| A service health marker used a predictable directory. | Containers use a private directory owned by the non-root application account. |

Redaction is heuristic for historical user-provided text. PostgreSQL holds workflow payloads and artifacts by design. Review data retention, access controls, and provider data-processing terms for your environment. The release check inspects Git-eligible files for common credentials and excluded data types. Screenshots contain synthetic data. [Security model](SECURITY.md) · [Repository reporting policy](../SECURITY.md)

## Measured benchmarks

The candidate completed all 100 tasks at each worker count. With one, two, and four workers it recorded 8.54, 15.13, and 22.86 successful tasks/s. Workflow p95 was 11.16, 6.21, and 4.26 seconds. Queue-wait p95 was 9.74, 4.60, and 2.65 seconds. These are single-trial observations on the development host. [Candidate report and chart](../benchmarks/results/release-candidate/REPORT.md)

The Phase 8 100-task comparison measured 7.86, 15.54, and 17.91 successful tasks per second with one, two, and four workers. A 10,000-task run completed in 361.83 seconds at 27.64 tasks/s with zero task failures. The isolated worker termination drill recorded 16.46 seconds to the first successful retry. The separate scheduler drill finished 24.20 seconds after restart. Locust recorded 603 requests, zero failures, and 11/26/52 ms p50/p95/p99 in the synthetic scenario. [Methodology and raw reports](BENCHMARKS.md)

## Remaining acceptance work

- Public TLS with the target hostname, target firewall and egress policies, service accounts, capacity budgets, failover, and a scheduled restore and credential-decryption drill require deployment-specific verification.
- A single PostgreSQL instance and one scheduler are the default. Browser streams send bounded snapshots. File cleanup and configurable retention remain open. Email verification, account recovery, and SSO are future work.
- Portfolio adapters and external providers still require live credentials and endpoint acceptance. Optional live Ollama inference was skipped. Exactly-once external side effects depend on provider guarantees.
- The local benchmark covers synthetic delays and one Docker Desktop host. It establishes a local baseline for the tested workload. GitHub-hosted CI and container base-image advisory coverage need independent confirmation.
- The Swagger page now loads version-pinned UI assets from the console origin. The remaining inline bootstrap scripts and styles use a documentation-specific CSP.

## GitHub publication

The owner has approved the existing MIT license, selected a free-only hosting budget and confirmed the Render workspace for a subsequent cloud trial. Publication remains conditional on completing the full security review. A fresh check of the official release endpoints returned Prometheus v3.17.0, Grafana v13.4.0 and Jaeger v2.23.0, matching the currently scanned upstream versions. GitHub authentication was verified. No remote repository or cloud resource was created. The README includes the six verified local application screenshots and records the hosted demo URL as pending.

1. Resolve the outstanding Gate C findings with a verified patched build or supported upstream release and repeat the clean-stack checks. The advisory review date is 2026-12-26.
2. Once C passes, complete Gate D by deleting disposable drill backup and secret files, reviewing Git-eligible files and screenshots, checking links and CI commands, and verifying ignore rules. The existing MIT `LICENSE` has been approved. Review dependency redistribution notices, repository visibility, and the security-reporting contact with the owner.
3. After Gates A–D pass, stage reviewed groups, run `python infra/check_release_files.py --staged` and `git diff --cached --check`, make the local commits, create the `v1.0.0-rc.1` tag and verify a clean local clone. At the current checkpoint, `git status --short --branch` reports an unborn main branch. Git log, remote list, tag list and staged diff are empty.
4. With explicit publication approval, create an empty private GitHub repository, configure required checks, branch protection, available secret scanning and Dependabot, and request external security review. After passing the local release gates, the owner can run the commands below. Public TLS, secrets, firewall and actual target-environment acceptance remain required for public deployment. [GitHub repository setup](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-new-repository)

```bash
git remote add origin https://github.com/<your-account>/FlowForge-AI.git
git push -u origin main
git push origin v1.0.0-rc.1
```

The commands above are conditional and have never been run for this repository.

## Suggested résumé bullets

- Built a versioned workflow editor and Python DAG engine with cycle detection, conditional branch propagation, and parallel execution across Celery workers.
- Implemented a transactional PostgreSQL outbox, scoped dispatch idempotency, and lease fencing. Verified worker loss, scheduler restart, duplicate delivery, cancellation, and recovery in a ten-case distributed suite.
- Built workspace-scoped execution monitoring, credential references, and an isolated load-testing lab. Measured 10,000 synthetic tasks in 361.83 seconds with zero observed task failures on a four-worker Docker Desktop setup.
