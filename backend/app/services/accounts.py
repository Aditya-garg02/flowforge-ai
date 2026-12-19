from datetime import timedelta
from secrets import token_urlsafe

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.errors import ApiError
from app.core.security import digest, dummy_password, matches_password, passwords
from app.models import Membership, User, UserSession, Workspace
from app.repositories import accounts
from app.schemas import Login, Register


def register(db: Session, payload: Register) -> User:
    if "\x00" in payload.display_name:
        raise ApiError(422, "invalid_display_name", "Display name contains an invalid character.")
    user = User(
        email=payload.email,
        display_name=payload.display_name,
        password_hash=passwords.hash(payload.password),
    )
    workspace = Workspace(name="Personal workspace")
    db.add_all((user, workspace))
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if accounts.user_by_email(db, payload.email):
            raise ApiError(409, "email_in_use", "This email is already registered.") from exc
        raise
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    return user


def authenticate(db: Session, payload: Login) -> User:
    user = accounts.user_by_email(db, payload.email)
    if (
        not matches_password(payload.password, user.password_hash if user else dummy_password)
        or not user
    ):
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")
    if passwords.check_needs_rehash(user.password_hash):
        user.password_hash = passwords.hash(payload.password)
    return user


def issue_session(db: Session, user: User, previous_token: str | None, ttl: int) -> str:
    now = utc_now()
    db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at <= now)
    )
    if previous_token:
        accounts.revoke_session(db, digest(previous_token))
    token = token_urlsafe(32)
    db.add(
        UserSession(
            token_hash=digest(token), user_id=user.id, expires_at=now + timedelta(seconds=ttl)
        )
    )
    db.commit()
    return token


def logout(db: Session, token: str | None) -> None:
    if token:
        accounts.revoke_session(db, digest(token))
        db.commit()
