"""Move the private Render database into a dedicated Neon PostgreSQL database."""

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy import URL, make_url

CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
CHECKPOINT = "render-to-neon-2026"


def database_url(raw: str, *, external: bool) -> URL:
    url = make_url(raw)
    if url.get_backend_name() != "postgresql" or not url.password or not url.host:
        raise ValueError("A PostgreSQL connection URL is required")
    options = {"sslmode": "require"}
    if external:
        if not url.host.endswith(".neon.tech") or "-pooler." in url.host:
            raise ValueError("Use a direct Neon PostgreSQL connection")
        options = {"sslmode": "verify-full", "sslrootcert": CA_FILE}
    return url.set(drivername="postgresql+psycopg").update_query_dict(options)


def connect(url: URL) -> psycopg.Connection:
    dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)
    return psycopg.connect(dsn, connect_timeout=10, autocommit=True)


def pg_environment(url: URL) -> dict[str, str]:
    env = {
        "PATH": os.environ["PATH"],
        "LANG": "C.UTF-8",
        "PGHOST": url.host or "",
        "PGPORT": str(url.port or 5432),
        "PGUSER": url.username or "",
        "PGPASSWORD": url.password or "",
        "PGDATABASE": url.database or "",
        "PGCONNECT_TIMEOUT": "10",
    }
    for key in ("sslmode", "sslrootcert", "channel_binding"):
        if value := url.query.get(key):
            env[f"PG{key.upper().replace('_', '')}"] = str(value)
    return env


def run_tool(command: list[str], env: dict[str, str]) -> bytes:
    # Do not print utility output: PostgreSQL diagnostics can contain private row data.
    result = subprocess.run(command, env=env, capture_output=True, timeout=360, check=False)
    if result.returncode:
        diagnostic = result.stderr.lower()
        reason = next(
            (
                label
                for needle, label in (
                    (b"permission denied", "permission denied"),
                    (b"already exists", "destination object already exists"),
                    (b"connection", "connection failure"),
                    (b"certificate", "TLS validation failure"),
                    (b"constraint", "constraint validation failure"),
                    (b"no space", "storage limit"),
                )
                if needle in diagnostic
            ),
            "database utility error",
        )
        print(
            f"FlowForge {command[0]} migration step failed ({reason}).", file=sys.stderr, flush=True
        )
        raise RuntimeError(f"{command[0]} failed with exit status {result.returncode}")
    return result.stdout


def public_tables(connection: psycopg.Connection) -> list[str]:
    return [
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        )
    ]


def database_signature(connection: psycopg.Connection) -> dict:
    connection.execute("SET timezone = 'UTC'")
    connection.execute("SET bytea_output = 'hex'")
    tables = {}
    for name in public_tables(connection):
        tables[name] = connection.execute(
            sql.SQL(
                "SELECT count(*), coalesce(sum(hashtextextended(to_jsonb(t)::text, 0)::numeric), 0) "
                "FROM {} AS t"
            ).format(sql.Identifier("public", name))
        ).fetchone()
    sequences = {}
    for (name,) in connection.execute(
        "SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' ORDER BY sequencename"
    ):
        sequences[name] = connection.execute(
            sql.SQL("SELECT last_value, is_called FROM {}").format(sql.Identifier("public", name))
        ).fetchone()
    return {"tables": tables, "sequences": sequences}


def checkpoint_exists(connection: psycopg.Connection) -> bool:
    if not connection.execute(
        "SELECT to_regclass('flowforge_deployment.neon_migration') IS NOT NULL"
    ).fetchone()[0]:
        return False
    return bool(
        connection.execute(
            "SELECT 1 FROM flowforge_deployment.neon_migration WHERE name = %s", (CHECKPOINT,)
        ).fetchone()
    )


