"""A person's own account: password, signing out everywhere, two-step sign-in."""

import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app import letters, two_step
from app.accounts import (
    COOKIE,
    MAX_PASSWORD,
    MIN_PASSWORD,
    Guard,
    SignedIn,
    end_all_sessions,
    find_user,
    hash_password,
    password_fits,
)
from app.audit import log as log_action
from app.deps import CurrentUser, Db
from app.errors import ApiError
from app.models import LoginSession, PasswordReset, User
from app.routes.auth import cookie_rules, place_in, too_many
from app.tokens import hash_token, new_login_token

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["accounts"])

RESET_MINUTES = 30

NewPassword = Annotated[str, Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD, repr=False)]
Password = Annotated[str, Field(max_length=MAX_PASSWORD, repr=False)]
Code = Annotated[str, Field(max_length=40, repr=False)]


class Forgot(BaseModel):
    email: str = Field(max_length=1000)


class Reset(BaseModel):
    token: Annotated[str, Field(max_length=200, repr=False)]
    password: NewPassword


class PasswordChange(BaseModel):
    old_password: Password
    new_password: NewPassword


class AccountOut(BaseModel):
    email: str
    two_step: bool
    recovery_codes_left: int


class WithPassword(BaseModel):
    password: Password


class WithCode(BaseModel):
    code: Code


class WithBoth(WithPassword):
    code: Code


class TwoStepSecret(BaseModel):
    secret: str
    # For the QR code.
    link: str


class RecoveryCodes(BaseModel):
    recovery_codes: list[str]


# --- a forgotten password -------------------------------------------------------------------


def _send_reset(sessions: sessionmaker, email: str) -> None:
    try:
        with sessions() as db:
            user = find_user(db, email)
            if user is None or user.disabled:
                return
            token, token_hash = new_login_token()
            ends = func.now() + timedelta(minutes=RESET_MINUTES)
            db.execute(delete(PasswordReset).where(PasswordReset.expires_at <= func.now()))
            db.add(PasswordReset(token_hash=token_hash, user_id=user.id, expires_at=ends))
            letters.forgotten_password(db, user.email, token)
            db.commit()
    except Exception:
        log.exception("could not store a password reset")


@router.post("/forgot", status_code=202, summary="Send a link to choose a new password")
def forgot(body: Forgot, request: Request, later: BackgroundTasks) -> dict[str, str]:
    guard: Guard = request.app.state.guard
    email = body.email.strip()
    wait = guard.resets_here.take(place_in(request)) or guard.resets.take(email.lower())
    if wait:
        raise too_many(wait)
    # Looked up after the answer is out: neither its words nor its time tell whether there
    # is such an account.
    later.add_task(_send_reset, request.app.state.session_factory, email)
    return {"message": "If there is an account with this email, a link is on its way."}


@router.post("/reset", status_code=204, summary="Choose a new password with the link")
def reset(body: Reset, request: Request, db: Db) -> None:
    usable = select(PasswordReset).where(
        PasswordReset.token_hash == hash_token(body.token),
        PasswordReset.used_at.is_(None),
        PasswordReset.expires_at > func.now(),
    )
    not_valid = ApiError(
        404, "reset_not_valid", "This link was used already or is too old. Ask for a new one."
    )
    if db.execute(usable).first() is None:
        raise not_valid
    db.rollback()
    password_hash = hash_password(body.password)
    row = db.execute(usable.with_for_update()).scalar_one_or_none()
    if row is None:  # clicked twice at once
        raise not_valid
    user = db.get(User, row.user_id, with_for_update=True)
    user.password_hash = password_hash
    row.used_at = func.now()
    # Other links that were asked for stop working too.
    db.execute(
        update(PasswordReset)
        .where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
        .values(used_at=func.now())
    )
    end_all_sessions(db, user.id)
    letters.account_changed(db, user.email, "Your password was changed")
    db.commit()
    request.app.state.guard.signed_in(user.email, place_in(request))


# --- password and sessions ------------------------------------------------------------------


def _me_again(db: Session, request: Request, user: SignedIn, password: str) -> User:
    """The person's row, locked, after they typed their password again."""
    guard: Guard = request.app.state.guard
    place = place_in(request)
    wait = guard.before_sign_in(user.email, place)
    if wait:
        raise too_many(wait)
    stored = db.execute(select(User.password_hash).where(User.id == user.id)).scalar_one_or_none()
    db.rollback()
    if not password_fits(password, stored):
        raise ApiError(403, "wrong_password", "Your password is not right.")
    guard.signed_in(user.email, place)
    row = db.get(User, user.id, with_for_update=True, populate_existing=True)
    if row is None or row.password_hash != stored:
        db.rollback()
        raise ApiError(409, "account_changed", "Your account just changed. Try again.")
    return row


