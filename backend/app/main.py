import asyncio
import logging
from contextlib import asynccontextmanager
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse, Response
from opentelemetry.trace import SpanKind, StatusCode
from prometheus_client import CONTENT_TYPE_LATEST
from sqlalchemy.orm import sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from app.api import (
    ai,
    analytics,
    approvals,
    auth,
    builder,
    connections,
    executions,
    files,
    health,
    lab,
    monitoring,
    operations,
    platform,
    templates,
    triggers,
    workspaces,
)
from app.core.config import Settings
from app.core.database import build_engine
from app.core.errors import ApiError
from app.core.security import redis_client
from app.core.telemetry import configure_logging, request_id, tracer
from app.models import ApiUsage
from app.services.lab import designated
from app.services.metrics import ApiMetrics

logger = logging.getLogger("flowforge.api")


def route_template(request: Request) -> str:
    template = getattr(request.scope.get("route"), "path", None)
    if not template:
        return "unmatched"
    if request.scope["path"].startswith("/api/v1/") and not template.startswith("/api/v1/"):
        return f"/api/v1{template}"
    return template


def create_app(config: Settings | None = None) -> FastAPI:
    if config is None:
        configure_logging()
    config = config or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = build_engine(config.sqlalchemy_url())
        cache = redis_client(config)
        app.state.sessions = sessionmaker(engine, expire_on_commit=False)
        app.state.redis = cache
        app.state.stream_slots = asyncio.Semaphore(40)
        try:
            yield
        finally:
            cache.close()
            engine.dispose()

    app = FastAPI(
        title="FlowForge AI",
        version="1.0.0-rc.1",
        lifespan=lifespan,
        debug=False,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.state.settings = config
    metrics = ApiMetrics(config)
    api_trace = tracer(config, "api")

    if config.metrics_enabled:

        @app.get("/metrics", include_in_schema=False)
        def expose_metrics():
            return Response(metrics.render(app.state.sessions), media_type=CONTENT_TYPE_LATEST)

    if config.lab_enabled:

        @app.get("/labz", include_in_schema=False)
        def verify_lab_stack():
            with app.state.sessions() as db:
                if designated(db, config):
                    return {"environment": "flowforge_lab"}
            raise ApiError(404, "lab_disabled", "The lab database designation is missing.")

    @app.get("/api/openapi.json", include_in_schema=False)
    def openapi_document():
        return app.openapi()

    @app.get("/api/docs", include_in_schema=False)
    def docs_page():
        return get_swagger_ui_html(
            openapi_url="/api/openapi.json",
            title="FlowForge REST API",
            swagger_js_url="/swagger-ui/swagger-ui-bundle.js",
            swagger_css_url="/swagger-ui/swagger-ui.css",
            swagger_favicon_url="/swagger-ui/favicon-32x32.png",
            swagger_ui_parameters={"validatorUrl": None},
        )

    def error_response(
        request: Request, status: int, code: str, message: str, headers=None, **details
    ):
        return JSONResponse(
            {
                "error": {
                    "code": code,
                    "message": message,
                    "request_id": request.state.request_id,
                    **details,
                }
            },
            status_code=status,
            headers=headers,
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        started = monotonic()
        request.state.request_id = uuid4().hex
        context = request_id.set(request.state.request_id)
        try:
            with api_trace.start_as_current_span(
                "http.request",
                kind=SpanKind.SERVER,
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                response = await complete_request(request, call_next, started)
                route = route_template(request)
                elapsed = monotonic() - started
                span.update_name(f"{request.method} {route}")
                span.set_attributes(
                    {
                        "http.route": route,
                        "http.request.method": request.method,
                        "http.response.status_code": response.status_code,
                        "flowforge.request.id": request.state.request_id,
                    }
                )
                if response.status_code >= 500:
                    span.set_status(StatusCode.ERROR)
                if route != "/metrics":
                    metrics.observe(request.method, route, response.status_code, elapsed)
                    logger.info(
                        "HTTP request completed",
                        extra={
                            "event": "http.request",
                            "request_id": request.state.request_id,
                            "route": route,
                            "method": request.method,
                            "status": response.status_code,
                            "duration_ms": round(elapsed * 1000, 2),
                        },
                    )
                return response
        finally:
            request_id.reset(context)

    async def complete_request(request: Request, call_next, started):
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(
                "Unhandled API error request_id=%s method=%s exception=%s",
                request.state.request_id,
                request.method,
                type(exc).__name__,
            )
            response = error_response(
                request, 500, "internal_error", "An unexpected error occurred."
            )
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if key_id := getattr(request.state, "api_key_id", None):
            route = request.scope.get("route")
            duration = int((monotonic() - started) * 1000)

            def record_usage():
                with request.app.state.sessions.begin() as db:
                    db.add(
                        ApiUsage(
                            key_id=key_id,
                            route=route.path if route else "unknown",
                            method=request.method,
                            status=response.status_code,
                            duration_ms=duration,
                        )
                    )

            try:
                await run_in_threadpool(record_usage)
            except Exception as exc:
                logger.error(
                    "API usage write failed request_id=%s exception=%s",
                    request.state.request_id,
                    type(exc).__name__,
                )
        return response

    @app.exception_handler(ApiError)
    async def expected_error(request: Request, exc: ApiError):
        return error_response(request, exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        fields = [
            {"path": list(issue["loc"]), "code": issue["type"], "message": issue["msg"]}
            for issue in exc.errors()
        ]
        return error_response(
            request,
            422,
            "validation_error",
            "Check the highlighted values and try again.",
            fields=fields,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error_response(request, exc.status_code, "http_error", str(exc.detail), exc.headers)

    app.include_router(health.router)
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(workspaces.router, prefix="/api/v1")
    app.include_router(executions.router, prefix="/api/v1")
    app.include_router(operations.router, prefix="/api/v1")
    app.include_router(builder.router, prefix="/api/v1")
    app.include_router(files.router, prefix="/api/v1")
    app.include_router(triggers.router, prefix="/api/v1")
    app.include_router(monitoring.router, prefix="/api/v1")
    app.include_router(analytics.router, prefix="/api/v1")
    app.include_router(ai.router, prefix="/api/v1")
    app.include_router(platform.router, prefix="/api/v1")
    app.include_router(connections.router, prefix="/api/v1")
    app.include_router(approvals.router, prefix="/api/v1")
    app.include_router(templates.router, prefix="/api/v1")
    app.include_router(lab.router, prefix="/api/v1")
    return app
