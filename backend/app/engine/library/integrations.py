from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import quote, urlencode

from pydantic import Field, SecretStr, StringConstraints, TypeAdapter, field_validator

from app.core.redaction import clean
from app.engine.contracts import Contract, Problem
from app.engine.http import checked_url
from app.engine.library.connections import CredentialRef, DatabaseCredential, WebhookCredential
from app.engine.library.files import file_ref
from app.engine.registry import (
    HttpOutput,
    NodeKind,
    NoValues,
    ObjectOutput,
    OneValue,
    OptionalValue,
)

Token = Annotated[SecretStr, Field(min_length=1, max_length=4096)]
Segment = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,99}$")]


class TokenConnection(Contract):
    kind: Literal["github", "slack_bot", "github_signing"]
    token: Token

    @field_validator("token")
    @classmethod
    def safe_token(cls, token):
        if any(ord(char) < 33 or ord(char) > 126 for char in token.get_secret_value()):
            raise ValueError("Use a token without whitespace or control characters")
        return token


class GoogleConnection(Contract):
    kind: Literal["gmail", "google_sheets"]
    client_id: str = Field(min_length=1, max_length=250)
    client_secret: Token
    refresh_token: Token
    spreadsheet_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{10,150}$")


class HttpConnection(Contract):
    kind: Literal["rest", "openai", "ollama", "pdf_studio", "modelforge", "commerceiq"]
    base_url: str = Field(max_length=350)
    token: Token | None = None
    check_path: str = Field(default="/", max_length=250)
    deployment_id: Segment | None = None
    models: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("token")
    @classmethod
    def token_header(cls, value):
        if value and any(
            ord(char) < 33 or ord(char) > 126 or char == ";" for char in value.get_secret_value()
        ):
            raise ValueError("Use a token without whitespace or header separators")
        return value

    @field_validator("base_url")
    @classmethod
    def base(cls, value):
        try:
            url = checked_url(value)
            if url.query_string:
                raise ValueError("A base URL must not include a query string")
            route(url.path)
        except Problem as exc:
            raise ValueError(exc.message) from exc
        return str(url).rstrip("/")


ExternalConnection = TokenConnection | GoogleConnection | HttpConnection
VaultConnection = Annotated[
    DatabaseCredential | WebhookCredential | ExternalConnection, Field(discriminator="kind")
]
VAULT_CONNECTION = TypeAdapter(VaultConnection)
EXTERNAL_CONNECTION = TypeAdapter(ExternalConnection)


@dataclass(frozen=True)
class Integration:
    label: str
    setup: str
    kind: str
    nodes: tuple[str, ...]
    optional_project: bool = False


CATALOG = (
    Integration(
        "GitHub",
        "Use a fine-grained token restricted to selected repositories with Metadata read access.",
        "github",
        ("github_repository",),
    ),
    Integration(
        "GitHub webhook signing",
        "Use the same webhook secret in GitHub and FlowForge. Select its alias on the deployed webhook.",
        "github_signing",
        (),
    ),
    Integration(
        "Gmail",
        "Use an OAuth refresh token granted gmail.readonly. Supply the OAuth client ID and secret.",
        "gmail",
        ("gmail_messages",),
    ),
    Integration(
        "Slack incoming webhook",
        "Create an incoming webhook for the intended Slack channel.",
        "slack",
        ("slack_webhook",),
    ),
    Integration(
        "Slack bot",
        "Install a Slack app in the target workspace. Grant chat:write and invite it to the channel.",
        "slack_bot",
        ("slack_message",),
    ),
    Integration(
        "Discord",
        "Create an incoming Discord webhook for the intended channel.",
        "discord",
        ("discord_webhook",),
    ),
    Integration(
        "Google Sheets",
        "Grant spreadsheets.readonly with OAuth and provide a spreadsheet ID for connection testing.",
        "google_sheets",
        ("google_sheet_values",),
    ),
    Integration(
        "PostgreSQL",
        "Use a dedicated read-only role and list the tables it may select. Ask the operator to allow the host and port.",
        "postgres",
        ("postgres_query",),
    ),
    Integration(
        "MySQL",
        "Use a dedicated read-only account and list the tables it may select. Ask the operator to allow the host and port.",
        "mysql",
        ("mysql_query",),
    ),
    Integration(
        "REST API",
        "Provide an allowlisted HTTPS base URL, a read-only test path, and an optional bearer token.",
        "rest",
        ("rest_request",),
    ),
    Integration(
        "OpenAI-compatible",
        "Provide an HTTPS API base URL ending in /v1, a bearer token, and enabled model names.",
        "openai",
        ("ai_summarize", "ai_classify", "ai_extract"),
    ),
    Integration(
        "Ollama",
        "Use an allowlisted HTTPS gateway and installed model names. Use deployment settings for private or local HTTP Ollama.",
        "ollama",
        ("ai_summarize", "ai_interpret"),
    ),
    Integration(
        "PDF Studio",
        "Set an exposed PDF Studio base URL. The adapter uses the local source contract for POST /api/extract-text.",
        "pdf_studio",
        ("pdf_studio_extract",),
        True,
    ),
    Integration(
        "ModelForge AI",
        "Supply the base URL, deployment ID, and that workspace's inference API key.",
        "modelforge",
        ("modelforge_predict",),
        True,
    ),
    Integration(
        "CommerceIQ Global",
        "Supply the base URL and a dedicated, short-lived authorized CommerceIQ session value.",
        "commerceiq",
        ("commerceiq_dashboard",),
        True,
    ),
)


