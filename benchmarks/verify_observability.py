"""Verify one local execution reaches Prometheus and Jaeger."""

import argparse
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx2
from cluster import check


def eventually(read, label):
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        if read():
            return
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for {label}.")


def has_linked_trace(records: str, request_id: str, execution_id: str) -> bool:
    # Jaeger v3 streams OTLP trace data as newline-delimited JSON envelopes.
    matches = {}
    for line in records.splitlines():
        if not line.strip():
            continue
        frame = json.loads(line)
        if "error" in frame:
            raise RuntimeError("Jaeger returned a trace query error.")
        for resource in frame.get("result", {}).get("resourceSpans", []):
            for scope in resource.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    tags = {
                        tag["key"]: tag["value"].get("stringValue")
                        for tag in span.get("attributes", [])
                    }
                    trace_matches = matches.setdefault(span["traceId"], set())
                    if tags.get("flowforge.request.id") == request_id:
                        trace_matches.add("api")
                    if tags.get("flowforge.execution.id") == execution_id and tags.get(
                        "flowforge.task.id"
                    ):
                        trace_matches.add("worker")
    return any(found == {"api", "worker"} for found in matches.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--web-port", type=int, default=3000)
    parser.add_argument("--prometheus-port", type=int, default=9090)
    parser.add_argument("--jaeger-port", type=int, default=16686)
    options = parser.parse_args()

    def origin(port):
        return f"http://127.0.0.1:{port}"

    with httpx2.Client(
        base_url=origin(options.api_port),
        headers={"X-FlowForge-Request": "1"},
        timeout=8,
        trust_env=False,
    ) as api:
        identity = check(
            api.post(
                "/api/v1/auth/register",
                json={
                    "email": f"telemetry-{uuid4().hex}@example.com",
                    "password": secrets.token_urlsafe(32) + "!T3",
                    "display_name": "Telemetry verification",
                },
            ),
            201,
        )
        root = f"/api/v1/workspaces/{identity['workspaces'][0]['id']}"
        workflows = root + "/workflows"
        workflow = check(api.post(workflows, json={"name": "Telemetry smoke"}), 201)
        workflow_path = f"{workflows}/{workflow['id']}"
        check(
            api.post(
                workflow_path + "/versions",
                json={"nodes": [{"id": "entry", "type": "manual_trigger"}]},
            ),
            201,
        )
        start = api.post(workflow_path + "/executions", json={})
        run = check(start, 202)
        request_id = start.headers["X-Request-ID"]
        eventually(
            lambda: check(api.get(f"{root}/executions/{run['id']}"), 200)["status"] == "succeeded",
            "workflow success",
        )
        metrics = api.get("/metrics")
        assert metrics.status_code == 200 and "flowforge_runtime_metrics_up 1.0" in metrics.text
        assert any(
            line.startswith("flowforge_api_requests_total{") and "{workflow_id}" in line
            for line in metrics.text.splitlines()
        )
        assert request_id not in metrics.text and run["id"] not in metrics.text
    with httpx2.Client(timeout=8, trust_env=False) as public:
        assert public.get(origin(options.web_port) + "/metrics").status_code == 404
        prom = origin(options.prometheus_port) + "/api/v1/query"

        def collected():
            data = check(public.get(prom, params={"query": "flowforge_runtime_metrics_up"}), 200)
            return any(row["value"][1] == "1" for row in data["data"]["result"])

        eventually(collected, "Prometheus scrape")
        prometheus_origin = origin(options.prometheus_port)
        assert public.get(prometheus_origin + "/query", follow_redirects=True).status_code == 200
        targets = check(public.get(prometheus_origin + "/api/v1/targets"), 200)
        assert any(
            target["labels"].get("job") == "flowforge" and target["health"] == "up"
            for target in targets["data"]["activeTargets"]
        )
        rules = check(public.get(prometheus_origin + "/api/v1/rules"), 200)
        assert any(group["name"] == "flowforge-runtime" for group in rules["data"]["groups"])
        assert public.get(origin(options.jaeger_port) + "/").status_code == 200

        def linked_trace():
            now = datetime.now(UTC)
            response = public.get(
                origin(options.jaeger_port) + "/api/v3/traces",
                params={
                    "query.service_name": "flowforge-worker",
                    "query.search_depth": 50,
                    "query.start_time_min": (now - timedelta(hours=1)).isoformat(),
                    "query.start_time_max": now.isoformat(),
                },
            )
            # Trace storage may not have received the first worker span yet.
            if response.status_code == 404:
                return False
            response.raise_for_status()
            return has_linked_trace(response.text, request_id, run["id"])

        eventually(linked_trace, "linked API and worker trace")
    print(
        "Verified protected metrics, Prometheus scraping and alert rules, and a linked API-to-worker Jaeger trace."
    )


if __name__ == "__main__":
    main()
