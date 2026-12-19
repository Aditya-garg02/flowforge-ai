import json
import os
import socket
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("FLOWFORGE_TEST_CLUSTER") != "1",
    reason="Run the opt-in isolated Docker Compose cluster suite",
)
ROOT = Path(__file__).resolve().parents[2]


class Cluster:
    def __init__(self):
        self.project = f"flowforge-it-{uuid4().hex[:10]}"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        self.env = {
            **os.environ,
            "FLOWFORGE_API_PORT": str(port),
            "SESSION_COOKIE_SECURE": "false",
            "ENGINE_WORKER_CONCURRENCY": "1",
            "ENGINE_WORKER_QUEUES": "compute,http",
            "ENGINE_WORKER_TIMEOUT": "6",
            "ENGINE_LEASE_SECONDS": "4",
            "ENGINE_REPUBLISH_SECONDS": "2",
            "ENGINE_RETRY_BASE": "0.35",
            "ENGINE_HTTP_HOSTS": "[]",
            "ENGINE_OPERATOR_IDS": "[]",
            "ENGINE_BROKER_URL": "",
        }
        self.client = httpx2.Client(base_url=f"http://127.0.0.1:{port}/api/v1", timeout=8)
        self.workspace = ""

    def command(self, *args, check=True):
        result = subprocess.run(
            args,
            cwd=ROOT,
            env=self.env,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=200,
            check=False,
        )
        if check and result.returncode:
            raise AssertionError(
                f"Command failed ({result.returncode}): {' '.join(args[:6])}\n{result.stdout[-3500:]}\n{result.stderr[-3500:]}"
            )
        return result.stdout

    def compose(self, *args, check=True):
        return self.command("docker", "compose", "--project-name", self.project, *args, check=check)

    def container_for(self, worker_name):
        hostname = worker_name.split("@")[-1]
        containers = self.compose("ps", "-q", "worker").splitlines()
        return next(
            container
            for container in containers
            if self.command(
                "docker", "inspect", "--format", "{{.Config.Hostname}}", container
            ).strip()
            == hostname
        )

    def request(self, method, path, data=None, *, expected=200, key=None):
        headers = {"X-FlowForge-Request": "1"}
        if key:
            headers["Idempotency-Key"] = key
        result = self.client.request(method, path, json=data, headers=headers)
        assert result.status_code == expected, (path, result.status_code, result.text)
        return result.json() if result.content else None

    @property
    def paths(self):
        return f"/workspaces/{self.workspace}"

    def publish(self, nodes, edges=(), outputs=None):
        workflow = self.request(
            "POST",
            f"{self.paths}/workflows",
            {"name": f"Cluster test {uuid4().hex[:8]}"},
            expected=201,
        )
        path = f"{self.paths}/workflows/{workflow['id']}"
        self.request(
            "POST",
            f"{path}/versions",
            {"nodes": nodes, "edges": list(edges), "output_schema": outputs or {}},
            expected=201,
        )
        return path

    def start(self, workflow, key=None):
        return self.request(
            "POST", f"{workflow}/executions", {"version": 1, "inputs": {}}, expected=202, key=key
        )["id"]

    def run(self, run_id):
        return self.request("GET", f"{self.paths}/executions/{run_id}")

    def task(self, run_id, node_id):
        return self.request("GET", f"{self.paths}/executions/{run_id}/tasks/{node_id}")

    def action(self, run_id, command, *, expected=200):
        return self.request(
            "POST", f"{self.paths}/executions/{run_id}/{command}", expected=expected
        )

    def until(self, read, predicate, label, timeout=24):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = read()
            if predicate(value):
                return value
            time.sleep(0.2)
        raise AssertionError(f"Timed out waiting for {label}: {value}")

    def finished(self, run_id, status="succeeded"):
        run = self.until(
            lambda: self.run(run_id),
            lambda item: item["status"] in {"succeeded", "failed", "cancelled"},
            status,
        )
        assert run["status"] == status, run
        return run

    def running_attempt(self, run_id, node_id):
        view = self.until(
            lambda: self.task(run_id, node_id),
            lambda item: item["status"] == "running",
            f"{node_id} assignment",
        )
        return view["dispatches"][-1]

    def assert_stale(self, attempt):
        self.compose(
            "exec",
            "-T",
            "scheduler",
            "python",
            "-c",
            """
import sys
from uuid import UUID
from sqlalchemy.orm import Session
from app.core.config import Settings
from app.core.database import build_engine
from app.repositories.distributed import settle
settings = Settings()
with Session(build_engine(settings.sqlalchemy_url())) as db, db.begin():
    assert not settle(db, UUID(sys.argv[1]), UUID(sys.argv[2]), settings, output={'value': 'stale'})
""",
            attempt["id"],
            attempt["worker_id"],
        )


