from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

Role = Literal["owner", "admin", "editor", "operator", "viewer"]
Action = Literal["workflow.created", "workflow.updated", "workflow.deleted"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Login(Input):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128, repr=False)

    @field_validator("email")
    @classmethod
    def canonical_email(cls, email: str) -> str:
        email = email.casefold()
        if len(email) > 254:
            raise ValueError("Email is too long")
        return email


class Register(Login):
    display_name: Name
    password: str = Field(min_length=12, max_length=128, repr=False)


class UserView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    display_name: str


class WorkspaceView(BaseModel):
    id: UUID
    name: str
    role: Role
    kind: Literal["personal", "team"] = "personal"


class Identity(BaseModel):
    user: UserView
    workspaces: list[WorkspaceView]


class WorkflowCreate(Input):
    name: Name
    description: Description = ""

    @field_validator("name", "description")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Text contains a null character")
        return value


class WorkflowUpdate(WorkflowCreate):
    name: Name = Field(default="", validate_default=False)


class WorkflowView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    name: str
    description: str
    created_at: datetime
    updated_at: datetime


class WorkflowList(BaseModel):
    items: list[WorkflowView]
    total: int
    offset: int
    limit: int


class ActivityDay(BaseModel):
    date: date
    created: int = 0
    updated: int = 0
    deleted: int = 0


class EventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action: Action
    resource_id: UUID
    resource_name: str
    created_at: datetime


class DashboardView(BaseModel):
    total_workflows: int
    created_last_7_days: int
    updated_last_7_days: int
    activity: list[ActivityDay]
    recent_events: list[EventView]
