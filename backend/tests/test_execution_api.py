import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from alembic import command
from conftest import POSTGRES
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError
from test_api import API, MUTATE, create, register, workflow_path

from app.core.database import build_engine
from app.engine.contracts import Definition
from app.engine.executor import LocalExecutor
from app.engine.http import GuardedHttp
from app.engine.states import TaskState
from app.models import TaskLog, WorkflowVersion
from app.repositories import executions as repository
from app.services import executions
from app.worker import claim, execute_job, recover


def prepare(client):
    identity = register(client).json()
    workspace = identity["workspaces"][0]["id"]
    workflow = create(client, workflow_path(identity))
    return workspace, workflow["id"], f"{workflow_path(identity)}/{workflow['id']}"


def document(operation="uppercase"):
    return {
        "input_schema": {"name": {"type": "string"}},
        "nodes": [
            {"id": "start", "type": "manual_trigger"},
            {"id": "select", "type": "json_transform", "config": {"path": "/name"}},
            {"id": "convert", "type": "data_transform", "config": {"operation": operation}},
            {"id": "end", "type": "logging", "config": {"message": "Processed name"}},
        ],
        "edges": [
            {"source": "start", "target": "select"},
            {"source": "select", "target": "convert"},
            {"source": "convert", "target": "end"},
        ],
        "output_schema": {"result": {"node": "end", "type": "string"}},
    }


def publish(client, workflow, definition):
    response = client.post(f"{workflow}/versions", json=definition, headers=MUTATE)
    assert response.status_code == 201, response.text
    return response.json()


def enqueue(client, workflow, version=1, inputs=None):
    response = client.post(
        f"{workflow}/executions",
        headers=MUTATE,
        json={
            "version": version,
            "inputs": {"name": "Ada"} if inputs is None else inputs,
        },
    )
    assert response.status_code == 202, response.text
    return response.json()


def test_persisted_runs_use_immutable_versions_and_retain_history(client):
    workspace, _, workflow = prepare(client)
    first = publish(client, workflow, document())
    earlier = enqueue(client, workflow)
    second = publish(client, workflow, document("lowercase"))
    later = enqueue(client, workflow, version=2)
    assert [item["number"] for item in client.get(f"{workflow}/versions").json()] == [2, 1]
    assert client.get(f"{workflow}/versions/1").json() == first
    assert (
        earlier["workflow_version_id"] == first["id"]
        and later["workflow_version_id"] == second["id"]
    )
    sessions = client.app.state.sessions
    with pytest.raises(DBAPIError, match="immutable"), sessions.begin() as db:
        db.execute(
            update(WorkflowVersion).where(WorkflowVersion.id == UUID(first["id"])).values(number=99)
        )

    async def process():
        executor = LocalExecutor(GuardedHttp([]), concurrency=3, per_run=2)
        a, b = claim(sessions), claim(sessions)
        assert a.id != b.id and claim(sessions) is None
        await asyncio.gather(execute_job(sessions, executor, a), execute_job(sessions, executor, b))

    asyncio.run(process())
    for run, value in ((earlier, "ADA"), (later, "ada")):
        endpoint = f"{API}/workspaces/{workspace}/executions/{run['id']}"
        detail = client.get(endpoint).json()
        assert detail["status"] == "succeeded", detail
        assert detail["input_data"] == {"name": "Ada"}
        assert detail["output_data"] == {"result": value}
        assert all(task["status"] == "succeeded" for task in detail["tasks"])
        log = client.get(f"{endpoint}/tasks/end").json()
        assert log["output_data"] == {"value": value}
        assert [event["event"] for event in log["logs"]] == [
            "task.ready",
            "task.running",
            "node.message",
            "task.succeeded",
        ]
        with sessions.begin() as db:
            task = repository.task(db, UUID(run["id"]), "end")
            first_log = repository.logs(db, task.id)[0]
            db.execute(
                update(TaskLog)
                .where(TaskLog.task_execution_id == task.id)
                .values(created_at=first_log.created_at)
            )
        tied = client.get(f"{endpoint}/tasks/end").json()
        assert [event["event"] for event in tied["logs"]] == [
            event["event"] for event in log["logs"]
        ]
        assert client.post(f"{endpoint}/cancel", headers=MUTATE).status_code == 409
    assert [
        item["id"] for item in client.get(f"{workflow}/executions?limit=1&offset=1").json()
    ] == [earlier["id"]]


