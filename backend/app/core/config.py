import json
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr | None = None
    postgres_host: str = "db"
    postgres_port: int = 5432
    postgres_db: str = "flowforge"
    postgres_user: str = "flowforge"
    postgres_password: SecretStr | None = None
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: SecretStr | None = None
    redis_url: SecretStr | None = None
    allowed_origins: list[str] | None = None
    flowforge_web_port: int = Field(default=3000, ge=1, le=65_535)
    flowforge_api_port: int = Field(default=8000, ge=1, le=65_535)
    session_cookie_secure: bool = True
    registration_enabled: bool = True
    session_ttl_seconds: int = Field(default=28_800, ge=300, le=604_800)
    auth_attempts_per_minute: int = Field(default=20, ge=1)
    engine_max_runs: int = Field(default=4, ge=1, le=16)
    engine_max_tasks: int = Field(default=8, ge=1, le=32)
    engine_tasks_per_run: int = Field(default=4, ge=1, le=32)
    engine_http_hosts: list[str] = Field(default_factory=list)
    engine_node_credentials: SecretStr | None = None
    engine_worker_concurrency: int = Field(default=2, ge=1, le=32)
    engine_worker_queues: str = "compute,http"
    engine_worker_timeout: int = Field(default=10, ge=3, le=300)
    engine_scheduler_interval_seconds: float = Field(default=0.25, ge=0.25, le=10)
    engine_lease_seconds: int = Field(default=12, ge=3, le=300)
    engine_republish_seconds: int = Field(default=30, ge=2, le=600)
    engine_retry_base: float = Field(default=1, gt=0, le=30)
    engine_operator_ids: list[UUID] = Field(default_factory=list)
    engine_broker_url: SecretStr | None = None
    ai_providers: SecretStr | None = None
    ai_credentials: SecretStr | None = None
    ai_requests_per_minute: int = Field(default=12, ge=1, le=120)
    vault_keys: SecretStr | None = None
    vault_primary_key: str = ""
    integration_db_hosts: list[str] = Field(default_factory=list)
    api_key_requests_per_minute: int = Field(default=120, ge=1, le=600)
    metrics_enabled: bool = False
    otel_exporter_otlp_endpoint: str = ""
    otel_traces_sample_ratio: float = Field(default=0.15, ge=0, le=1)
    lab_enabled: bool = False
    lab_max_tasks: int = Field(default=1000, ge=100, le=10000)
    flowforge_production: bool = False

    @model_validator(mode="after")
    def validate_production_secrets(self):
        if not self.flowforge_production:
            return self

        if not self.session_cookie_secure:
            raise ValueError("SESSION_COOKIE_SECURE must be enabled in production")
        if not self.allowed_origins or any(
            not origin.startswith("https://") for origin in self.allowed_origins
        ):
            raise ValueError("ALLOWED_ORIGINS must contain explicit HTTPS origins in production")
        if self.lab_enabled:
            raise ValueError("LAB_ENABLED must be disabled in production")

        required = {
            "POSTGRES_PASSWORD": self.postgres_password.get_secret_value()
            if self.postgres_password
            else "",
            "REDIS_PASSWORD": self.redis_password.get_secret_value() if self.redis_password else "",
            "VAULT_KEYS": self.vault_keys.get_secret_value() if self.vault_keys else "",
            "VAULT_PRIMARY_KEY": self.vault_primary_key,
        }
        for name, value in required.items():
            normalized = value.strip().casefold()
            if not value.strip() or any(
                marker in normalized
                for marker in ("change_me", "change-me", "changeme", "placeholder", "your_")
            ):
                raise ValueError(f"{name} must be a generated production secret, not a placeholder")

        for name in ("POSTGRES_PASSWORD", "REDIS_PASSWORD"):
            if len(required[name]) < 16:
                raise ValueError(f"{name} must contain at least 16 characters in production")
        if required["POSTGRES_PASSWORD"] == required["REDIS_PASSWORD"]:
            raise ValueError("POSTGRES_PASSWORD and REDIS_PASSWORD must use distinct secrets")

        try:
            keyring = json.loads(required["VAULT_KEYS"])
        except (TypeError, ValueError) as exc:
            raise ValueError("VAULT_KEYS must be a JSON object containing AES-256 keys") from exc
        if not isinstance(keyring, dict) or required["VAULT_PRIMARY_KEY"] not in keyring:
            raise ValueError("VAULT_PRIMARY_KEY must name a key in VAULT_KEYS")
        for key in keyring.values():
            if not isinstance(key, str) or len(key) != 64:
                raise ValueError("VAULT_KEYS must contain 32-byte hexadecimal keys")
            try:
                decoded = bytes.fromhex(key)
            except ValueError as exc:
                raise ValueError("VAULT_KEYS must contain hexadecimal key material") from exc
            if len(decoded) != 32:
                raise ValueError("VAULT_KEYS must contain 32-byte hexadecimal keys")
        return self

    @property
    def worker_queues(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(queue.strip() for queue in self.engine_worker_queues.split(",")))

    @field_validator("engine_worker_queues")
    @classmethod
    def valid_queues(cls, value: str) -> str:
        if not all(queue.strip() in {"compute", "http"} for queue in value.split(",")):
            raise ValueError("Use a comma-separated list containing compute or http")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def exact_origins(cls, origins: list[str] | None) -> list[str] | None:
        if origins is None:
            return None
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or "*" in origin
                or origin != f"{parsed.scheme}://{parsed.netloc}"
            ):
                raise ValueError("Use exact HTTP(S) origins without a trailing slash")
        return origins

    @property
    def trusted_origins(self) -> list[str]:
        if self.allowed_origins is not None:
            return self.allowed_origins
        return [
            f"http://{host}:{port}"
            for host in ("localhost", "127.0.0.1")
            for port in (self.flowforge_web_port, 5173, self.flowforge_api_port)
        ]

    @property
    def cookie_name(self) -> str:
        if self.lab_enabled:
            return (
                "__Host-flowforge_lab_session"
                if self.session_cookie_secure
                else "flowforge_lab_session"
            )
        return "__Host-flowforge_session" if self.session_cookie_secure else "flowforge_session"

    def sqlalchemy_url(self) -> str | URL:
        if self.database_url:
            return self.database_url.get_secret_value()
        if not self.postgres_password or not self.postgres_password.get_secret_value():
            raise ValueError("Set DATABASE_URL or POSTGRES_PASSWORD before starting FlowForge AI")
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
