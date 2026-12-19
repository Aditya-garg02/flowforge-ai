import asyncio
import socket

import pytest
from pydantic import JsonValue

from app.engine.contracts import Contract, Definition, Problem, validate_input
from app.engine.executor import LocalExecutor
from app.engine.graph import compile_graph
from app.engine.http import GuardedHttp, PublicResolver, checked_url, is_public
from app.engine.nodes import BUILTINS
from app.engine.registry import NodeKind, OneValue, ValueOutput
from app.engine.states import InvalidTransition, RunState, TaskState, check_run, check_task

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Recording:
    def __init__(self, graph):
        self.status = {node: TaskState.PENDING for node in graph.nodes}
        self.events = []
        self.outputs = {}
        self.errors = {}
        self.logs = []
        self.cancel = False
        self.started = asyncio.Event()

    async def task(self, node, state, *, output=None, error=None):
        check_task(self.status[node], state)
        self.status[node] = state
        self.events.append((node, state))
        if state == TaskState.RUNNING:
            self.started.set()
        if output is not None:
            self.outputs[node] = output
        if error is not None:
            self.errors[node] = error.code

    async def log(self, node, level, event, message):
        self.logs.append((node, level, event, message))

    async def cancellation_requested(self):
        return self.cancel


def node(id, type, config=None, **settings):
    return {"id": id, "type": type, "config": config or {}, **settings}


def edge(source, target, **options):
    return {"source": source, "target": target, **options}


def plan(nodes, edges=(), *, inputs=None, outputs=None, registry=None):
    definition = Definition.model_validate(
        {
            "nodes": nodes,
            "edges": list(edges),
            "input_schema": inputs or {},
            "output_schema": outputs or {},
        }
    )
    return compile_graph(definition, registry or BUILTINS)


async def run(graph, inputs=None, *, concurrency=4, per_run=4, http=None):
    reporter = Recording(graph)
    executor = LocalExecutor(
        http or GuardedHttp([]), concurrency=concurrency, per_run=per_run, poll_interval=0.01
    )
    return await executor.execute(graph, inputs or {}, reporter), reporter


async def test_linear_graph_propagates_json_records_logs_and_validates_contracts():
    graph = plan(
        [
            node("start", "manual_trigger"),
            node("pick", "json_transform", {"path": "/text"}),
            node("uppercase", "data_transform", {"operation": "uppercase"}),
            node("log", "logging", {"message": "Report complete"}),
        ],
        [edge("start", "pick"), edge("pick", "uppercase"), edge("uppercase", "log")],
        inputs={"text": {"type": "string"}},
        outputs={"result": {"node": "log", "type": "string"}},
    )
    assert graph.order == ("start", "pick", "uppercase", "log")
    validate_input(graph.definition, {"text": "hello"})
    with pytest.raises(Problem, match="required"):
        validate_input(graph.definition, {})
    with pytest.raises(Problem, match="must be string"):
        validate_input(graph.definition, {"text": True})
    result, recorded = await run(graph, {"text": "hello"})
    assert result.state == RunState.SUCCEEDED
    assert result.output == {"result": "HELLO"}
    assert recorded.logs == [("log", "info", "node.message", "Report complete")]
    assert set(recorded.status.values()) == {TaskState.SUCCEEDED}


async def test_diamond_join_orders_data_by_edges_and_dispatches_by_priority():
    graph = plan(
        [
            node("root", "manual_trigger"),
            node("left", "json_transform", {"path": "/left"}),
            node("right", "json_transform", {"path": "/right"}, priority=10),
            node("join", "merge"),
        ],
        [edge("root", "left"), edge("root", "right"), edge("left", "join"), edge("right", "join")],
        outputs={"joined": {"node": "join", "type": "array"}},
    )
    result, reporter = await run(graph, {"left": 1, "right": 2}, concurrency=1)
    assert [node for node, state in reporter.events if state == TaskState.RUNNING] == [
        "root",
        "right",
        "left",
        "join",
    ]
    assert result.output == {"joined": [1, 2]}


