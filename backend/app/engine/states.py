from enum import StrEnum


class RunState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskState(StrEnum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
    RETRYING = "retrying"


RUN_TRANSITIONS = {
    RunState.PENDING: {RunState.RUNNING, RunState.PAUSED, RunState.CANCELLED},
    RunState.RUNNING: {RunState.PAUSED, RunState.SUCCEEDED, RunState.FAILED, RunState.CANCELLED},
    RunState.PAUSED: {RunState.RUNNING, RunState.PENDING, RunState.FAILED, RunState.CANCELLED},
}
TASK_TRANSITIONS = {
    TaskState.PENDING: {TaskState.READY, TaskState.SKIPPED, TaskState.CANCELLED},
    TaskState.READY: {TaskState.RUNNING, TaskState.SKIPPED, TaskState.CANCELLED},
    TaskState.RUNNING: {
        TaskState.SUCCEEDED,
        TaskState.FAILED,
        TaskState.CANCELLED,
        TaskState.RETRYING,
    },
    TaskState.RETRYING: {TaskState.READY, TaskState.FAILED, TaskState.CANCELLED},
}
TERMINAL_RUNS = frozenset(RunState) - RUN_TRANSITIONS.keys()
TERMINAL_TASKS = frozenset(TaskState) - TASK_TRANSITIONS.keys()


class InvalidTransition(ValueError):
    pass


def check_run(current: RunState, next_state: RunState) -> None:
    if (
        not isinstance(current, RunState)
        or not isinstance(next_state, RunState)
        or next_state not in RUN_TRANSITIONS.get(current, ())
    ):
        raise InvalidTransition(f"Run transition {current} → {next_state} is invalid.")


def check_task(current: TaskState, next_state: TaskState) -> None:
    if (
        not isinstance(current, TaskState)
        or not isinstance(next_state, TaskState)
        or next_state not in TASK_TRANSITIONS.get(current, ())
    ):
        raise InvalidTransition(f"Task transition {current} → {next_state} is invalid.")
