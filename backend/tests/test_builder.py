import asyncio
import io
import json
import sqlite3
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from conftest import POSTGRES, REDIS
from openpyxl import Workbook
from pydantic import SecretStr, ValidationError
from sqlalchemy import make_url, select, text
from test_api import API, MUTATE, register
from test_execution_api import document, prepare, publish

from app.engine.contracts import Definition, Problem
from app.engine.graph import compile_graph, dependency_values
from app.engine.http import GuardedHttp
from app.engine.library.connections import (
    DatabaseCredential,
    EmailConfig,
    RemoteQueryConfig,
    SmtpCredential,
    make_query,
    remote_rows,
    send_smtp,
)
from app.engine.nodes import BUILTINS
from app.engine.registry import NodeContext
from app.models import Execution, WorkflowTrigger
from app.repositories.distributed import clock
from app.services.triggers import tick
from app.services.workspace_files import WorkspaceResources, store


def test_draft_revision_validation_duplication_and_published_isolation(client):
    _, _, workflow = prepare(client)
    assert client.get(f"{workflow}/draft").json()["graph"]["nodes"] == []
    graph = document()
    graph["layout"] = {"start": {"x": 42, "y": 96}}
    result = client.patch(f"{workflow}/draft", json={"revision": 0, "graph": graph}, headers=MUTATE)
    assert result.status_code == 200, result.text
    assert result.json()["revision"] == 1
    assert (
        client.patch(
            f"{workflow}/draft", json={"revision": 0, "graph": graph}, headers=MUTATE
        ).status_code
        == 409
    )
    assert client.post(f"{workflow}/validate", json=graph, headers=MUTATE).json()["valid"]
    first = publish(client, workflow, graph)
    graph["nodes"][1]["config"] = {"path": "invalid pointer"}
    check = client.post(f"{workflow}/validate", json=graph, headers=MUTATE).json()
    assert not check["valid"] and check["issues"][0]["nodes"] == ["select"]
    assert (
        client.patch(
            f"{workflow}/draft", json={"revision": 1, "graph": graph}, headers=MUTATE
        ).status_code
        == 200
    )
    assert client.get(f"{workflow}/versions/1").json() == first
    duplicate = client.post(f"{workflow}/duplicate", headers=MUTATE)
    assert duplicate.status_code == 201, duplicate.text
    path = workflow.rsplit("/", 1)[0] + "/" + duplicate.json()["id"]
    assert client.get(f"{path}/draft").json()["graph"]["layout"] == graph["layout"]
    assert client.get(f"{path}/versions").json() == []


def test_schema_catalog_and_bounded_node_testing(client):
    _, _, workflow = prepare(client)
    catalog = {node["type"]: node for node in client.get(f"{API}/node-types").json()}
    assert {item["category"] for item in catalog.values()} == {
        "AI-ready",
        "Communication",
        "Data",
        "Database",
        "Files",
        "HTTP",
        "Integrations",
        "Logic",
        "Triggers",
    }
    assert catalog["switch"]["branch_mode"] == "switch"
    assert catalog["file_upload"]["config"]["properties"]["file_id"]["format"] == "workspace-file"
    assert sum(item["category"] == "AI-ready" and item["enabled"] for item in catalog.values()) == 5
    node = {"id": "parse", "type": "json_parser"}
    endpoint = f"{workflow}/test-node"
    assert client.post(
        endpoint, json={"node": node, "values": ['{"amount":5}']}, headers=MUTATE
    ).json()["output"] == {"value": {"amount": 5}}
    assert (
        client.post(endpoint, json={"node": node, "values": ["bad"]}, headers=MUTATE).status_code
        == 422
    )
    for kind, entry in catalog.items():
        if not entry["testable"]:
            invalid = client.post(
                endpoint, json={"node": {"id": "attempt", "type": kind}}, headers=MUTATE
            )
            assert (
                invalid.status_code == 422
                and invalid.json()["error"]["code"] == "test_not_supported"
            )
        if not entry["enabled"]:
            check = client.post(
                f"{workflow}/validate",
                json={"nodes": [{"id": "disabled", "type": kind}]},
                headers=MUTATE,
            )
            assert check.json()["issues"][0]["nodes"] == ["disabled"]


