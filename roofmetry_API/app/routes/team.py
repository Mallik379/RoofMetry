"""The team of a company: members, invites, companies of a person, and the activity log."""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Text, cast, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import letters
from app.accounts import (
    COOKIE,
    MAX_PASSWORD,
    MIN_PASSWORD,
    TEAM,
    Guard,
    SignedIn,
    find_user,
    hash_password,
    is_email,
    password_fits,
)
from app.audit import log
from app.customers import take_over_requests
from app.deps import CurrentUser, Db, Manager, Owner
from app.errors import ApiError
from app.models import ApiKey, AuditEntry, Company, Invite, LoginSession, Membership, User
from app.routes.auth import Me, me_out, place_in, remember, second_step, too_many
from app.tokens import hash_token, new_login_token

router = APIRouter(prefix="/api", tags=["team"])

INVITE_DAYS = 7
MAX_OPEN_INVITES = 100

Role = Literal["owner", "manager", "staff"]


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    role: str
    member_since: datetime
    last_sign_in: datetime | None
    disabled: bool


class InviteOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    expires_at: datetime
    created_at: datetime


class TeamOut(BaseModel):
    members: list[MemberOut]
    invites: list[InviteOut]


class InviteNew(BaseModel):
    email: str
    role: Role

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip()
        if not is_email(value):
            raise ValueError("enter an email address such as name@example.com")
        return value


class RoleChange(BaseModel):
    role: Role


class InviteToken(BaseModel):
    token: Annotated[str, Field(max_length=200, repr=False)]


class InviteSeen(BaseModel):
    company: str
    email: str
    role: str
    # True: accept with the password of that account. False: choose a new one.
    has_account: bool


class InviteAccept(InviteToken):
    password: Annotated[str, Field(max_length=MAX_PASSWORD, repr=False)]
    code: Annotated[str | None, Field(max_length=40, repr=False)] = None


class CompanyRow(BaseModel):
    id: uuid.UUID
    name: str
    role: str
    current: bool


class CompanyPick(BaseModel):
    company_id: uuid.UUID


class AuditRow(BaseModel):
    id: int
    actor: str
    action: str
    target: str
    detail: dict[str, Any]
    created_at: datetime


class AuditPage(BaseModel):
    entries: list[AuditRow]
    # Ask again with `before` set to this for older entries. Empty at the end.
    next_before: int | None


# --- members ------------------------------------------------------------------------------


def _only_owners_touch_owners(user: SignedIn, *roles: str) -> None:
    """Otherwise a manager could make themselves an owner through somebody else."""
    if "owner" in roles and user.role != "owner":
        raise ApiError(403, "owners_only", "Only an owner can add, change or remove an owner.")


def _member(db: Session, company_id: uuid.UUID, user_id: uuid.UUID) -> tuple[Membership, User]:
    """A colleague, with the team locked: two changes at once take turns, so they cannot
    each remove one of the last two owners."""
    db.execute(select(Company.id).where(Company.id == company_id).with_for_update())
    found = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.company_id == company_id,
            Membership.user_id == user_id,
            Membership.role.in_(TEAM),
        )
    ).one_or_none()
    if found is None:
        db.rollback()
        raise ApiError(404, "member_not_found", "This person is not in your team.")
    return found


def _keep_an_owner(db: Session, member: Membership) -> None:
    others = db.execute(
        select(func.count())
        .select_from(Membership)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.company_id == member.company_id,
            Membership.role == "owner",
            Membership.user_id != member.user_id,
            ~User.disabled,
        )
    ).scalar_one()
    if member.role == "owner" and others == 0:
        db.rollback()
        raise ApiError(
            409,
            "last_owner",
            "This is the last owner of the company. Make somebody else an owner first.",
        )


@router.get("/team", summary="Members and open invites")
def team(db: Db, user: Manager) -> TeamOut:
    last = (
        select(func.max(AuditEntry.created_at))
        .where(
            AuditEntry.company_id == Membership.company_id,
            AuditEntry.action.in_(("signed_in", "signed_up", "invite_accepted")),
            AuditEntry.detail["by"].astext == cast(Membership.user_id, Text),
        )
        .scalar_subquery()
    )
    rows = db.execute(
        select(Membership, User, last)
        .join(User, User.id == Membership.user_id)
        .where(Membership.company_id == user.company_id, Membership.role.in_(TEAM))
        .order_by(Membership.created_at, User.email)
    ).all()
    open_invites = db.execute(
        select(Invite)
        .where(
            Invite.company_id == user.company_id,
            Invite.role.in_(TEAM),
            Invite.accepted_at.is_(None),
            Invite.expires_at > func.now(),
        )
        .order_by(Invite.created_at.desc())
    ).scalars()
    return TeamOut(
        members=[
            MemberOut(
                user_id=person.id,
                email=person.email,
                role=member.role,
                member_since=member.created_at,
                last_sign_in=seen,
                disabled=person.disabled,
            )
            for member, person, seen in rows
        ],
        invites=[InviteOut.model_validate(i, from_attributes=True) for i in open_invites],
    )