def route(value):
    if (
        not value.startswith("/")
        or any(part in {".", ".."} for part in value.split("/"))
        or any(char in value for char in ("%", "\\", "?", "#"))
        or "//" in value
        or any(ord(char) < 33 or ord(char) > 126 for char in value)
    ):
        raise Problem(
            "integration_path", "Use a simple absolute path within the configured service."
        )
    return value


def bearer(token):
    return {"Authorization": f"Bearer {token.get_secret_value()}"} if token else {}


async def json_request(http, url, method="GET", body=None, *, headers=None, form=None, file=None):
    reply = await http.request(url, method, "json", body, headers=headers, form=form, file=file)
    return reply["value"]


async def google_token(http, entry):
    result = await json_request(
        http,
        "https://oauth2.googleapis.com/token",
        "POST",
        form={
            "grant_type": "refresh_token",
            "client_id": entry.client_id,
            "client_secret": entry.client_secret.get_secret_value(),
            "refresh_token": entry.refresh_token.get_secret_value(),
        },
    )
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("access_token"), str)
        or not result["access_token"]
    ):
        raise Problem("integration_oauth", "Google did not return an access token.")
    return result["access_token"]


def start(context, alias, kind):
    return context.workspace_resources().credential(alias, kind)


def filtered(result, fields):
    if not isinstance(result, dict):
        raise Problem(
            "integration_response", "The service did not return the expected JSON object."
        )
    return {key: result[key] for key in fields if key in result}


class ConnectionRef(Contract):
    credential: CredentialRef


class RepoConfig(ConnectionRef):
    owner: Segment
    repository: Segment


class GmailConfig(ConnectionRef):
    query: str = Field(default="", max_length=250)
    maximum: int = Field(default=15, ge=1, le=40)


class SheetConfig(ConnectionRef):
    spreadsheet_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{10,150}$")
    range: str = Field(min_length=1, max_length=120, pattern=r"^[^/\\\r\n]+$")


class SlackConfig(ConnectionRef):
    channel: str = Field(pattern=r"^[A-Z][A-Z0-9]{6,25}$")
    message: str = Field(min_length=1, max_length=1600)


class RestConfig(ConnectionRef):
    path: str = Field(max_length=250)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    response_format: Literal["json", "text"] = "json"

    @field_validator("path")
    @classmethod
    def path_only(cls, value):
        try:
            return route(value)
        except Problem as exc:
            raise ValueError(exc.message) from exc


class DashboardConfig(ConnectionRef):
    dataset: Segment | None = None