def test_switch_fallback_and_data_handlers(client):
    _, _, workflow = prepare(client)
    endpoint = f"{workflow}/test-node"

    def sample(kind, config, value):
        response = client.post(
            endpoint,
            headers=MUTATE,
            json={"node": {"id": "test", "type": kind, "config": config}, "values": [value]},
        )
        assert response.status_code == 200, response.text
        return response.json()["output"]

    assert sample(
        "data_mapping", {"fields": {"customer": "/name", "missing": "/unknown"}}, [{"name": "Ada"}]
    )["value"] == [
        {"customer": "Ada", "missing": None},
    ]
    rows = [{"score": 3, "name": "first"}, {"score": 1}, {"score": 3, "name": "third"}]
    assert sample("sorting", {"path": "/score"}, rows)["value"] == [rows[1], rows[0], rows[2]]
    assert sample("switch", {"cases": {"one": 1}}, True)["branch"] == "default"
    definition = Definition.model_validate(
        {
            "nodes": [
                {"id": "start", "type": "manual_trigger"},
                {
                    "id": "route",
                    "type": "switch",
                    "config": {"path": "/mode", "cases": {"fast": "go"}},
                },
                {"id": "fast", "type": "logging", "config": {"message": "fast"}},
                {"id": "fallback", "type": "logging", "config": {"message": "fallback"}},
                {"id": "join", "type": "merge"},
            ],
            "edges": [
                {"source": "start", "target": "route"},
                {"source": "route", "target": "fast", "when": "fast"},
                {"source": "route", "target": "fallback", "when": "default"},
                {"source": "fast", "target": "join"},
                {"source": "fallback", "target": "join"},
            ],
        }
    )
    graph = compile_graph(definition, BUILTINS)
    outputs = {"route": {"value": {}, "branch": "default"}}
    assert dependency_values(graph, "fast", outputs) == []
    assert dependency_values(graph, "fallback", outputs) == [{}]


def test_workspace_files_and_document_nodes(client, settings):
    workspace, _, _ = prepare(client)
    workspace_id = UUID(workspace)
    endpoint = f"{API}/workspaces/{workspace}/files"
    headers = {**MUTATE, "Content-Type": "application/octet-stream"}
    assert (
        client.post(endpoint + "?name=../x.csv", content=b"a,b", headers=headers).status_code == 422
    )
    assert (
        client.post(
            endpoint + "?name=huge.csv", content=b"x" * (5 * 1024 * 1024 + 1), headers=headers
        ).status_code
        == 413
    )

    def upload(name, data):
        result = client.post(endpoint, params={"name": name}, content=data, headers=headers)
        assert result.status_code == 201, result.text
        return {"file_id": result.json()["id"]}

    tabular = upload("sample.csv", b"name,count\r\nAda,2\r\n")
    workbook = Workbook()
    workbook.active.append(["name", "count"])
    workbook.active.append(["Ada", 2])
    buffer = io.BytesIO()
    workbook.save(buffer)
    excel = upload("sample.xlsx", buffer.getvalue())
    with sqlite3.connect(":memory:") as connection:
        connection.execute("create table report (name text, count int)")
        connection.execute("insert into report values (?, ?)", ("Ada", 2))
        sqlite = upload("data.sqlite", connection.serialize())

    async def call(name, config, values):
        kind = BUILTINS[name]
        resources = WorkspaceResources(client.app.state.sessions, workspace_id, settings)

        async def log(*_args):
            pass

        result = await kind.execute(
            kind.config_schema.model_validate(config),
            kind.input_schema(values=values),
            NodeContext({}, GuardedHttp([]), log, resources),
        )
        with client.app.state.sessions.begin() as db:
            store(db, workspace_id, resources.generated)
        return result.value

    async def roundtrip():
        assert (await call("file_upload", tabular, []))["name"] == "sample.csv"
        assert await call("csv_reader", {}, [tabular]) == [{"name": "Ada", "count": "2"}]
        assert await call("excel_reader", {}, [excel]) == [{"name": "Ada", "count": 2}]
        assert await call(
            "sqlite_query", {"table": "report", "columns": ["name", "count"]}, [sqlite]
        ) == [{"name": "Ada", "count": 2}]
        pdf = await call("pdf_generate", {"title": "Weekly report"}, ["Total 42"])
        csv = await call("csv_generate", {}, [[{"formula": "=2+2"}]])
        output = await call("json_generate", {}, [{"count": 2}])
        assert "Total 42" in await call("pdf_extract", {}, [pdf])
        assert "'=2+2" in client.get(f"{endpoint}/{csv['file_id']}").text
        download = client.get(f"{endpoint}/{output['file_id']}")
        assert download.headers["content-disposition"].startswith("attachment")
        assert download.json() == {"count": 2}
        return output["file_id"]

    file_id = asyncio.run(roundtrip())
    other = register(client, "other-file@example.com").json()["workspaces"][0]["id"]
    assert client.get(f"{API}/workspaces/{other}/files/{file_id}").status_code == 404
    assert client.get(f"{endpoint}/{file_id}").status_code == 404


