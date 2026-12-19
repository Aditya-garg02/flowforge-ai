from math import ceil
from urllib.parse import quote
from uuid import UUID

from celery import Celery
from kombu import Queue

from app.core.config import Settings

TASK_NAME = "flowforge.execute_attempt"
QUEUES = ("compute", "http")


def create_celery(settings: Settings) -> Celery:
    if settings.engine_broker_url:
        url = settings.engine_broker_url.get_secret_value()
        if not url.startswith(("redis://", "rediss://")):
            raise ValueError("ENGINE_BROKER_URL must refer to Redis")
    else:
        password = (
            quote(settings.redis_password.get_secret_value(), safe="")
            if settings.redis_password
            else ""
        )
        auth = f":{password}@" if password else ""
        url = f"redis://{auth}{settings.redis_host}:{settings.redis_port}/1"
    app = Celery("flowforge", broker=url)
    app.conf.update(
        task_default_queue="compute",
        task_queues=tuple(Queue(name, routing_key=name) for name in QUEUES),
        task_create_missing_queues=False,
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_cancel_long_running_tasks_on_connection_loss=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_connection_timeout=3,
        broker_transport_options={
            "queue_order_strategy": "priority",
            "priority_steps": list(range(10)),
            "visibility_timeout": 300,
            "socket_timeout": 3,
            "socket_connect_timeout": 3,
            "global_keyprefix": "flowforge:",
        },
        worker_enable_remote_control=False,
    )
    return app


def send(app: Celery, dispatch: UUID, queue: str, priority: int, timeout_seconds: float) -> None:
    app.send_task(
        TASK_NAME,
        args=[str(dispatch)],
        task_id=str(dispatch),
        queue=queue,
        priority=(100 - priority) * 9 // 200,
        time_limit=ceil(timeout_seconds) + 10,
        retry=False,
    )