async def repository(config, _inputs, context):
    entry = start(context, config.credential, "github")
    value = await json_request(
        context.http,
        f"https://api.github.com/repos/{config.owner}/{config.repository}",
        headers={
            **bearer(entry.token),
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    return ObjectOutput(
        value=filtered(
            value,
            (
                "id",
                "name",
                "full_name",
                "description",
                "default_branch",
                "private",
                "open_issues_count",
                "html_url",
                "updated_at",
            ),
        )
    )


async def gmail(config, _inputs, context):
    entry = start(context, config.credential, "gmail")
    access = await google_token(context.http, entry)
    query = urlencode({"maxResults": config.maximum, "q": config.query})
    value = await json_request(
        context.http,
        f"https://gmail.googleapis.com/gmail/v1/users/me/messages?{query}",
        headers={"Authorization": f"Bearer {access}"},
    )
    return ObjectOutput(value=filtered(value, ("messages", "resultSizeEstimate", "nextPageToken")))


async def sheets(config, _inputs, context):
    entry = start(context, config.credential, "google_sheets")
    access = await google_token(context.http, entry)
    value = await json_request(
        context.http,
        f"https://sheets.googleapis.com/v4/spreadsheets/{config.spreadsheet_id}/values/{quote(config.range, safe='')}",
        headers={"Authorization": f"Bearer {access}"},
    )
    return ObjectOutput(value=filtered(value, ("range", "majorDimension", "values")))


async def slack_message(config, inputs, context):
    entry = start(context, config.credential, "slack_bot")
    message = inputs.values[0] if inputs.values else config.message
    if not isinstance(message, str) or not 1 <= len(message) <= 1600:
        raise Problem("integration_input", "Supply a message between 1 and 1,600 characters.")
    value = await json_request(
        context.http,
        "https://slack.com/api/chat.postMessage",
        "POST",
        {"channel": config.channel, "text": message, "mrkdwn": False, "unfurl_links": False},
        headers=bearer(entry.token),
    )
    if not isinstance(value, dict) or value.get("ok") is not True:
        raise Problem(
            "integration_rejected",
            "Slack rejected the message. Check channel membership and permissions.",
        )
    return ObjectOutput(value=filtered(value, ("ok", "channel", "ts")))


async def rest(config, inputs, context):
    entry = start(context, config.credential, "rest")
    secret = entry.token.get_secret_value() if entry.token else ""
    response = await context.http.request(
        entry.base_url + route(config.path),
        config.method,
        config.response_format,
        inputs.values[0] if inputs.values else None,
        headers=bearer(entry.token),
    )
    return HttpOutput.model_validate(clean(response, (secret,)))


async def pdf_extract(config, inputs, context):
    entry = start(context, config.credential, "pdf_studio")
    info, raw = await context.workspace_resources().read(file_ref(inputs.values[0]))
    if not raw.startswith(b"%PDF-"):
        raise Problem("integration_input", "Select a PDF inside workspace files.")
    value = await json_request(
        context.http,
        entry.base_url + "/api/extract-text",
        "POST",
        headers=bearer(entry.token),
        file=(info["name"], raw, "application/pdf"),
    )
    return ObjectOutput(value=filtered(value, ("total", "pages", "text", "has_text")))


async def predict(config, inputs, context):
    entry = start(context, config.credential, "modelforge")
    if not entry.deployment_id or not isinstance(inputs.values[0], dict):
        raise Problem(
            "integration_input", "Configure a model deployment and supply a JSON feature object."
        )
    token = entry.token.get_secret_value()
    value = await json_request(
        context.http,
        f"{entry.base_url}/api/inference/{entry.deployment_id}/predict",
        "POST",
        {"features": inputs.values[0], "explain": False},
        headers={"X-API-Key": token},
    )
    return ObjectOutput(
        value=clean(filtered(value, value.keys() if isinstance(value, dict) else ()), (token,))
    )


async def commerce(config, _inputs, context):
    entry = start(context, config.credential, "commerceiq")
    token = entry.token.get_secret_value()
    suffix = "?" + urlencode({"dataset": config.dataset}) if config.dataset else ""
    value = await json_request(
        context.http,
        entry.base_url + "/api/dashboard" + suffix,
        headers={"Cookie": f"commerceiq_session={token}"},
    )
    return ObjectOutput(
        value=clean(filtered(value, value.keys() if isinstance(value, dict) else ()), (token,))
    )


def connected_node(config, inputs, output, handler, label, safe):
    return NodeKind(
        config,
        inputs,
        output,
        handler,
        label=label,
        category="Integrations",
        queue="http",
        replay_safe=safe,
        testable=False,
        description="Uses a credential alias from the workspace Integration Centre.",
    )


INTEGRATION_NODES = {
    "github_repository": connected_node(
        RepoConfig, NoValues, ObjectOutput, repository, "GitHub Repository", lambda _: True
    ),
    "gmail_messages": connected_node(
        GmailConfig, NoValues, ObjectOutput, gmail, "Gmail Message Search", lambda _: True
    ),
    "google_sheet_values": connected_node(
        SheetConfig, NoValues, ObjectOutput, sheets, "Google Sheets Read", lambda _: True
    ),
    "slack_message": connected_node(
        SlackConfig,
        OptionalValue,
        ObjectOutput,
        slack_message,
        "Slack Bot Message",
        lambda _: False,
    ),
    "rest_request": connected_node(
        RestConfig,
        OptionalValue,
        HttpOutput,
        rest,
        "Connected REST Request",
        lambda config: config.method == "GET",
    ),
    "pdf_studio_extract": connected_node(
        ConnectionRef, OneValue, ObjectOutput, pdf_extract, "PDF Studio Extract", lambda _: False
    ),
    "modelforge_predict": connected_node(
        ConnectionRef, OneValue, ObjectOutput, predict, "ModelForge Prediction", lambda _: False
    ),
    "commerceiq_dashboard": connected_node(
        DashboardConfig, NoValues, ObjectOutput, commerce, "CommerceIQ Dashboard", lambda _: True
    ),
}