def test_queue_cancellation_and_execution_workspace_scope(client):
    workspace, workflow_id, workflow = prepare(client)
    publish(client, workflow, document())
    run = enqueue(client, workflow)
    endpoint = f"{API}/workspaces/{workspace}/executions/{run['id']}"
    assert client.post(f"{endpoint}/cancel").status_code == 403
    response = client.post(f"{endpoint}/cancel", headers=MUTATE)
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    assert client.post(f"{endpoint}/cancel", headers=MUTATE).json()["status"] == "cancelled"
    assert claim(client.app.state.sessions) is None
    assert all(item["status"] == "cancelled" for item in client.get(endpoint).json()["tasks"])
    other = register(client, "other@example.com").json()["workspaces"][0]["id"]
    assert client.get(endpoint).status_code == 404
    assert client.post(f"{endpoint}/cancel", headers=MUTATE).status_code == 404
    assert (
        client.get(f"{API}/workspaces/{other}/executions/{run['id']}/tasks/start").status_code
        == 404
    )
    assert (
        client.get(f"{API}/workspaces/{other}/workflows/{workflow_id}/versions").status_code == 404
    )


def test_validation_rejects_invalid_graphs_and_run_inputs_without_writing(client):
    _, _, workflow = prepare(client)
    cyclic = {
        "nodes": [{"id": "one", "type": "delay"}],
        "edges": [{"source": "one", "target": "one"}],
    }
    response = client.post(f"{workflow}/versions", json=cyclic, headers=MUTATE)
    assert response.status_code == 422 and response.json()["error"]["code"] == "cycle"
    assert client.get(f"{workflow}/versions").json() == []
    publish(client, workflow, document())
    response = client.post(f"{workflow}/executions", headers=MUTATE, json={"inputs": {"name": 5}})
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_input_type"
    assert client.get(f"{workflow}/executions").json() == []


def test_restart_marks_interrupted_run_and_keeps_pending_run(client):
    workspace, _, workflow = prepare(client)
    publish(client, workflow, document())
    started = enqueue(client, workflow)
    pending = enqueue(client, workflow)
    sessions = client.app.state.sessions
    job = claim(sessions)
    with sessions.begin() as db:
        record = repository.task(db, job.id, "start")
        repository.move_task(db, record, TaskState.READY)
        repository.move_task(db, record, TaskState.RUNNING)
    recover(sessions)
    result = client.get(f"{API}/workspaces/{workspace}/executions/{started['id']}").json()
    assert result["status"] == "failed" and result["error"]["code"] == "worker_interrupted"
    assert {item["status"] for item in result["tasks"]} == {"failed", "skipped"}
    assert claim(sessions).id == UUID(pending["id"])


@pytest.mark.skipif(not POSTGRES, reason="Requires PostgreSQL row locks")
def test_concurrent_publications_and_claims_use_distinct_versions_and_runs(client):
    workspace, workflow_id, workflow = prepare(client)
    sessions = client.app.state.sessions

    def write(_):
        with sessions() as db:
            return executions.publish(
                db, UUID(workspace), UUID(workflow_id), Definition.model_validate(document())
            ).number

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(write, range(4))) == [1, 2, 3, 4]
        expected = {enqueue(client, workflow, number)["id"] for number in range(1, 5)}
        assert {str(job.id) for job in pool.map(lambda _: claim(sessions), range(4))} == expected
        assert claim(sessions) is None


@pytest.mark.skipif(
    not POSTGRES, reason="Verifies the forward migration of existing PostgreSQL rows"
)
def test_phase_one_rows_survive_forward_migration(client, settings, migrated):
    workspace, workflow_id, workflow = prepare(client)
    run_id, version_id = uuid4(), uuid4()
    database = build_engine(settings.sqlalchemy_url())
    try:
        with database.connect() as connection:
            migrated.attributes["connection"] = connection
            command.downgrade(migrated, "20261215_0001")
            connection.execute(
                text("""
                INSERT INTO workflow_versions (id, workflow_id, number, definition, created_at)
                VALUES (:version, :workflow, 1, CAST(:definition AS jsonb), now())
            """),
                {
                    "version": version_id,
                    "workflow": UUID(workflow_id),
                    "definition": json.dumps(document()),
                },
            )
            connection.execute(
                text("""
                INSERT INTO executions (id, workspace_id, workflow_id, workflow_version_id, status, created_at)
                VALUES (:run, :workspace, :workflow, :version, 'queued', now())
            """),
                {
                    "run": run_id,
                    "workspace": UUID(workspace),
                    "workflow": UUID(workflow_id),
                    "version": version_id,
                },
            )
            connection.execute(
                text("""
                INSERT INTO task_executions (id, execution_id, node_id, attempt, status, created_at)
                VALUES (:task, :run, 'start', 1, 'queued', now())
            """),
                {"task": uuid4(), "run": run_id},
            )
            connection.commit()
            command.upgrade(migrated, "head")
    finally:
        database.dispose()
    assert client.get(workflow).json()["name"] == "Import invoices"
    assert client.get(f"{workflow}/versions/1").json()["id"] == str(version_id)
    run = client.get(f"{API}/workspaces/{workspace}/executions/{run_id}").json()
    assert run["status"] == "pending" and run["input_data"] == {}
    assert run["tasks"][0]["status"] == "pending"