def mark_completed(connection: psycopg.Connection, signature: dict) -> None:
    table_count = len(signature["tables"])
    row_count = sum(row[0] for row in signature["tables"].values())
    with connection.transaction():
        connection.execute("CREATE SCHEMA IF NOT EXISTS flowforge_deployment")
        connection.execute("REVOKE ALL ON SCHEMA flowforge_deployment FROM PUBLIC")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS flowforge_deployment.neon_migration ("
            "name text PRIMARY KEY, completed_at timestamptz NOT NULL DEFAULT now(), "
            "table_count integer NOT NULL, row_count bigint NOT NULL)"
        )
        connection.execute(
            "INSERT INTO flowforge_deployment.neon_migration (name, table_count, row_count) "
            "VALUES (%s, %s, %s)",
            (CHECKPOINT, table_count, row_count),
        )
    print(
        f"FlowForge database migration verified {table_count} tables and {row_count} rows.",
        flush=True,
    )


def wait_for_source_drain(source: psycopg.Connection) -> None:
    # Render has switched traffic to the maintenance instance. Wait until the old
    # API, scheduler and worker have disconnected before acquiring the write fence.
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        active = source.execute(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname = current_database() AND usename = 'flowforge_demo_runtime' "
            "AND pid <> pg_backend_pid()"
        ).fetchone()[0]
        if active == 0:
            return
        time.sleep(3)
    raise RuntimeError("The old application still has database connections")


def restore_archive(source: URL, destination: URL) -> None:
    with tempfile.TemporaryDirectory(prefix="flowforge-migration-", dir="/run/flowforge") as folder:
        archive = Path(folder) / "source.dump"
        toc = Path(folder) / "restore.list"
        run_tool(
            [
                "pg_dump",
                "--format=custom",
                "--schema=public",
                "--no-owner",
                "--no-acl",
                "--file",
                str(archive),
            ],
            pg_environment(source),
        )
        # Neon already supplies the public schema. Restore all objects inside it,
        # keeping the target schema's owner rather than trying to recreate it.
        entries = run_tool(["pg_restore", "--list", str(archive)], pg_environment(destination))
        toc.write_bytes(
            b"\n".join(
                b";" + line if re.match(rb"^\d+;.*\bSCHEMA - public(?: |$)", line) else line
                for line in entries.splitlines()
            )
            + b"\n"
        )
        print(
            f"FlowForge private migration archive created ({archive.stat().st_size} bytes).",
            flush=True,
        )
        run_tool(
            [
                "pg_restore",
                "--exit-on-error",
                "--single-transaction",
                "--no-owner",
                "--no-acl",
                "--use-list",
                str(toc),
                "--dbname",
                destination.database or "",
                str(archive),
            ],
            pg_environment(destination),
        )


def migrate(source_url: URL | None, destination_url: URL) -> None:
    os.umask(0o077)
    with connect(destination_url) as destination:
        if checkpoint_exists(destination):
            print(
                "FlowForge Neon migration already verified; source database is unused.", flush=True
            )
            return
        if source_url is None:
            raise ValueError("The original private database is required for the first migration")
        destination.execute("SELECT pg_advisory_lock(2026122001)")
        if checkpoint_exists(destination):
            print(
                "FlowForge Neon migration already verified; source database is unused.", flush=True
            )
            return
        with connect(source_url) as source:
            wait_for_source_drain(source)
            with source.transaction():
                source.execute("SET LOCAL lock_timeout = '15s'")
                tables = public_tables(source)
                if not tables or "alembic_version" not in tables:
                    raise RuntimeError("The source FlowForge schema was not found")
                source.execute(
                    sql.SQL("LOCK TABLE {} IN SHARE MODE").format(
                        sql.SQL(", ").join(sql.Identifier("public", name) for name in tables)
                    )
                )
                expected = database_signature(source)
                if not public_tables(destination):
                    restore_archive(source_url, destination_url)
                # A partially interrupted restore is accepted only when every table
                # and sequence matches the still-frozen source.
                if database_signature(destination) != expected:
                    raise RuntimeError("Migration verification failed; source is unchanged")
                mark_completed(destination, expected)
        destination.execute("SELECT pg_advisory_unlock(2026122001)")
