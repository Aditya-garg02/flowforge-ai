import json
import logging
import os
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import cache

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from app.core.redaction import text

request_id = ContextVar("request_id", default=None)
propagator = TraceContextTextMapPropagator()
fields = (
    "event",
    "request_id",
    "execution_id",
    "task_id",
    "dispatch_id",
    "attempt",
    "route",
    "method",
    "status",
    "duration_ms",
)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        data = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": text(record.getMessage()),
        }
        for field in fields:
            if (value := getattr(record, field, None)) is not None:
                data[field] = value
        span = trace.get_current_span().get_span_context()
        if span.is_valid:
            data["trace_id"] = f"{span.trace_id:032x}"
            data["span_id"] = f"{span.span_id:016x}"
        return json.dumps(data, default=str, separators=(",", ":"))


def configure_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    logging.getLogger("flowforge").setLevel(logging.INFO)
    # Access logs are emitted by our middleware with route templates only.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        server = logging.getLogger(name)
        server.handlers.clear()
        server.propagate = True


@cache
def provider(_pid, service, endpoint, ratio):
    if not endpoint:
        return None
    tracing = TracerProvider(
        resource=Resource.create({"service.name": f"flowforge-{service}"}),
        sampler=ParentBased(TraceIdRatioBased(ratio)),
    )
    tracing.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(
                endpoint=f"{endpoint.rstrip('/')}/v1/traces",
                timeout=3,
            )
        )
    )
    return tracing


def tracer(settings, service):
    tracing = provider(
        os.getpid(),
        service,
        settings.otel_exporter_otlp_endpoint,
        settings.otel_traces_sample_ratio,
    )
    return tracing.get_tracer("flowforge") if tracing else trace.NoOpTracer()


def traceparent():
    carrier = {}
    propagator.inject(carrier)
    return carrier.get("traceparent")


def parent(value):
    return propagator.extract({"traceparent": value} if value else {})