async def test_multiple_roots_and_parallel_branches_share_bounded_global_concurrency():
    entered = asyncio.Event()
    release = asyncio.Event()
    active = peak = 0

    async def probe(_config, inputs, _context):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        if active == 2:
            entered.set()
        try:
            await release.wait()
            return ValueOutput(value=inputs.values[0])
        finally:
            active -= 1

    graph = plan(
        [
            node("one", "manual_trigger"),
            node("two", "manual_trigger"),
            node("a", "probe"),
            node("b", "probe"),
            node("join", "merge"),
        ],
        [edge("one", "a"), edge("two", "b"), edge("a", "join"), edge("b", "join")],
        registry={**BUILTINS, "probe": NodeKind(Contract, OneValue, ValueOutput, probe)},
        outputs={"joined": {"node": "join"}},
    )
    assert [node for node in graph.order if not graph.inbound[node]] == ["one", "two"]
    executor = LocalExecutor(GuardedHttp([]), concurrency=2, per_run=2)
    one = asyncio.create_task(executor.execute(graph, {"run": 1}, Recording(graph)))
    two = asyncio.create_task(executor.execute(graph, {"run": 2}, Recording(graph)))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert active == 2  # tasks overlap instead of running serially
        release.set()
        result = await asyncio.wait_for(asyncio.gather(one, two), timeout=2)
    finally:
        for task in (one, two):
            task.cancel()
        await asyncio.gather(one, two, return_exceptions=True)
    assert peak == 2
    assert [item.output for item in result] == [
        {"joined": [{"run": 1}, {"run": 1}]},
        {"joined": [{"run": 2}, {"run": 2}]},
    ]


@pytest.mark.parametrize("flags", [True, False])
async def test_conditional_skips_inactive_descendants_and_unblocks_join(flags):
    graph = plan(
        [
            node("start", "manual_trigger"),
            node("branch", "conditional", {"path": "/flag", "operator": "eq", "value": True}),
            node("left", "delay", {"seconds": 0}),
            node("leaf", "data_transform"),
            node("right", "delay", {"seconds": 0}),
            node("join", "merge"),
        ],
        [
            edge("start", "branch"),
            edge("branch", "left", when=True),
            edge("branch", "right", when=False),
            edge("left", "leaf"),
            edge("leaf", "join"),
            edge("right", "join"),
        ],
        outputs={"joined": {"node": "join"}, "optional": {"node": "leaf", "required": False}},
    )
    result, reporter = await run(graph, {"flag": flags})
    assert result.state == RunState.SUCCEEDED
    assert result.output["joined"] == [{"flag": flags}]
    assert reporter.status["right" if flags else "leaf"] == TaskState.SKIPPED
    assert ("optional" in result.output) is flags


async def test_node_failure_skips_only_blocked_descendants_and_preserves_other_results():
    graph = plan(
        [
            node("start", "manual_trigger"),
            node("bad", "data_transform", {"operation": "uppercase"}),
            node("blocked", "data_transform"),
            node("good", "json_transform", {"path": "/items"}),
            node("count", "aggregate"),
            node("join", "merge"),
        ],
        [
            edge("start", "bad"),
            edge("bad", "blocked"),
            edge("start", "good"),
            edge("good", "count"),
            edge("blocked", "join"),
            edge("count", "join"),
        ],
    )
    result, reporter = await run(graph, {"items": [1, 2]})
    assert result.state == RunState.FAILED
    assert reporter.errors["bad"] == "node_input_type"
    assert reporter.status["blocked"] == TaskState.SKIPPED
    assert reporter.outputs["join"] == {"value": [2]}


async def test_task_timeout_and_retry_then_success():
    graph = plan([node("pause", "delay", {"seconds": 1}, timeout_seconds=0.01, retries=1)])
    result, reporter = await run(graph)
    assert result.state == RunState.FAILED and reporter.errors["pause"] == "task_timeout"
    assert [state for _, state in reporter.events] == [
        TaskState.READY,
        TaskState.RUNNING,
        TaskState.RETRYING,
        TaskState.READY,
        TaskState.RUNNING,
        TaskState.FAILED,
    ]

    class UnstableHttp:
        attempts = 0

        async def request(self, *_args) -> dict[str, JsonValue]:
            self.attempts += 1
            if self.attempts == 1:
                raise Problem("http_unavailable", "Network error", retryable=True)
            return {"value": {"ok": True}, "status": 200, "content_type": "application/json"}

    graph = plan(
        [node("fetch", "http_request", {"url": "https://example.com"}, retries=1)],
        outputs={"status": {"node": "fetch", "port": "status"}},
    )
    transport = UnstableHttp()
    result, _ = await run(graph, http=transport)
    assert result.output == {"status": 200} and transport.attempts == 2


