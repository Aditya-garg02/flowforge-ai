import asyncio
import ipaddress
import json
import smtplib
import socket
import sqlite3
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Annotated, Literal

import psycopg
import pymysql
from pydantic import EmailStr, Field, SecretStr, StringConstraints, TypeAdapter, field_validator

from app.engine.contracts import DATA_LIMIT, Contract, Identifier, Problem, validate_json
from app.engine.http import checked_url, is_public
from app.engine.library.files import file_ref
from app.engine.registry import (
    ArrayOutput,
    HttpOutput,
    NodeContext,
    NodeKind,
    NoValues,
    ObjectOutput,
    OneValue,
    OptionalValue,
)

SqlName = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")]
CredentialRef = Annotated[Identifier, Field(json_schema_extra={"format": "credential-reference"})]
QueryScalar = str | int | float | bool


class DatabaseCredential(Contract):
    kind: Literal["postgres", "mysql"]
    host: str
    port: int = Field(ge=1, le=65535)
    database: str
    username: str
    password: SecretStr
    schema_name: SqlName = "public"
    tables: list[SqlName] = Field(min_length=1, max_length=100)
    tls: bool = True


class SmtpCredential(Contract):
    kind: Literal["smtp"]
    host: str
    username: str
    password: SecretStr
    sender: EmailStr
    recipients: list[EmailStr] = Field(min_length=1, max_length=100)


class WebhookCredential(Contract):
    kind: Literal["discord", "slack"]
    url: SecretStr


Credential = Annotated[
    DatabaseCredential | SmtpCredential | WebhookCredential, Field(discriminator="kind")
]
CREDENTIAL = TypeAdapter(Credential)


class QueryFilter(Contract):
    field: SqlName
    operator: Literal["eq", "gt", "gte", "lt", "lte", "ne"] = "eq"
    value: QueryScalar


class QueryConfig(Contract):
    table: SqlName
    columns: list[SqlName] = Field(min_length=1, max_length=24)
    filters: list[QueryFilter] = Field(default_factory=list, max_length=12)
    sort_by: SqlName | None = None
    limit: int = Field(default=50, ge=1, le=200)


class RemoteQueryConfig(QueryConfig):
    credential: CredentialRef


@dataclass(frozen=True)
class Query:
    statement: str
    parameters: list[QueryScalar]


