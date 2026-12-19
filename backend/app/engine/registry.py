from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from annotated_types import MaxLen, MinLen
from pydantic import Field, JsonValue

from app.engine.contracts import Contract, Problem

LogLevel = Literal["info", "warning", "error"]


class HttpTransport(Protocol):
    async def request(
        self,
        url: str,
        method: str,
        response_format: str,
        body: JsonValue,
        *,
        headers: dict[str, str] | None = None,
        form: dict[str, str] | None = None,
        file: tuple[str, bytes, str] | None = None,
    ) -> dict[str, JsonValue]: ...


class Resources(Protocol):
    async def read(self, file_id: str) -> tuple[dict[str, JsonValue], bytes]: ...
    async def write(self, name: str, content: bytes) -> dict[str, JsonValue]: ...
    def credential(self, reference: str, kind: str) -> Contract: ...


class AiTransport(Protocol):
    async def ask(
        self, provider: str, model: str, instruction: str, data: JsonValue, schema: dict
    ) -> dict: ...


@dataclass(frozen=True)
class NodeContext:
    workflow_input: dict[str, JsonValue]
    http: HttpTransport
    log: Callable[[LogLevel, str, str], Awaitable[None]]
    resources: Resources | None = None
    ai: AiTransport | None = None

    def workspace_resources(self) -> Resources:
        if self.resources is None:
            raise Problem("workspace_required", "This node requires a workspace execution.")
        return self.resources


class Values(Contract):
    values: list[JsonValue] = Field(max_length=512)

    @classmethod
    def accepts_connections(cls, count: int) -> bool:
        return all(
            count >= bound.min_length if isinstance(bound, MinLen) else count <= bound.max_length
            for bound in cls.model_fields["values"].metadata
            if isinstance(bound, MinLen | MaxLen)
        )


class OneValue(Values):
    values: list[JsonValue] = Field(min_length=1, max_length=1)


class ArrayValue(Values):
    values: list[list[JsonValue]] = Field(min_length=1, max_length=1)


class OptionalValue(Values):
    values: list[JsonValue] = Field(max_length=1)


class NoValues(Values):
    values: list[JsonValue] = Field(max_length=0)


class MergeValues(Values):
    values: list[JsonValue] = Field(min_length=1, max_length=512)


class ValueOutput(Contract):
    value: JsonValue


class ObjectOutput(ValueOutput):
    value: dict[str, JsonValue]


class ArrayOutput(ValueOutput):
    value: list[JsonValue]


class NumberOutput(ValueOutput):
    value: int | float


class BranchOutput(ValueOutput):
    matched: bool


class SwitchOutput(ValueOutput):
    branch: str


class HttpOutput(ValueOutput):
    status: int
    content_type: str | None


@dataclass(frozen=True)
class NodeKind[Config: Contract, Inputs: Values, Output: Contract]:
    config_schema: type[Config]
    input_schema: type[Inputs]
    output_schema: type[Output]
    execute: Callable[[Config, Inputs, NodeContext], Awaitable[Output]]
    queue: Literal["compute", "http"] = "compute"
    replay_safe: Callable[[Config], bool] = lambda _config: True
    label: str = ""
    category: str = "Data"
    description: str = ""
    testable: bool = True
    enabled: bool = True
    trigger: Literal["manual", "webhook", "schedule"] | None = None
    branches: Callable[[Config], tuple[str, ...]] | None = None
