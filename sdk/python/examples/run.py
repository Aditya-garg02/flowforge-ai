"""Start an existing published workflow with a scoped key."""
import os
from uuid import uuid4

from flowforge import Client

client = Client(
    os.getenv("FLOWFORGE_URL", "http://127.0.0.1:8000"),
    os.environ["FLOWFORGE_WORKSPACE"],
    os.environ["FLOWFORGE_API_KEY"],
)
result = client.start(os.environ["FLOWFORGE_WORKFLOW"], inputs={}, idempotency_key=uuid4().hex)
print(result["id"], result["status"])
