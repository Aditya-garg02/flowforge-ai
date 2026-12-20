"""Bootstrap the bounded Render demo, then supervise its local processes."""

import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from threading import Event
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

RUNTIME = Path("/run/flowforge")
RUNTIME_ROLE = "flowforge_demo_runtime"
HERE = Path(__file__).resolve().parent


def bootstrap() -> None:
    import psycopg
    from migrate_database import database_url, migrate
    from psycopg import sql

    source = os.environ.pop("FLOWFORGE_RENDER_DATABASE_URL", "")
    neon = os.environ.pop("FLOWFORGE_NEON_DATABASE_URL", "")
    move = os.environ.pop("FLOWFORGE_RENDER_MIGRATE_DATABASE", "false") == "true"
    if not (source or neon):
        raise ValueError("A managed PostgreSQL URL is required")
    admin = database_url(neon or source, external=bool(neon))
    password = os.environ.pop("FLOWFORGE_RENDER_RUNTIME_PASSWORD")
    seed = os.environ.pop("FLOWFORGE_RENDER_VAULT_SEED")
    redis_password = os.environ["REDIS_PASSWORD"]
    if len(password) < 16 or len(seed) < 32 or password == redis_password:
        raise ValueError("Distinct generated demo credentials are required")
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]{16,256}", redis_password):
        raise ValueError("Invalid generated broker credential")

    origin = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or origin != f"https://{parsed.netloc}":
        raise ValueError("An exact HTTPS deployment origin is required")

    if move:
        if not neon:
            raise ValueError("A Neon destination is required for migration")
        migrate(database_url(source, external=False) if source else None, admin)

    runtime = admin.set(username=RUNTIME_ROLE, password=password)
    env = dict(os.environ)
    env.update(
        DATABASE_URL=runtime.render_as_string(hide_password=False),
        POSTGRES_PASSWORD=password,
        REDIS_HOST="127.0.0.1",
        REDIS_PORT="6379",
        ALLOWED_ORIGINS=json.dumps([origin]),
        VAULT_KEYS=json.dumps({"render": hashlib.sha256(seed.encode()).hexdigest()}),
        VAULT_PRIMARY_KEY="render",
        FLOWFORGE_PRODUCTION="true",
        SESSION_COOKIE_SECURE="true",
        LAB_ENABLED="false",
        METRICS_ENABLED="false",
        ENGINE_WORKER_CONCURRENCY="1",
        ENGINE_WORKER_TIMEOUT="45",
        ENGINE_LEASE_SECONDS="75",
        ENGINE_SCHEDULER_INTERVAL_SECONDS="2" if neon else "0.25",
    )

    # The database owner only runs migrations. API, scheduler and worker receive the
    # restricted role and never inherit the owner URL or the vault seed.
    owner_dsn = admin.set(drivername="postgresql").render_as_string(hide_password=False)
    role = sql.Identifier(RUNTIME_ROLE)
    for attempt in range(8):
        try:
            connection = psycopg.connect(owner_dsn, connect_timeout=5, autocommit=True)
            break
        except psycopg.OperationalError:
            if attempt == 7:
                raise
            time.sleep(3)
    with connection:
        with connection.cursor() as cursor:
            # Render may briefly overlap deployments. Serialize bootstraps and migrations.
            cursor.execute("SELECT pg_advisory_lock(2026121901)")
            cursor.execute(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, "
                "rolcanlogin FROM pg_roles WHERE rolname = %s",
                (RUNTIME_ROLE,),
            )
            privileges = cursor.fetchone()
            if privileges is None:
                cursor.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}"
                    ).format(role, sql.Literal(password))
                )
            else:
                if any(privileges[:-1]) or not privileges[-1]:
                    raise ValueError("The existing demo runtime role has unexpected privileges")
                # A non-superuser managed owner cannot re-specify NOSUPERUSER during ALTER ROLE.
                cursor.execute(
                    sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(password))
                )
            cursor.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
            migration_env = dict(env, DATABASE_URL=admin.render_as_string(hide_password=False))
            result = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                env=migration_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=240,
                check=False,
            )
            if result.returncode:
                raise RuntimeError("Database migration failed")
            cursor.execute(
                sql.SQL(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}"
                ).format(role)
            )
            cursor.execute(
                sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(role)
            )
            cursor.execute("SELECT pg_advisory_unlock(2026121901)")

    if neon:
        runtime_dsn = runtime.set(drivername="postgresql").render_as_string(hide_password=False)
        with psycopg.connect(runtime_dsn, connect_timeout=10) as runtime_connection:
            if not runtime_connection.pgconn.ssl_in_use:
                raise RuntimeError("The Neon runtime connection must use TLS")
            runtime_connection.execute("SELECT version_num FROM alembic_version").fetchone()
        print("FlowForge verified TLS with the restricted Neon runtime credentials.", flush=True)

    print("FlowForge demo database migration and runtime grants completed.", flush=True)
    os.execve(sys.executable, [sys.executable, str(HERE / "start.py"), "serve"], env)


