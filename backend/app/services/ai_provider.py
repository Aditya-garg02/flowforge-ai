import json
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlsplit
from uuid import UUID

from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, TCPConnector
from pydantic import Field, TypeAdapter, field_validator, model_validator
from redis.exceptions import RedisError
from sqlalchemy import select

from app.core.vault import Vault, secret_values
from app.engine.contracts import Contract, Identifier, Problem
from app.engine.http import PublicResolver, checked_url
from app.models import VaultEntry

MAX_REPLY = 256 * 1024


class Model(Contract):
    name: str = Field(min_length=1, max_length=100)
    input_price: float | None = Field(default=None, ge=0, le=1000)
    output_price: float | None = Field(default=None, ge=0, le=1000)
    temperature_supported: bool = True
    token_parameter: Literal["max_completion_tokens", "max_tokens"] = "max_completion_tokens"


class ProviderConfig(Contract):
    id: Identifier
    kind: Literal["openai", "ollama"]
    base_url: str
    models: list[Model] = Field(min_length=1, max_length=30)
    credential: Identifier | None = None
    workspaces: list[str] = Field(default_factory=list, max_length=1000)
    timeout: float = Field(default=25, ge=1, le=90)
    stream: bool = True

    @field_validator("base_url")
    @classmethod
    def trusted_origin(cls, url):
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or len(url) > 250
        ):
            raise ValueError("Configure an explicit credential-free service URL")
        return url.rstrip("/")

    @model_validator(mode="after")
    def protect_credentials(self):
        parsed = urlsplit(self.base_url)
        if (
            (self.kind == "openai" or self.credential)
            and parsed.scheme != "https"
            and parsed.hostname
            not in {
                "localhost",
                "127.0.0.1",
                "::1",
            }
        ):
            raise ValueError("Use HTTPS for credential-bearing AI connections outside loopback")
        return self


@dataclass(frozen=True)
class Result:
    value: str
    input_tokens: int | None
    output_tokens: int | None
    calls: tuple[dict, ...] = ()


class Provider(Protocol):
    async def complete(
        self,
        model: str,
        messages: list[dict],
        *,
        schema: dict | None,
        limit: int,
        temperature: float,
        tools: list[dict] | None = None,
    ) -> Result: ...

    async def health(self) -> set[str]: ...


class Service:
    def __init__(self, config: ProviderConfig, token: str | None, *, public=False):
        self.config = config
        self.token = token
        self.public = public

    def session(self):
        return ClientSession(
            connector=TCPConnector(resolver=PublicResolver(), use_dns_cache=False)
            if self.public
            else None,
            timeout=ClientTimeout(total=self.config.timeout, connect=min(5, self.config.timeout)),
            headers={"Authorization": f"Bearer {self.token}"} if self.token else {},
            trust_env=False,
            cookie_jar=DummyCookieJar(),
        )

    @staticmethod
    def check(status):
        if status == 429:
            raise Problem("provider_rate_limit", "The AI provider rate limit was reached.", True)
        if status in {401, 403}:
            raise Problem(
                "provider_authentication", "The AI provider rejected its configured credential."
            )
        if not 200 <= status < 300:
            raise Problem(
                "provider_error", f"The AI provider returned HTTP {status}.", status >= 500
            )

    async def request(self, endpoint, body=None, *, streamed=False):
        try:
            async with (
                self.session() as session,
                session.request(
                    "POST" if body is not None else "GET",
                    self.config.base_url + endpoint,
                    json=body,
                    allow_redirects=False,
                ) as response,
            ):
                self.check(response.status)
                size = 0
                if not streamed:
                    raw = bytearray()
                    async for part in response.content.iter_chunked(8192):
                        size += len(part)
                        if size > MAX_REPLY:
                            raise Problem(
                                "provider_output_limit",
                                "The provider response exceeded the output limit.",
                            )
                        raw.extend(part)
                    return json.loads(raw)
                events = []
                async for line in response.content:
                    size += len(line)
                    if size > MAX_REPLY:
                        raise Problem(
                            "provider_output_limit",
                            "The provider stream exceeded the output limit.",
                        )
                    payload = line.strip()
                    if self.config.kind == "openai":
                        if not payload.startswith(b"data:"):
                            continue
                        payload = payload[5:].strip()
                    if payload and payload != b"[DONE]":
                        event = json.loads(payload)
                        if not isinstance(event, dict) or "error" in event:
                            raise Problem(
                                "provider_error", "The AI provider interrupted its response."
                            )
                        events.append(event)
                return events
        except TimeoutError as exc:
            raise Problem(
                "provider_timeout", "The AI provider did not respond before its deadline.", True
            ) from exc
        except (ClientError, OSError) as exc:
            raise Problem(
                "provider_unreachable", "The configured AI provider could not be reached.", True
            ) from exc
        except (ValueError, TypeError) as exc:
            raise Problem(
                "provider_response", "The AI provider returned an invalid response."
            ) from exc