def _right_code(db: Session, request: Request, row: User, code: str) -> None:
    guard: Guard = request.app.state.guard
    wait = guard.codes.take(str(row.id))
    if wait:
        raise too_many(wait)
    if not two_step.use_code(row, code):
        db.rollback()
        raise ApiError(403, "wrong_code", "This code is not right, or it was used already.")
    guard.codes.forget(str(row.id))


@router.get("/account", summary="My account")
def account(db: Db, user: CurrentUser) -> AccountOut:
    row = db.get(User, user.id)
    return AccountOut(
        email=row.email, two_step=row.totp_on, recovery_codes_left=len(row.recovery_hashes)
    )


@router.post("/password", status_code=204, summary="Change my password")
def change_password(body: PasswordChange, request: Request, db: Db, user: CurrentUser) -> None:
    """Every other browser is signed out."""
    new_hash = hash_password(body.new_password)
    row = _me_again(db, request, user, body.old_password)
    row.password_hash = new_hash
    end_all_sessions(db, user.id, keep=request.cookies[COOKIE])
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    letters.account_changed(db, row.email, "Your password was changed")
    log_action(db, user, "password_changed")
    db.commit()


@router.post("/logout-everywhere", status_code=204, summary="Sign out in every browser")
def sign_out_everywhere(request: Request, response: Response, db: Db, user: CurrentUser) -> None:
    end_all_sessions(db, user.id)
    db.commit()
    response.delete_cookie(COOKIE, **cookie_rules(request))


# --- two-step sign-in -----------------------------------------------------------------------


@router.post("/two-step/start", summary="Begin two-step sign-in: the secret for the app")
def start_two_step(
    body: WithPassword, request: Request, db: Db, user: CurrentUser
) -> TwoStepSecret:
    row = _me_again(db, request, user, body.password)
    if row.totp_on:
        db.rollback()
        raise ApiError(409, "already_on", "Two-step sign-in is on already.")
    secret = two_step.new_secret()
    row.totp_secret, row.totp_last_step = two_step.lock_up(secret), 0
    db.commit()
    return TwoStepSecret(secret=two_step.as_text(secret), link=two_step.app_link(secret, row.email))


@router.post("/two-step/on", summary="Switch it on with a first code; shows the recovery codes")
def two_step_on(body: WithCode, request: Request, db: Db, user: CurrentUser) -> RecoveryCodes:
    row = db.get(User, user.id, with_for_update=True)
    if row.totp_on or row.totp_secret is None:
        db.rollback()
        raise ApiError(409, "not_started", "Start two-step sign-in again.")
    _right_code(db, request, row, body.code)
    row.totp_on = True
    codes = two_step.new_recovery_codes(row)
    token = request.cookies[COOKIE]
    end_all_sessions(db, user.id, keep=token)
    db.execute(
        update(LoginSession)
        .where(LoginSession.token_hash == hash_token(token))
        .values(second_factor=True)
    )
    letters.account_changed(db, row.email, "Two-step sign-in was switched on")
    log_action(db, user, "two_step_on")
    db.commit()
    return RecoveryCodes(recovery_codes=codes)


def _both(body: WithBoth, request: Request, db: Session, user: SignedIn) -> User:
    row = _me_again(db, request, user, body.password)
    if not row.totp_on:
        db.rollback()
        raise ApiError(409, "not_on", "Two-step sign-in is not on.")
    _right_code(db, request, row, body.code)
    return row


@router.post("/two-step/off", status_code=204, summary="Switch two-step sign-in off")
def two_step_off(body: WithBoth, request: Request, db: Db, user: CurrentUser) -> None:
    row = _both(body, request, db, user)
    row.totp_on, row.totp_secret, row.recovery_hashes = False, None, []
    db.execute(
        update(LoginSession).where(LoginSession.user_id == user.id).values(second_factor=False)
    )
    letters.account_changed(db, row.email, "Two-step sign-in was switched off")
    log_action(db, user, "two_step_off")
    db.commit()


@router.post("/two-step/recovery-codes", summary="Ten new recovery codes; the old ones end")
def new_codes(body: WithBoth, request: Request, db: Db, user: CurrentUser) -> RecoveryCodes:
    row = _both(body, request, db, user)
    codes = two_step.new_recovery_codes(row)
    log_action(db, user, "recovery_codes_made")
    db.commit()
    return RecoveryCodes(recovery_codes=codes)