def make_query(config: QueryConfig, flavor: str, schema: str | None = None) -> Query:
    quote = "`" if flavor == "mysql" else '"'
    placeholder = "?" if flavor == "sqlite" else "%s"
    ops = {"eq": "=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "ne": "<>"}

    def identifier(value: str) -> str:
        # Pydantic restricts each identifier before interpolation. Values go through the driver.
        return f"{quote}{value}{quote}"

    table = identifier(config.table)
    if schema:
        table = f"{identifier(schema)}.{table}"
    prefix = "SELECT /*+ MAX_EXECUTION_TIME(5000) */ " if flavor == "mysql" else "SELECT "
    sql = f"{prefix}{', '.join(map(identifier, config.columns))} FROM {table}"
    if config.filters:
        sql += " WHERE " + " AND ".join(
            f"{identifier(item.field)} {ops[item.operator]} {placeholder}"
            for item in config.filters
        )
    if config.sort_by:
        sql += f" ORDER BY {identifier(config.sort_by)}"
    sql += f" LIMIT {placeholder}"
    return Query(sql, [*(item.value for item in config.filters), config.limit])


def remote_rows(config: RemoteQueryConfig, credential: DatabaseCredential):
    if config.table not in credential.tables:
        raise Problem("table_blocked", "The credential does not allow the selected table.")
    config_values = dict(
        host=credential.host,
        port=credential.port,
        user=credential.username,
        password=credential.password.get_secret_value(),
        connect_timeout=5,
    )
    try:
        if credential.kind == "postgres":
            query = make_query(config, "postgres", credential.schema_name)
            with (
                psycopg.connect(
                    **config_values,
                    dbname=credential.database,
                    sslmode="verify-full" if credential.tls else "disable",
                    sslrootcert="system" if credential.tls else None,
                    options="-c statement_timeout=5000 -c lock_timeout=2000 -c default_transaction_read_only=on",
                ) as connection,
                connection.cursor(name="flowforge_query") as cursor,
            ):
                cursor.execute(query.statement, query.parameters)
                return bounded_rows(config.columns, cursor)
        else:
            query = make_query(config, "mysql")
            with (
                pymysql.connect(
                    **config_values,
                    database=credential.database,
                    read_timeout=5,
                    write_timeout=5,
                    ssl=ssl.create_default_context() if credential.tls else None,
                ) as connection,
                connection.cursor(pymysql.cursors.SSCursor) as cursor,
            ):
                cursor.execute("SET SESSION TRANSACTION READ ONLY")
                cursor.execute(query.statement, query.parameters)
                return bounded_rows(config.columns, cursor)
    except (psycopg.Error, pymysql.MySQLError, OSError, ValueError) as exc:
        raise Problem(
            "query_failed", "The read-only database query could not be completed."
        ) from exc


def bounded_rows(columns, rows):
    budget = DATA_LIMIT
    output = []
    for row in rows:
        record = json.dumps(
            dict(zip(columns, row, strict=True)), default=str, allow_nan=False, ensure_ascii=False
        )
        budget -= len(record.encode()) + 1
        if budget < 0:
            raise Problem("payload_limit", "The query exceeded the result size limit.")
        output.append(json.loads(record))
    validate_json(output)
    return output


def probe_database(binding):
    options = dict(
        host=binding.host,
        port=binding.port,
        user=binding.username,
        password=binding.password.get_secret_value(),
        connect_timeout=5,
    )
    try:
        if binding.kind == "postgres":
            connection = psycopg.connect(
                **options,
                dbname=binding.database,
                options="-c statement_timeout=5000 -c default_transaction_read_only=on",
                sslmode="verify-full" if binding.tls else "disable",
                sslrootcert="system" if binding.tls else None,
            )
        else:
            connection = pymysql.connect(
                **options,
                database=binding.database,
                read_timeout=5,
                write_timeout=5,
                ssl=ssl.create_default_context() if binding.tls else None,
            )
        with connection, connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except (psycopg.Error, pymysql.MySQLError, OSError, ValueError) as exc:
        raise Problem("db_connection_failed", "The database connection test failed.") from exc


async def postgres(
    config: RemoteQueryConfig, _inputs: NoValues, context: NodeContext
) -> ArrayOutput:
    binding = context.workspace_resources().credential(config.credential, "postgres")
    return ArrayOutput(value=await asyncio.to_thread(remote_rows, config, binding))


async def mysql(config: RemoteQueryConfig, _inputs: NoValues, context: NodeContext) -> ArrayOutput:
    binding = context.workspace_resources().credential(config.credential, "mysql")
    return ArrayOutput(value=await asyncio.to_thread(remote_rows, config, binding))


def sqlite_rows(config: QueryConfig, content: bytes):
    if not content.startswith(b"SQLite format 3\x00"):
        raise Problem("invalid_sqlite", "Upload a valid SQLite database file first.")
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(content)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, DATA_LIMIT)
        deadline = time.monotonic() + 3
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        db.set_authorizer(
            lambda action, table, *_: (
                sqlite3.SQLITE_OK
                if (
                    action == sqlite3.SQLITE_SELECT
                    or (action == sqlite3.SQLITE_READ and table == config.table)
                )
                else sqlite3.SQLITE_DENY
            )
        )
        query = make_query(config, "sqlite")
        return bounded_rows(config.columns, db.execute(query.statement, query.parameters))
    except (sqlite3.Error, ValueError) as exc:
        raise Problem("query_failed", "SQLite could not complete the read-only query.") from exc
    finally:
        db.close()


async def sqlite(config: QueryConfig, inputs: OneValue, context: NodeContext) -> ArrayOutput:
    _, content = await context.workspace_resources().read(file_ref(inputs.values[0]))
    return ArrayOutput(value=await asyncio.to_thread(sqlite_rows, config, content))


class HttpEndpoint(Contract):
    url: str = Field(min_length=1, max_length=2048, description="Allowlisted public HTTPS endpoint")
    response_format: Literal["json", "text"] = "json"

    @field_validator("url")
    @classmethod
    def public_https(cls, value: str) -> str:
        try:
            checked_url(value)
        except Problem as exc:
            raise ValueError(exc.message) from exc
        return value


def http_kind(method: str):
    async def run(config: HttpEndpoint, inputs: OptionalValue, context: NodeContext) -> HttpOutput:
        return HttpOutput.model_validate(
            await context.http.request(
                config.url,
                method,
                config.response_format,
                inputs.values[0] if inputs.values else None,
            )
        )

    return NodeKind(
        HttpEndpoint,
        NoValues if method == "GET" else OptionalValue,
        HttpOutput,
        run,
        queue="http",
        replay_safe=lambda _: method == "GET",
        label=f"HTTP {method}",
        category="HTTP",
        testable=False,
        description=f"Send a guarded HTTPS {method} request to an allowlisted host.",
    )


class WebhookMessage(Contract):
    credential: CredentialRef
    message: str = Field(
        min_length=1, max_length=1800, description="Message body used without an incoming string"
    )


