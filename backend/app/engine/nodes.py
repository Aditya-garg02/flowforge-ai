import asyncio
import json
import math
from typing import Literal

from pydantic import Field, JsonValue, field_validator

from app.engine.contracts import Contract, Problem
from app.engine.http import checked_url
from app.engine.library.ai import AI_NODES
from app.engine.library.connections import CONNECTION_NODES
from app.engine.library.data import DATA_NODES, MISSING, pointer, valid_pointer
from app.engine.library.files import FILE_NODES
from app.engine.library.integrations import INTEGRATION_NODES
from app.engine.registry import (
    ArrayOutput,
    ArrayValue,
    BranchOutput,
    HttpOutput,
    LogLevel,
    MergeValues,
    NodeContext,
    NodeKind,
    NoValues,
    NumberOutput,
    ObjectOutput,
    OneValue,
    OptionalValue,
    ValueOutput,
)


class Pointer(Contract):
    path: str = Field(default="", max_length=256)

    _pointer = field_validator("path")(valid_pointer)


class Predicate(Pointer):
    operator: Literal["exists", "eq", "ne", "gt", "gte", "lt", "lte"] = "exists"
    value: str | int | float | bool | None = None

    def matches(self, source: JsonValue) -> bool:
        actual = pointer(source, self.path)
        if self.operator == "exists":
            return actual is not MISSING
        if actual is MISSING:
            return False
        expected = self.value
        numbers = type(actual) in (int, float) and type(expected) in (int, float)
        if self.operator in {"eq", "ne"}:
            equal = (numbers or type(actual) is type(expected)) and actual == expected
            return equal if self.operator == "eq" else not equal
        if not numbers and not (isinstance(actual, str) and isinstance(expected, str)):
            return False
        if self.operator == "gt":
            return actual > expected
        if self.operator == "gte":
            return actual >= expected
        if self.operator == "lt":
            return actual < expected
        return actual <= expected


class HttpConfig(Contract):
    url: str = Field(max_length=2048)
    method: Literal["GET", "POST"] = "GET"
    response_format: Literal["json", "text"] = "json"

    @field_validator("url")
    @classmethod
    def https_url(cls, url: str) -> str:
        try:
            return str(checked_url(url))
        except Problem as exc:
            raise ValueError(exc.message) from exc


class TransformConfig(Contract):
    operation: Literal["identity", "uppercase", "lowercase", "trim", "number"] = "identity"


class MergeConfig(Contract):
    strategy: Literal["array", "object"] = "array"


class DelayConfig(Contract):
    seconds: float = Field(default=1, ge=0, le=60)


class JsonConfig(Pointer):
    operation: Literal["select", "parse", "stringify"] = "select"


class AggregateConfig(Contract):
    operation: Literal["count", "sum", "min", "max", "average"] = "count"


class LogConfig(Contract):
    message: str = Field(min_length=1, max_length=300)
    level: LogLevel = "info"


class ScheduleConfig(Contract):
    interval_seconds: int = Field(
        default=300,
        ge=10,
        le=86400,
        description="Seconds between firings of this published trigger",
    )


async def manual(_config: Contract, _inputs: NoValues, context: NodeContext) -> ObjectOutput:
    return ObjectOutput(value=context.workflow_input)


async def http(config: HttpConfig, inputs: OptionalValue, context: NodeContext) -> HttpOutput:
    body = inputs.values[0] if inputs.values else None
    return HttpOutput.model_validate(
        await context.http.request(config.url, config.method, config.response_format, body)
    )


async def transform(
    config: TransformConfig, inputs: OneValue, _context: NodeContext
) -> ValueOutput:
    value = inputs.values[0]
    if config.operation == "identity":
        return ValueOutput(value=value)
    if config.operation == "number":
        if type(value) in (int, float):
            return ValueOutput(value=value)
        if isinstance(value, str):
            try:
                result = float(value)
                if math.isfinite(result):
                    return ValueOutput(value=result)
            except ValueError:
                pass
        raise Problem("node_input_type", "Number transformation requires a number or numeric text.")
    if not isinstance(value, str):
        raise Problem("node_input_type", "Text transformation requires a string.")
    operation = {"uppercase": str.upper, "lowercase": str.lower, "trim": str.strip}[
        config.operation
    ]
    return ValueOutput(value=operation(value))


async def conditional(config: Predicate, inputs: OneValue, _context: NodeContext) -> BranchOutput:
    value = inputs.values[0]
    return BranchOutput(value=value, matched=config.matches(value))


async def filter_node(config: Predicate, inputs: ArrayValue, _context: NodeContext) -> ArrayOutput:
    return ArrayOutput(value=[item for item in inputs.values[0] if config.matches(item)])


async def merge(config: MergeConfig, inputs: MergeValues, _context: NodeContext) -> ValueOutput:
    if config.strategy == "array":
        return ValueOutput(value=inputs.values)
    merged: dict[str, JsonValue] = {}
    for value in inputs.values:
        if not isinstance(value, dict):
            raise Problem("node_input_type", "Object merge requires objects on every active input.")
        merged.update(value)
    return ValueOutput(value=merged)


async def delay(config: DelayConfig, inputs: OptionalValue, context: NodeContext) -> ValueOutput:
    await asyncio.sleep(config.seconds)
    return ValueOutput(value=inputs.values[0] if inputs.values else context.workflow_input)


