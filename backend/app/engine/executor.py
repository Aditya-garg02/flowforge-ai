import asyncio
import heapq
import logging
from dataclasses import dataclass
from typing import Protocol

from pydantic import JsonValue, ValidationError

from app.engine.contracts import Problem, validate_json, workflow_output
from app.engine.graph import CompiledNode, Graph, dependency_values
from app.engine.registry import HttpTransport, LogLevel, NodeContext
from app.engine.states import RunState, TaskState

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Outcome:
    state: RunState
    output: dict[str, JsonValue] | None = None
    error: Problem | None = None


class Reporter(Protocol):
    async def task(
        self,
        node: str,
        state: TaskState,
        *,
        output: dict[str, JsonValue] | None = None,
        error: Problem | None = None,
    ) -> None: ...

    async def log(self, node: str, level: LogLevel, event: str, message: str) -> None: ...

    async def cancellation_requested(self) -> bool: ...


class Executor(Protocol):
    async def execute(
        self, graph: Graph, inputs: dict[str, JsonValue], reporter: Reporter
    ) -> Outcome: ...


async def execute_attempt(
    node: CompiledNode, values: list[JsonValue], context: NodeContext
) -> dict[str, JsonValue]:
    try:
        validate_json(values)
        typed_inputs = node.kind.input_schema.model_validate({"values": values})
        async with asyncio.timeout(node.spec.timeout_seconds):
            output = await node.kind.execute(node.config, typed_inputs, context)
        result = node.kind.output_schema.model_validate(output.model_dump()).model_dump(mode="json")
        validate_json(result)
        return result
    except TimeoutError as exc:
        raise Problem("task_timeout", "The task exceeded its configured timeout.", True) from exc
    except Problem:
        raise
    except ValidationError as exc:
        raise Problem(
            "node_contract", "The node input or output did not match its contract."
        ) from exc
    except Exception as exc:
        logger.error("Node %s failed (%s)", node.spec.type, type(exc).__name__)
        raise Problem("node_error", "The node encountered an unexpected error.") from exc


class LocalExecutor:
    def __init__(
        self, http: HttpTransport, *, concurrency: int, per_run: int, poll_interval: float = 0.2
    ):
        if min(concurrency, per_run) < 1 or poll_interval <= 0:
            raise ValueError("Executor limits must be positive")
        self.http = http
        self.slots = asyncio.Semaphore(concurrency)
        self.per_run = min(per_run, concurrency)
        self.poll_interval = poll_interval

    async def execute(
        self, graph: Graph, inputs: dict[str, JsonValue], reporter: Reporter
    ) -> Outcome:
        outputs: dict[str, dict[str, JsonValue]] = {}
        remaining = {node: len(edges) for node, edges in graph.inbound.items()}
        order = {node: i for i, node in enumerate(graph.order)}
        ready: list[tuple[int, int, str]] = []
        active: dict[asyncio.Task[dict[str, JsonValue] | None], str] = {}
        failed = False

        def values(node: str) -> list[JsonValue]:
            return dependency_values(graph, node, outputs)

        async def mark_ready(node: str) -> None:
            await reporter.task(node, TaskState.READY)
            heapq.heappush(ready, (-graph.nodes[node].spec.priority, order[node], node))

        async def settle(node: str) -> None:
            finished = [node]
            while finished:
                for edge in graph.outbound[finished.pop()]:
                    target = edge.target
                    remaining[target] -= 1
                    if remaining[target] != 0:
                        continue
                    if values(target):
                        await mark_ready(target)
                    else:
                        await reporter.task(target, TaskState.SKIPPED)
                        finished.append(target)

        async def watch_cancellation() -> None:
            while not await reporter.cancellation_requested():
                await asyncio.sleep(self.poll_interval)

        if await reporter.cancellation_requested():
            return Outcome(RunState.CANCELLED)
        watcher = asyncio.create_task(watch_cancellation())
        try:
            for node in graph.order:
                if not graph.inbound[node]:
                    await mark_ready(node)
            while ready or active:
                while ready and len(active) < self.per_run and not watcher.done():
                    _, _, node = heapq.heappop(ready)
                    task = asyncio.create_task(
                        self.run_node(graph.nodes[node], values(node), inputs, reporter)
                    )
                    active[task] = node
                done, _ = await asyncio.wait(
                    {watcher, *active}, return_when=asyncio.FIRST_COMPLETED
                )
                if watcher in done:
                    watcher.result()
                    return Outcome(RunState.CANCELLED)
                for task in sorted(done, key=lambda item: order[active[item]]):
                    node = active.pop(task)
                    result = task.result()
                    if result is None:
                        failed = True
                    else:
                        outputs[node] = result
                    await settle(node)
            if failed:
                return Outcome(
                    RunState.FAILED, error=Problem("task_failed", "One or more tasks failed.")
                )
            try:
                return Outcome(
                    RunState.SUCCEEDED, output=workflow_output(graph.definition, outputs)
                )
            except Problem as error:
                return Outcome(RunState.FAILED, error=error)
        finally:
            for task in [watcher, *active]:
                task.cancel()
            await asyncio.gather(watcher, *active, return_exceptions=True)

    async def run_node(
        self,
        node: CompiledNode,
        values: list[JsonValue],
        inputs: dict[str, JsonValue],
        reporter: Reporter,
    ) -> dict[str, JsonValue] | None:
        node_id = node.spec.id

        async def log(level: LogLevel, event: str, message: str) -> None:
            await reporter.log(node_id, level, event, message)

        context = NodeContext(inputs, self.http, log)
        for attempt in range(node.spec.retries + 1):
            async with self.slots:
                await reporter.task(node_id, TaskState.RUNNING)
                try:
                    result = await execute_attempt(node, values, context)
                except Problem as exc:
                    error = exc
                else:
                    await reporter.task(node_id, TaskState.SUCCEEDED, output=result)
                    return result
                retry = (
                    error.retryable
                    and node.kind.replay_safe(node.config)
                    and attempt < node.spec.retries
                )
                await reporter.task(
                    node_id, TaskState.RETRYING if retry else TaskState.FAILED, error=error
                )
            if not retry:
                return None
            await asyncio.sleep(0.25 * 2**attempt)
            await reporter.task(node_id, TaskState.READY)
        raise AssertionError("An attempt must produce a terminal result")