@router.put("/team/{user_id}", summary="Change somebody's role")
def change_role(user_id: uuid.UUID, body: RoleChange, db: Db, user: Manager) -> TeamOut:
    member, person = _member(db, user.company_id, user_id)
    _only_owners_touch_owners(user, member.role, body.role)
    if body.role != member.role:
        if body.role != "owner":
            _keep_an_owner(db, member)
        log(db, user, "role_changed", person.email, before=member.role, after=body.role)
        member.role = body.role
    db.commit()
    return team(db, user)


@router.delete("/team/{user_id}", status_code=204, summary="Remove somebody from the company")
def remove_member(user_id: uuid.UUID, db: Db, user: Manager) -> None:
    member, person = _member(db, user.company_id, user_id)
    _only_owners_touch_owners(user, member.role)
    _keep_an_owner(db, member)
    log(db, user, "member_removed", person.email, role=member.role)
    # Their API keys stop, and stay stopped if they ever come back.
    db.execute(
        update(ApiKey)
        .where(
            ApiKey.company_id == user.company_id,
            ApiKey.created_by == user_id,
            ApiKey.revoked_at.is_(None),
        )
        .values(revoked_at=func.now())
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(LoginSession).where(
            LoginSession.user_id == user_id, LoginSession.company_id == user.company_id
        )
    )
    db.delete(member)
    db.commit()


# --- invites ------------------------------------------------------------------------------


@router.post("/team/invites", status_code=201, summary="Invite somebody by email")
def invite(body: InviteNew, db: Db, user: Manager) -> InviteOut:
    _only_owners_touch_owners(user, body.role)
    # One after the other, so two clicks do not leave two open invites.
    db.execute(select(Company.id).where(Company.id == user.company_id).with_for_update())
    person = find_user(db, body.email)
    if person is not None:
        member = db.get(Membership, (user.company_id, person.id))
        if member is not None and member.role in TEAM:
            db.rollback()
            raise ApiError(409, "already_member", "This person is in your team already.")
    # A new invite replaces the one before: only the newest link works.
    earlier = db.execute(
        select(Invite).where(
            Invite.company_id == user.company_id,
            func.lower(Invite.email) == body.email.lower(),
            Invite.accepted_at.is_(None),
        )
    ).scalars()
    for old in earlier:
        _only_owners_touch_owners(user, old.role)
        db.delete(old)
    waiting = db.execute(
        select(func.count())
        .select_from(Invite)
        .where(
            Invite.company_id == user.company_id,
            Invite.accepted_at.is_(None),
            Invite.expires_at > func.now(),
        )
    ).scalar_one()
    if waiting >= MAX_OPEN_INVITES:
        db.rollback()
        raise ApiError(
            409, "too_many_invites", "There are too many open invites. Withdraw some first."
        )
    token, token_hash = new_login_token()
    row = Invite(
        company_id=user.company_id,
        email=body.email,
        role=body.role,
        token_hash=token_hash,
        expires_at=func.now() + timedelta(days=INVITE_DAYS),
        created_by=user.id,
    )
    db.add(row)
    log(db, user, "invite_sent", body.email, role=body.role)
    # Only the email holds the link: whoever joins has shown that the mailbox is theirs.
    letters.invited(db, body.email, db.get(Company, user.company_id).name, user.email, token)
    db.commit()
    db.refresh(row)
    return InviteOut.model_validate(row, from_attributes=True)