async def json_transform(
    config: JsonConfig, inputs: OneValue, _context: NodeContext
) -> ValueOutput:
    value = inputs.values[0]
    if config.operation == "parse":
        if not isinstance(value, str):
            raise Problem("node_input_type", "JSON parsing requires a string.")
        try:
            value = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise Problem("node_json_parse", "The input is not valid JSON text.") from exc
    selected = pointer(value, config.path)
    if selected is MISSING:
        raise Problem(
            "node_path_missing", "The JSON Pointer does not identify a value in the input."
        )
    if config.operation == "stringify":
        selected = json.dumps(selected, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return ValueOutput(value=selected)


async def aggregate(
    config: AggregateConfig, inputs: ArrayValue, _context: NodeContext
) -> NumberOutput:
    values = inputs.values[0]
    if config.operation == "count":
        return NumberOutput(value=len(values))
    if any(type(value) not in (int, float) for value in values):
        raise Problem("node_input_type", "Numeric aggregation requires an array of numbers.")
    if not values and config.operation != "sum":
        raise Problem("node_input_empty", "This aggregation requires at least one number.")
    operation = {
        "sum": sum,
        "min": min,
        "max": max,
        "average": lambda items: sum(items) / len(items),
    }[config.operation]
    return NumberOutput(value=operation(values))


async def logging_node(
    config: LogConfig, inputs: OptionalValue, context: NodeContext
) -> ValueOutput:
    await context.log(config.level, "node.message", config.message)
    return ValueOutput(value=inputs.values[0] if inputs.values else context.workflow_input)


class ApprovalConfig(Contract):
    prompt: str = Field(min_length=1, max_length=250)


async def human_approval(
    _config: ApprovalConfig, _inputs: OptionalValue, _context: NodeContext
) -> ValueOutput:
    raise Problem("approval_required", "A human approval can only be resolved by the scheduler.")


BUILTINS: dict[str, NodeKind] = {
    "human_approval": NodeKind(
        ApprovalConfig,
        OptionalValue,
        ValueOutput,
        human_approval,
        label="Human Approval",
        category="Logic",
        testable=False,
        description="Wait for an authorized workspace member before releasing the connected value.",
    ),
    "manual_trigger": NodeKind(
        Contract,
        NoValues,
        ObjectOutput,
        manual,
        label="Manual Trigger",
        category="Triggers",
        trigger="manual",
        description="Start from values supplied in the execution dialog.",
    ),
    "webhook_trigger": NodeKind(
        Contract,
        NoValues,
        ObjectOutput,
        manual,
        label="Webhook Trigger",
        category="Triggers",
        trigger="webhook",
        testable=False,
        description="Start from a bearer-authenticated JSON request. Enable the trigger on a published version.",
    ),
    "schedule_trigger": NodeKind(
        ScheduleConfig,
        NoValues,
        ObjectOutput,
        manual,
        label="Schedule Trigger",
        category="Triggers",
        trigger="schedule",
        testable=False,
        description="Start recurring interval runs from a published version's trigger settings.",
    ),
    "http_request": NodeKind(
        HttpConfig,
        OptionalValue,
        HttpOutput,
        http,
        queue="http",
        replay_safe=lambda config: config.method == "GET",
        label="HTTP Request",
        category="HTTP",
        testable=False,
        description="Make a guarded HTTPS request and emit its response.",
    ),
    "data_transform": NodeKind(
        TransformConfig,
        OneValue,
        ValueOutput,
        transform,
        label="Data Transformation",
        description="Apply a predefined text or number operation.",
    ),
    "conditional": NodeKind(
        Predicate,
        OneValue,
        BranchOutput,
        conditional,
        label="If / Else",
        category="Logic",
        description="Select the true or false branch using a predicate.",
    ),
    "filter": NodeKind(
        Predicate,
        ArrayValue,
        ArrayOutput,
        filter_node,
        label="Filter",
        category="Logic",
        description="Keep array elements that match a predicate.",
    ),
    "merge": NodeKind(
        MergeConfig,
        MergeValues,
        ValueOutput,
        merge,
        label="Merge",
        category="Logic",
        description="Combine successful branch outputs in connection order.",
    ),
    "delay": NodeKind(
        DelayConfig,
        OptionalValue,
        ValueOutput,
        delay,
        label="Delay",
        category="Logic",
        description="Wait for a bounded interval, then forward the input.",
    ),
    "json_transform": NodeKind(
        JsonConfig,
        OneValue,
        ValueOutput,
        json_transform,
        label="JSON Transformation",
        description="Select, parse, or stringify JSON using an optional pointer.",
    ),
    "aggregate": NodeKind(
        AggregateConfig,
        ArrayValue,
        NumberOutput,
        aggregate,
        label="Data Aggregation",
        description="Count elements or calculate a numeric aggregate.",
    ),
    "logging": NodeKind(
        LogConfig,
        OptionalValue,
        ValueOutput,
        logging_node,
        label="Logging",
        category="Logic",
        description="Write a node log and forward the input.",
    ),
    **DATA_NODES,
    **FILE_NODES,
    **CONNECTION_NODES,
    **AI_NODES,
    **INTEGRATION_NODES,
}
