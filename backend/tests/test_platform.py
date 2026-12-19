import asyncio
import hmac
import json
from uuid import UUID, uuid4

import pytest
from conftest import REDIS
from pydantic import SecretStr
from sqlalchemy import func, select
from test_api import API, MUTATE, PASSWORD, create, register
from test_execution_api import enqueue, prepare, publish

from app.core.vault import Vault, payload
from app.distributed.scheduler import reconcile_run
from app.engine.contracts import Definition, Problem
from app.engine.graph import compile_graph
from app.engine.library.integrations import GoogleConnection, gmail, google_token
from app.engine.nodes import BUILTINS
from app.engine.registry import NodeContext
from app.models import ApiKey, Execution, VaultEntry, WorkflowVersion
from app.services.ai_provider import Providers
from app.services.templates import TEMPLATES


def setup_vault(settings):
    settings.vault_keys = SecretStr(json.dumps({"initial": "ab" * 32, "next": "cd" * 32}))
    settings.vault_primary_key = "initial"
    settings.engine_http_hosts = ["example.com"]


def login(client, email):
    assert (
        client.post(
            f"{API}/auth/login", headers=MUTATE, json={"email": email, "password": PASSWORD}
        ).status_code
        == 200
    )


def connection(client, base, alias, kind, configuration):
    result = client.post(
        f"{base}/connections",
        headers=MUTATE,
        json={"alias": alias, "kind": kind, "configuration": configuration},
    )
    assert result.status_code == 201, result.text
    return result.json()


def test_vault_encrypts_rotates_scopes_and_redacts_exports(client, settings, monkeypatch):
    setup_vault(settings)
    workspace, _, workflow = prepare(client)
    base = f"{API}/workspaces/{workspace}"
    secret = "fixture-token-" + uuid4().hex
    cfg = {"base_url": "https://example.com/api", "token": secret, "check_path": "/health"}
    item = connection(client, base, "store", "rest", cfg)
    alias = f"{base}/connections/store"
    assert secret not in str(item) and "configuration" not in item and "sealed" not in item
    with client.app.state.sessions() as db:
        row = db.scalar(select(VaultEntry))
        original = row.sealed
        assert secret.encode() not in original and Vault(settings).open(row)["token"] == secret
        assert payload(db, uuid4(), "store", settings, "rest") is None
        row.alias = "changed"
        with pytest.raises(Problem, match="cannot be decrypted"):
            Vault(settings).open(row)

    monkeypatch.setattr("app.api.connections.limit_test", lambda *_: None)

    async def check(entry, _transport):
        assert entry.token.get_secret_value() == secret
        return "verified"

    monkeypatch.setattr("app.services.connections.test_connection", check)
    assert client.post(alias + "/test", headers=MUTATE).json()["check_status"] == "verified"
    graph = {
        "nodes": [{"id": "start", "type": "logging", "config": {"message": f"Copied {secret}"}}]
    }
    redacted = client.post(f"{workflow}/export", headers=MUTATE, json=graph)
    assert (
        redacted.status_code == 200
        and redacted.json()["nodes"][0]["config"]["message"] == "Copied [redacted]"
    )
    for method, suffix, body in [
        ("PATCH", "draft", {"graph": graph, "revision": 0}),
        ("POST", "versions", graph),
    ]:
        rejected = client.request(method, f"{workflow}/{suffix}", headers=MUTATE, json=body)
        assert (
            rejected.status_code == 422 and rejected.json()["error"]["code"] == "inline_credential"
        )
        assert secret not in rejected.text
    settings.vault_primary_key = "next"
    response = client.patch(alias, headers=MUTATE, json={"revision": 1})
    assert response.status_code == 200 and response.json()["revision"] == 2
    with client.app.state.sessions() as db:
        row = db.scalar(select(VaultEntry))
        assert (
            row.key_id == "next"
            and row.sealed != original
            and Vault(settings).open(row)["token"] == secret
        )
    assert client.patch(alias, headers=MUTATE, json={"revision": 1}).status_code == 409
    outcome = client.get(f"{base}/audit").json()
    assert {event["action"] for event in outcome} >= {
        "credential.created",
        "credential.rotated",
        "credential.test.verified",
    }
    assert secret not in str(outcome)
    assert (
        client.post(
            f"{base}/connections",
            headers=MUTATE,
            json={
                "alias": "blocked",
                "kind": "rest",
                "configuration": {"base_url": "https://unapproved.example"},
            },
        ).status_code
        == 422
    )
    assert client.delete(alias, headers=MUTATE).status_code == 204
    assert client.post(alias + "/test", headers=MUTATE).status_code == 409
    with client.app.state.sessions() as db:
        with pytest.raises(Problem, match="revoked"):
            payload(db, UUID(workspace), "store", settings, "rest")


