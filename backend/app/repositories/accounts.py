from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.models import Membership, User, UserSession, Workspace
from app.schemas import Identity, UserView, WorkspaceView


def user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def session_user(db: Session, token_hash: str) -> User | None:
    return db.scalar(
        select(User)
        .join(UserSession)
        .where(
            UserSession.token_hash == token_hash,
            UserSession.expires_at > utc_now(),
        )
    )


def revoke_session(db: Session, token_hash: str) -> None:
    db.execute(delete(UserSession).where(UserSession.token_hash == token_hash))


def membership(db: Session, workspace_id: UUID, user_id: UUID) -> Membership | None:
    return db.get(Membership, (workspace_id, user_id))


def identity(db: Session, user: User) -> Identity:
    rows = db.execute(
        select(Workspace.id, Workspace.name, Workspace.kind, Membership.role)
        .join(Membership)
        .where(Membership.user_id == user.id)
        .order_by(Workspace.created_at, Workspace.id)
    ).mappings()
    return Identity(
        user=UserView.model_validate(user),
        workspaces=[WorkspaceView.model_validate(row) for row in rows],
    )
