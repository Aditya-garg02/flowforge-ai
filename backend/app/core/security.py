from hashlib import sha256
from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Response
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.core.config import Settings
from app.core.errors import ApiError

passwords = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
dummy_password = passwords.hash(token_urlsafe(32))


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def matches_password(password: str, stored_hash: str) -> bool:
    try:
        return passwords.verify(stored_hash, password)
    except VerifyMismatchError:
        return False


def redis_client(settings: Settings) -> Redis:
    options = {"socket_timeout": 2, "socket_connect_timeout": 2, "retry": Retry(NoBackoff(), 0)}
    if settings.redis_url:
        return Redis.from_url(settings.redis_url.get_secret_value(), **options)
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password.get_secret_value() if settings.redis_password else None,
        **options,
    )


def limit_auth(redis: Redis, ip: str, settings: Settings) -> None:
    key = f"flowforge:auth:v1:{digest(ip)}"
    try:
        with redis.pipeline() as transaction:
            transaction.incr(key)
            transaction.expire(key, 60, nx=True)
            transaction.ttl(key)
            count, _, expires_in = transaction.execute()
    except RedisError as exc:
        raise ApiError(
            503, "auth_unavailable", "Authentication is temporarily unavailable."
        ) from exc
    if count > settings.auth_attempts_per_minute:
        raise ApiError(
            429,
            "rate_limited",
            "Too many attempts. Try again shortly.",
            {"Retry-After": str(max(1, expires_in))},
        )


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        settings.cookie_name,
        token,
        max_age=settings.session_ttl_seconds,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
