from datetime import timedelta
from threading import Lock
from time import monotonic

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    ProcessCollector,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import text

from app.core.database import utc_now

METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
ROUTES = {"/healthz", "/readyz", "/labz", "/metrics", "/api/docs", "/api/openapi.json"}
QUANTILES = ["0.5", "0.95", "0.99"]


class ApiMetrics:
    def __init__(self, settings):
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        self.requests = Counter(
            "flowforge_api_requests_total",
            "HTTP responses.",
            ["method", "route", "status_class"],
            registry=self.registry,
        )
        self.latency = Histogram(
            "flowforge_api_request_duration_seconds",
            "HTTP request duration.",
            ["method", "route"],
            registry=self.registry,
        )
        self.collector_up = Gauge(
            "flowforge_runtime_metrics_up",
            "Availability of database-backed metrics.",
            registry=self.registry,
        )
        self.settings = settings
        self.lock = Lock()
        self.next_refresh = 0.0
        self.snapshot = b""

    def observe(self, method, route, code, elapsed):
        method = method if method in METHODS else "OTHER"
        route = route if route in ROUTES or route.startswith("/api/v1/") else "unmatched"
        self.requests.labels(method, route, f"{code // 100}xx").inc()
        self.latency.labels(method, route).observe(elapsed)

    def render(self, sessions):
        with self.lock:
            if monotonic() >= self.next_refresh:
                # A failed database projection leaves API metrics available and marks runtime data unavailable.
                from sqlalchemy.exc import SQLAlchemyError

                try:
                    with sessions() as db:
                        observations = (
                            runtime_snapshot(db, self.settings)
                            if db.bind.dialect.name == "postgresql"
                            else []
                        )
                    registry = CollectorRegistry()
                    registry.register(Snapshot(observations))
                    self.snapshot = generate_latest(registry)
                    self.collector_up.set(1)
                except SQLAlchemyError:
                    self.snapshot = b""
                    self.collector_up.set(0)
                self.next_refresh = monotonic() + 10
        return generate_latest(self.registry) + self.snapshot


class Snapshot:
    def __init__(self, metrics):
        self.metrics = metrics

    def collect(self):
        yield from self.metrics


