from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from conftest import POSTGRES
from sqlalchemy import func, select, text
from test_api import API, MUTATE, register
from test_execution_api import enqueue, prepare, publish

from app.api.health import SCHEMA_HEAD
from app.core.config import Settings
from app.core.database import utc_now
from app.core.redaction import clean, strings
from app.engine.contracts import Problem
from app.engine.states import RunState
from app.models import AuditEvent, Execution, Membership, WorkerPresence
from app.repositories.executions import scoped_run
from app.services.connections import binding


def test_readiness_uses_the_current_migration(client, monkeypatch):
    assert ScriptDirectory.from_config(Config("alembic.ini")).get_current_head() == SCHEMA_HEAD
    monkeypatch.setattr(client.app.state.redis, "ping", lambda: True)
    assert client.get("/readyz").status_code == 200
    with client.app.state.sessions.begin() as db:
        db.execute(
            text("UPDATE alembic_version SET version_num = :head"), {"head": "20261215_0007"}
        )
    assert client.get("/healthz").status_code == 200
    response = client.get("/readyz")
    assert (
        response.status_code == 503 and response.json()["checks"]["postgresql"] == "schema_mismatch"
    )


def test_api_documentation_uses_only_explicit_routes(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    page = client.get("/api/docs")
    assert page.status_code == 200
    assert "/swagger-ui/swagger-ui-bundle.js" in page.text
    assert "/swagger-ui/swagger-ui.css" in page.text
    assert "cdn.jsdelivr.net" not in page.text
    assert client.get("/api/openapi.json").status_code == 200


def test_closed_registration_keeps_existing_login_available(client, settings):
    from test_api import PASSWORD

    account = register(client).json()["user"]
    settings.registration_enabled = False
    assert client.get(f"{API}/auth/registration").json() == {"enabled": False}
    blocked = client.post(
        f"{API}/auth/register",
        headers=MUTATE,
        json={"email": "closed@example.com", "display_name": "Signup", "password": PASSWORD},
    )
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "registration_disabled"
    logged = client.post(
        f"{API}/auth/login", headers=MUTATE, json={"email": account["email"], "password": PASSWORD}
    )
    assert logged.status_code == 200


@pytest.mark.parametrize(
    "field", ["postgres_password", "redis_password", "vault_keys", "vault_primary_key"]
)
@pytest.mark.parametrize("value", [None, "CHANGE_ME"])
def test_production_settings_reject_placeholder_secrets(field, value, monkeypatch):
    valid = {
        "database_url": "sqlite://",
        "flowforge_production": True,
        "session_cookie_secure": True,
        "lab_enabled": False,
        "allowed_origins": ["https://flowforge.example.com"],
        "postgres_password": token_hex(32),
        "redis_password": token_hex(32),
        "vault_keys": '{"primary":"' + token_hex(32) + '"}',
        "vault_primary_key": "primary",
    }
    assert Settings(_env_file=None, **valid).flowforge_production is True
    monkeypatch.delenv(field.upper(), raising=False)
    invalid = dict(valid)
    if value is None:
        del invalid[field]
    else:
        invalid[field] = value
    with pytest.raises(ValueError, match=field.upper()) as error:
        Settings(_env_file=None, **invalid)
    assert valid["postgres_password"] not in str(error.value)
    assert valid["redis_password"] not in str(error.value)
    assert valid["vault_keys"] not in str(error.value)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"session_cookie_secure": False}, "SESSION_COOKIE_SECURE"),
        ({"allowed_origins": None}, "ALLOWED_ORIGINS"),
        ({"allowed_origins": []}, "ALLOWED_ORIGINS"),
        ({"allowed_origins": ["http://flowforge.example.com"]}, "ALLOWED_ORIGINS"),
        ({"allowed_origins": ["*"]}, "exact HTTP"),
        ({"lab_enabled": True}, "LAB_ENABLED"),
        ({"postgres_password": "short-fixture"}, "POSTGRES_PASSWORD"),
        ({"redis_password": "short-fixture"}, "REDIS_PASSWORD"),
        (
            {
                "postgres_password": "same-fixture-password",
                "redis_password": "same-fixture-password",
            },
            "distinct secrets",
        ),
    ],
)
def test_production_rejects_insecure_configuration(overrides, message):
    config = {
        "flowforge_production": True,
        "session_cookie_secure": True,
        "lab_enabled": False,
        "allowed_origins": ["https://flowforge.example.com"],
        "postgres_password": token_hex(32),
        "redis_password": token_hex(32),
        "vault_keys": '{"primary":"' + token_hex(32) + '"}',
        "vault_primary_key": "primary",
    }
    assert Settings(_env_file=None, **config).flowforge_production
    with pytest.raises(ValueError, match=message):
        Settings(_env_file=None, **(config | overrides))


def test_analytics_rejects_calendar_overflow(client):
    workspace = register(client).json()["workspaces"][0]["id"]
    for end in ("0001-01-01", "9999-12-31"):
        result = client.get(f"{API}/workspaces/{workspace}/analytics", params={"end": end})
        assert (
            result.status_code == 422 and result.json()["error"]["code"] == "analytics_date_range"
        )


