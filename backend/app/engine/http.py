import asyncio
import ipaddress
import json
import re
import socket

from aiohttp import (
    ClientError,
    ClientSession,
    ClientTimeout,
    DummyCookieJar,
    FormData,
    TCPConnector,
)
from aiohttp.abc import AbstractResolver, ResolveResult
from pydantic import JsonValue
from yarl import URL

from app.engine.contracts import Problem

HOSTNAME = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$"
)
RESPONSE_LIMIT = 64 * 1024
TRANSLATION_PREFIXES = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)


def checked_url(value: str) -> URL:
    try:
        url = URL(value)
        if (
            url.scheme == "https"
            and url.raw_host
            and HOSTNAME.fullmatch(url.raw_host)
            and url.port == 443
            and "@" not in url.raw_authority
            and not url.fragment
        ):
            return url
    except (ValueError, UnicodeError):
        pass
    raise Problem(
        "invalid_http_url",
        "Use an absolute HTTPS URL on port 443 with a hostname and no credentials or fragment.",
    )


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public(str(ip.ipv4_mapped))
        if (
            ip.scope_id
            or ip.sixtofour
            or ip.teredo
            or any(ip in item for item in TRANSLATION_PREFIXES)
        ):
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved)


class PublicResolver(AbstractResolver):
    async def resolve(
        self, host: str, port: int = 0, family: int = socket.AF_UNSPEC
    ) -> list[ResolveResult]:
        answers = await asyncio.get_running_loop().getaddrinfo(
            host,
            port,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
        )
        if not answers or any(not is_public(addr[0]) for _, _, _, _, addr in answers):
            raise Problem(
                "http_destination_blocked",
                "The destination did not resolve exclusively to public addresses.",
            )
        return [
            ResolveResult(
                hostname=host,
                host=addr[0],
                port=addr[1],
                family=kind,
                proto=proto,
                flags=socket.AI_NUMERICHOST,
            )
            for kind, _, proto, _, addr in answers
        ]

    async def close(self) -> None:
        pass


class GuardedHttp:
    def __init__(self, allowed_hosts: list[str]):
        self.hosts = frozenset(host.lower() for host in allowed_hosts)
        if any(not HOSTNAME.fullmatch(host) for host in self.hosts):
            raise ValueError("ENGINE_HTTP_HOSTS must contain exact HTTPS hostnames.")

    async def request(
        self,
        url: str,
        method: str,
        response_format: str,
        body: JsonValue,
        *,
        headers: dict[str, str] | None = None,
        form: dict[str, str] | None = None,
        file: tuple[str, bytes, str] | None = None,
    ) -> dict[str, JsonValue]:
        target = checked_url(url)
        if target.raw_host not in self.hosts:
            raise Problem(
                "http_destination_blocked",
                "The destination is outside the worker's HTTP allowlist.",
            )
        connector = TCPConnector(resolver=PublicResolver(), use_dns_cache=False)
        data = form
        if file:
            filename, content, content_type = file
            data = FormData(fields=list((form or {}).items()))
            data.add_field("file", content, filename=filename, content_type=content_type)
        try:
            async with (
                ClientSession(
                    connector=connector,
                    trust_env=False,
                    cookie_jar=DummyCookieJar(),
                    auto_decompress=False,
                    timeout=ClientTimeout(total=None, connect=10, sock_read=15),
                ) as client,
                client.request(
                    method,
                    target,
                    allow_redirects=False,
                    json=body
                    if data is None and method in {"POST", "PUT", "PATCH", "DELETE"}
                    else None,
                    data=data,
                    headers={**(headers or {}), "Accept-Encoding": "identity"},
                ) as response,
            ):
                if 300 <= response.status < 400:
                    raise Problem("http_redirect_blocked", "HTTP redirects are disabled.")
                if not 200 <= response.status < 300:
                    raise Problem(
                        "http_status",
                        f"The endpoint returned HTTP {response.status}.",
                        response.status >= 500 or response.status == 429,
                    )
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise Problem(
                        "http_encoding", "The endpoint returned an unsupported content encoding."
                    )
                data = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    data.extend(chunk)
                    if len(data) > RESPONSE_LIMIT:
                        raise Problem("http_response_limit", "The HTTP response exceeded 64 KiB.")
                try:
                    text = data.decode("utf-8")
                    value = (
                        (json.loads(text) if text else None) if response_format == "json" else text
                    )
                except (ValueError, UnicodeError, RecursionError) as exc:
                    raise Problem(
                        "http_response_invalid",
                        "The HTTP response did not match the requested format.",
                    ) from exc
                return {
                    "value": value,
                    "status": response.status,
                    "content_type": response.headers.get("Content-Type"),
                }
        except (ClientError, OSError, TimeoutError) as exc:
            raise Problem(
                "http_unavailable", "The worker could not complete the HTTPS request.", True
            ) from exc
