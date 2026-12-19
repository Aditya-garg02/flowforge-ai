import json
import re
from typing import Literal

from pydantic import Field, JsonValue, field_validator

from app.engine.contracts import Contract, Identifier, Problem
from app.engine.registry import (
    ArrayOutput,
    ArrayValue,
    NodeContext,
    NodeKind,
    OneValue,
    SwitchOutput,
    ValueOutput,
)

MISSING = object()


def pointer(value: JsonValue, path: str):
    if not path:
        return value
    for token in path[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif (
            isinstance(value, list)
            and re.fullmatch(r"0|[1-9][0-9]{0,8}", key)
            and int(key) < len(value)
        ):
            value = value[int(key)]
        else:
            return MISSING
    return value


def valid_pointer(path: str) -> str:
    if len(path) > 256 or (path and (not path.startswith("/") or re.search(r"~(?![01])", path))):
        raise ValueError("Use a JSON Pointer such as /items/0/name")
    return path


class SwitchConfig(Contract):
    path: str = Field(default="", description="JSON Pointer to the value to match")
    cases: dict[Identifier, str | int | float | bool | None] = Field(
        min_length=1, max_length=12, description="Map branch names to exact scalar values"
    )

    _pointer = field_validator("path")(valid_pointer)

    @field_validator("cases")
    @classmethod
    def reserve_default(cls, cases):
        if "default" in cases or len({(type(item), item) for item in cases.values()}) != len(cases):
            raise ValueError("Use distinct match values and reserve the default branch")
        return cases


class MappingConfig(Contract):
    fields: dict[Identifier, str] = Field(
        min_length=1, max_length=30, description="Map result keys to JSON Pointers in each row"
    )

    @field_validator("fields")
    @classmethod
    def check_paths(cls, fields):
        for path in fields.values():
            valid_pointer(path)
        return fields


class SortConfig(Contract):
    path: str = Field(default="", description="JSON Pointer to a string or number in each element")
    direction: Literal["ascending", "descending"] = "ascending"

    _pointer = field_validator("path")(valid_pointer)


async def parse_json(_config: Contract, inputs: OneValue, _context: NodeContext) -> ValueOutput:
    text = inputs.values[0]
    if not isinstance(text, str):
        raise Problem("node_input_type", "JSON parsing requires a string.")
    try:
        return ValueOutput(value=json.loads(text))
    except (ValueError, RecursionError) as exc:
        raise Problem("node_json_parse", "The input is not valid JSON text.") from exc


async def switch(config: SwitchConfig, inputs: OneValue, _context: NodeContext) -> SwitchOutput:
    value = inputs.values[0]
    selected = pointer(value, config.path)
    branch = next(
        (
            name
            for name, expected in config.cases.items()
            if type(selected) is type(expected) and selected == expected
        ),
        "default",
    )
    return SwitchOutput(value=value, branch=branch)


async def map_data(config: MappingConfig, inputs: ArrayValue, _context: NodeContext) -> ArrayOutput:
    rows = []
    for item in inputs.values[0]:
        row = {}
        for key, path in config.fields.items():
            value = pointer(item, path)
            row[key] = None if value is MISSING else value
        rows.append(row)
    return ArrayOutput(value=rows)


async def sort_data(config: SortConfig, inputs: ArrayValue, _context: NodeContext) -> ArrayOutput:
    keyed = [(pointer(item, config.path), item) for item in inputs.values[0]]
    keys = [key for key, _ in keyed]
    if not (
        all(type(key) in (int, float) for key in keys) or all(isinstance(key, str) for key in keys)
    ):
        raise Problem(
            "invalid_sort_key", "Sort keys must be all strings or all numbers and must be present."
        )
    return ArrayOutput(
        value=[
            item
            for _, item in sorted(
                keyed, key=lambda pair: pair[0], reverse=config.direction == "descending"
            )
        ]
    )


DATA_NODES = {
    "json_parser": NodeKind(
        Contract,
        OneValue,
        ValueOutput,
        parse_json,
        label="JSON Parser",
        description="Parse a JSON string into structured data.",
    ),
    "switch": NodeKind(
        SwitchConfig,
        OneValue,
        SwitchOutput,
        switch,
        label="Switch",
        category="Logic",
        description="Select a named branch using an exact match or the default branch.",
        branches=lambda config: (*config.cases, "default"),
    ),
    "data_mapping": NodeKind(
        MappingConfig,
        ArrayValue,
        ArrayOutput,
        map_data,
        label="Data Mapping",
        description="Select and rename fields in every array element. Missing fields become null.",
    ),
    "sorting": NodeKind(
        SortConfig,
        ArrayValue,
        ArrayOutput,
        sort_data,
        label="Sorting",
        description="Stably sort an array by a string or numeric field.",
    ),
}