def runtime_snapshot(db, settings):
    now = utc_now()
    args = {
        "now": now,
        "minute": now - timedelta(minutes=1),
        "window": now - timedelta(minutes=15),
        "heartbeat": now - timedelta(seconds=settings.engine_worker_timeout),
    }
    db.execute(text("SET LOCAL statement_timeout = '3s'"))
    metrics = []

    def rows(query):
        return db.execute(text(query), args).all()

    def add(name, description, labels, values):
        gauge = GaugeMetricFamily(f"flowforge_{name}", description, labels=labels)
        for label_values, value in values:
            if value is not None:
                gauge.add_metric(label_values, value)
        metrics.append(gauge)

    for name, table in (("workflow", "executions"), ("task", "task_executions")):
        finished = dict(
            rows(
                f"SELECT status, count(*) FROM {table} WHERE finished_at >= :minute GROUP BY status"
            )
        )
        add(
            f"{name}_completions_last_minute",
            "Terminal logical executions in the previous 60 seconds.",
            ["outcome"],
            [
                ([status], finished.get(status, 0))
                for status in ("succeeded", "failed", "cancelled", "skipped")
                if name == "task" or status != "skipped"
            ],
        )

    workers = rows("""SELECT count(*) FILTER (WHERE NOT draining AND NOT drain_requested),
                      count(*) FILTER (WHERE draining OR drain_requested)
                      FROM worker_presence WHERE stopped_at IS NULL AND last_seen_at >= :heartbeat""")[
        0
    ]
    add(
        "workers",
        "Workers with a fresh heartbeat by availability.",
        ["state"],
        zip((["online"], ["draining"]), workers, strict=True),
    )
    worker_absent = rows("""SELECT count(*) FROM worker_presence
                             WHERE stopped_at IS NULL AND last_seen_at >= :window AND last_seen_at < :heartbeat""")[
        0
    ][0]
    add(
        "workers_missed_heartbeat",
        "Workers seen in the last 15 minutes that missed their heartbeat deadline.",
        [],
        [([], worker_absent)],
    )
    open_attempts = {
        queue: (waiting, running)
        for queue, waiting, running in rows("""SELECT queue,
                     count(*) FILTER (WHERE claimed_at IS NULL), count(*) FILTER (WHERE claimed_at IS NOT NULL)
                     FROM task_dispatches WHERE closed_at IS NULL GROUP BY queue""")
    }
    for index, (name, description) in enumerate(
        (
            (
                "queue_depth",
                "Durable open attempts awaiting claim, including outbox and broker wait.",
            ),
            ("worker_active_tasks", "Claimed attempts that have not reached a terminal outcome."),
        )
    ):
        add(
            name,
            description,
            ["queue"],
            [([queue], open_attempts.get(queue, (0, 0))[index]) for queue in ("compute", "http")],
        )

    add(
        "task_retries_last_minute",
        "Retry attempts created in the last minute.",
        [],
        [
            (
                [],
                rows(
                    "SELECT count(*) FROM task_dispatches WHERE created_at >= :minute AND attempt > 1"
                )[0][0],
            )
        ],
    )
    add(
        "dead_letters",
        "Task dispatches moved to application-managed dead-letter handling.",
        [],
        [
            (
                [],
                rows("SELECT count(*) FROM task_dispatches WHERE dead_lettered_at IS NOT NULL")[0][
                    0
                ],
            )
        ],
    )
    add(
        "scheduler_lag",
        "Enabled scheduled triggers whose next fire time is overdue.",
        [],
        [
            (
                [],
                rows(
                    "SELECT count(*) FROM workflow_triggers WHERE enabled AND next_fire_at < :now"
                )[0][0],
            )
        ],
    )
    for name, table, where, duration in (
        (
            "queue_wait",
            "task_dispatches",
            "claimed_at >= :window",
            "extract(epoch FROM claimed_at - created_at)",
        ),
        (
            "task_attempt",
            "task_dispatches",
            "closed_at >= :window AND claimed_at IS NOT NULL",
            "extract(epoch FROM closed_at - claimed_at)",
        ),
        (
            "workflow_completion",
            "executions",
            "finished_at >= :window",
            "extract(epoch FROM finished_at - created_at)",
        ),
        (
            "ai_provider",
            "ai_records",
            "created_at >= :window AND provider_duration_ms IS NOT NULL",
            "provider_duration_ms / 1000.0",
        ),
    ):
        quantiles = rows(
            f"SELECT percentile_cont(ARRAY[0.5,0.95,0.99]) WITHIN GROUP (ORDER BY {duration}) FROM {table} WHERE {where}"
        )[0][0]
        add(
            f"{name}_seconds",
            "Observed duration percentiles over the last 15 minutes.",
            ["quantile"],
            [
                ([label], value)
                for label, value in zip(QUANTILES, quantiles or [None] * 3, strict=True)
            ],
        )

    ai = rows(
        "SELECT coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0) FROM ai_records WHERE created_at >= :minute"
    )[0]
    add(
        "ai_tokens_last_minute",
        "Reported AI token use for records created in the last minute.",
        ["direction"],
        zip((["input"], ["output"]), ai, strict=True),
    )
    connections = rows(
        "SELECT state, count(*) FROM pg_stat_activity WHERE datname = current_database() GROUP BY state"
    )
    totals = dict.fromkeys(("active", "idle", "idle in transaction", "other"), 0)
    for state, count in connections:
        totals[state if state in totals else "other"] += count
    add(
        "database_connections",
        "PostgreSQL sessions for the application database.",
        ["state"],
        [([state], count) for state, count in totals.items()],
    )
    return metrics
