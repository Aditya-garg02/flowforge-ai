import asyncio
import logging
import signal
from dataclasses import dataclass
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.database import build_engine
from app.engine.contracts import Definition, Problem
from app.engine.executor import Executor, LocalExecutor, Outcome
from app.engine.graph import compile_graph
from app.engine.http import GuardedHttp
from app.engine.nodes import BUILTINS
from app.engine.registry import LogLevel
from app.engine.states import TERMINAL_RUNS, InvalidTransition, RunState, TaskState
from app.models import Execution, WorkflowVersion
from app.repositories import executions as store

logger = logging.getLogger("flowforge.worker")
LEADER_LOCK = 0x464C4F57464F5247


@dataclass(frozen=True)
class Job:
    id: UUID
    definition: dict[str, JsonValue]
    inputs: dict[str, JsonValue]


class DatabaseReporter:
    def __init__(self, sessions: sessionmaker[Session], run: UUID):
        self.sessions = sessions
        self.run = run

    def _record(self, db: Session, node: str):
        if store.locked_run(db, self.run).status != RunState.RUNNING:
            raise InvalidTransition("Task writes require a running execution")
        record = store.task(db, self.run, node)
        if record is None:
            raise RuntimeError("Execution task record is missing")
        return record

    async def task(
        self, node: str, state: TaskState, *, output=None, error: Problem | None = None
    ) -> None:
        def write():
            with self.sessions.begin() as db:
                store.move_task(db, self._record(db, node), state, output=output, error=error)

        await asyncio.to_thread(write)

    async def log(self, node: str, level: LogLevel, event: str, message: str) -> None:
        def write():
            with self.sessions.begin() as db:
                store.append_log(db, self._record(db, node), level, event, message)

        await asyncio.to_thread(write)

    async def cancellation_requested(self) -> bool:
        def read():
            with self.sessions() as db:
                return (
                    db.scalar(select(Execution.cancel_requested_at).where(Execution.id == self.run))
                    is not None
                )

        return await asyncio.to_thread(read)


def claim(sessions: sessionmaker[Session]) -> Job | None:
    with sessions.begin() as db:
        run = store.pending_run(db)
        if run is None:
            return None
        version = db.get(WorkflowVersion, run.workflow_version_id)
        store.begin(run)
        return Job(run.id, version.definition, run.input_data)


def finish(sessions: sessionmaker[Session], run_id: UUID, outcome: Outcome) -> None:
    with sessions.begin() as db:
        run = store.locked_run(db, run_id)
        if run.status not in TERMINAL_RUNS:
            store.finish(db, run, outcome)


def recover(sessions: sessionmaker[Session]) -> None:
    with sessions() as db:
        interrupted = list(
            db.scalars(select(Execution.id).where(Execution.status == RunState.RUNNING))
        )
    for run_id in interrupted:
        finish(
            sessions,
            run_id,
            Outcome(
                RunState.FAILED,
                error=Problem(
                    "worker_interrupted", "The local worker stopped during this execution."
                ),
            ),
        )


async def execute_job(sessions: sessionmaker[Session], executor: Executor, job: Job) -> None:
    try:
        graph = compile_graph(Definition.model_validate(job.definition), BUILTINS)
        result = await executor.execute(graph, job.inputs, DatabaseReporter(sessions, job.id))
        await asyncio.to_thread(finish, sessions, job.id, result)
    except asyncio.CancelledError:
        await asyncio.to_thread(
            finish,
            sessions,
            job.id,
            Outcome(
                RunState.FAILED,
                error=Problem(
                    "worker_interrupted", "The local worker stopped during this execution."
                ),
            ),
        )
        raise
    except Exception as exc:
        logger.error("Execution %s interrupted (%s)", job.id, type(exc).__name__)
        await asyncio.to_thread(
            finish,
            sessions,
            job.id,
            Outcome(
                RunState.FAILED,
                error=Problem(
                    "executor_failure", "The local executor could not finish this execution."
                ),
            ),
        )


async def work(settings: Settings, stop: asyncio.Event) -> None:
    database = build_engine(settings.sqlalchemy_url())
    sessions = sessionmaker(database, expire_on_commit=False)
    executor = LocalExecutor(
        GuardedHttp(settings.engine_http_hosts),
        concurrency=settings.engine_max_tasks,
        per_run=settings.engine_tasks_per_run,
    )
    active: set[asyncio.Task] = set()
    try:
        with database.connect().execution_options(isolation_level="AUTOCOMMIT") as leader:

            def leader_query(sql: str, **parameters):
                return leader.scalar(text(sql), parameters)

            if not await asyncio.to_thread(
                leader_query, "SELECT pg_try_advisory_lock(:key)", key=LEADER_LOCK
            ):
                raise RuntimeError("Only one local executor may be connected to this database")
            leader_pid = await asyncio.to_thread(leader_query, "SELECT pg_backend_pid()")
            try:
                await asyncio.to_thread(recover, sessions)
                logger.info("Local worker is accepting executions")
                while not stop.is_set():
                    for task in [item for item in active if item.done()]:
                        active.remove(task)
                        task.result()
                    # A replacement session cannot hold the original advisory lock.
                    if leader_pid != await asyncio.to_thread(
                        leader_query, "SELECT pg_backend_pid()"
                    ):
                        raise RuntimeError("Local executor lost database leadership")
                    while len(active) < settings.engine_max_runs and not stop.is_set():
                        job = await asyncio.to_thread(claim, sessions)
                        if job is None:
                            break
                        active.add(asyncio.create_task(execute_job(sessions, executor, job)))
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=0.25)
                    except TimeoutError:
                        pass
            finally:
                for task in active:
                    task.cancel()
                await asyncio.gather(*active, return_exceptions=True)
                if not leader.invalidated:
                    await asyncio.to_thread(
                        leader_query, "SELECT pg_advisory_unlock(:key)", key=LEADER_LOCK
                    )
    finally:
        database.dispose()


async def main() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    try:
        loop.add_signal_handler(signal.SIGTERM, stop.set)
    except NotImplementedError:
        signal.signal(signal.SIGTERM, lambda *_: loop.call_soon_threadsafe(stop.set))
    await work(Settings(), stop)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
