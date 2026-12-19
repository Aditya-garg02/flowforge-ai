from datetime import timedelta
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import EmailStr, Field
from sqlalchemy import select, update

from app.api.dependencies import (
    CurrentUser,
    Db,
    Token,
    WorkspaceAccess,
    WorkspaceAdmin,
    require_mutation,
)
from app.core.database import utc_now
from app.core.errors import ApiError
from app.core.security import digest
from app.models import (
    ApiKey,
    ApiUsage,
    AuditEvent,
    Membership,
    User,
    UserSession,
    Workspace,
    WorkspaceInvitation,
)
from app.schemas import Input, Name, WorkspaceView
from app.services.access import SCOPES, Scope, audit

router = APIRouter(tags=["Workspace administration"])
WS = "/workspaces/{workspace_id}"
MUTATE = [Depends(require_mutation)]
MemberRole = Literal["admin", "editor", "operator", "viewer"]
Page = Annotated[int, Query(ge=0, le=100000)]


class TeamInput(Input):
    name: Name


class MemberInput(Input):
    role: MemberRole


class InviteInput(MemberInput):
    email: EmailStr = Field(max_length=254)


class InvitationCode(Input):
    code: str = Field(min_length=43, max_length=43)


class KeyInput(Input):
    name: Name
    scopes: list[Scope] = Field(min_length=1, max_length=len(SCOPES))
    expires_in_days: int = Field(default=30, ge=1, le=365)


@router.post("/workspaces", status_code=201, dependencies=MUTATE)
def create_team(payload: TeamInput, db: Db, user: CurrentUser) -> WorkspaceView:
    workspace = Workspace(name=payload.name, kind="team")
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    audit(db, workspace.id, user.id, "workspace.created", workspace.id, workspace.name)
    db.commit()
    return WorkspaceView(id=workspace.id, name=workspace.name, kind=workspace.kind, role="owner")


def lock_team(db, membership):
    workspace = db.get(Workspace, membership.workspace_id, with_for_update=True)
    current = db.get(
        Membership, (membership.workspace_id, membership.user_id), populate_existing=True
    )
    if current is None or current.role not in {"owner", "admin"}:
        raise ApiError(403, "workspace_admin_required", "Owner or admin permission is required.")
    if workspace.kind != "team":
        raise ApiError(409, "team_workspace_required", "Members can be managed in team workspaces.")
    return current


@router.get(f"{WS}/members")
def members(db: Db, access: WorkspaceAccess):
    result = db.execute(
        select(User.id, User.display_name, User.email, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == access.workspace_id)
        .order_by(Membership.created_at, User.id)
        .limit(250)
    )
    return [dict(row._mapping) for row in result]


def invitation_view(item):
    return {
        "id": item.id,
        "email": item.email,
        "role": item.role,
        "expires_at": item.expires_at,
        "accepted_at": item.accepted_at,
        "revoked_at": item.revoked_at,
        "created_at": item.created_at,
    }


@router.get(f"{WS}/invitations")
def invitations(db: Db, access: WorkspaceAdmin):
    return [
        invitation_view(row)
        for row in db.scalars(
            select(WorkspaceInvitation)
            .where(WorkspaceInvitation.workspace_id == access.workspace_id)
            .order_by(WorkspaceInvitation.created_at.desc(), WorkspaceInvitation.id)
            .limit(100)
        )
    ]