class EmailConfig(WebhookMessage):
    to: EmailStr
    subject: str = Field(min_length=1, max_length=150, pattern=r"^[^\r\n]+$")


def message_text(config: WebhookMessage, inputs: OptionalValue) -> str:
    if not inputs.values:
        return config.message
    value = inputs.values[0]
    if not isinstance(value, str) or not 1 <= len(value) <= 1800:
        raise Problem(
            "invalid_message", "A connected message must contain 1 to 1,800 characters of text."
        )
    return value


def send_smtp(credential: SmtpCredential, config: EmailConfig, message: str) -> None:
    if config.to not in credential.recipients:
        raise Problem("recipient_blocked", "This SMTP credential does not allow the recipient.")
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = credential.sender, config.to, config.subject
    mail.set_content(message)
    tls = ssl.create_default_context()

    class PinnedSmtp(smtplib.SMTP_SSL):
        def _get_socket(self, host, port, timeout):
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            if not addresses or any(not is_public(row[4][0]) for row in addresses):
                raise Problem(
                    "smtp_destination_blocked",
                    "The SMTP host must resolve exclusively to public addresses.",
                )
            address = ipaddress.ip_address(addresses[0][4][0]).compressed
            with socket.create_connection((address, port), timeout=timeout) as plain:
                return tls.wrap_socket(plain, server_hostname=host)

    try:
        with PinnedSmtp(credential.host, 465, context=tls, timeout=6) as client:
            client.login(credential.username, credential.password.get_secret_value())
            client.send_message(mail)
    except (OSError, smtplib.SMTPException) as exc:
        raise Problem("smtp_failed", "The SMTP delivery could not be confirmed.", True) from exc


async def smtp(config: EmailConfig, inputs: OptionalValue, context: NodeContext) -> ObjectOutput:
    binding = context.workspace_resources().credential(config.credential, "smtp")
    await asyncio.to_thread(send_smtp, binding, config, message_text(config, inputs))
    return ObjectOutput(value={"submitted": True})


def webhook_kind(provider: Literal["slack", "discord"], hostname: str, path: str, field: str):
    async def run(
        config: WebhookMessage, inputs: OptionalValue, context: NodeContext
    ) -> HttpOutput:
        binding = context.workspace_resources().credential(config.credential, provider)
        url = checked_url(binding.url.get_secret_value())
        if url.raw_host != hostname or not url.path.startswith(path):
            raise Problem(
                "webhook_destination_blocked",
                "The credential must reference an incoming webhook at the supported provider.",
            )
        payload = {field: message_text(config, inputs)}
        options = (
            {"allowed_mentions": {"parse": []}} if provider == "discord" else {"mrkdwn": False}
        )
        return HttpOutput.model_validate(
            await context.http.request(str(url), "POST", "text", {**payload, **options})
        )

    return NodeKind(
        WebhookMessage,
        OptionalValue,
        HttpOutput,
        run,
        queue="http",
        replay_safe=lambda _: False,
        label=f"{provider.title()} Webhook",
        category="Communication",
        testable=False,
        description="Send a message using a workspace-scoped incoming webhook credential.",
    )


CONNECTION_NODES = {
    **{f"http_{method.lower()}": http_kind(method) for method in ("GET", "POST", "PUT", "DELETE")},
    "postgres_query": NodeKind(
        RemoteQueryConfig,
        NoValues,
        ArrayOutput,
        postgres,
        queue="http",
        label="PostgreSQL Query",
        category="Database",
        testable=False,
        description="Select permitted columns from a registered read-only PostgreSQL table.",
    ),
    "mysql_query": NodeKind(
        RemoteQueryConfig,
        NoValues,
        ArrayOutput,
        mysql,
        queue="http",
        label="MySQL Query",
        category="Database",
        testable=False,
        description="Select rows using a registered read-only MySQL credential.",
    ),
    "sqlite_query": NodeKind(
        QueryConfig,
        OneValue,
        ArrayOutput,
        sqlite,
        label="SQLite Query",
        category="Database",
        testable=False,
        description="Query one table from an uploaded workspace SQLite database, opened read-only in memory.",
    ),
    "smtp_email": NodeKind(
        EmailConfig,
        OptionalValue,
        ObjectOutput,
        smtp,
        queue="http",
        replay_safe=lambda _: False,
        label="SMTP Email",
        category="Communication",
        testable=False,
        description="Send TLS email to an operator-approved recipient.",
    ),
    "discord_webhook": webhook_kind("discord", "discord.com", "/api/webhooks/", "content"),
    "slack_webhook": webhook_kind("slack", "hooks.slack.com", "/services/", "text"),
}
