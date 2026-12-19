from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from alembic import command
from conftest import REDIS
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from app.core.database import build_engine, utc_now
from app.core.security import digest
from app.models import AuditEvent, Membership, User, UserSession, Workflow

API = "/api/v1"
MUTATE = {"X-FlowForge-Request": "1"}
PASSWORD = f"test-{uuid4().hex}"


def register(client, email="ada@example.com"):
    response = client.post(
        f"{API}/auth/register",
        headers=MUTATE,
        json={
            "email": email,
            "display_name": "Ada Lovelace",
            "password": PASSWORD,
        },
    )
    assert response.status_code == 201, response.text
    return response


def workflow_path(identity):
    return f"{API}/workspaces/{identity['workspaces'][0]['id']}/workflows"


def create(client, path, name="Import invoices", description="Import CSV reports"):
    response = client.post(path, headers=MUTATE, json={"name": name, "description": description})
    assert response.status_code == 201, response.text
    return response.json()


def test_registration_login_rotation_and_logout(client):
    signup = register(client, "ADA@EXAMPLE.COM")
    identity = signup.json()
    assert identity["user"]["email"] == "ada@example.com"
    assert identity["workspaces"][0]["role"] == "owner"
    assert identity["workspaces"] == client.get(f"{API}/workspaces").json()
    cookie = signup.headers["set-cookie"].lower()
    assert all(
        flag in cookie
        for flag in ("__host-flowforge_session", "httponly", "secure", "samesite=lax", "path=/")
    )
    key = client.app.state.settings.cookie_name
    initial = client.cookies[key]
    with client.app.state.sessions() as db:
        assert db.get(UserSession, initial) is None
        assert db.get(UserSession, digest(initial)) is not None
        assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
    duplicate = client.post(
        f"{API}/auth/register",
        headers=MUTATE,
        json={
            "email": "ada@example.com",
            "display_name": "Another Ada",
            "password": PASSWORD,
        },
    )
    assert duplicate.status_code == 409
    assert client.get(f"{API}/auth/me").json() == identity
    login = client.post(
        f"{API}/auth/login", headers=MUTATE, json={"email": "ada@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    assert client.cookies[key] != initial
    assert client.get(f"{API}/auth/me", headers={"Cookie": f"{key}={initial}"}).status_code == 401
    current = client.cookies[key]
    assert client.post(f"{API}/auth/logout", headers=MUTATE).status_code == 204
    assert client.get(f"{API}/auth/me", headers={"Cookie": f"{key}={current}"}).status_code == 401
    assert client.post(f"{API}/auth/logout", headers=MUTATE).status_code == 204


def test_expired_token_and_invalid_credentials(client):
    assert client.get(f"{API}/auth/me").status_code == 401
    register(client)
    with client.app.state.sessions() as db:
        db.scalar(select(UserSession)).expires_at = utc_now() - timedelta(seconds=1)
        db.commit()
    assert client.get(f"{API}/auth/me").status_code == 401
    for email in ("ada@example.com", "unknown@example.com"):
        result = client.post(
            f"{API}/auth/login", headers=MUTATE, json={"email": email, "password": "incorrect"}
        )
        assert result.status_code == 401
        assert result.json()["error"]["code"] == "invalid_credentials"


def test_mutation_origin_and_header(client):
    path = f"{API}/auth/login"
    data = {"email": "ada@example.com", "password": PASSWORD}
    for headers in ({}, {**MUTATE, "Origin": "https://example.org"}, {**MUTATE, "Origin": "null"}):
        blocked = client.post(path, headers=headers, json=data)
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "request_blocked"
        assert blocked.headers["x-request-id"] == blocked.json()["error"]["request_id"]
    origin = client.app.state.settings.trusted_origins[0]
    allowed = client.post(path, headers={**MUTATE, "Origin": origin}, json=data)
    assert allowed.status_code == 401


def test_workflow_crud_and_dashboard_audit(client):
    path = workflow_path(register(client).json())
    dashboard = path.replace("/workflows", "/dashboard")
    empty = client.get(dashboard).json()
    assert empty["total_workflows"] == 0
    assert len(empty["activity"]) == 7
    workflow = create(client, path)
    detail = f"{path}/{workflow['id']}"
    assert client.get(detail).json() == workflow
    assert client.get(path, params={"q": "CSV"}).json()["total"] == 1
    assert client.get(path, params={"q": "%"}).json()["total"] == 0
    assert client.get(path, params={"limit": 1, "offset": 1}).json()["items"] == []
    updated = client.patch(detail, headers=MUTATE, json={"name": "  Updated invoices  "})
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Updated invoices"
    assert updated.json()["description"] == workflow["description"]
    assert (
        client.patch(detail, headers=MUTATE, json={"name": "Updated invoices"}).status_code == 200
    )
    assert client.delete(detail, headers=MUTATE).status_code == 204
    assert client.get(detail).status_code == 404
    assert client.get(path).json()["total"] == 0
    data = client.get(dashboard).json()
    assert (data["total_workflows"], data["created_last_7_days"], data["updated_last_7_days"]) == (
        0,
        1,
        1,
    )
    assert [event["action"] for event in data["recent_events"]] == [
        "workflow.deleted",
        "workflow.updated",
        "workflow.created",
    ]
    assert data["activity"][-1]["deleted"] == 1
    with client.app.state.sessions() as db:
        assert db.get(Workflow, UUID(workflow["id"])).deleted_at is not None
        assert len(db.scalars(select(AuditEvent)).all()) == 3


def test_workspace_isolation_and_viewer_authorization(client):
    owner = register(client).json()
    owner_path = workflow_path(owner)
    owner_workflow = create(client, owner_path)
    guest = register(client, "grace@example.com").json()
    guest_path = workflow_path(guest)
    assert client.get(owner_path).status_code == 404
    assert client.get(owner_path.replace("/workflows", "/dashboard")).status_code == 404
    assert client.get(f"{guest_path}/{owner_workflow['id']}").status_code == 404
    assert (
        client.patch(
            f"{guest_path}/{owner_workflow['id']}", headers=MUTATE, json={"name": "x"}
        ).status_code
        == 404
    )
    assert client.delete(f"{owner_path}/{owner_workflow['id']}", headers=MUTATE).status_code == 404
    with client.app.state.sessions() as db:
        db.add(
            Membership(
                workspace_id=UUID(owner["workspaces"][0]["id"]),
                user_id=UUID(guest["user"]["id"]),
                role="viewer",
            )
        )
        db.commit()
    assert client.get(owner_path).json()["total"] == 1
    assert client.post(owner_path, headers=MUTATE, json={"name": "Restricted"}).status_code == 403
    assert client.delete(f"{owner_path}/{owner_workflow['id']}", headers=MUTATE).status_code == 403


def test_validation_redacts_password_and_rejects_invalid_patch(client):
    secret = f"{PASSWORD}" * 6
    response = client.post(
        f"{API}/auth/login", headers=MUTATE, json={"email": "not-an-email", "password": secret}
    )
    assert response.status_code == 422
    assert secret not in response.text
    path = workflow_path(register(client).json())
    item = create(client, path)
    for payload in (
        {},
        {"unexpected": 42},
        {"name": None},
        {"description": None},
        {"name": "  "},
        {"name": "bad\x00name"},
    ):
        response = client.patch(f"{path}/{item['id']}", headers=MUTATE, json=payload)
        assert response.status_code == 422, response.text


def test_readiness_and_redis_outage(client, monkeypatch):
    assert client.get("/healthz").json() == {"status": "ok"}
    if REDIS:
        assert client.get("/readyz").status_code == 200

    def unavailable():
        raise RedisConnectionError("private connection detail")

    monkeypatch.setattr(client.app.state.redis, "ping", unavailable)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgresql": "ok", "redis": "unavailable"}
    assert "private connection detail" not in response.text
    assert client.get("/healthz").status_code == 200


@pytest.mark.skipif(
    not REDIS, reason="Run the Compose tests service to test the actual Redis limit"
)
def test_auth_attempt_limit(client):
    client.app.state.settings.auth_attempts_per_minute = 2
    payload = {"email": "ada@example.com", "password": PASSWORD}
    for _ in range(2):
        assert client.post(f"{API}/auth/login", headers=MUTATE, json=payload).status_code == 401
    response = client.post(f"{API}/auth/login", headers=MUTATE, json=payload)
    assert response.status_code == 429
    assert 1 <= int(response.headers["retry-after"]) <= 60


def test_migrations_match_models_and_can_reapply(client, settings, migrated):
    engine = build_engine(settings.sqlalchemy_url())
    try:
        with engine.connect() as connection:
            migrated.attributes["connection"] = connection
            command.check(migrated)
            connection.rollback()
            command.downgrade(migrated, "base")
            command.upgrade(migrated, "head")
    finally:
        engine.dispose()
