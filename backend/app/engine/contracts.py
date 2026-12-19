import json
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
JsonType = Literal["any", "null", "boolean", "number", "string", "array", "object"]
DATA_LIMIT = 128 * 1024


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class NodeSpec(Contract):
    id: Identifier
    type: Identifier
    config: dict[str, JsonValue] = Field(default_factory=dict)
    priority: int = Field(default=0, ge=-100, le=100)
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    retries: int = Field(default=0, ge=0, le=3)
    label: str | None = Field(default=None, max_length=64)


class Edge(Contract):
    source: Identifier
    target: Identifier
    port: Identifier = "value"
    when: bool | Identifier | None = None


class FieldSpec(Contract):
    type: JsonType = "any"
    required: bool = True


class OutputSpec(FieldSpec):
    node: Identifier
    port: Identifier = "value"


class Position(Contract):
    x: float = Field(ge=-100_000, le=100_000)
    y: float = Field(ge=-100_000, le=100_000)


class DraftGraph(Contract):
    nodes: list[NodeSpec] = Field(default_factory=list, max_length=150)
    edges: list[Edge] = Field(default_factory=list, max_length=512)
    input_schema: dict[Identifier, FieldSpec] = Field(default_factory=dict, max_length=64)
    output_schema: dict[Identifier, OutputSpec] = Field(default_factory=dict, max_length=64)
    layout: dict[Identifier, Position] = Field(default_factory=dict, max_length=150)


class Definition(DraftGraph):
    nodes: list[NodeSpec] = Field(min_length=1, max_length=150)


@dataclass
class Problem(Exception):
    code: str
    message: str
    retryable: bool = False
    nodes: tuple[str, ...] = ()

    def __str__(self) -> str:
        return self.message

    def payload(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def validate_json(value: JsonValue, limit: int = DATA_LIMIT) -> None:
    size = 0
    try:
        for chunk in json.JSONEncoder(
            ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).iterencode(value):
            size += len(chunk.encode("utf-8"))
            if size > limit:
                raise Problem("payload_limit", f"JSON data exceeds {limit} bytes.")
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise Problem("invalid_json", "Use valid UTF-8 JSON with finite numbers.") from exc

    def check(item: JsonValue, depth: int) -> None:
        if depth > 32:
            raise Problem("payload_limit", "JSON data exceeds 32 levels of nesting.")
        if isinstance(item, str) and "\x00" in item:
            raise Problem("invalid_json", "JSON strings cannot contain null characters.")
        if isinstance(item, dict):
            for key, child in item.items():
                check(key, depth + 1)
                check(child, depth + 1)
        elif isinstance(item, list):
            for child in item:
                check(child, depth + 1)

    check(value, 0)


def has_type(value: JsonValue, expected: JsonType) -> bool:
    if expected == "any":
        return True
    if expected == "number":
        return type(value) in (int, float)
    return (
        type(value)
        is {
            "null": type(None),
            "boolean": bool,
            "string": str,
            "array": list,
            "object": dict,
        }[expected]
    )


def validate_input(definition: Definition, values: dict[str, JsonValue]) -> None:
    validate_json(values, limit=64 * 1024)
    if values.keys() - definition.input_schema.keys():
        raise Problem("unexpected_input", "Workflow input contains undeclared fields.")
    for name, field in definition.input_schema.items():
        if name not in values:
            if field.required:
                raise Problem("missing_input", f"Workflow input '{name}' is required.")
        elif not has_type(values[name], field.type):
            raise Problem("invalid_input_type", f"Workflow input '{name}' must be {field.type}.")


def workflow_output(
    definition: Definition, outputs: dict[str, dict[str, JsonValue]]
) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for name, field in definition.output_schema.items():
        output = outputs.get(field.node, {})
        if field.port not in output:
            if field.required:
                raise Problem(
                    "missing_output", f"Required workflow output '{name}' was not produced."
                )
        elif not has_type(output[field.port], field.type):
            raise Problem("invalid_output_type", f"Workflow output '{name}' must be {field.type}.")
        else:
            result[name] = output[field.port]
    validate_json(result)
    return result
