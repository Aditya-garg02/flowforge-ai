# Observability and the distributed systems lab

## Start the monitoring stack

From the repository root, generate the development credentials and start the optional Compose overlay.

```powershell
& .\infra\Initialize-DevEnvironment.ps1
docker compose -f compose.yaml -f compose.observability.yaml up --build --detach --wait --scale worker=2
```

Open [Prometheus](http://127.0.0.1:9090/query) for metrics and alerts, and [Jaeger](http://127.0.0.1:16686) to search execution traces. The ports can be set through `PROMETHEUS_PORT` and `JAEGER_PORT`. Use FlowForge's Overview, Execution history, Workers, and Task queues pages for workspace-scoped operational dashboards. Both telemetry consoles are operator-only, loopback-bound interfaces.

The overlay pins Prometheus 3.17.0 and Jaeger 2.23.0, with reviewed Go dependency locks, the verified Go 1.27.5 compiler and checksum-verified upstream UI archives. The first monitoring build can take several minutes or longer. The Prometheus build retains static, file and HTTP discovery with the upstream `remove_all_sd` build tag. It omits unused cloud discovery providers to eliminate the obsolete AWS SDK. Each service has a readiness check and publishes its console only on loopback. The Jaeger configuration accepts FlowForge's OTLP/HTTP traffic with identity or gzip encoding, limits the request body to 4 MiB, and binds its unused query gRPC listener to container loopback. The owner approved retiring Grafana because of vulnerabilities in upstream signed datasource plugins. [Container security assessment](CONTAINER_SECURITY_FINDINGS.md)

Paste these expressions into the Prometheus query page and choose a time range to graph real telemetry. Sliding-window gauges already represent their stated sampling period.

| View | PromQL |
| --- | --- |
| API requests per second | `sum(rate(flowforge_api_requests_total[5m]))` |
| 95th percentile API duration | `histogram_quantile(0.95, sum by (le) (rate(flowforge_api_request_duration_seconds_bucket[5m])))` |
| API error rate | `sum(rate(flowforge_api_requests_total{status_class="5xx"}[5m])) / clamp_min(sum(rate(flowforge_api_requests_total[5m])), 0.001)` |
| Workflow and task outcomes | `flowforge_workflow_completions_last_minute` and `flowforge_task_completions_last_minute` |
| Waiting and running tasks | `flowforge_queue_depth` and `flowforge_worker_active_tasks` |
| Worker health and retries | `flowforge_workers` and `flowforge_task_retries_last_minute` |
| Queue wait and task duration | `flowforge_queue_wait_seconds` and `flowforge_task_attempt_seconds` |
| Database and AI usage | `flowforge_database_connections` and `flowforge_ai_tokens_last_minute` |

The Prometheus Alerts page lists the six configured alert rules. Search traces by service in Jaeger's console or query its stable v3 API. [Jaeger query API](https://www.jaegertracing.io/docs/2.23/architecture/apis/)

| Measurement | Source and interpretation |
| --- | --- |
| API request rate, latency and errors | HTTP responses and a Prometheus latency histogram in each API process. Labels use method, route template, and status class. Scrape each API replica separately in a multi-replica deployment. |
| Workflow and task throughput and failures | Logical runs and tasks that reached terminal state in the trailing 60 seconds, grouped by outcome. These sliding counts are gauges. |
| Queue depth and active work | Open PostgreSQL dispatch attempts, grouped by compute or HTTP queue and claim state. Queue depth includes pending outbox dispatches. |
| Queue wait and task duration | p50, p95 and p99 in the trailing 15 minutes. Queue wait spans dispatch creation to worker claim. Attempt duration spans claim to close, including a lease timeout when applicable. |
| Workers and retries | Available and draining workers with fresh heartbeats, recent missed heartbeats, and retry attempts opened during the trailing minute. |
| PostgreSQL connections | Counts of database sessions grouped into active, idle, idle in transaction, and other. |
| AI latency and tokens | Time spent in provider operations, summed per AI record, with observed percentiles over the trailing 15 minutes. Token gauges reflect reported usage for records created in the last minute. An empty chart indicates unavailable measurements. |

The `/metrics` endpoint is enabled by the overlay and reachable on the direct API port and the internal Compose network. The browser proxy rejects that path. Keep scraper and trace traffic on a private operational network in hosted deployments. The PostgreSQL projection caches readings for 10 seconds and applies a three-second statement timeout. `flowforge_runtime_metrics_up` indicates whether that projection succeeded. Metric labels omit user, workspace, workflow, task, worker, model, and correlation identifiers.

The API returns its server-generated `X-Request-ID`. Workflow creation and worker attempts carry it when a request initiated execution. API, scheduler, worker, and proxy logs emit JSON metadata. Worker events include execution, task, dispatch, and attempt identifiers. Request bodies, query strings, credentials, and workflow values stay out of access log and trace attributes. Task-level application logs continue to use the vault redaction path.

The overlay exports sampled API spans and Celery attempt spans through OTLP/HTTP to Jaeger. PostgreSQL carries the W3C trace parent from request-driven executions into worker attempts. Timed triggers and other background work can produce independent worker traces. Set `OTEL_TRACES_SAMPLE_RATIO` to control sampling for newly rooted spans. Use `1` briefly on a local stack to inspect an individual run. The local Jaeger store uses memory, and Prometheus storage retains up to seven days or its configured size. Use durable trace storage, authenticated ingress, and tuned retention for hosted deployments. [OpenTelemetry OTLP exporter](https://opentelemetry-python.readthedocs.io/en/latest/exporter/otlp/otlp.html)

## Start the isolated lab

Install the benchmark dependencies and start the lab Compose project.

```powershell
& .\.venv\Scripts\python.exe -m pip install -r benchmarks/requirements.txt
& .\.venv\Scripts\python.exe benchmarks/cluster.py up --console --workers 2
```

Open `http://127.0.0.1:4408` and register a lab account. Copy its `user.id` from the lab console's `/api/v1/auth/me` response. Grant access using the host-side runner.

```powershell
& .\.venv\Scripts\python.exe benchmarks/cluster.py grant <user-uuid>
```

Open **Systems Lab** and select the task count, tasks per workflow, topology, scenario, task delay, and deadline. Progress shows durable state. Cancel requests the normal transactional execution cancellation for all linked runs. The coordinator resumes from PostgreSQL after service restarts and stops admitting new work at the deadline.

| Control | Behavior |
| --- | --- |
| Environment | The `flowforge-lab` Compose project uses an internal network, independent vault-free credentials, and a separate `flowforge_lab` database and broker. The API requires both lab mode and that PostgreSQL database designation. |
| Permissions | A lab account needs a host-issued lab grant and owner or admin membership in the active workspace. Experiments and results are scoped to the workspace. API keys cannot launch or cancel experiments. |
| Resource bounds | One active experiment, 100 logical tasks per individual workflow at most, bounded submission batches, time limits, and per-container CPU and memory caps. The normal engine handles all DAGs. |
| High-load confirmation | 100 tasks are enabled by default. Type `RUN 1000` for 1,000 tasks. Set `LAB_MAX_TASKS=10000` in `.env.lab` and restart the lab to enable 10,000 tasks, which require `RUN 10000`. Use a dedicated host for that workload when local capacity is limited. |
| Synthetic scenarios | Parallel fan-out or sequential chains, deterministic task failure, deadline expiry, and retry exhaustion. Simulated network latency is a bounded delay in the task, with no outbound request or actual network fault. |
| Fault injection | Only the host-side runner may terminate one actively assigned worker or restart the scheduler. It verifies the lab health marker and the Docker project, service, and lab labels before acting. The operator must provide `--confirm-fault`. The API and frontend have no Docker socket. |

The lab uses localhost ports `8408` and `4408` and its own session cookie. Its passwords live in the ignored `.env.lab` file. The dedicated Postgres volume persists across `benchmarks/cluster.py down`. [Docker isolated networks](https://docs.docker.com/reference/compose-file/networks/)

## Reproduce benchmarks

Run equivalent 100-task trials on one, two, and four workers. Change output paths for subsequent runs so prior results remain available.

```powershell
$tool = '.\.venv\Scripts\python.exe'
& $tool benchmarks/cluster.py run --workers 1 2 4 --output benchmarks/results/scaling-repeat
& $tool benchmarks/cluster.py run --workers 2 --scenario network_delay --fault worker --confirm-fault --output benchmarks/results/worker-recovery-repeat
& $tool benchmarks/cluster.py run --workers 2 --scenario network_delay --fault scheduler --confirm-fault --output benchmarks/results/scheduler-recovery-repeat
& $tool -m locust -f benchmarks/locustfile.py --host http://127.0.0.1:8408 --headless --users 8 --spawn-rate 4 --run-time 20s --csv benchmarks/results/locust-repeat --only-summary
```

The Python runner measures successful tasks per second, workflow and queue wait percentiles, retries, outcome rates, and observed recovery. Reports retain the workload, worker configuration, Docker CPU and memory samples, operating environment, methodology, and measured timestamps. Locust measures API readiness and liveness traffic independently of worker scaling. Run tests and background workloads separately when comparing throughput across machines. [Locust command-line configuration](https://docs.locust.io/en/stable/configuration.html)

## Verification commands

Use `npm run test:components` in `frontend` for frontend component tests. The standard Playwright suite checks that the main stack rejects lab requests. With the lab console running, run the dedicated browser test using `FLOWFORGE_LAB_BROWSER=1` and `FLOWFORGE_BASE_URL=http://127.0.0.1:4408`. On Windows, set `FLOWFORGE_TEST_PYTHON` to the project virtual environment's Python executable so the test can issue and verify a lab grant. [Development checks](DEVELOPMENT.md)

```powershell
$env:FLOWFORGE_LAB_BROWSER = '1'
$env:FLOWFORGE_BASE_URL = 'http://127.0.0.1:4408'
$env:FLOWFORGE_TEST_PYTHON = (Resolve-Path '.\.venv\Scripts\python.exe').Path
npm.cmd --prefix frontend run test:e2e -- --grep 'authorized operator can launch'
```

To verify the local telemetry pipeline, start the overlay with `OTEL_TRACES_SAMPLE_RATIO=1` and run `python benchmarks/verify_observability.py`. Pass `--web-port` if the main console uses a nondefault port. The script checks Prometheus collection and alert rules, both native monitoring interfaces, and a linked API and worker trace using Jaeger's stable v3 HTTP query API. Restore the chosen sampling ratio after verification.
