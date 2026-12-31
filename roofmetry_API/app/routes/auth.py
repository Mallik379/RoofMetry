"""Accounts: sign up, sign in, sign out, and who is signed in."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import two_step
from app.accounts import (
    COOKIE,
    MAX_PASSWORD,
    MIN_PASSWORD,
    SESSION_DAYS,
    Guard,
    SignedIn,
    create_owner,
    end_session,
    find_user,
    first_company,
    hash_password,
    is_email,
    needs_new_hash,
    password_fits,
    place_of,
    start_session,
)
from app.audit import log as log_action
from app.deps import CurrentUser, Db
from app.errors import ApiError
from app.models import Company, Membership, User

router = APIRouter(prefix="/api/auth", tags=["accounts"])


class SignUp(BaseModel):
    company_name: str = Field(max_length=120)
    email: str
    password: Annotated[str, Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD, repr=False)]

    @field_validator("company_name")
    @classmethod
    def _readable(cls, value: str) -> str:
        value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip()
        if not is_email(value):
            raise ValueError("enter an email address such as name@example.com")
        return value


class SignIn(BaseModel):
    email: str = Field(max_length=1000)
    password: Annotated[str, Field(max_length=MAX_PASSWORD, repr=False)]
    # For accounts with two-step sign-in: from the authenticator app, or a recovery code.
    code: Annotated[str | None, Field(max_length=40, repr=False)] = None


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    platform_staff: bool  # may open the platform page, with two-step sign-in


class CompanyOut(BaseModel):
    id: uuid.UUID
    name: str


class Me(BaseModel):
    user: UserOut
    company: CompanyOut


def me_out(db: Session, email: str, member: Membership) -> Me:
    company = db.get(Company, member.company_id)
    staff = db.get(User, member.user_id).platform_role is not None
    return Me(
        user=UserOut(id=member.user_id, email=email, role=member.role, platform_staff=staff),
        company=CompanyOut(id=company.id, name=company.name),
    )


def cookie_rules(request: Request) -> dict:
    return {
        "httponly": True,
        "samesite": "lax",
        "secure": request.app.state.secure_cookies,
        "path": "/",
    }


def _signed(member: Membership, email: str) -> SignedIn:
    return SignedIn(member.user_id, member.company_id, email, member.role)


def remember(
    request: Request,
    response: Response,
    db: Session,
    member: Membership,
    second_factor: bool = False,
) -> None:
    """Sign this browser in. Whoever was signed in here before is signed out."""
    before = request.cookies.get(COOKIE)
    if before:
        end_session(db, before)
    token = start_session(db, member.user_id, member.company_id, second_factor)
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, **cookie_rules(request))


def too_many(wait: int) -> ApiError:
    minutes = -(-wait // 60)
    return ApiError(
        429,
        "too_many_attempts",
        f"Too many attempts. Try again in {minutes} minute{'' if minutes == 1 else 's'}.",
        {"retry_after_s": wait},
    )


def place_in(request: Request) -> str:
    return place_of(request.client.host if request.client else None)


def second_step(db: Session, guard: Guard, user: User, code: str | None) -> bool:
    """The second step, after the right password. False when the account has none.
    The user's row is locked by the caller, so a code cannot be used twice at once."""
    if not user.totp_on:
        return False
    if not code:
        raise ApiError(401, "code_needed", "Enter the code from your authenticator app.")
    wait = guard.codes.take(str(user.id))
    if wait:
        raise too_many(wait)
    if not two_step.use_code(user, code):
        db.rollback()
        raise ApiError(401, "wrong_code", "This code is not right, or it was used already.")
    guard.codes.forget(str(user.id))
    return True


def _email_taken() -> ApiError:
    return ApiError(
        409, "email_taken", "There is already an account with this email. Sign in instead."
    )


@router.post("/signup", status_code=201, summary="Create a company and its owner")
def sign_up(body: SignUp, request: Request, response: Response, db: Db) -> Me:
    guard: Guard = request.app.state.guard
    wait = guard.sign_ups.take(place_in(request))
    if wait:
        raise too_many(wait)
    if find_user(db, body.email) is not None:
        raise _email_taken()
    db.rollback()  # hashing takes a moment: hold no connection meanwhile
    password_hash = hash_password(body.password)
    try:
        member = create_owner(db, body.company_name, body.email, password_hash)
        remember(request, response, db, member)
        me = me_out(db, body.email, member)
        log_action(db, _signed(member, body.email), "signed_up")
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if find_user(db, body.email) is None:
            raise
        raise _email_taken() from error  # another sign-up was faster
    return me


@router.post("/login", summary="Sign in")
def sign_in(body: SignIn, request: Request, response: Response, db: Db) -> Me:
    guard: Guard = request.app.state.guard
    email, place = body.email.strip(), place_in(request)
    wait = guard.before_sign_in(email, place)
    if wait:
        raise too_many(wait)
    user = find_user(db, email)
    user_id, stored = (user.id, user.password_hash) if user else (None, None)
    db.rollback()  # hold no connection while the password is checked
    # Also without such an account a password is checked, so both take the same time.
    if not password_fits(body.password, stored):
        raise ApiError(401, "wrong_sign_in", "The email or the password is not right.")
    guard.signed_in(email, place)  # the second step has its own limit
    user = db.get(User, user_id, populate_existing=True, with_for_update=True)
    if user is None or user.password_hash != stored:  # removed or changed in this very moment
        raise ApiError(401, "wrong_sign_in", "The email or the password is not right.")
    second = second_step(db, guard, user, body.code)
    if needs_new_hash(user.password_hash):
        user.password_hash = hash_password(body.password)
    member = first_company(db, user.id)
    if member is None:
        db.rollback()
        raise ApiError(
            403,
            "no_company",
            "This account has no access to a company at the moment. Ask the owner of your company.",
        )
    remember(request, response, db, member, second)
    me = me_out(db, user.email, member)
    log_action(db, _signed(member, user.email), "signed_in")
    db.commit()
    return me


@router.post("/logout", status_code=204, summary="Sign out this browser")
def sign_out(request: Request, response: Response, db: Db, user: CurrentUser) -> None:
    end_session(db, request.cookies[COOKIE])
    db.commit()
    response.delete_cookie(COOKIE, **cookie_rules(request))


@router.get("/me", summary="Who is signed in")
def me(db: Db, user: CurrentUser) -> Me:
    row = db.get(Membership, (user.company_id, user.id))
    if row is None:
        raise ApiError(401, "not_signed_in", "Sign in first.")
    return me_out(db, user.email, row)
