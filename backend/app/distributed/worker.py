import asyncio
import logging
import os
import socket
from functools import cache
from threading import Event, Thread
from uuid import UUID, uuid4

from celery import signals
from opentelemetry.trace import SpanKind, StatusCode
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.database import build_engine
from app.core.telemetry import configure_logging, parent, tracer
from app.distributed.broker import TASK_NAME, create_celery
from app.distributed.probe import pulse, reset
from app.engine.contracts import Problem
from app.engine.executor import execute_attempt
from app.engine.http import GuardedHttp
from app.engine.registry import LogLevel, NodeContext
from app.models import WorkerPresence
from app.repositories import distributed as store
from app.services.ai_worker import WorkerAi
from app.services.workspace_files import WorkspaceResources
from app.services.workspace_files import store as store_files

settings = Settings()
app = create_celery(settings)
worker_id = uuid4()
name = f"flowforge@{socket.gethostname()}"
heartbeat_period = min(settings.engine_worker_timeout / 3, 2)
shutdown = Event()
stopping = Event()
logger = logging.getLogger("flowforge.worker")
presence: Thread | None = None


@cache
def child_sessions(_pid: int) -> sessionmaker[Session]:
    return sessionmaker(build_engine(settings.sqlalchemy_url()), expire_on_commit=False)


async def assigned(dispatch_id: UUID) -> None:
    sessions = child_sessions(os.getpid())

    async def database(operation, *args, **kwargs):
        def transact():
            with sessions.begin() as db:
                return operation(db, dispatch_id, worker_id, *args, **kwargs)

        return await asyncio.to_thread(transact)

    job = await database(store.claim, settings)
    if job is None or not await database(store.renew, settings):
        return
    context = {
        "execution_id": str(job.execution),
        "task_id": str(job.task_id),
        "dispatch_id": str(dispatch_id),
        "request_id": job.correlation_id,
        "attempt": job.attempt,
    }
    with tracer(settings, "worker").start_as_current_span(
        "workflow.task.attempt",
        context=parent(job.traceparent),
        kind=SpanKind.CONSUMER,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        span.set_attributes(
            {
                "flowforge.execution.id": context["execution_id"],
                "flowforge.task.id": context["task_id"],
                "flowforge.task.attempt": job.attempt,
                "flowforge.node.type": job.node.spec.type,
            }
        )
        logger.info("Task attempt claimed", extra={**context, "event": "task.claim"})
        result = await execute_assignment(sessions, database, job)
        if result == "failed":
            span.set_status(StatusCode.ERROR)
        span.set_attribute("flowforge.task.outcome", result)
        logger.info("Task attempt finished", extra={**context, "event": f"task.{result}"})


async def execute_assignment(sessions, database, job):
    resources = WorkspaceResources(sessions, job.workspace, settings)

    async def log(level: LogLevel, event: str, message: str) -> None:
        if not await database(store.log, settings, level, event, message):
            raise asyncio.CancelledError

    async def watch_lease() -> None:
        while True:
            await asyncio.sleep(min(1, settings.engine_lease_seconds / 3))
            if not await database(store.renew, settings):
                return

    task = asyncio.create_task(
        execute_attempt(
            job.node,
            job.values,
            NodeContext(
                job.inputs,
                GuardedHttp(settings.engine_http_hosts),
                log,
                resources,
                WorkerAi(settings, sessions, job.workspace, job.execution, job.node.spec.id),
            ),
        )
    )
    watchdog = asyncio.create_task(watch_lease())
    try:
        done, _ = await asyncio.wait({task, watchdog}, return_when=asyncio.FIRST_COMPLETED)
        if watchdog in done:
            watchdog.result()
            return "lease_lost"
        if task.cancelled():
            return "interrupted"
        try:
            output = task.result()
        except Problem as error:
            return "failed" if await database(store.settle, settings, error=error) else "lease_lost"
        else:

            def checkpoint(db, attempt, worker):
                if store.settle(db, attempt, worker, settings, output=output):
                    store_files(db, job.workspace, resources.generated)
                    return True
                return False

            try:
                return "succeeded" if await database(checkpoint) else "lease_lost"
            except Problem as error:
                return (
                    "failed"
                    if await database(store.settle, settings, error=error)
                    else "lease_lost"
                )
    finally:
        watchdog.cancel()
        task.cancel()
        await asyncio.gather(watchdog, task, return_exceptions=True)


@app.task(name=TASK_NAME)
def execute(dispatch_id: str) -> None:
    asyncio.run(assigned(UUID(dispatch_id)))


def adjust_consumer(consumer, drain: bool) -> None:
    if stopping.is_set() or consumer.task_consumer is None:
        return
    for queue in settings.worker_queues:
        consuming = consumer.task_consumer.consuming_from(queue)
        if drain and consuming:
            consumer.cancel_task_queue(queue)
        elif not drain and not consuming:
            consumer.add_task_queue(queue)


def report_presence(consumer) -> None:
    # The parent uses fresh connections. Prefork children never reuse a parent session.
    engine = build_engine(settings.sqlalchemy_url(), poolclass=NullPool)
    sessions = sessionmaker(engine)
    last_drain = None
    try:
        while not shutdown.is_set():
            try:
                with sessions.begin() as db:
                    now = store.clock(db)
                    row = db.get(WorkerPresence, worker_id, with_for_update=True)
                    if row is None:
                        row = WorkerPresence(
                            id=worker_id,
                            name=name,
                            queues=list(settings.worker_queues),
                            concurrency=settings.engine_worker_concurrency,
                            last_seen_at=now,
                            drain_requested=False,
                            draining=False,
                        )
                        db.add(row)
                    drain = row.drain_requested or stopping.is_set()
                    row.draining = drain
                    row.last_seen_at = now
                if drain != last_drain or drain:
                    consumer.call_soon(adjust_consumer, consumer, drain)
                    last_drain = drain
                pulse("worker")
            except Exception as exc:
                logger.warning("Worker heartbeat unavailable (%s)", type(exc).__name__)
            shutdown.wait(heartbeat_period)
        with sessions.begin() as db:
            if row := db.get(WorkerPresence, worker_id, with_for_update=True):
                row.draining = True
                row.stopped_at = store.clock(db)
    except Exception as exc:
        logger.warning("Worker shutdown registration unavailable (%s)", type(exc).__name__)
    finally:
        engine.dispose()


@signals.worker_ready.connect
def ready(sender, **_kwargs):
    global presence
    presence = Thread(
        target=report_presence, args=(sender,), name="flowforge-presence", daemon=True
    )
    presence.start()


@signals.worker_shutting_down.connect
def warm_stop(**_kwargs):
    stopping.set()


@signals.worker_shutdown.connect
def stopped(**_kwargs):
    shutdown.set()
    if presence:
        presence.join(timeout=5)


if __name__ == "__main__":
    configure_logging()
    app.conf.worker_hijack_root_logger = False
    app.conf.worker_redirect_stdouts = False
    reset("worker")
    app.worker_main(
        [
            "worker",
            "--loglevel=INFO",
            f"--hostname={name}",
            "--pool=prefork",
            f"--concurrency={settings.engine_worker_concurrency}",
            f"--queues={','.join(settings.worker_queues)}",
            "--without-mingle",
            "--without-gossip",
            "--without-heartbeat",
        ]
    )