def token_count(value):
    return value if type(value) is int and value >= 0 else None


class OpenAIProvider(Service):
    async def health(self):
        result = await self.request("/models")
        return available_models(result, "data", "id")

    async def complete(self, model, messages, *, schema, limit, temperature, tools=None):
        streaming = self.config.stream and not tools
        choice = next(
            (entry for entry in self.config.models if entry.name == model), Model(name=model)
        )
        normalized = [
            {
                key: value
                for key, value in message.items()
                if message["role"] != "tool" or key != "name"
            }
            for message in messages
        ]
        body = {
            "model": model,
            "messages": normalized,
            choice.token_parameter: limit,
            "stream": streaming,
        }
        if choice.temperature_supported:
            body["temperature"] = temperature
        if schema:
            # Compatible servers may implement JSON mode without full schema support.
            normalized.insert(
                0,
                {
                    "role": "system",
                    "content": "Return a JSON object matching this schema: "
                    + json.dumps(schema, ensure_ascii=False, separators=(",", ":")),
                },
            )
            body["response_format"] = {"type": "json_object"}
        if tools:
            body.update(tools=tools, parallel_tool_calls=False)
        if streaming:
            body["stream_options"] = {"include_usage": True}
        data = await self.request("/chat/completions", body, streamed=streaming)
        try:
            if streaming:
                value = "".join(
                    item["choices"][0].get("delta", {}).get("content") or ""
                    for item in data
                    if item.get("choices")
                )
                usage = next((item["usage"] for item in reversed(data) if item.get("usage")), {})
                return Result(
                    value,
                    token_count(usage.get("prompt_tokens")),
                    token_count(usage.get("completion_tokens")),
                )
            message = data["choices"][0]["message"]
            usage = data.get("usage") or {}
            return Result(
                message.get("content") or "",
                token_count(usage.get("prompt_tokens")),
                token_count(usage.get("completion_tokens")),
                tuple(message.get("tool_calls") or ()),
            )
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise Problem(
                "provider_response", "The AI provider returned an invalid completion."
            ) from exc


class OllamaProvider(Service):
    async def health(self):
        result = await self.request("/api/tags")
        return available_models(result, "models", "name")

    async def complete(self, model, messages, *, schema, limit, temperature, tools=None):
        streaming = self.config.stream and not tools
        normalized = []
        for message in messages:
            entry = dict(message)
            if entry.get("tool_calls"):
                entry["tool_calls"] = [
                    {
                        "type": "function",
                        "function": {
                            **call["function"],
                            "arguments": (
                                json.loads(call["function"]["arguments"])
                                if isinstance(call["function"]["arguments"], str)
                                else call["function"]["arguments"]
                            ),
                        },
                    }
                    for call in entry["tool_calls"]
                ]
            if entry["role"] == "tool":
                entry["tool_name"] = entry.pop("name")
                entry.pop("tool_call_id", None)
            normalized.append(entry)
        body = {
            "model": model,
            "messages": normalized,
            "stream": streaming,
            "options": {"num_predict": limit, "temperature": temperature},
        }
        if schema:
            body["format"] = schema
        if tools:
            body["tools"] = tools
        response = await self.request("/api/chat", body, streamed=streaming)
        events = response if streaming else [response]
        try:
            value = "".join(item.get("message", {}).get("content") or "" for item in events)
            usage = events[-1]
            calls = tuple(usage.get("message", {}).get("tool_calls", []))
            return Result(
                value,
                token_count(usage.get("prompt_eval_count")),
                token_count(usage.get("eval_count")),
                calls,
            )
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise Problem(
                "provider_response", "The AI provider returned an invalid completion."
            ) from exc


