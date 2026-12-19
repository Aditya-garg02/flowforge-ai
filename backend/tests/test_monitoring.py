from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import POSTGRES, REDIS
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect
from test_api import API, MUTATE, register
from test_execution_api import enqueue, prepare, publish

from app.models import Execution, TriggerReceipt, WorkflowTrigger
from app.repositories.distributed import clock
from app.services.scheduling import ScheduleOptions
from app.services.triggers import tick

DELAY = {"nodes": [{"id": "wait", "type": "delay", "config": {"seconds": 1}}]}


def test_stream_orders_updates_resyncs_and_checks_workspace(client, settings):
    workspace, _, workflow = prepare(client)
    publish(client, workflow, DELAY)
    run = enqueue(client, workflow, inputs={})
    path = f"{API}/workspaces/{workspace}/executions/{run['id']}"
    endpoint = f"wss://testserver{path}/stream"
    headers = {"origin": settings.trusted_origins[0]}
    with client.websocket_connect(endpoint, headers=headers) as stream:
        frame = stream.receive_json()
        assert frame["sequence"] == 1 and frame["run"]["status"] == "pending"
        assert client.post(f"{path}/cancel", headers=MUTATE).status_code == 200
        updated = stream.receive_json()
        assert updated["sequence"] > frame["sequence"]
        assert updated["run"]["status"] == "cancelled"
        assert updated["logs"][-1]["event"] == "task.cancelled"
    assert client.get(f"{path}/monitor").json()["run"]["status"] == "cancelled"
    with client.websocket_connect(endpoint, headers=headers) as reconnected:
        assert reconnected.receive_json()["run"]["status"] == "cancelled"
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(endpoint, headers={"origin": "https://foreign.example"}),
    ):
        pass
    register(client, "unrelated@example.com")
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(endpoint, headers=headers):
        pass
    assert client.get(f"{path}/monitor").status_code == 404


def test_analytics_uses_actual_durations_and_scoped_runs(client):
    workspace, _, workflow = prepare(client)
    publish(client, workflow, DELAY)
    runs = [enqueue(client, workflow, inputs={}) for _ in range(3)]
    with client.app.state.sessions.begin() as db:
        now = clock(db)
        for item, seconds, status in zip(
            runs, [2, 6, 10], ["succeeded", "succeeded", "failed"], strict=True
        ):
            row = db.get(Execution, UUID(item["id"]))
            row.started_at, row.finished_at, row.status = (
                now - timedelta(seconds=seconds),
                now,
                status,
            )
    response = client.get(f"{API}/workspaces/{workspace}/analytics?days=7")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total_workflows"] == data["active_workflows"] == data["failed_executions"] == 1
    assert data["success_rate"] == pytest.approx(2 / 3)
    assert data["duration"]["average"] == data["duration"]["p50"] == 6
    assert data["duration"]["p95"] == pytest.approx(9.6)
    assert sum(day["started"] for day in data["trend"]) == 3
    another = register(client, "analytics@example.com").json()["workspaces"][0]["id"]
    blank = client.get(f"{API}/workspaces/{another}/analytics").json()
    assert blank["failed_executions"] == 0 and blank["success_rate"] is None


def test_cron_calendar_zone_and_window(client):
    _, _, workflow = prepare(client)
    cron = ScheduleOptions(
        cron="0 9 * * MON", timezone="Asia/Kolkata", start_date="2027-01-01", end_date="2027-01-10"
    )
    result = cron.preview(datetime(2026, 12, 25, tzinfo=UTC))
    assert result == [datetime(2027, 1, 4, 3, 30, tzinfo=UTC)]
    response = client.post(
        f"{workflow}/triggers/preview",
        headers=MUTATE,
        json={"cron": "0 9 1 * *", "timezone": "America/New_York"},
    )
    assert response.status_code == 200 and len(response.json()["next"]) == 5, response.text
    assert (
        client.post(
            f"{workflow}/triggers/preview", headers=MUTATE, json={"cron": "0 0 * * * *"}
        ).status_code
        == 422
    )


@pytest.mark.skipif(not POSTGRES, reason="Concurrent scheduler row locking requires PostgreSQL")
def test_concurrent_schedulers_and_overlap_policy(client):
    _, _, workflow = prepare(client)
    publish(client, workflow, {"nodes": [{"id": "timer", "type": "schedule_trigger"}]})
    response = client.post(
        f"{workflow}/triggers",
        headers=MUTATE,
        json={
            "version": 1,
            "node_id": "timer",
            "schedule": {"cron": "* * * * *", "overlap": "skip"},
        },
    )
    assert response.status_code == 201, response.text
    trigger = UUID(response.json()["id"])
    sessions = client.app.state.sessions
    with sessions.begin() as db:
        first = clock(db) - timedelta(seconds=5)
        db.get(WorkflowTrigger, trigger).next_fire_at = first
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: tick(sessions), range(4)))
    with sessions.begin() as db:
        history = db.scalars(
            select(TriggerReceipt).where(TriggerReceipt.trigger_id == trigger)
        ).all()
        assert len(history) == 1 and history[0].outcome == "queued"
        db.get(WorkflowTrigger, trigger).next_fire_at = first - timedelta(minutes=1)
    tick(sessions)
    history_path = f"{workflow}/triggers/{trigger}"
    assert [row["outcome"] for row in client.get(history_path + "/history").json()] == [
        "overlap",
        "queued",
    ]
    assert client.delete(history_path, headers=MUTATE).status_code == 204
    assert client.patch(history_path, headers=MUTATE, json={"enabled": True}).json()["next_fire_at"]


@pytest.mark.skipif(not REDIS, reason="Public webhook rate limiting requires Redis")
def test_webhook_mapping_method_and_duplicate_receipts(client):
    _, _, workflow = prepare(client)
    publish(
        client,
        workflow,
        {
            "nodes": [{"id": "source", "type": "webhook_trigger"}],
            "input_schema": {"invoice": {"type": "number"}, "region": {"type": "string"}},
        },
    )
    response = client.post(
        f"{workflow}/triggers",
        headers=MUTATE,
        json={
            "version": 1,
            "node_id": "source",
            "webhook": {
                "method": "PUT",
                "input_mapping": {"invoice": "/body/amount", "region": "/query/region/0"},
                "id_field": "execution",
                "status_field": "phase",
                "rate_limit": 4,
            },
        },
    )
    assert response.status_code == 201, response.text
    target = response.json()
    path = f"{API}/webhooks/{target['id']}?region=EU"
    headers = {"Authorization": f"Bearer {target['token']}", "Idempotency-Key": uuid4().hex}
    assert client.put(path, json={"amount": 42}).status_code == 404
    assert client.post(path, headers=headers, json={"amount": 42}).status_code == 405
    result = client.put(path, headers=headers, json={"amount": 42})
    assert result.status_code == 202, result.text
    assert client.put(path, headers=headers, json={"amount": 42}).json() == result.json()
    assert client.put(path, headers=headers, json={"amount": 50}).status_code == 409
    assert client.put(path, headers=headers, json={"amount": "invalid"}).status_code == 409
    assert client.put(path, headers=headers, json={"amount": 42}).status_code == 429
    history = client.get(f"{workflow}/triggers/{target['id']}/history").json()
    assert [item["outcome"] for item in history] == ["duplicate", "queued"]
    assert len({item["execution_id"] for item in history}) == 1