@pytest.fixture(scope="module")
def cluster():
    stack = Cluster()
    try:
        stack.compose(
            "up",
            "--build",
            "--detach",
            "--wait",
            "--wait-timeout",
            "110",
            "--scale",
            "worker=2",
            "api",
            "scheduler",
            "worker",
        )
        identity = stack.request(
            "POST",
            "/auth/register",
            {
                "email": f"cluster-{uuid4().hex}@example.com",
                "password": uuid4().hex,
                "display_name": "Distributed integration test",
            },
            expected=201,
        )
        stack.workspace = identity["workspaces"][0]["id"]
        stack.env["ENGINE_OPERATOR_IDS"] = json.dumps([identity["user"]["id"]])
        stack.compose("up", "--detach", "--no-deps", "--wait", "--force-recreate", "api")
        yield stack
    except Exception:
        print(stack.compose("logs", "--tail", "45", "migrate", "worker", "scheduler", check=False))
        raise
    finally:
        stack.client.close()
        # The generated project name belongs only to this fixture and its disposable volumes.
        stack.compose("down", "--timeout", "4", "--volumes", check=False)


def node(name, type="delay", seconds=0, **settings):
    return {
        "id": name,
        "type": type,
        "config": {"seconds": seconds} if type == "delay" else {},
        **settings,
    }


def edge(source, target):
    return {"source": source, "target": target}


def test_independent_tasks_use_multiple_workers_and_safely_join(cluster):
    path = cluster.publish(
        [
            node("root", "manual_trigger"),
            node("left", seconds=4),
            node("right", seconds=4),
            node("join", "merge"),
        ],
        [edge("root", "left"), edge("root", "right"), edge("left", "join"), edge("right", "join")],
        {"joined": {"node": "join"}},
    )
    run_id = cluster.start(path)
    left = cluster.running_attempt(run_id, "left")
    right = cluster.running_attempt(run_id, "right")
    assert left["worker_id"] != right["worker_id"]
    assert cluster.finished(run_id)["output_data"] == {"joined": [{}, {}]}
    assert cluster.task(run_id, "join")["attempt"] == 1


def test_duplicate_delivery_and_idempotent_start(cluster):
    path = cluster.publish([node("pause", seconds=4)], outputs={"value": {"node": "pause"}})
    key = uuid4().hex
    run_id = cluster.start(path, key)
    assert cluster.start(path, key) == run_id
    cluster.request(
        "POST", f"{path}/executions", {"inputs": {"unexpected": 1}}, expected=409, key=key
    )
    attempt = cluster.running_attempt(run_id, "pause")
    cluster.compose(
        "exec",
        "-T",
        "scheduler",
        "python",
        "-c",
        """
import sys
from uuid import UUID
from app.core.config import Settings
from app.distributed.broker import create_celery, send
send(create_celery(Settings()), UUID(sys.argv[1]), 'compute', 0, 15)
""",
        attempt["id"],
    )
    cluster.finished(run_id)
    result = cluster.task(run_id, "pause")
    assert len(result["dispatches"]) == 1
    assert sum(item["event"] == "task.running" for item in result["logs"]) == 1


def test_scheduler_restart_and_durable_checkpoints(cluster):
    path = cluster.publish(
        [node("work", seconds=4), node("next")],
        [edge("work", "next")],
        {"result": {"node": "next"}},
    )
    run_id = cluster.start(path)
    cluster.running_attempt(run_id, "work")
    cluster.compose("stop", "scheduler")
    try:
        cluster.until(
            lambda: cluster.task(run_id, "work"),
            lambda item: item["status"] == "succeeded",
            "completed checkpoint",
        )
        assert cluster.task(run_id, "next")["status"] == "pending"
    finally:
        cluster.compose("up", "--detach", "--wait", "--no-deps", "scheduler")
    assert cluster.finished(run_id)["output_data"] == {"result": {}}
    before = cluster.task(run_id, "work")["dispatches"]
    cluster.compose("up", "--detach", "--wait", "--force-recreate", "--no-deps", "api", "scheduler")
    assert cluster.finished(run_id)["output_data"] == {"result": {}}
    assert cluster.task(run_id, "work")["dispatches"] == before


def test_killed_worker_lease_recovers_on_other_worker(cluster):
    path = cluster.publish(
        [node("work", seconds=6, retries=1)], outputs={"checkpoint": {"node": "work"}}
    )
    run_id = cluster.start(path)
    first = cluster.running_attempt(run_id, "work")
    victim = cluster.container_for(first["worker_name"])
    cluster.command("docker", "kill", "--signal", "KILL", victim)
    try:
        result = cluster.finished(run_id)
        assert result["output_data"] == {"checkpoint": {}}
        expired, recovered = cluster.task(run_id, "work")["dispatches"]
        assert expired["outcome"] == "expired" and recovered["outcome"] == "succeeded"
        assert recovered["worker_id"] != first["worker_id"]
        cluster.assert_stale(first)
    finally:
        cluster.compose("up", "--detach", "--wait", "--no-deps", "--scale", "worker=2", "worker")