def test_redaction_masks_secrets_in_json_keys_and_values():
    secret = "audit-fixture-" + uuid4().hex
    document = {secret: {"value": f"prefix {secret} suffix"}}
    for sanitize in (clean, strings):
        result = sanitize(document, (secret,))
        assert result == {"[redacted]": {"value": "prefix [redacted] suffix"}}


def test_database_integration_requires_exact_host_and_port(settings):
    credentials = {
        "kind": "postgres",
        "host": "database.example.com",
        "port": 5432,
        "database": "fixture",
        "username": "reader",
        "password": "fixture",
        "tables": ["items"],
    }
    settings.integration_db_hosts = ["database.example.com:5433"]
    with pytest.raises(Problem) as error:
        binding(credentials, settings)
    assert error.value.code == "database_destination_blocked"
    settings.integration_db_hosts = ["database.example.com:5432"]
    assert binding(credentials, settings).port == 5432


def test_all_workspace_http_routes_enforce_membership_and_mutation_roles(client):
    owner = register(client).json()
    workspace = UUID(owner["workspaces"][0]["id"])
    outsider = UUID(register(client, "route-audit@example.com").json()["user"]["id"])
    paths = client.get("/api/openapi.json").json()["paths"]
    routes = []
    for path, methods in paths.items():
        if "{workspace_id}" not in path:
            continue
        for method, operation in methods.items():
            if method not in {"get", "post", "patch", "put", "delete"}:
                continue
            concrete = path.replace("{workspace_id}", str(workspace))
            for parameter in operation.get("parameters", []):
                if parameter["in"] != "path" or parameter["name"] == "workspace_id":
                    continue
                schema = parameter["schema"]
                value = (
                    str(uuid4())
                    if schema.get("format") == "uuid"
                    else "1"
                    if schema.get("type") == "integer"
                    else "fixture"
                )
                concrete = concrete.replace("{" + parameter["name"] + "}", value)
            routes.append((method, path, concrete))
    assert len(routes) >= 50
    for method, path, concrete in routes:
        result = client.request(method, concrete, headers=MUTATE, json={})
        assert result.status_code == 404, (method, path, result.status_code)
        assert result.json()["error"]["code"] == "workspace_not_found", (method, path)

    with client.app.state.sessions.begin() as db:
        db.add(Membership(workspace_id=workspace, user_id=outsider, role="viewer"))
    # These POST operations compute read-only results; their route dependencies
    # intentionally allow workspace readers. Actual mutations must deny viewers.
    read_only = {"export", "validate", "preview"}
    mutations = [
        (method, path, concrete)
        for method, path, concrete in routes
        if method != "get" and path.rsplit("/", 1)[-1] not in read_only
    ]
    assert len(mutations) >= 25
    for method, path, concrete in mutations:
        result = client.request(method, concrete, headers=MUTATE, json={})
        assert result.status_code == 403, (method, path, result.status_code)


def test_worker_controls_require_workspace_admin_and_deployment_operator(client, settings):
    register(client)
    team = UUID(
        client.post(f"{API}/workspaces", headers=MUTATE, json={"name": "Operations team"}).json()[
            "id"
        ]
    )
    operator = UUID(register(client, "release-operator@example.com").json()["user"]["id"])
    worker = uuid4()
    with client.app.state.sessions.begin() as db:
        db.add(Membership(workspace_id=team, user_id=operator, role="editor"))
        db.add(
            WorkerPresence(
                id=worker, name="fixture", queues=["compute"], concurrency=1, last_seen_at=utc_now()
            )
        )
    settings.engine_operator_ids = [operator]
    collection = f"{API}/workspaces/{team}/workers"
    endpoint = f"{collection}/{worker}"
    assert client.get(collection).json()["can_manage"] is False
    assert client.patch(endpoint, headers=MUTATE, json={"drain": True}).status_code == 403
    with client.app.state.sessions.begin() as db:
        db.get(Membership, (team, operator)).role = "admin"
    assert client.get(collection).json()["can_manage"] is True
    assert client.patch(endpoint, headers=MUTATE, json={"drain": True}).status_code == 204
    assert client.patch(endpoint, headers=MUTATE, json={"drain": True}).status_code == 204
    with client.app.state.sessions() as db:
        assert db.get(WorkerPresence, worker).drain_requested is True
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.resource_id == worker, AuditEvent.action == "worker.drain_requested"
                )
            )
            == 1
        )


@pytest.mark.skipif(not POSTGRES, reason="Uses PostgreSQL session and row-lock semantics")
def test_run_row_lock_refreshes_previously_loaded_state(client):
    workspace, _, workflow = prepare(client)
    publish(client, workflow, {"nodes": [{"id": "start", "type": "manual_trigger"}]})
    run_id = UUID(enqueue(client, workflow, inputs={})["id"])
    sessions = client.app.state.sessions
    with sessions() as cached:
        snapshot = cached.get(Execution, run_id)
        assert snapshot.status == RunState.PENDING
        with sessions.begin() as competing:
            competing.get(Execution, run_id).status = RunState.RUNNING
        locked = scoped_run(cached, UUID(workspace), run_id, lock=True)
        assert locked is snapshot and locked.status == RunState.RUNNING