@router.delete("/team/invites/{invite_id}", status_code=204, summary="Withdraw an invite")
def withdraw(invite_id: uuid.UUID, db: Db, user: Manager) -> None:
    row = db.execute(
        select(Invite)
        .where(
            Invite.id == invite_id,
            Invite.company_id == user.company_id,
            Invite.role.in_(TEAM),
            Invite.accepted_at.is_(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ApiError(404, "invite_not_found", "This invite does not exist any more.")
    _only_owners_touch_owners(user, row.role)
    log(db, user, "invite_withdrawn", row.email, role=row.role)
    db.delete(row)
    db.commit()


def _open_invite(db: Session, token: str, *, lock: bool = False) -> Invite:
    question = select(Invite).where(
        Invite.token_hash == hash_token(token),
        Invite.accepted_at.is_(None),
        Invite.expires_at > func.now(),
    )
    found = db.execute(question.with_for_update() if lock else question).scalar_one_or_none()
    if found is None:
        raise ApiError(
            404,
            "invite_not_valid",
            "This invite was used already, was withdrawn or is too old. Ask for a new one.",
        )
    return found


# The token travels in the body, never in an address: addresses end up in logs.
@router.post("/invites/open", summary="What an invite link is for")
def open_invite(body: InviteToken, db: Db) -> InviteSeen:
    found = _open_invite(db, body.token)
    company = db.get(Company, found.company_id)
    return InviteSeen(
        company=company.name,
        email=found.email,
        role=found.role,
        has_account=find_user(db, found.email) is not None,
    )


@router.post("/invites/accept", summary="Join the company and sign in")
def accept_invite(body: InviteAccept, request: Request, response: Response, db: Db) -> Me:
    email = _open_invite(db, body.token).email
    person = find_user(db, email)
    person_id, stored = (person.id, person.password_hash) if person else (None, None)
    db.rollback()  # hold no connection while the password is worked on
    guard: Guard = request.app.state.guard
    if person_id is not None:
        wait = guard.before_sign_in(email, place_in(request))
        if wait:
            raise too_many(wait)
        if not password_fits(body.password, stored):
            raise ApiError(
                401, "wrong_password", "You have an account already. Its password is not right."
            )
        guard.signed_in(email, place_in(request))
        new_hash = None
    else:
        if len(body.password) < MIN_PASSWORD:
            raise ApiError(422, "password_too_short", f"Use at least {MIN_PASSWORD} characters.")
        new_hash = hash_password(body.password)

    # Locked and looked up again: a link works once, also when it is clicked twice.
    found = _open_invite(db, body.token, lock=True)
    try:
        if new_hash is not None:
            person = User(email=found.email, password_hash=new_hash)
            db.add(person)
            db.flush()
        else:
            person = db.get(User, person_id, populate_existing=True, with_for_update=True)
            if person is None or person.password_hash != stored:
                db.rollback()
                raise ApiError(409, "account_changed", "Your account just changed. Try again.")
        if person.disabled:
            db.rollback()
            raise ApiError(403, "account_disabled", "This account is switched off.")
        second = False
        if new_hash is None:
            second = second_step(db, guard, person, body.code)
        member = db.get(Membership, (found.company_id, person.id), with_for_update=True)
        if member is None:
            member = Membership(company_id=found.company_id, user_id=person.id, role=found.role)
            db.add(member)
        elif member.role not in TEAM:
            member.role = found.role  # a customer who now works here
        found.accepted_at = func.now()
        db.flush()
        take_over_requests(db, member, found.email)
        remember(request, response, db, member, second)
        who = SignedIn(person.id, member.company_id, person.email, member.role)
        log(db, who, "invite_accepted", role=member.role)
        me = me_out(db, person.email, member)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise ApiError(
            409, "account_changed", "An account with this email was just made. Try again."
        ) from error
    return me


# --- a person in several companies ---------------------------------------------------------


@router.get("/companies", summary="The companies of the person signed in")
def companies(db: Db, user: CurrentUser) -> list[CompanyRow]:
    rows = db.execute(
        select(Company, Membership.role)
        .join(Membership, Membership.company_id == Company.id)
        .where(Membership.user_id == user.id)
        .order_by(func.lower(Company.name), Company.id)
    ).all()
    return [
        CompanyRow(id=c.id, name=c.name, role=role, current=c.id == user.company_id)
        for c, role in rows
    ]


@router.post("/session/company", summary="Work in another of my companies")
def switch_company(body: CompanyPick, request: Request, db: Db, user: CurrentUser) -> Me:
    member = db.get(Membership, (body.company_id, user.id))
    if member is None:
        raise ApiError(404, "company_not_found", "You do not belong to this company.")
    db.execute(
        update(LoginSession)
        .where(LoginSession.token_hash == hash_token(request.cookies[COOKIE]))
        .values(company_id=member.company_id)
    )
    me = me_out(db, user.email, member)
    db.commit()
    return me


# --- the activity log ----------------------------------------------------------------------


@router.get("/audit", summary="What happened in the company, newest first")
def audit(
    db: Db,
    user: Owner,
    action: Annotated[str | None, Query(max_length=50)] = None,
    actor: Annotated[str | None, Query(max_length=254)] = None,
    before: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPage:
    question = select(AuditEntry).where(AuditEntry.company_id == user.company_id)
    if action:
        question = question.where(AuditEntry.action == action)
    if actor:
        question = question.where(func.lower(AuditEntry.actor) == actor.strip().lower())
    if before:
        question = question.where(AuditEntry.id < before)
    rows = db.execute(question.order_by(AuditEntry.id.desc()).limit(limit + 1)).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditPage(
        entries=[AuditRow.model_validate(r, from_attributes=True) for r in rows],
        next_before=rows[-1].id if more else None,
    )