def test_team_invites_scope_permissions_approval_and_revocation(client, settings):
    owner = register(client).json()
    result = client.post(f"{API}/workspaces", headers=MUTATE, json={"name": "Production"})
    assert result.status_code == 201 and result.json()["kind"] == "team"
    team = result.json()["id"]
    base = f"{API}/workspaces/{team}"
    workflow = f"{base}/workflows/{create(client, base + '/workflows')['id']}"
    publish(
        client,
        workflow,
        {
            "nodes": [
                {
                    "id": "review",
                    "type": "human_approval",
                    "config": {"prompt": "Release this export?"},
                }
            ]
        },
    )
    target = "operator@example.com"
    invite = client.post(
        f"{base}/invitations", headers=MUTATE, json={"email": target, "role": "operator"}
    ).json()
    assert len(invite["code"]) == 43 and "code" not in client.get(f"{base}/invitations").json()[0]
    login(client, owner["user"]["email"])
    assert (
        client.post(
            f"{API}/invitations/accept", headers=MUTATE, json={"code": invite["code"]}
        ).status_code
        == 404
    )
    operator = register(client, target).json()
    assert (
        client.post(
            f"{API}/invitations/accept", headers=MUTATE, json={"code": invite["code"]}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{API}/invitations/accept", headers=MUTATE, json={"code": invite["code"]}
        ).status_code
        == 404
    )
    assert (
        client.post(f"{base}/workflows", headers=MUTATE, json={"name": "forbidden"}).status_code
        == 403
    )
    assert (
        client.post(
            f"{base}/api-keys",
            headers=MUTATE,
            json={"name": "forbidden", "scopes": ["workflows:read"]},
        ).status_code
        == 403
    )
    pending = enqueue(client, workflow, inputs={})
    run_id = UUID(pending["id"])
    sessions = client.app.state.sessions
    with sessions.begin() as db:
        reconcile_run(db, db.get(Execution, run_id), settings)
    endpoint = f"{base}/executions/{run_id}/approvals"
    item = client.get(endpoint).json()[0]
    assert item["status"] == "pending"
    assert client.get(f"{base}/executions/{run_id}").json()["tasks"][0]["status"] == "pending"
    feedback = client.post(f"{endpoint}/{item['id']}", headers=MUTATE, json={"approved": True})
    assert feedback.status_code == 200
    assert (
        client.post(
            f"{endpoint}/{item['id']}", headers=MUTATE, json={"approved": False}
        ).status_code
        == 409
    )
    with sessions.begin() as db:
        reconcile_run(db, db.get(Execution, run_id), settings)
    assert client.get(f"{base}/executions/{run_id}").json()["status"] == "succeeded"
    login(client, owner["user"]["email"])
    assert (
        client.delete(f"{base}/members/{operator['user']['id']}", headers=MUTATE).status_code == 204
    )
    login(client, target)
    assert client.get(f"{base}/members").status_code == 404


@pytest.mark.skipif(not REDIS, reason="Scoped key authentication uses Redis")
def test_key_scopes_audit_rate_and_hashed_storage(client, settings):
    workspace, _, workflow = prepare(client)
    base = f"{API}/workspaces/{workspace}"
    settings.api_key_requests_per_minute = 2
    result = client.post(
        f"{base}/api-keys", headers=MUTATE, json={"name": "Reader", "scopes": ["workflows:read"]}
    )
    assert result.status_code == 201
    key = result.json()
    auth = {"Authorization": f"Bearer {key['secret']}", **MUTATE}
    assert client.get(f"{base}/workflows", headers=auth).status_code == 200
    assert (
        client.post(
            f"{workflow}/versions",
            headers=auth,
            json={"nodes": [{"id": "go", "type": "manual_trigger"}]},
        ).status_code
        == 403
    )
    assert client.get(f"{base}/workflows", headers=auth).status_code == 429
    usage = client.get(f"{base}/api-usage").json()
    assert [item["status"] for item in usage] == [429, 403, 200]
    assert "secret" not in client.get(f"{base}/api-keys").json()["keys"][0]
    with client.app.state.sessions() as db:
        saved = db.get(ApiKey, UUID(key["id"]))
        assert key["secret"] not in saved.token_hash and len(saved.token_hash) == 64
    assert client.delete(f"{base}/api-keys/{key['id']}", headers=MUTATE).status_code == 204
    assert client.get(f"{base}/workflows", headers=auth).status_code == 401


