from fastapi import APIRouter, Depends, Response

from app.api.dependencies import Config, CurrentUser, Db, Token, require_mutation, throttle_auth
from app.core.errors import ApiError
from app.core.security import clear_session_cookie, set_session_cookie
from app.repositories import accounts as account_repository
from app.schemas import Identity, Login, Register
from app.services import accounts

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.get("/registration")
def registration(config: Config) -> dict[str, bool]:
    return {"enabled": config.registration_enabled}


@router.post(
    "/register", status_code=201, dependencies=[Depends(require_mutation), Depends(throttle_auth)]
)
def register(
    payload: Register, response: Response, db: Db, config: Config, token: Token
) -> Identity:
    if not config.registration_enabled:
        raise ApiError(
            403, "registration_disabled", "Account registration is closed on this deployment."
        )
    user = accounts.register(db, payload)
    new_token = accounts.issue_session(db, user, token, config.session_ttl_seconds)
    set_session_cookie(response, new_token, config)
    return account_repository.identity(db, user)


@router.post("/login", dependencies=[Depends(require_mutation), Depends(throttle_auth)])
def login(payload: Login, response: Response, db: Db, config: Config, token: Token) -> Identity:
    user = accounts.authenticate(db, payload)
    new_token = accounts.issue_session(db, user, token, config.session_ttl_seconds)
    set_session_cookie(response, new_token, config)
    return account_repository.identity(db, user)


@router.post("/logout", status_code=204, dependencies=[Depends(require_mutation)])
def logout(response: Response, db: Db, config: Config, token: Token) -> None:
    accounts.logout(db, token)
    clear_session_cookie(response, config)


@router.get("/me")
def me(db: Db, user: CurrentUser) -> Identity:
    return account_repository.identity(db, user)
