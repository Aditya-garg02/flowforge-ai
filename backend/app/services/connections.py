import asyncio
from urllib.parse import quote

from pydantic import ValidationError

from app.engine.contracts import Problem
from app.engine.http import GuardedHttp, checked_url
from app.engine.library.connections import DatabaseCredential, probe_database
from app.engine.library.integrations import (
    VAULT_CONNECTION,
    GoogleConnection,
    HttpConnection,
    bearer,
    google_token,
    json_request,
    route,
)


def binding(data, settings):
    try:
        entry = VAULT_CONNECTION.validate_python(data)
    except ValidationError as exc:
        raise Problem(
            "invalid_connection", "Check the selected integration's configuration fields."
        ) from exc
    if isinstance(entry, DatabaseCredential):
        if f"{entry.host.lower()}:{entry.port}" not in settings.integration_db_hosts:
            raise Problem(
                "database_destination_blocked",
                "The database host and port require an operator allowlist entry.",
            )
        return entry
    if isinstance(entry, HttpConnection):
        if (
            checked_url(entry.base_url).raw_host
            not in GuardedHttp(settings.engine_http_hosts).hosts
        ):
            raise Problem(
                "http_destination_blocked",
                "The service hostname requires an operator allowlist entry.",
            )
        route(entry.check_path)
        if entry.kind in {"modelforge", "commerceiq", "openai"} and not entry.token:
            raise Problem("connection_token_required", "This integration requires a token.")
        if entry.kind == "modelforge" and not entry.deployment_id:
            raise Problem("deployment_required", "Configure a ModelForge deployment ID.")
        if entry.kind in {"openai", "ollama"} and (
            not entry.models or any(not item.strip() or len(item) > 100 for item in entry.models)
        ):
            raise Problem(
                "connection_models_required", "Include at least one supported model name."
            )
    if (
        isinstance(entry, GoogleConnection)
        and entry.kind == "google_sheets"
        and not entry.spreadsheet_id
    ):
        raise Problem("spreadsheet_required", "Provide a spreadsheet ID for connection testing.")
    if entry.kind in {"slack", "discord"}:
        url = checked_url(entry.url.get_secret_value())
        host, prefix = (
            ("discord.com", "/api/webhooks/")
            if entry.kind == "discord"
            else ("hooks.slack.com", "/services/")
        )
        if url.raw_host != host or not url.path.startswith(prefix) or url.query_string:
            raise Problem(
                "invalid_webhook_target", "Use an incoming webhook URL from the supported provider."
            )
    return entry


async def test_connection(entry, http):
    kind = entry.kind
    if isinstance(entry, DatabaseCredential):
        await asyncio.to_thread(probe_database, entry)
        return "verified"
    if kind == "github":
        await json_request(
            http,
            "https://api.github.com/user",
            headers={
                **bearer(entry.token),
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
    elif kind in {"gmail", "google_sheets"}:
        access = await google_token(http, entry)
        url = (
            "https://gmail.googleapis.com/gmail/v1/users/me/profile"
            if kind == "gmail"
            else (
                f"https://sheets.googleapis.com/v4/spreadsheets/{quote(entry.spreadsheet_id, safe='')}?fields=spreadsheetId"
            )
        )
        await json_request(http, url, headers={"Authorization": f"Bearer {access}"})
    elif kind == "slack_bot":
        result = await json_request(
            http, "https://slack.com/api/auth.test", "POST", {}, headers=bearer(entry.token)
        )
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise Problem("integration_auth", "Slack did not accept the app's token.")
    elif kind in {"slack", "github_signing"}:
        # Neither provider offers a passive authentication check for this kind of secret.
        return "configuration_valid"
    elif kind == "discord":
        await json_request(http, entry.url.get_secret_value())
    else:
        path = {
            "openai": "/models",
            "ollama": "/api/tags",
            "pdf_studio": "/api/health",
            "modelforge": f"/api/inference/{entry.deployment_id}/health",
            "commerceiq": "/api/datasets",
            "rest": entry.check_path,
        }[kind]
        headers = (
            {"X-API-Key": entry.token.get_secret_value()}
            if kind == "modelforge"
            else {"Cookie": f"commerceiq_session={entry.token.get_secret_value()}"}
            if kind == "commerceiq"
            else bearer(entry.token)
        )
        await http.request(entry.base_url + route(path), "GET", "text", None, headers=headers)
    return "verified"
