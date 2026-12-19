"""Operate the isolated FlowForge Compose lab and record real benchmark results."""

import argparse
import csv
import json
import os
import platform
import secrets
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from uuid import UUID, uuid4

import httpx2

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env.lab"
PROJECT = "flowforge-lab"
COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    str(ENV),
    "-p",
    PROJECT,
    "-f",
    "compose.lab.yaml",
]
SERVICES = ("db", "redis", "migrate", "api", "scheduler", "worker")
MARKER = {"X-FlowForge-Request": "1"}


def init_credentials():
    if not ENV.exists():
        handle = os.open(ENV, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(handle, "w", encoding="ascii") as stream:
            for name in ("LAB_POSTGRES_PASSWORD", "LAB_REDIS_PASSWORD"):
                stream.write(f"{name}={secrets.token_hex(32)}\n")
        ENV.chmod(0o600)


def run(*args, capture=False, timeout=300):
    return subprocess.run(
        args,
        cwd=ROOT,
        check=True,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    ).stdout


def compose(*args, capture=False):
    return run(*COMPOSE, *args, capture=capture)


def up(workers, *, build=False, console=False):
    init_credentials()
    if build:
        compose("build", "migrate", *(("web",) if console else ()))
    compose(
        "up",
        "--detach",
        "--wait",
        "--wait-timeout",
        "90",
        "--scale",
        f"worker={workers}",
        *SERVICES,
        *(("web",) if console else ()),
    )


def port(name, fallback):
    configured = os.getenv(name) or next(
        (
            line.partition("=")[2]
            for line in ENV.read_text().splitlines()
            if line.startswith(name + "=")
        ),
        str(fallback),
    )
    value = int(configured)
    if not 1024 <= value <= 65535:
        raise ValueError(f"Invalid port for {name}")
    return value


def origin():
    return f"http://127.0.0.1:{port('LAB_API_PORT', 8408)}"


def check(response, expected):
    if response.status_code != expected:
        code = (
            response.json().get("error", {}).get("code", "unexpected_status")
            if response.headers.get("content-type", "").startswith("application/json")
            else "unexpected_status"
        )
        raise RuntimeError(
            f"{response.request.method} {response.request.url.path} returned {response.status_code} ({code})"
        )
    return response.json()


def verify_stack(client):
    if check(client.get("/labz"), 200).get("environment") != "flowforge_lab":
        raise RuntimeError("The HTTP target did not identify itself as the lab stack.")


def designated_containers(service):
    ids = compose("ps", "-q", service, capture=True).splitlines()
    result = {}
    for item in ids:
        details = (
            run(
                "docker",
                "inspect",
                "--format",
                '{{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "io.flowforge.environment"}} {{index .Config.Labels "com.docker.compose.service"}} {{.Config.Hostname}}',
                item,
                capture=True,
            )
            .strip()
            .split()
        )
        if len(details) != 4 or details[:3] != [PROJECT, "lab", service]:
            raise RuntimeError(
                "Container designation did not match the isolated lab project."
            )
        result[details[3]] = item
    return result


def grant(account: str | UUID, operation="grant"):
    user_id = account if isinstance(account, UUID) else UUID(account)
    compose(
        "exec",
        "-T",
        "api",
        "python",
        "-m",
        "app.distributed.lab_admin",
        operation,
        str(user_id),
    )


def sign_in(client):
    identity = check(
        client.post(
            "/api/v1/auth/register",
            json={
                "email": f"bench-{uuid4().hex}@example.com",
                "password": secrets.token_urlsafe(32) + "!B9",
                "display_name": "Benchmark operator",
            },
        ),
        201,
    )
    grant(identity["user"]["id"])
    return identity["user"][
        "id"
    ], f"/api/v1/workspaces/{identity['workspaces'][0]['id']}/lab"


def sample_resources(stop, output):
    while not stop.is_set():
        try:
            ids = designated_containers("worker").values()
            if ids:
                raw = run(
                    "docker",
                    "stats",
                    "--no-stream",
                    "--format",
                    "{{json .}}",
                    *ids,
                    capture=True,
                    timeout=15,
                )
                output.append(
                    {
                        "at": datetime.now(UTC).isoformat(),
                        "workers": [
                            {
                                field: value
                                for field, value in json.loads(row).items()
                                if field not in {"Container", "ID", "Name"}
                            }
                            for row in raw.splitlines()
                        ],
                    }
                )
        except (RuntimeError, subprocess.SubprocessError, ValueError) as error:
            output.append(
                {"at": datetime.now(UTC).isoformat(), "error": type(error).__name__}
            )
        stop.wait(3)


def interrupt(fault, workers, details):
    if fault == "worker":
        worker = details.get("active_worker")
        if not worker:
            return None
        hostname = worker.rsplit("@", 1)[-1]
        target = designated_containers("worker").get(hostname)
        if not target:
            return None
        timestamp = datetime.now(UTC)
        run("docker", "kill", "--signal", "SIGKILL", target)
        compose("up", "--detach", "--no-deps", "--scale", f"worker={workers}", "worker")
        return timestamp
    if fault == "scheduler" and details["tasks"].get("running", 0):
        if len(designated_containers("scheduler")) != 1:
            raise RuntimeError("Expected one designated lab scheduler.")
        timestamp = datetime.now(UTC)
        compose("restart", "--timeout", "4", "scheduler")
        return timestamp
    return None


def measure(options, workers):
    with httpx2.Client(
        base_url=origin(), headers=MARKER, timeout=15, trust_env=False
    ) as client:
        verify_stack(client)
        operator, route = sign_in(client)
        config = {
            "tasks": options.tasks,
            "tasks_per_workflow": options.per_workflow,
            "delay_ms": options.delay_ms,
            "scenario": options.scenario,
            "topology": options.topology,
            "deadline_seconds": options.deadline,
            "confirmation": options.confirm,
        }
        endpoint = None
        complete = False
        stop = Event()
        samples = []
        sampler = Thread(target=sample_resources, args=(stop, samples), daemon=True)
        fault_at = None
        peak_ready = 0
        observation_timeouts = 0
        try:
            experiment = check(client.post(route, json=config), 202)
            endpoint = f"{route}/{experiment['id']}"
            sampler.start()
            end = time.monotonic() + options.deadline + 90
            while time.monotonic() < end:
                try:
                    details = check(client.get(endpoint), 200)
                except httpx2.TimeoutException:
                    # GET is safe to retry. Preserve gaps in the measured trial metadata.
                    observation_timeouts += 1
                    continue
                peak_ready = max(peak_ready, details["tasks"].get("ready", 0))
                if details["status"] in {"completed", "cancelled", "expired"}:
                    complete = True
                    break
                if options.fault and fault_at is None:
                    fault_at = interrupt(options.fault, workers, details)
                time.sleep(0.5)
            if not complete:
                raise TimeoutError(
                    "The experiment did not settle by the observation deadline."
                )
            report = check(client.get(endpoint + "/report"), 200)
        finally:
            stop.set()
            if sampler.ident is not None:
                sampler.join(timeout=18)
            try:
                if endpoint and not complete:
                    check(client.post(endpoint + "/cancel"), 202)
            finally:
                grant(operator, "revoke")

    recovery_end = (
        report["first_recovered_at"]
        if options.fault == "worker"
        else report["latest_workflow_finished_at"]
    )
    recovery = (
        (datetime.fromisoformat(recovery_end) - fault_at).total_seconds()
        if fault_at and recovery_end
        else None
    )
    if recovery is not None and recovery < 0:
        recovery = None
    return {
        "workers": workers,
        "concurrency_per_worker": int(os.getenv("LAB_WORKER_CONCURRENCY", "2")),
        "reported_status": details["status"],
        "workload": details["configuration"],
        "started_at": details["created_at"],
        "finished_at": details["finished_at"],
        "fault": options.fault or None,
        "fault_at": fault_at.isoformat() if fault_at else None,
        "recovery_seconds": recovery,
        "peak_ready_tasks_observed": peak_ready,
        "observation_timeouts": observation_timeouts,
        "measurements": report,
        "resource_samples": samples,
    }


def host_metadata():
    info = (
        run(
            "docker",
            "info",
            "--format",
            "{{json .OSType}} {{json .Architecture}} {{json .NCPU}} {{json .MemTotal}} {{json .ServerVersion}}",
            capture=True,
        )
        .strip()
        .split()
    )
    return {
        "host": platform.platform(),
        "processor": platform.processor(),
        "logical_cpus_host": os.cpu_count(),
        "docker_vm": dict(
            zip(
                ("os", "arch", "logical_cpus", "memory_bytes", "engine_version"),
                map(json.loads, info),
                strict=True,
            )
        ),
    }


def save_report(output, samples, hardware):
    directory = ROOT / output
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "results.json").exists():
        raise RuntimeError(
            "Choose a new results directory to avoid replacing an existing benchmark."
        )
    base = next(
        (
            entry["measurements"]["tasks_per_second"]
            for entry in samples
            if entry["workers"] == 1 and not entry["fault"]
        ),
        None,
    )
    for row in samples:
        rate = row["measurements"]["tasks_per_second"]
        row["scaling_efficiency"] = (
            rate / (base * row["workers"])
            if base and rate is not None and not row["fault"]
            else None
        )
    method = (
        "One trial per configuration. Each trial uses freshly created synthetic workflows with equivalent input, topology and task delays. "
        "Throughput divides successful tasks by experiment submission-to-settlement time. Queue wait measures dispatch creation to worker claim. "
        "Percentiles use linear interpolation of observed durations. Worker CPU and memory are sampled using Docker stats at approximately three-second intervals. "
        "Worker recovery measures time to first successful retry. Scheduler recovery measures time to final workflow completion after the requested restart."
    )
    (directory / "results.json").write_text(
        json.dumps(
            {"system": hardware, "methodology": method, "trials": samples}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    with (directory / "summary.csv").open("w", newline="", encoding="utf-8") as report:
        writer = csv.writer(report)
        writer.writerow(
            [
                "workers",
                "tasks_per_second",
                "duration_seconds",
                "success_rate",
                "failure_rate",
                "recovery_seconds",
                "scaling_efficiency",
                "workflow_p50_seconds",
                "workflow_p95_seconds",
                "workflow_p99_seconds",
                "queue_wait_p95_seconds",
            ]
        )
        for row in samples:
            m = row["measurements"]
            latency = m["workflow_latency_seconds"] or {}
            writer.writerow(
                [
                    row["workers"],
                    m["tasks_per_second"],
                    m["duration_seconds"],
                    m["success_rate"],
                    m["failure_rate"],
                    row["recovery_seconds"],
                    row["scaling_efficiency"],
                    *[latency.get(p) for p in ("p50", "p95", "p99")],
                    (m["queue_wait_seconds"] or {}).get("p95"),
                ]
            )
    chart(directory, samples)
    lines = [
        "# FlowForge lab benchmark",
        "",
        method,
        "",
        f"Host {hardware['host']}\n",
        f"Docker VM {hardware['docker_vm']['logical_cpus']} logical CPUs, {hardware['docker_vm']['memory_bytes'] / 2**30:.1f} GiB RAM",
        "",
        "| Workers | Successful tasks/s | Duration (s) | Workflow p95 (s) | Queue wait p95 (s) | Recovery (s) | Efficiency |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in samples:
        m = row["measurements"]
        values = (
            m["tasks_per_second"],
            m["duration_seconds"],
            (m["workflow_latency_seconds"] or {}).get("p95"),
            (m["queue_wait_seconds"] or {}).get("p95"),
            row["recovery_seconds"],
            row["scaling_efficiency"],
        )
        lines.append(
            f"| {row['workers']} | "
            + " | ".join(
                f"{value:.3f}" if value is not None else "—" for value in values
            )
            + " |"
        )
    lines += [
        "",
        "![Throughput and observed queue wait](comparison.png)",
        "",
        "[Raw observations](results.json) · [CSV summary](summary.csv)",
        "",
    ]
    (directory / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print(
        f"Report saved to {directory.relative_to(ROOT) if directory.is_relative_to(ROOT) else directory}",
        flush=True,
    )


def chart(output, rows):
    from matplotlib import pyplot as plt

    plt.switch_backend("Agg")
    ticks = [str(item["workers"]) for item in rows]
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.6), layout="constrained")
    for axis, title, key, units in (
        (axes[0], "Task throughput", "tasks_per_second", "Successful tasks per second"),
        (axes[1], "Queue wait p95", "queue_wait_seconds", "Seconds"),
    ):
        values = [item["measurements"][key] for item in rows]
        if key == "queue_wait_seconds":
            values = [value["p95"] if value else None for value in values]
        points = [
            (label, value)
            for label, value in zip(ticks, values, strict=True)
            if value is not None
        ]
        if points:
            names, numbers = zip(*points, strict=True)
            bars = axis.bar(names, numbers, color="#4e46a9", width=0.55)
            axis.bar_label(bars, fmt="%.2f", padding=3)
            axis.set_ylim(0, max(numbers) * 1.2 or 1)
        else:
            axis.text(
                0.5, 0.5, "No observations", transform=axis.transAxes, ha="center"
            )
        axis.set(title=title, xlabel="Workers", ylabel=units)
    fig.savefig(output / "comparison.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(required=True, dest="action")
    setup = actions.add_parser("up")
    setup.add_argument("--workers", type=int, choices=(1, 2, 4), default=2)
    setup.add_argument("--console", action="store_true")
    actions.add_parser("down")
    for operation in ("grant", "revoke"):
        admin = actions.add_parser(operation)
        admin.add_argument("user_id", type=UUID)
    bench = actions.add_parser("run")
    bench.add_argument(
        "--workers", nargs="+", type=int, choices=(1, 2, 4), default=[1, 2, 4]
    )
    bench.add_argument("--tasks", type=int, choices=(100, 1000, 10000), default=100)
    bench.add_argument("--per-workflow", type=int, choices=(20, 50, 100), default=50)
    bench.add_argument(
        "--topology", choices=("parallel", "sequential"), default="parallel"
    )
    bench.add_argument(
        "--scenario",
        choices=("baseline", "network_delay", "failure", "timeout", "retry_exhaustion"),
        default="baseline",
    )
    bench.add_argument("--delay-ms", type=int, default=150)
    bench.add_argument("--deadline", type=int, default=300)
    bench.add_argument("--confirm", default="")
    bench.add_argument("--fault", choices=("worker", "scheduler"))
    bench.add_argument("--confirm-fault", action="store_true")
    bench.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.action == "up":
        up(options.workers, build=True, console=options.console)
        print(f"Lab API at {origin()}")
    elif options.action == "down":
        compose("--profile", "console", "down")
    elif options.action in {"grant", "revoke"}:
        grant(options.user_id, options.action)
    else:
        if options.tasks >= 1000 and options.confirm != f"RUN {options.tasks}":
            parser.error(f"For a high-load trial pass --confirm 'RUN {options.tasks}'.")
        if options.fault and not options.confirm_fault:
            parser.error(
                "Fault experiments require --confirm-fault and operate only on the dedicated lab project."
            )
        if (ROOT / options.output / "results.json").exists():
            parser.error("Choose a new output directory.")
        hardware = host_metadata()
        trials = []
        for index, workers in enumerate(options.workers):
            up(workers, build=index == 0)
            trial = measure(options, workers)
            trials.append(trial)
            print(
                f"Workers {workers} · {trial['reported_status']} · {trial['measurements']['tasks_per_second']:.2f} successful tasks/s",
                flush=True,
            )
        save_report(options.output, trials, hardware)
        if options.fault and any(not trial["fault_at"] for trial in trials):
            sys.exit(
                "The requested fault did not occur during an active task. Results contain the observed workload only."
            )


if __name__ == "__main__":
    main()