async def test_cancellation_interrupts_delay():
    graph = plan([node("pause", "delay", {"seconds": 30})])
    reporter = Recording(graph)
    executor = LocalExecutor(GuardedHttp([]), concurrency=1, per_run=1, poll_interval=0.01)
    running = asyncio.create_task(executor.execute(graph, {}, reporter))
    await asyncio.wait_for(reporter.started.wait(), timeout=2)
    reporter.cancel = True
    result = await asyncio.wait_for(running, timeout=2)
    assert result.state == RunState.CANCELLED and not reporter.outputs


def test_cycle_detection_reports_dfs_cycle_and_refuses_self_edge():
    with pytest.raises(Problem, match="a → b → a"):
        plan([node("a", "delay"), node("b", "delay")], [edge("a", "b"), edge("b", "a")])
    with pytest.raises(Problem, match="a → a"):
        plan([node("a", "delay")], [edge("a", "a")])


@pytest.mark.parametrize(
    "nodes,edges,code",
    [
        ([node("a", "delay"), node("b", "delay")], [], "disconnected_graph"),
        ([node("a", "delay")], [edge("a", "b")], "missing_dependency"),
        ([node("a", "data_transform")], [], "invalid_connections"),
        ([node("a", "delay")], [edge("missing", "a")], "missing_dependency"),
        ([node("a", "delay"), node("a", "delay")], [], "duplicate_node"),
        (
            [node("a", "delay"), node("b", "delay")],
            [edge("a", "b"), edge("a", "b")],
            "duplicate_edge",
        ),
        ([node("a", "delay"), node("b", "delay")], [edge("a", "b", port="absent")], "invalid_port"),
        ([node("a", "delay"), node("b", "delay")], [edge("a", "b", when=True)], "invalid_branch"),
        ([node("a", "delay", {"seconds": -1})], [], "invalid_node_config"),
    ],
)
def test_invalid_dags(nodes, edges, code):
    with pytest.raises(Problem) as caught:
        plan(nodes, edges)
    assert caught.value.code == code


def test_invalid_state_transitions():
    check_run(RunState.PENDING, RunState.RUNNING)
    check_task(TaskState.RETRYING, TaskState.READY)
    for previous, following in [
        (RunState.PENDING, RunState.SUCCEEDED),
        (RunState.SUCCEEDED, RunState.RUNNING),
    ]:
        with pytest.raises(InvalidTransition):
            check_run(previous, following)
    for previous, following in [
        (TaskState.PENDING, TaskState.RUNNING),
        (TaskState.FAILED, TaskState.RETRYING),
        (TaskState.SKIPPED, TaskState.READY),
        (TaskState.RUNNING, TaskState.READY),
    ]:
        with pytest.raises(InvalidTransition):
            check_task(previous, following)


async def test_outbound_policy_rejects_literals_and_mixed_dns(monkeypatch):
    for url in (
        "http://example.com",
        "https://127.0.0.1",
        "https://[::1]",
        "https://example.com:8443",
        "https://me@example.com",
        "https://example.com/#fragment",
    ):
        with pytest.raises(Problem):
            checked_url(url)
    for address in (
        "169.254.169.254",
        "127.0.0.1",
        "10.0.0.1",
        "224.0.0.1",
        "::ffff:10.0.0.1",
        "64:ff9b::a00:1",
    ):
        assert not is_public(address)

    async def results(*_args, **_options):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
            for ip in ("8.8.8.8", "192.168.1.1")
        ]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", results)
    with pytest.raises(Problem, match="public addresses"):
        await PublicResolver().resolve("example.com", 443)
    with pytest.raises(Problem, match="allowlist"):
        await GuardedHttp([]).request("https://example.com", "GET", "text", None)


async def test_outbound_http_never_follows_redirect_to_private_destination(monkeypatch):
    from contextlib import asynccontextmanager

    calls = []

    class Redirect:
        status = 302
        headers = {"Location": "https://127.0.0.1/internal"}

    class Session:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return None

        @asynccontextmanager
        async def request(self, method, target, **kwargs):
            calls.append((method, str(target)))
            assert kwargs["allow_redirects"] is False
            yield Redirect()

    monkeypatch.setattr("app.engine.http.TCPConnector", lambda **_kwargs: None)
    monkeypatch.setattr("app.engine.http.ClientSession", Session)
    with pytest.raises(Problem, match="redirects are disabled") as result:
        await GuardedHttp(["example.com"]).request("https://example.com/start", "GET", "text", None)
    assert result.value.code == "http_redirect_blocked"
    assert calls == [("GET", "https://example.com/start")]
