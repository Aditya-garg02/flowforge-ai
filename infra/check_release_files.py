"""Check publication candidates without printing matched secret values."""

import argparse
import json
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ENV_EXAMPLES = {PurePosixPath(".env.example"), PurePosixPath(".env.production.example")}
PRIVATE_DIRECTORIES = {
    "uploads",
    "backups",
    "logs",
    ".venv",
    "venv",
    "env",
    ".virtualenv",
    ".virtualenvs",
    "virtualenv",
    ".pytest_cache",
    ".ruff_cache",
    ".hypothesis",
    "node_modules",
    "playwright-report",
    "htmlcov",
    "coverage",
    ".flowforge-runtime",
    "test-results",
}
PRIVATE_SUFFIXES = {
    ".db",
    ".db-shm",
    ".db-wal",
    ".db-journal",
    ".dump",
    ".backup",
    ".log",
    ".key",
    ".pem",
    ".p12",
    ".pfx",
}
SENSITIVE_TEXT = {
    "private key": rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "GitHub token": rb"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b",
    "FlowForge API key": rb"\bffk_[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])",
    "cloud access key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "live AI or payment key": rb"\b(?:sk-proj-|sk_live_|sk-ant-api\d+-)[A-Za-z0-9_-]{24,}\b",
    "Slack credential URL": rb"https://hooks\.slack\.com/services/[A-Z0-9]+/[A-Z0-9]+/[A-Za-z0-9]{16,}",
    "Discord credential URL": rb"https://discord(?:app)?\.com/api/webhooks/\d{15,}/[A-Za-z0-9_-]{20,}",
    "local user path": rb"[A-Za-z]:[\\/]Users[\\/](?!username\b|example\b)[A-Za-z][^\s'\"<>/\\]{1,30}[\\/]",
}


def local_secret_values() -> tuple[bytes, ...]:
    """Read ignored deployment files for exact comparisons without emitting values."""
    secrets = set()

    def collect(value):
        if isinstance(value, str) and len(value) >= 16:
            secrets.add(value.encode())
        elif isinstance(value, dict):
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    for path in ROOT.glob(".env*"):
        if PurePosixPath(path.name) in ENV_EXAMPLES or not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            if not separator or not re.search(
                r"PASSWORD|SECRET|TOKEN|CREDENTIALS|VAULT_KEYS|API_KEY|DATABASE_URL|REDIS_URL|BROKER_URL",
                name,
            ):
                continue
            value = (
                value.strip().strip("'\"")
                if not value.lstrip().startswith("{")
                else value.strip()
            )
            try:
                collect(json.loads(value))
            except ValueError:
                collect(value)
                if name.endswith("_URL"):
                    try:
                        password = urlsplit(value).password
                    except ValueError:
                        password = None
                    if password:
                        collect(unquote(password))
    return tuple(secrets)


def git(*arguments: str) -> bytes:
    return subprocess.check_output(["git", *arguments], cwd=ROOT)


def inspect(staged: bool, compare_local: bool = False) -> int:
    raw = (
        git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
        if staged
        else git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    )
    failures = []
    names = sorted(set(raw.decode("utf-8").split("\0")) - {""})
    local_secrets = local_secret_values() if compare_local else ()
    for name in names:
        relative = PurePosixPath(name)
        local = ROOT / name
        filename = relative.name.lower()
        if (
            (filename == ".env" or filename.startswith(".env."))
            and relative not in ENV_EXAMPLES
            or PRIVATE_DIRECTORIES.intersection(
                part.lower() for part in relative.parts[:-1]
            )
            or relative.suffix.lower() in PRIVATE_SUFFIXES
            or filename.endswith((".sql.gz", ".sql.zip"))
            or ".log." in filename
            or ".sqlite" in filename
        ):
            failures.append((name, "private file or runtime data"))
            continue
        if not staged and (local.is_symlink() or not local.is_file()):
            failures.append((name, "check symlink or missing file"))
            continue
        data = git("show", f":{name}") if staged else local.read_bytes()
        if any(value in data for value in local_secrets):
            failures.append((name, "matches ignored local credential"))
        if data.startswith((b"SQLite format 3\0", b"PGDMP")):
            failures.append((name, "database or backup signature"))
        if b"\0" not in data:
            failures.extend(
                (name, kind)
                for kind, pattern in SENSITIVE_TEXT.items()
                if re.search(pattern, data)
            )
    for name, kind in failures:
        print(f"{name} [{kind}]")
    print(
        f"Checked {len(names)} {'staged' if staged else 'publication candidate'} files. Found {len(failures)} hits."
    )
    return int(bool(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--staged",
        action="store_true",
        help="inspect staged content instead of local files",
    )
    parser.add_argument(
        "--compare-local",
        action="store_true",
        help="compare against ignored deployment credentials",
    )
    args = parser.parse_args()
    raise SystemExit(inspect(args.staged, args.compare_local))