def test_template_library_compiles_and_imports_unpublished(client):
    workspace, _, _ = prepare(client)
    base = f"{API}/workspaces/{workspace}"
    assert len(TEMPLATES) >= 12
    for item in TEMPLATES:
        compile_graph(Definition.model_validate(item.graph.model_dump(mode="json")), BUILTINS)
    matches = client.get(f"{base}/templates?q=aggregation&category=Data").json()
    assert [entry["slug"] for entry in matches] == ["data-aggregation"]
    result = client.post(f"{base}/templates/data-aggregation/import", headers=MUTATE, json={})
    assert result.status_code == 201, result.text
    workflow = f"{base}/workflows/{result.json()['id']}"
    assert client.get(f"{workflow}/draft").json()["graph"]["nodes"][2]["type"] == "aggregate"
    with client.app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(WorkflowVersion)) == 0


@pytest.mark.skipif(not REDIS, reason="Public signed webhooks use Redis")
def test_signed_github_delivery_uses_raw_body_and_dedupes(client, settings):
    setup_vault(settings)
    workspace, _, workflow = prepare(client)
    base = f"{API}/workspaces/{workspace}"
    secret = "github-fixture-" + uuid4().hex
    connection(client, base, "github_hook", "github_signing", {"token": secret})
    publish(
        client,
        workflow,
        {
            "nodes": [{"id": "hook", "type": "webhook_trigger"}],
            "input_schema": {"action": {"type": "string"}},
        },
    )
    deployed = client.post(
        f"{workflow}/triggers",
        headers=MUTATE,
        json={
            "version": 1,
            "node_id": "hook",
            "webhook": {
                "github_signing": "github_hook",
                "input_mapping": {"action": "/body/action"},
            },
        },
    )
    assert deployed.status_code == 201 and deployed.json()["token"] is None
    endpoint = f"{API}/webhooks/{deployed.json()['id']}"
    content = b'{"action": "opened"}'
    headers = {
        "X-Hub-Signature-256": "sha256=" + hmac.digest(secret.encode(), content, "sha256").hex(),
        "X-GitHub-Delivery": str(uuid4()),
    }
    assert (
        client.post(endpoint, content=b'{"action": "closed"}', headers=headers).status_code == 404
    )
    assert client.post(endpoint, content=b"{", headers=headers).status_code == 404
    assert (
        client.post(
            endpoint,
            content=content,
            headers={"X-Hub-Signature-256": headers["X-Hub-Signature-256"]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            endpoint,
            content=content,
            headers={**headers, "X-Hub-Signature-256": "sha256=" + "?" * 64},
        ).status_code
        == 404
    )
    first = client.post(endpoint, content=content, headers=headers)
    second = client.post(endpoint, content=content, headers=headers)
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    with client.app.state.sessions() as db:
        assert db.get(Execution, UUID(first.json()["id"])).input_data == {"action": "opened"}


def test_google_refresh_feeds_official_api_and_vault_ai_is_scoped(client, settings):
    setup_vault(settings)
    workspace, _, _ = prepare(client)
    base = f"{API}/workspaces/{workspace}"
    connection(
        client,
        base,
        "local_ai",
        "ollama",
        {"base_url": "https://example.com/ollama", "models": ["fixture"]},
    )
    with client.app.state.sessions() as db:
        provider, model = Providers(settings, None, UUID(workspace), db).resolve(
            "local_ai", "fixture"
        )
        assert provider.public and model.name == "fixture"
        assert Providers(settings, None, uuid4(), db).choices() == []
    entry = GoogleConnection(
        kind="gmail",
        client_id="fixture-client",
        client_secret="fixture-secret",
        refresh_token="fixture-refresh",
    )

    class Transport:
        async def request(self, url, method, _response, _body, **options):
            if url == "https://oauth2.googleapis.com/token":
                assert method == "POST" and options["form"]["grant_type"] == "refresh_token"
                return {"value": {"access_token": "fixture-access"}}
            assert url.startswith("https://gmail.googleapis.com/gmail/v1/users/me/messages?")
            assert options["headers"]["Authorization"] == "Bearer fixture-access"
            return {"value": {"messages": [{"id": "msg"}], "resultSizeEstimate": 1}}

    class Resources:
        def credential(self, alias, kind):
            assert (alias, kind) == ("mail", "gmail")
            return entry

    async def log(*_):
        pass

    transport = Transport()
    assert asyncio.run(google_token(transport, entry)) == "fixture-access"
    node = BUILTINS["gmail_messages"]
    output = asyncio.run(
        gmail(
            node.config_schema(credential="mail"),
            node.input_schema(values=[]),
            NodeContext({}, transport, log, Resources()),
        )
    )
    assert output.value["messages"] == [{"id": "msg"}]