def serve() -> int:
    os.umask(0o077)
    port = int(os.environ.get("PORT", "10000"))
    if port < 1024 or port > 65535 or port in {6379, 8000, 18012, 18013, 19099}:
        raise ValueError("Invalid public listener port")
    conf = RUNTIME / "redis.conf"
    conf.write_text(
        "bind 127.0.0.1\nprotected-mode yes\nport 6379\n"
        'save ""\nappendonly no\nmaxmemory 32mb\nmaxmemory-policy noeviction\n'
        f'requirepass "{os.environ["REDIS_PASSWORD"]}"\nloglevel warning\n',
        encoding="utf-8",
    )
    nginx = RUNTIME / "nginx.conf"
    nginx.write_text(
        (HERE / "nginx.conf").read_text(encoding="utf-8").replace("__FLOWFORGE_PORT__", str(port)),
        encoding="utf-8",
    )
    stopping = Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    children: dict[str, subprocess.Popen] = {}

    def start(name: str, command: list[str]) -> None:
        children[name] = subprocess.Popen(command, start_new_session=True)

    def check_children() -> None:
        for name, child in children.items():
            if child.poll() is not None:
                raise RuntimeError(f"The {name} process stopped")

    def wait_for(predicate, label: str, seconds: int = 180) -> None:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            check_children()
            if stopping.is_set():
                raise InterruptedError()
            if predicate():
                return
            stopping.wait(0.5)
        raise RuntimeError(f"Waiting for {label} timed out")

    def broker_ready() -> bool:
        try:
            with socket.create_connection(("127.0.0.1", 6379), timeout=1):
                return True
        except OSError:
            return False

    def api_ready() -> bool:
        try:
            with urlopen("http://127.0.0.1:8000/readyz", timeout=3) as response:
                return response.status == 200
        except (OSError, URLError):
            return False

    def workers_ready() -> bool:
        try:
            return all(
                time.time() - (RUNTIME / f"{name}.heartbeat").stat().st_mtime < 45
                for name in ("scheduler", "worker")
            )
        except FileNotFoundError:
            return False

    try:
        start("broker", ["redis-server", str(conf)])
        wait_for(broker_ready, "local broker")
        start(
            "api",
            [
                "uvicorn",
                "app.main:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
                "--forwarded-allow-ips",
                "127.0.0.1",
                "--limit-concurrency",
                "24",
                "--ws-max-size",
                "4096",
            ],
        )
        wait_for(api_ready, "API readiness")
        start("scheduler", [sys.executable, "-m", "app.distributed.scheduler"])
        start("worker", [sys.executable, "-m", "app.distributed.worker"])
        wait_for(workers_ready, "scheduler and worker heartbeat")
        start("proxy", ["nginx", "-e", "/dev/stderr", "-c", str(nginx), "-g", "daemon off;"])
        print("FlowForge bounded demo is ready.", flush=True)
        while not stopping.wait(1):
            check_children()
            if not workers_ready():
                raise RuntimeError("Scheduler or worker heartbeat expired")
        return 0
    except InterruptedError:
        return 0
    except RuntimeError as exc:
        print(f"FlowForge demo process supervision: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        for child in reversed(list(children.values())):
            if child.poll() is None:
                child.terminate()
        deadline = time.monotonic() + 24
        for child in children.values():
            try:
                child.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


def serve_maintenance() -> None:
    """Keep the public origin available without letting the old database receive writes."""
    os.umask(0o077)
    port = int(os.environ.get("PORT", "10000"))
    if port < 1024 or port > 65535 or port in {6379, 8000, 18012, 18013, 19099}:
        raise ValueError("Invalid maintenance listener port")
    config = RUNTIME / "maintenance.conf"
    config.write_text(
        f"""
worker_processes 1;
pid /tmp/nginx.pid;
error_log /dev/stderr warn;
events {{ worker_connections 128; }}
http {{
    access_log off;
    client_body_temp_path /tmp/nginx-client;
    proxy_temp_path /tmp/nginx-proxy;
    fastcgi_temp_path /tmp/nginx-fastcgi;
    uwsgi_temp_path /tmp/nginx-uwsgi;
    scgi_temp_path /tmp/nginx-scgi;
    server {{
        listen {port};
        server_name _;
        server_tokens off;
        add_header Strict-Transport-Security "max-age=31536000" always;
        add_header X-Content-Type-Options nosniff always;
        location = /render-health {{ return 200 "maintenance\\n"; }}
        location / {{
            default_type text/plain;
            add_header Retry-After 120 always;
            return 503 "FlowForge AI is briefly unavailable while its database is being migrated. Please try again shortly.\\n";
        }}
    }}
}}
""",
        encoding="utf-8",
    )
    print(
        "FlowForge maintenance mode is active; no application database writes are accepted.",
        flush=True,
    )
    os.execvpe(
        "nginx",
        ["nginx", "-e", "/dev/stderr", "-c", str(config), "-g", "daemon off;"],
        {"PATH": os.environ["PATH"]},
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        raise SystemExit(serve())
    try:
        if os.environ.get("FLOWFORGE_RENDER_MAINTENANCE") == "true":
            serve_maintenance()
        bootstrap()
    except Exception as exc:
        # Connection strings and SQL involving credentials must never reach logs.
        code = getattr(exc, "sqlstate", None)
        print(
            f"FlowForge demo bootstrap failed ({type(exc).__name__}, {code or 'no SQL state'}).",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
