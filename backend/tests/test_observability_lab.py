import json
import logging
from uuid import UUID, uuid4

import pytest
from conftest import POSTGRES
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from test_api import API, MUTATE, create, register

from app.core.telemetry import JsonFormatter
from app.engine.graph import compile_graph
from app.engine.nodes import BUILTINS
from app.main import create_app
from app.models import Execution, LabExecution, LabOperator
from app.services import lab


def test_http_request_correlation_and_safe_metrics(settings, migrated):
    settings.metrics_enabled = True
    app = create_app(settings)
    with TestClient(app, base_url="https://testserver") as client:
        target = f"/api/v1/unregistered-{uuid4().hex}"
        missing = client.get(target)
        assert missing.status_code == 404
        assert missing.headers["X-Request-ID"] == missing.json()["error"]["request_id"]
        assert client.get(target).headers["X-Request-ID"] != missing.headers["X-Request-ID"]
        workspace_id, workflow_id = uuid4(), uuid4()
        workflow = f"/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}"
        assert client.get(workflow).status_code == 401
        scrape = client.get("/metrics")
        assert scrape.status_code == 200 and "text/plain" in scrape.headers["content-type"]
        assert (
            'flowforge_api_requests_total{method="GET",route="unmatched",status_class="4xx"} 2.0'
            in scrape.text
        )
        assert target not in scrape.text and missing.headers["X-Request-ID"] not in scrape.text
        assert str(workspace_id) not in scrape.text and str(workflow_id) not in scrape.text
        assert 'route="/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}"' in scrape.text
        assert "flowforge_runtime_metrics_up 1.0" in scrape.text
        if POSTGRES:
            assert 'flowforge_queue_depth{queue="compute"} 0.0' in scrape.text
            assert "flowforge_database_connections" in scrape.text


def test_structured_log_whitelists_metadata_and_redacts():
    fixture = "test-authentication-" + uuid4().hex
    log = logging.LogRecord(
        "flowforge.test", logging.INFO, __file__, 1, "token=%s", (fixture,), None
    )
    log.execution_id, log.task_id, log.request_id = "execution", "task", "request"
    log.input_payload = {"fixture": fixture}
    serialized = JsonFormatter().format(log)
    data = json.loads(serialized)
    assert data["message"] == "token=[redacted]" and fixture not in serialized
    assert data["execution_id"] == "execution" and data["task_id"] == "task"
    assert "input_payload" not in data

    cookie = uuid4().hex
    log = logging.LogRecord(
        "flowforge.test",
        logging.INFO,
        __file__,
        1,
        "Cookie: __Host-flowforge_session=%s; secondary=%s",
        (fixture, cookie),
        None,
    )
    serialized = JsonFormatter().format(log)
    assert fixture not in serialized and cookie not in serialized
    assert json.loads(serialized)["message"] == "Cookie: [redacted]"


def test_workflow_correlation_is_persisted(client):
    identity = register(client).json()
    workspace = identity["workspaces"][0]["id"]
    path = f"{API}/workspaces/{workspace}/workflows"
    workflow = create(client, path)["id"]
    path += f"/{workflow}"
    graph = {"nodes": [{"id": "start", "type": "manual_trigger"}]}
    assert client.post(path + "/versions", headers=MUTATE, json=graph).status_code == 201
    response = client.post(path + "/executions", headers=MUTATE, json={})
    assert response.status_code == 202
    with client.app.state.sessions() as db:
        run = db.get(Execution, UUID(response.json()["id"]))
        assert run.correlation_id == response.headers["X-Request-ID"]


def test_lab_graphs_and_high_load_confirmation():
    with pytest.raises(ValidationError, match="RUN 10000"):
        lab.ExperimentInput(tasks=10000, confirmation="run 10000")
    assert lab.ExperimentInput(tasks=10000, confirmation="RUN 10000").tasks == 10000
    for scenario in ("baseline", "network_delay", "failure", "timeout", "retry_exhaustion"):
        for topology in ("parallel", "sequential"):
            spec = lab.ExperimentInput(tasks_per_workflow=20, scenario=scenario, topology=topology)
            graph = compile_graph(lab.definition(spec), BUILTINS)
            assert len(graph.nodes) == 20 and len(graph.definition.edges) == 19
            assert len(graph.outbound["sample_0"]) == (19 if topology == "parallel" else 1)
            assert {item.spec.type for item in graph.nodes.values()} <= {"delay", "json_transform"}
            if scenario == "retry_exhaustion":
                assert graph.nodes["sample_19"].spec.retries == 2
    assert lab.percentiles([1, 3, 5]) == {"p50": 3.0, "p95": 4.8, "p99": 4.96}


@pytest.mark.skipif(not POSTGRES, reason="Lab admission uses PostgreSQL advisory locks")
def test_lab_access_isolation_capacity_single_admission_and_cancellation(
    client, settings, monkeypatch
):
    identity = register(client).json()
    workspace = identity["workspaces"][0]["id"]
    route = f"{API}/workspaces/{workspace}/lab"
    assert client.get(route).status_code == 404
    settings.lab_enabled = True
    identity = register(client, "designated-lab@example.com").json()
    workspace = identity["workspaces"][0]["id"]
    route = f"{API}/workspaces/{workspace}/lab"
    assert client.get(route).status_code == 404
    # The integration profile supplies an isolated PostgreSQL schema per test.
    monkeypatch.setattr(lab, "designated", lambda *_: True)
    assert client.get(route).status_code == 403
    assert client.post(route, headers=MUTATE, json={}).status_code == 403
    sessions = client.app.state.sessions
    user_id = UUID(identity["user"]["id"])
    with sessions.begin() as db:
        db.add(LabOperator(user_id=user_id))
    assert client.post(route, json={}).status_code == 403
    assert client.post(route, headers=MUTATE, json={"tasks": 1000}).status_code == 422
    assert (
        client.post(
            route, headers=MUTATE, json={"tasks": 10000, "confirmation": "RUN 10000"}
        ).status_code
        == 422
    )
    started = client.post(route, headers=MUTATE, json={"tasks_per_workflow": 20})
    assert started.status_code == 202, started.text
    assert client.post(route, headers=MUTATE, json={}).status_code == 409
    endpoint = f"{route}/{started.json()['id']}"
    assert client.get(endpoint + "/report").status_code == 409
    lab.tick(sessions, settings)
    lab.tick(sessions, settings)
    assert client.get(endpoint).json()["submitted_runs"] == 5
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(LabExecution)) == 5
    other = client.post(
        f"{API}/workspaces", headers=MUTATE, json={"name": "Other laboratory"}
    ).json()["id"]
    assert client.get(f"{API}/workspaces/{other}/lab/{started.json()['id']}").status_code == 404
    assert client.post(endpoint + "/cancel", headers=MUTATE).status_code == 202
    lab.tick(sessions, settings)
    details = client.get(endpoint).json()
    assert details["status"] == "cancelled" and details["tasks"] == {"cancelled": 100}
    assert client.get(endpoint + "/report").json()["workflows"]["cancelled"] == 5
