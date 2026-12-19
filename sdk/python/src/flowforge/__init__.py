"""Small standard-library client for the FlowForge v1 API."""

from __future__ import annotations

import json
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


class FlowForgeError(RuntimeError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, base_url: str, workspace_id: str, api_key: str, *, timeout: float = 15):
        address = urlsplit(base_url)
        if (address.scheme != "https" and (address.scheme != "http" or address.hostname not in {
            "localhost", "127.0.0.1", "::1",
        })) or not address.hostname or address.username or address.password or address.query or address.fragment:
            raise ValueError("Use an HTTPS origin or HTTP on loopback.")
        self.base_url = base_url.rstrip("/") + "/api/v1"
        self.workspace = f"/workspaces/{UUID(workspace_id)}"
        self.api_key, self.timeout = api_key, timeout
        self._opener = build_opener(NoRedirect)

    def _request(self, method, path, payload=None, *, token=None, idempotency_key=None):
        headers = {"Authorization": f"Bearer {token or self.api_key}", "Accept": "application/json"}
        if method != "GET":
            headers["X-FlowForge-Request"] = "1"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        body = None if payload is None else json.dumps(payload, allow_nan=False).encode()
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            with self._opener.open(Request(self.base_url + path, body, headers, method=method), timeout=self.timeout) as reply:
                return None if reply.status == 204 else json.load(reply)
        except HTTPError as exc:
            try:
                error = json.load(exc).get("error", {})
            except (ValueError, AttributeError):
                error = {}
            raise FlowForgeError(exc.code, error.get("code", "http_error"),
                                 error.get("message", f"FlowForge returned HTTP {exc.code}.")) from exc

    def _workflow(self, workflow_id):
        return f"{self.workspace}/workflows/{UUID(workflow_id)}"

    def _execution(self, run_id):
        return f"{self.workspace}/executions/{UUID(run_id)}"

    def workflows(self, *, search="", offset=0, limit=20):
        query = urlencode({"q": search, "offset": offset, "limit": limit})
        return self._request("GET", f"{self.workspace}/workflows?{query}")

    def create_workflow(self, name, description=""):
        return self._request("POST", f"{self.workspace}/workflows", {"name": name, "description": description})

    def draft(self, workflow_id):
        return self._request("GET", self._workflow(workflow_id) + "/draft")

    def save_draft(self, workflow_id, graph, revision):
        return self._request("PATCH", self._workflow(workflow_id) + "/draft", {"graph": graph, "revision": revision})

    def publish(self, workflow_id, definition):
        return self._request("POST", self._workflow(workflow_id) + "/versions", definition)

    def start(self, workflow_id, *, inputs=None, version=None, idempotency_key=None):
        return self._request("POST", self._workflow(workflow_id) + "/executions",
                             {"version": version, "inputs": inputs or {}}, idempotency_key=idempotency_key)

    def execution(self, run_id):
        return self._request("GET", self._execution(run_id))

    def task(self, run_id, node_id):
        if node_id in {"", ".", ".."}:
            raise ValueError("Use a node identifier.")
        return self._request("GET", self._execution(run_id) + f"/tasks/{quote(node_id, safe='')}")

    def control(self, run_id, action):
        if action not in {"pause", "resume", "retry", "cancel"}:
            raise ValueError("Choose a supported execution action.")
        return self._request("POST", self._execution(run_id) + f"/{action}")

    def webhook(self, trigger_id, webhook_token, *, inputs=None, method="POST", idempotency_key=None):
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"} or not webhook_token:
            raise ValueError("Supply a supported HTTP method and webhook bearer token.")
        return self._request(method, f"/webhooks/{UUID(trigger_id)}", inputs,
                             token=webhook_token, idempotency_key=idempotency_key)