def test_outbound_credentials_and_replay_policies(client, settings, monkeypatch):
    workspace, _, _ = prepare(client)
    other = uuid4()
    slack_url = "https://hooks.slack.com/services/fixture"
    discord_url = "https://discord.com/api/webhooks/fixture"
    email = {
        "kind": "smtp",
        "host": "smtp.example.com",
        "username": "sender",
        "password": "fixture",
        "sender": "sender@example.com",
        "recipients": ["allowed@example.com"],
    }
    settings.engine_node_credentials = SecretStr(
        json.dumps(
            {
                workspace: {
                    "alerts": {"kind": "slack", "url": slack_url},
                    "channel": {"kind": "discord", "url": discord_url},
                    "mail": email,
                }
            }
        )
    )
    calls = []
    deliveries = []

    class Transport:
        async def request(self, url, method, response_format, body):
            calls.append((url, method, response_format, body))
            return {"value": None, "status": 204, "content_type": None}

    async def log(*_args):
        pass

    monkeypatch.setattr(
        "app.engine.library.connections.send_smtp",
        lambda binding, config, body: deliveries.append((binding.host, config.to, body)),
    )
    resources = WorkspaceResources(client.app.state.sessions, UUID(workspace), settings)
    with pytest.raises(Problem, match="missing or incompatible"):
        WorkspaceResources(client.app.state.sessions, other, settings).credential("alerts", "slack")
    with pytest.raises(Problem, match="does not allow"):
        send_smtp(
            SmtpCredential.model_validate(email),
            EmailConfig(
                credential="mail",
                to="blocked@example.com",
                subject="Test",
                message="hello",
            ),
            "hello",
        )

    async def run(name, config, values):
        kind = BUILTINS[name]
        options = kind.config_schema.model_validate(config)
        assert kind.replay_safe(options) is (name == "http_get")
        await kind.execute(
            options, kind.input_schema(values=values), NodeContext({}, Transport(), log, resources)
        )

    for method in ("GET", "POST", "PUT", "DELETE"):
        values = [] if method == "GET" else [{"hello": True}]
        asyncio.run(run(f"http_{method.lower()}", {"url": "https://example.com/items"}, values))
        assert calls[-1][1:] == (method, "json", values[0] if values else None)
    asyncio.run(run("slack_webhook", {"credential": "alerts", "message": "notice"}, []))
    assert calls[-1] == (slack_url, "POST", "text", {"text": "notice", "mrkdwn": False})
    asyncio.run(run("discord_webhook", {"credential": "channel", "message": "notice"}, []))
    assert calls[-1] == (
        discord_url,
        "POST",
        "text",
        {"content": "notice", "allowed_mentions": {"parse": []}},
    )
    asyncio.run(
        run(
            "smtp_email",
            {
                "credential": "mail",
                "message": "notice",
                "to": "allowed@example.com",
                "subject": "Report",
            },
            [],
        )
    )
    assert deliveries == [("smtp.example.com", "allowed@example.com", "notice")]


