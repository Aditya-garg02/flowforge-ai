"""Seed and verify synthetic data in the designated loopback production stack."""

import argparse
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import requests

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".flowforge-runtime" / "restore-drill.json"
CA = ROOT / ".flowforge-runtime" / "production-ca.crt"
ORIGIN = "https://localhost:18444"


def call(session, method, path, status, **kwargs):
    response = session.request(method, ORIGIN + "/api/v1" + path, timeout=15, **kwargs)
    if response.status_code != status:
        raise RuntimeError(
            f"{method} returned {response.status_code}, expected {status}"
        )
    return response.json()


def seed(session):
    if STATE.exists():
        raise RuntimeError("The ignored recovery-drill state already exists.")
    email = f"restore-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(32)
    user = call(
        session,
        "POST",
        "/auth/register",
        201,
        json={
            "email": email,
            "password": password,
            "display_name": "Synthetic Restore Operator",
        },
    )["user"]
    workspace = call(
        session, "POST", "/workspaces", 201, json={"name": "Synthetic Recovery Drill"}
    )
    base = f"/workspaces/{workspace['id']}"
    workflow = call(
        session, "POST", base + "/workflows", 201, json={"name": "Recovery smoke"}
    )
    path = base + f"/workflows/{workflow['id']}"
    version = call(
        session,
        "POST",
        path + "/versions",
        201,
        json={
            "nodes": [
                {
                    "id": "record",
                    "type": "logging",
                    "config": {"message": "Recovery fixture"},
                }
            ]
        },
    )
    run_ids = [
        call(
            session,
            "POST",
            path + "/executions",
            202,
            json={"version": 1, "inputs": {}},
        )["id"]
        for _ in range(2)
    ]
    deadline = time.monotonic() + 45
    for run in run_ids:
        while True:
            result = call(session, "GET", base + f"/executions/{run}", 200)
            if result["status"] == "succeeded":
                break
            if (
                result["status"] in {"failed", "cancelled"}
                or time.monotonic() >= deadline
            ):
                raise RuntimeError("Synthetic workflow did not complete successfully.")
            time.sleep(0.5)
    token = secrets.token_hex(32)
    credential = call(
        session,
        "POST",
        base + "/connections",
        201,
        json={
            "alias": "restore_fixture",
            "kind": "github_signing",
            "configuration": {"token": token},
        },
    )
    assert token not in json.dumps(credential)
    state = {
        "email": email,
        "password": password,
        "user": user["id"],
        "workspace": workspace["id"],
        "workflow": workflow["id"],
        "version": version["id"],
        "runs": run_ids,
        "credential": credential["id"],
    }
    handle = os.open(STATE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(state, stream)
    print(
        "Seeded 1 synthetic user, 1 team workspace, 1 published workflow, 2 completed runs and 1 vault connection."
    )


def verify(session, wrong_key=False):
    state = json.loads(STATE.read_text(encoding="utf-8"))
    identity = call(
        session,
        "POST",
        "/auth/login",
        200,
        json={"email": state["email"], "password": state["password"]},
    )
    assert identity["user"]["id"] == state["user"]
    assert state["workspace"] in {item["id"] for item in identity["workspaces"]}
    base = f"/workspaces/{state['workspace']}"
    path = base + f"/workflows/{state['workflow']}"
    assert call(session, "GET", path, 200)["name"] == "Recovery smoke"
    assert call(session, "GET", path + "/versions/1", 200)["id"] == state["version"]
    runs = call(session, "GET", path + "/executions", 200)
    assert {item["id"] for item in runs if item["status"] == "succeeded"} == set(
        state["runs"]
    )
    audit = call(session, "GET", base + "/audit", 200)
    assert {"workflow.created", "credential.created"} <= {
        item["action"] for item in audit
    }
    connections = call(session, "GET", base + "/connections", 200)
    assert state["credential"] in {item["id"] for item in connections["connections"]}
    checked = call(session, "POST", base + "/connections/restore_fixture/test", 200)
    if wrong_key:
        assert (
            checked["check_status"] == "failed"
            and checked["error"]["code"] == "vault_unavailable"
        )
        print(
            "Wrong-key restore: user, workspace, versions, 2 completed executions and audit intact; vault rejected decryption safely."
        )
    else:
        assert (
            checked["check_status"] == "configuration_valid"
            and checked["error"] is None
        )
        print(
            f"Correct-key restore: sign-in, workspace, version, 2 completed executions, {len(audit)} audit events and authenticated vault decryption verified."
        )


def verify_security(session):
    state = json.loads(STATE.read_text(encoding="utf-8"))
    response = session.post(
        ORIGIN + "/api/v1/auth/login",
        json={"email": state["email"], "password": state["password"]},
        timeout=10,
    )
    response.raise_for_status()
    cookie = response.headers["Set-Cookie"].lower()
    assert all(
        flag in cookie
        for flag in (
            "__host-flowforge_session=",
            "secure",
            "httponly",
            "samesite=lax",
            "path=/",
        )
    )
    token = session.cookies["__Host-flowforge_session"]
    target = ORIGIN + f"/api/v1/workspaces/{state['workspace']}/workflows"
    for headers in (
        {"X-FlowForge-Request": None},
        {"Origin": "https://untrusted.example.com"},
    ):
        rejected = session.post(
            target, json={"name": "Blocked CSRF"}, headers=headers, timeout=10
        )
        assert (
            rejected.status_code == 403
            and rejected.json()["error"]["code"] == "request_blocked"
        )
    services = ("api-1", "web-1", "scheduler-1", "worker-1", "worker-2")
    for service in services:
        logs = subprocess.run(
            ["docker", "logs", "--since", "10m", f"ffprodverify-{service}"],
            capture_output=True,
            check=True,
        )
        combined = logs.stdout + logs.stderr
        assert (
            token.encode() not in combined
            and state["password"].encode() not in combined
        )
    print(
        "Live HTTPS: Secure, HttpOnly, SameSite=Lax, __Host cookie verified; CSRF marker and wrong origin rejected; no tested session token or password in five service logs."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=["seed", "verify", "verify-wrong-key", "security"]
    )
    args = parser.parse_args()
    with requests.Session() as session:
        session.trust_env = False
        session.verify = str(CA)
        session.headers.update({"X-FlowForge-Request": "1", "Origin": ORIGIN})
        registration = call(session, "GET", "/auth/registration", 200)
        if registration != {"enabled": True}:
            raise RuntimeError(
                "Use the open-registration, isolated production verification stack."
            )
        if args.mode == "seed":
            seed(session)
        elif args.mode == "security":
            verify_security(session)
        else:
            verify(session, args.mode == "verify-wrong-key")