class Providers:
    def __init__(self, settings, redis, workspace: UUID, db=None):
        self.redis = redis
        self.workspace = workspace
        self.requests = settings.ai_requests_per_minute
        try:
            self.entries = {
                item.id: item
                for item in TypeAdapter(list[ProviderConfig]).validate_json(
                    settings.ai_providers.get_secret_value() or "[]"
                    if settings.ai_providers
                    else "[]"
                )
                if not item.workspaces or str(workspace) in item.workspaces
            }
            self.credentials = TypeAdapter(dict[str, str]).validate_json(
                settings.ai_credentials.get_secret_value() or "{}"
                if settings.ai_credentials
                else "{}"
            )
            self.config_error = False
        except ValueError:
            self.entries, self.credentials, self.config_error = {}, {}, True
        self.vault_tokens = {}
        self.secrets = secret_values(db, workspace, settings) if db is not None else ()
        if db is not None:
            self.load_vault(db, settings)

    def load_vault(self, db, settings):
        vault = Vault(settings)
        rows = db.scalars(
            select(VaultEntry)
            .where(
                VaultEntry.workspace_id == self.workspace, VaultEntry.kind.in_(["ollama", "openai"])
            )
            .limit(150)
        )
        for row in rows:
            self.entries.pop(row.alias, None)
            if row.revoked_at:
                continue
            try:
                entry = vault.open(row)
                if checked_url(entry["base_url"]).raw_host not in settings.engine_http_hosts:
                    continue
                provider = ProviderConfig(
                    id=row.alias,
                    kind=row.kind,
                    base_url=entry["base_url"],
                    models=[Model(name=name) for name in entry["models"]],
                )
                self.entries[row.alias] = provider
                self.vault_tokens[row.alias] = entry.get("token")
            except (Problem, ValueError, KeyError, TypeError):
                self.config_error = True

    def choices(self):
        return [
            {"id": item.id, "kind": item.kind, "models": item.models, "available": self.bound(item)}
            for item in self.entries.values()
        ]

    def bound(self, item):
        if item.id in self.vault_tokens:
            return item.kind == "ollama" or bool(self.vault_tokens[item.id])
        return (item.kind == "ollama" and item.credential is None) or bool(
            self.credentials.get(item.credential)
        )

    def resolve(self, provider, model) -> tuple[Provider, Model]:
        item = self.entries.get(provider)
        choice = (
            next((entry for entry in item.models if entry.name == model), None) if item else None
        )
        if not item or not choice or not self.bound(item):
            raise Problem(
                "provider_unavailable",
                "This workspace has no configured provider and model for the request.",
            )
        connector = OpenAIProvider if item.kind == "openai" else OllamaProvider
        if item.id in self.vault_tokens:
            return connector(item, self.vault_tokens[item.id], public=True), choice
        return connector(item, self.credentials.get(item.credential)), choice

    def throttle(self):
        if self.redis is None:
            return
        try:
            with self.redis.pipeline() as pipeline:
                key = f"flowforge:ai:rate:{self.workspace}"
                count, _ = pipeline.incr(key).expire(key, 60, nx=True).execute()
        except RedisError as exc:
            raise Problem("provider_unavailable", "The AI rate limiter is unavailable.") from exc
        if count > self.requests:
            raise Problem("ai_rate_limit", "The workspace AI request limit was reached.")


def estimate(result: Result, model: Model) -> float | None:
    factors = (result.input_tokens, model.input_price, result.output_tokens, model.output_price)
    return (
        (factors[0] * factors[1] + factors[2] * factors[3]) / 1_000_000
        if None not in factors
        else None
    )


def available_models(response, key, field):
    rows = response.get(key) if isinstance(response, dict) else None
    if not isinstance(rows, list):
        raise Problem("provider_response", "The provider returned an invalid model list.")
    return {
        item[field] for item in rows if isinstance(item, dict) and isinstance(item.get(field), str)
    }