@pytest.mark.skipif(not POSTGRES, reason="PostgreSQL connection required")
def test_postgres_connector_reads_parameterized_data(client, settings):
    expected = "value with an apostrophe: '"
    with client.app.state.sessions.begin() as db:
        schema = db.scalar(text("SELECT current_schema()"))
        db.execute(text("CREATE TABLE phase4_items (name text, quantity int)"))
        db.execute(text("INSERT INTO phase4_items VALUES (:name, 7)"), {"name": expected})
    url = make_url(settings.sqlalchemy_url())
    binding = DatabaseCredential(
        kind="postgres",
        host=url.host,
        port=url.port or 5432,
        database=url.database,
        username=url.username,
        password=url.password,
        schema_name=schema,
        tables=["phase4_items"],
        tls=False,
    )
    query = RemoteQueryConfig(
        credential="demo",
        table="phase4_items",
        columns=["quantity"],
        filters=[{"field": "name", "value": expected}],
    )
    assert remote_rows(query, binding) == [{"quantity": 7}]
    with pytest.raises(Problem, match="does not allow"):
        remote_rows(query.model_copy(update={"table": "unapproved"}), binding)
    with pytest.raises(ValidationError):
        RemoteQueryConfig(credential="demo", table="phase4_items; DROP", columns=["quantity"])
    assert expected not in make_query(query, "mysql").statement


@pytest.mark.skipif(not REDIS, reason="Webhook rate limiting requires Redis")
def test_webhook_token_idempotency_and_scheduled_version(client):
    workspace, workflow_id, workflow = prepare(client)
    publish(
        client,
        workflow,
        {
            "nodes": [{"id": "hook", "type": "webhook_trigger"}],
            "input_schema": {"event": {"type": "string"}},
        },
    )
    response = client.post(
        f"{workflow}/triggers", json={"version": 1, "node_id": "hook"}, headers=MUTATE
    )
    assert response.status_code == 201, response.text
    hook = response.json()
    endpoint = f"{API}/webhooks/{hook['id']}"
    assert client.post(endpoint, json={}).status_code == 404
    headers = {"Authorization": f"Bearer {hook['token']}", "Idempotency-Key": uuid4().hex}
    calls = [client.post(endpoint, json={"event": "received"}, headers=headers) for _ in range(2)]
    assert [call.status_code for call in calls] == [202, 202], [call.text for call in calls]
    assert calls[0].json()["id"] == calls[1].json()["id"]
    assert "token" not in client.get(f"{workflow}/triggers").json()[0]
    assert client.delete(f"{workflow}/triggers/{hook['id']}", headers=MUTATE).status_code == 204
    assert client.post(endpoint, json={}, headers=headers).status_code == 404

    scheduled = publish(
        client,
        workflow,
        {
            "nodes": [
                {"id": "timer", "type": "schedule_trigger", "config": {"interval_seconds": 10}}
            ]
        },
    )
    response = client.post(
        f"{workflow}/triggers", json={"version": 2, "node_id": "timer"}, headers=MUTATE
    )
    assert response.status_code == 201, response.text
    trigger_id = UUID(response.json()["id"])
    sessions = client.app.state.sessions
    with sessions.begin() as db:
        db.get(WorkflowTrigger, trigger_id).next_fire_at = clock(db) - timedelta(seconds=35)
    tick(sessions)
    tick(sessions)
    with sessions() as db:
        runs = db.scalars(
            select(Execution).where(
                Execution.workflow_id == UUID(workflow_id), Execution.trigger_node == "timer"
            )
        ).all()
        assert len(runs) == 1 and runs[0].workflow_version_id == UUID(scheduled["id"])
        assert runs[0].workspace_id == UUID(workspace)
        item = db.get(WorkflowTrigger, trigger_id)
        assert item.next_fire_at > item.last_fire_at