def test_graceful_shutdown_finishes_a_leased_task(cluster):
    path = cluster.publish([node("work", seconds=4)])
    run_id = cluster.start(path)
    attempt = cluster.running_attempt(run_id, "work")
    try:
        cluster.command(
            "docker", "stop", "--time", "12", cluster.container_for(attempt["worker_name"])
        )
        cluster.finished(run_id)
        (finished,) = cluster.task(run_id, "work")["dispatches"]
        assert finished["id"] == attempt["id"] and finished["outcome"] == "succeeded"
    finally:
        cluster.compose("up", "--detach", "--wait", "--no-deps", "--scale", "worker=2", "worker")


def test_retry_exhaustion_dead_letter_and_failed_dependency_propagation(cluster):
    path = cluster.publish(
        [
            node("root", "manual_trigger"),
            node("fail", seconds=1, retries=2, timeout_seconds=0.08),
            node("blocked"),
        ],
        [edge("root", "fail"), edge("fail", "blocked")],
    )
    run_id = cluster.start(path)
    cluster.finished(run_id, "failed")
    failed = cluster.task(run_id, "fail")
    assert len(failed["dispatches"]) == 3
    assert failed["error"]["code"] == "retry_exhausted"
    assert failed["dispatches"][-1]["dead_lettered_at"]
    assert cluster.task(run_id, "blocked")["status"] == "skipped"
    initial = cluster.task(run_id, "root")["dispatches"]
    assert any(
        item["execution_id"] == run_id
        for item in cluster.request("GET", f"{cluster.paths}/queues?view=dead")["entries"]
    )
    cluster.action(run_id, "tasks/fail/retry")
    cluster.finished(run_id, "failed")
    assert len(cluster.task(run_id, "fail")["dispatches"]) == 6
    assert cluster.task(run_id, "root")["dispatches"] == initial


def test_pause_resume_and_cancellation_fences_results(cluster):
    path = cluster.publish([node("work", seconds=3), node("next")], [edge("work", "next")])
    run_id = cluster.start(path)
    cluster.running_attempt(run_id, "work")
    assert cluster.action(run_id, "pause")["status"] == "paused"
    cluster.until(
        lambda: cluster.task(run_id, "work"),
        lambda item: item["status"] == "succeeded",
        "draining running task",
    )
    assert cluster.task(run_id, "next")["status"] == "pending"
    cluster.action(run_id, "resume")
    cluster.finished(run_id)
    cancelled = cluster.start(path)
    attempt = cluster.running_attempt(cancelled, "work")
    cluster.action(cancelled, "cancel")
    assert cluster.finished(cancelled, "cancelled")["output_data"] is None
    cluster.assert_stale(attempt)
    assert {task["status"] for task in cluster.run(cancelled)["tasks"]} == {"cancelled"}


def test_operator_can_drain_and_restore_worker(cluster):
    roster = cluster.request("GET", f"{cluster.paths}/workers")
    assert roster["can_manage"]
    worker = next(row for row in roster["workers"] if row["status"] == "online")
    path = f"{cluster.paths}/workers/{worker['id']}"
    cluster.request("PATCH", path, {"drain": True}, expected=204)
    try:
        cluster.until(
            lambda: cluster.request("GET", f"{cluster.paths}/workers"),
            lambda data: any(
                row["id"] == worker["id"] and row["status"] == "draining" for row in data["workers"]
            ),
            "worker drain",
        )
        workflow = cluster.publish([node("work", seconds=1)])
        run_id = cluster.start(workflow)
        cluster.finished(run_id)
        assert cluster.task(run_id, "work")["dispatches"][0]["worker_id"] != worker["id"]
    finally:
        cluster.request("PATCH", path, {"drain": False}, expected=204)


def test_post_side_effect_is_never_manually_replayed(cluster):
    path = cluster.publish(
        [
            {
                "id": "external",
                "type": "http_request",
                "retries": 3,
                "config": {"method": "POST", "url": "https://example.com"},
            }
        ]
    )
    run_id = cluster.start(path)
    cluster.finished(run_id, "failed")
    assert len(cluster.task(run_id, "external")["dispatches"]) == 1
    assert cluster.action(run_id, "retry", expected=409)["error"]["code"] == "unsafe_replay"


def test_broker_restart_redrives_an_unclaimed_outbox_message(cluster):
    blockers = cluster.publish(
        [node("left", seconds=18), node("right", seconds=18), node("join", "merge")],
        [edge("left", "join"), edge("right", "join")],
    )
    blocking_run = cluster.start(blockers)
    cluster.running_attempt(blocking_run, "left")
    cluster.running_attempt(blocking_run, "right")
    path = cluster.publish([node("waiting")])
    run_id = cluster.start(path)
    queued = cluster.until(
        lambda: cluster.task(run_id, "waiting"),
        lambda task: task["status"] == "ready" and task["dispatches"][0]["publish_count"] >= 1,
        "published but unclaimed dispatch",
    )["dispatches"][0]
    cluster.compose("restart", "redis")
    cluster.finished(run_id)
    (result,) = cluster.task(run_id, "waiting")["dispatches"]
    assert result["id"] == queued["id"] and result["publish_count"] >= 2