@router.post(f"{WS}/invitations", status_code=201, dependencies=MUTATE)
def invite(payload: InviteInput, db: Db, access: WorkspaceAdmin):
    access = lock_team(db, access)
    if payload.role == "admin" and access.role != "owner":
        raise ApiError(403, "owner_required", "Only an owner can invite an admin.")
    email, now = payload.email.casefold(), utc_now()
    if db.scalar(
        select(Membership.user_id)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == access.workspace_id, User.email == email)
    ):
        raise ApiError(409, "already_member", "This account already belongs to the workspace.")
    db.execute(
        update(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.workspace_id == access.workspace_id,
            WorkspaceInvitation.email == email,
            WorkspaceInvitation.accepted_at.is_(None),
            WorkspaceInvitation.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    code = token_urlsafe(32)
    row = WorkspaceInvitation(
        workspace_id=access.workspace_id,
        email=email,
        role=payload.role,
        token_hash=digest(code),
        expires_at=now + timedelta(days=3),
    )
    db.add(row)
    db.flush()
    audit(db, access.workspace_id, access.user_id, "invitation.issued", row.id, email)
    db.commit()
    return {**invitation_view(row), "code": code}


@router.delete(f"{WS}/invitations/{{invitation_id}}", status_code=204, dependencies=MUTATE)
def revoke_invite(invitation_id: UUID, db: Db, access: WorkspaceAdmin):
    access = lock_team(db, access)
    row = db.scalar(
        select(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.id == invitation_id,
            WorkspaceInvitation.workspace_id == access.workspace_id,
        )
        .with_for_update()
    )
    if row is None:
        raise ApiError(404, "invitation_not_found", "Invitation not found.")
    if row.role == "admin" and access.role != "owner":
        raise ApiError(403, "owner_required", "Only an owner can revoke an admin invitation.")
    if not row.revoked_at and not row.accepted_at:
        row.revoked_at = utc_now()
        audit(db, access.workspace_id, access.user_id, "invitation.revoked", row.id, row.email)
    db.commit()


@router.post("/invitations/accept", dependencies=MUTATE)
def accept(payload: InvitationCode, db: Db, user: CurrentUser):
    hashed = digest(payload.code)
    workspace_id = db.scalar(
        select(WorkspaceInvitation.workspace_id).where(WorkspaceInvitation.token_hash == hashed)
    )
    if workspace_id is None:
        raise ApiError(
            404, "invitation_unavailable", "This invitation is unavailable for this account."
        )
    workspace = db.get(Workspace, workspace_id, with_for_update=True)
    row = db.scalar(
        select(WorkspaceInvitation)
        .where(WorkspaceInvitation.token_hash == hashed)
        .with_for_update()
    )
    if row.email != user.email or row.revoked_at or row.accepted_at or row.expires_at <= utc_now():
        raise ApiError(
            404, "invitation_unavailable", "This invitation is unavailable for this account."
        )
    if db.get(Membership, (workspace.id, user.id)) is None:
        db.add(Membership(workspace_id=workspace.id, user_id=user.id, role=row.role))
    row.accepted_at = utc_now()
    audit(db, workspace.id, user.id, "invitation.accepted", row.id, user.email)
    db.commit()
    return {"workspace_id": workspace.id, "name": workspace.name}


def member_to_change(db, access, member_id, target=None):
    access = lock_team(db, access)
    member = db.get(Membership, (access.workspace_id, member_id), with_for_update=True)
    if member is None:
        raise ApiError(404, "member_not_found", "Workspace member not found.")
    if member.role == "owner" or (
        access.role != "owner" and (member.role == "admin" or target == "admin")
    ):
        raise ApiError(
            403, "role_change_denied", "This membership is protected from the requested change."
        )
    return member


@router.patch(f"{WS}/members/{{member_id}}", dependencies=MUTATE)
def change_member(member_id: UUID, payload: MemberInput, db: Db, access: WorkspaceAdmin):
    member = member_to_change(db, access, member_id, payload.role)
    member.role = payload.role
    audit(db, access.workspace_id, access.user_id, "membership.updated", member_id, payload.role)
    db.commit()
    return {"role": member.role}


@router.delete(f"{WS}/members/{{member_id}}", status_code=204, dependencies=MUTATE)
def remove_member(member_id: UUID, db: Db, access: WorkspaceAdmin):
    db.delete(member_to_change(db, access, member_id))
    db.execute(
        update(ApiKey)
        .where(
            ApiKey.workspace_id == access.workspace_id,
            ApiKey.issuer_id == member_id,
            ApiKey.revoked_at.is_(None),
        )
        .values(revoked_at=utc_now())
    )
    audit(
        db, access.workspace_id, access.user_id, "membership.removed", member_id, "Member removed"
    )
    db.commit()


@router.get(f"{WS}/audit")
def audits(db: Db, access: WorkspaceAdmin, offset: Page = 0):
    rows = db.execute(
        select(
            AuditEvent.id,
            AuditEvent.action,
            AuditEvent.created_at,
            AuditEvent.resource_name,
            AuditEvent.resource_id,
            User.display_name.label("actor"),
        )
        .outerjoin(User, AuditEvent.actor_id == User.id)
        .where(AuditEvent.workspace_id == access.workspace_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
        .offset(offset)
        .limit(50)
    )
    return [dict(row._mapping) for row in rows]


def key_view(key):
    return {
        "id": key.id,
        "name": key.name,
        "prefix": key.prefix,
        "scopes": key.scopes,
        "created_at": key.created_at,
        "expires_at": key.expires_at,
        "revoked_at": key.revoked_at,
    }


@router.get(f"{WS}/api-keys")
def keys(db: Db, access: WorkspaceAdmin):
    return {
        "scopes": SCOPES,
        "keys": [
            key_view(item)
            for item in db.scalars(
                select(ApiKey)
                .where(ApiKey.workspace_id == access.workspace_id)
                .order_by(ApiKey.created_at.desc())
                .limit(100)
            )
        ],
    }


@router.post(f"{WS}/api-keys", status_code=201, dependencies=MUTATE)
def create_key(payload: KeyInput, db: Db, access: WorkspaceAdmin):
    secret = "ffk_" + token_urlsafe(32)
    row = ApiKey(
        workspace_id=access.workspace_id,
        issuer_id=access.user_id,
        name=payload.name,
        prefix=secret[:12],
        token_hash=digest(secret),
        scopes=list(dict.fromkeys(payload.scopes)),
        expires_at=utc_now() + timedelta(days=payload.expires_in_days),
    )
    db.add(row)
    db.flush()
    audit(db, access.workspace_id, access.user_id, "api_key.created", row.id, row.name)
    db.commit()
    return {**key_view(row), "secret": secret}


@router.delete(f"{WS}/api-keys/{{key_id}}", status_code=204, dependencies=MUTATE)
def revoke_key(key_id: UUID, db: Db, access: WorkspaceAdmin):
    key = db.scalar(
        select(ApiKey)
        .where(ApiKey.id == key_id, ApiKey.workspace_id == access.workspace_id)
        .with_for_update()
    )
    if key is None:
        raise ApiError(404, "api_key_not_found", "API key not found.")
    if key.revoked_at is None:
        key.revoked_at = utc_now()
        audit(db, access.workspace_id, access.user_id, "api_key.revoked", key.id, key.name)
    db.commit()


@router.get(f"{WS}/api-usage")
def usage(db: Db, access: WorkspaceAdmin, offset: Page = 0):
    rows = db.execute(
        select(
            ApiUsage.id,
            ApiUsage.route,
            ApiUsage.status,
            ApiUsage.method,
            ApiUsage.duration_ms,
            ApiUsage.created_at,
            ApiKey.name.label("key_name"),
        )
        .join(ApiKey, ApiUsage.key_id == ApiKey.id)
        .where(ApiKey.workspace_id == access.workspace_id)
        .order_by(ApiUsage.created_at.desc(), ApiUsage.id)
        .offset(offset)
        .limit(50)
    )
    return [dict(row._mapping) for row in rows]


def session_id(row):
    return digest(f"flowforge-session-id:{row.token_hash}")


@router.get("/auth/sessions")
def sessions(db: Db, user: CurrentUser, token: Token):
    return [
        {
            "id": session_id(row),
            "current": row.token_hash == digest(token),
            "created_at": row.created_at,
            "expires_at": row.expires_at,
        }
        for row in db.scalars(
            select(UserSession)
            .where(UserSession.user_id == user.id, UserSession.expires_at > utc_now())
            .order_by(UserSession.created_at.desc())
        )
    ]


@router.delete("/auth/sessions/{target}", status_code=204, dependencies=MUTATE)
def revoke_session(target: str, db: Db, user: CurrentUser):
    row = next(
        (
            item
            for item in db.scalars(select(UserSession).where(UserSession.user_id == user.id))
            if session_id(item) == target
        ),
        None,
    )
    if row is None:
        raise ApiError(404, "session_not_found", "Session not found.")
    db.delete(row)
    db.commit()
