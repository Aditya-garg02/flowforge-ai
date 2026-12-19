import sys
import time
from os import environ
from pathlib import Path


def heartbeat_file(service: str) -> Path:
    if service not in {"scheduler", "worker"}:
        raise ValueError("Use a known FlowForge service name.")
    return Path(environ.get("FLOWFORGE_RUNTIME_DIR", ".flowforge-runtime")) / f"{service}.heartbeat"


def pulse(service: str) -> None:
    marker = heartbeat_file(service)
    marker.parent.mkdir(mode=0o700, exist_ok=True)
    marker.touch(mode=0o600)


def reset(service: str) -> None:
    heartbeat_file(service).unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        alive = time.time() - heartbeat_file(sys.argv[1]).stat().st_mtime < 20
    except FileNotFoundError:
        alive = False
    raise SystemExit(0 if alive else 1)
