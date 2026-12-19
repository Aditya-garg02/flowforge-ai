import logging
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import Db

router = APIRouter(tags=["Health"])
logger = logging.getLogger(__name__)
SCHEMA_HEAD = "20261216_0008"


@router.get("/healthz")
def live() -> dict[str, Literal["ok"]]:
    return {"status": "ok"}


@router.get("/readyz")
def ready(request: Request, db: Db) -> JSONResponse:
    checks = {"postgresql": "ok", "redis": "ok"}
    try:
        if set(db.scalars(text("SELECT version_num FROM alembic_version"))) != {SCHEMA_HEAD}:
            checks["postgresql"] = "schema_mismatch"
    except SQLAlchemyError as exc:
        logger.warning("Readiness PostgreSQL check failed (%s)", type(exc).__name__)
        checks["postgresql"] = "unavailable"
    try:
        if not request.app.state.redis.ping():
            checks["redis"] = "unavailable"
    except RedisError as exc:
        logger.warning("Readiness Redis check failed (%s)", type(exc).__name__)
        checks["redis"] = "unavailable"
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        {"status": "ready" if healthy else "not_ready", "checks": checks},
        status_code=200 if healthy else 503,
    )
