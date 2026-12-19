"""Readiness load on the lab API and opt-in loopback HTTPS edge smoke load."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from locust import HttpUser, between, task
from locust.exception import StopUser


class HealthTraffic(HttpUser):
    wait_time = between(0.10, 0.35)

    def on_start(self):
        target = urlsplit(self.host)
        if (
            target.scheme != "http"
            or target.hostname not in {"127.0.0.1", "localhost"}
            or target.username
            or target.password
        ):
            raise StopUser("Use the loopback lab API.")
        self.client.trust_env = False
        response = self.client.get("/labz", name="lab designation", timeout=3)
        if (
            response.status_code != 200
            or response.json().get("environment") != "flowforge_lab"
        ):
            raise StopUser("This target is missing the lab designation.")

    @task(2)
    def readiness(self):
        self.client.get("/readyz", name="readiness", timeout=5)

    @task(1)
    def liveness(self):
        self.client.get("/healthz", name="liveness", timeout=5)


class ProductionEdgeTraffic(HttpUser):
    # Keep the default workload on the designated lab. Opt in with the exact
    # disposable production verification origin and its exported local CA.
    abstract = not bool(os.getenv("FLOWFORGE_PRODUCTION_LOAD_ORIGIN"))
    wait_time = between(0.10, 0.35)

    def on_start(self):
        target = urlsplit(self.host)
        ca = os.getenv("FLOWFORGE_PRODUCTION_LOAD_CA", "")
        if (
            target.scheme != "https"
            or target.hostname not in {"127.0.0.1", "localhost"}
            or target.username
            or target.password
            or self.host != os.getenv("FLOWFORGE_PRODUCTION_LOAD_ORIGIN")
            or not Path(ca).is_file()
        ):
            raise StopUser(
                "Use the isolated loopback production verification edge and its CA."
            )
        self.client.trust_env = False
        self.client.verify = ca
        response = self.client.get("/api/v1/auth/registration", timeout=5)
        if response.status_code != 200 or response.json().get("enabled") is not True:
            raise StopUser(
                "Open registration on the disposable verification stack is required."
            )

    @task(2)
    def registration_status(self):
        with self.client.get(
            "/api/v1/auth/registration",
            name="registration status",
            timeout=5,
            catch_response=True,
        ) as response:
            if (
                response.status_code == 200
                and response.json().get("enabled") is not True
            ):
                response.failure("Unexpected verification stack registration state")

    @task(1)
    def console(self):
        self.client.get("/", name="console document", timeout=5)
