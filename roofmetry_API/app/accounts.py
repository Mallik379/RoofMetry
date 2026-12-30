"""Passwords, signed-in browsers and the limit on repeated attempts (API-9)."""

import ipaddress
import re
import threading
import time
import unicodedata
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import DEFAULT_COMPANY_ID, Company, LoginSession, Membership, User
from app.tokens import hash_token, new_login_token

COOKIE = "session"
SESSION_DAYS = 30
MIN_PASSWORD = 12
MAX_PASSWORD = 1024

# Plain letters only: two addresses that look the same can then never be two accounts.
EMAIL = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@([A-Za-z0-9-]{1,63}\.)+[A-Za-z0-9-]{2,63}"
)
MAX_EMAIL = 254

# Who works for a company. Its customers and partners can sign in too, but only the routes
# made for them let them in (see `require` in app/deps.py).
TEAM = ("owner", "manager", "staff")


# --- passwords ----------------------------------------------------------------------------

_hasher = PasswordHasher()  # Argon2id
# Every hash takes 64 MB for a moment. Only a few at once, the others wait.
_turns = threading.BoundedSemaphore(4)


def _same_letters(password: str) -> str:
    """One form for letters that keyboards send in two ways, such as é."""
    return unicodedata.normalize("NFKC", password)


def hash_password(password: str) -> str:
    with _turns:
        return _hasher.hash(_same_letters(password))


# Checked when an email has no account, so that answer takes just as long.
_NOBODY = hash_password(uuid.uuid4().hex)


def password_fits(password: str, stored: str | None) -> bool:
    with _turns:
        try:
            _hasher.verify(stored or _NOBODY, _same_letters(password))
        except (VerificationError, InvalidHashError):
            return False
    return stored is not None


def needs_new_hash(stored: str) -> bool:
    """The hash was made with older, weaker settings."""
    return _hasher.check_needs_rehash(stored)


# --- users --------------------------------------------------------------------------------


def is_email(text: str) -> bool:
    return len(text) <= MAX_EMAIL and EMAIL.fullmatch(text) is not None


def find_user(db: Session, email: str) -> User | None:
    if not is_email(email):
        return None
    return db.execute(
        select(User).where(func.lower(User.email) == email.lower())
    ).scalar_one_or_none()


def create_owner(db: Session, company_name: str, email: str, password_hash: str) -> Membership:
    """A new company with its owner. The first person of all takes over the default company,
    with the projects made before there were accounts."""
    # Locked: of two first sign-ups at the same moment only one gets it.
    company = db.execute(
        select(Company).where(Company.id == DEFAULT_COMPANY_ID).with_for_update()
    ).scalar_one_or_none()
    taken = select(Membership.user_id).where(Membership.company_id == DEFAULT_COMPANY_ID).limit(1)
    if company is None or db.execute(taken).first() is not None:
        company = Company(name=company_name)
        db.add(company)
    else:
        company.name = company_name
    db.flush()
    user = User(email=email, password_hash=password_hash)
    db.add(user)
    db.flush()
    member = Membership(company_id=company.id, user_id=user.id, role="owner")
    db.add(member)
    db.flush()
    return member


def first_company(db: Session, user_id: uuid.UUID) -> Membership | None:
    """The company a person starts in: one they work for before one they are a customer of,
    and of those the one they have belonged to longest."""
    return db.execute(
        select(Membership)
        .join(User, User.id == Membership.user_id)
        .where(Membership.user_id == user_id, ~User.disabled)
        .order_by(Membership.role.not_in(TEAM), Membership.created_at, Membership.company_id)
        .limit(1)
    ).scalar_one_or_none()


# --- signed-in browsers -------------------------------------------------------------------


@dataclass(frozen=True)
class SignedIn:
    """The person asking."""

    id: uuid.UUID
    company_id: uuid.UUID
    email: str
    role: str
    second_factor: bool = False  # this browser signed in with two steps


def start_session(
    db: Session, user_id: uuid.UUID, company_id: uuid.UUID, second_factor: bool = False
) -> str:
    """Remember this browser, for one company. Returns the token for its cookie."""
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= func.now()))
    token, token_hash = new_login_token()
    ends = func.now() + timedelta(days=SESSION_DAYS)
    db.add(
        LoginSession(
            token_hash=token_hash,
            user_id=user_id,
            company_id=company_id,
            expires_at=ends,
            second_factor=second_factor,
        )
    )
    return token


def end_all_sessions(db: Session, user_id: uuid.UUID, keep: str | None = None) -> None:
    """Sign a person out in every browser and company, except the one with token `keep`."""
    old = delete(LoginSession).where(LoginSession.user_id == user_id)
    if keep is not None:
        old = old.where(LoginSession.token_hash != hash_token(keep))
    db.execute(old)


def end_session(db: Session, token: str) -> None:
    db.execute(delete(LoginSession).where(LoginSession.token_hash == hash_token(token)))


def who_is(db: Session, token: str) -> SignedIn | None:
    # The membership is looked up every time: somebody removed from a company is out at once.
    found = db.execute(
        select(
            User.id,
            Membership.company_id,
            User.email,
            Membership.role,
            LoginSession.second_factor,
        )
        .join(LoginSession, LoginSession.user_id == User.id)
        .join(
            Membership,
            (Membership.user_id == User.id) & (Membership.company_id == LoginSession.company_id),
        )
        .where(
            LoginSession.token_hash == hash_token(token),
            LoginSession.expires_at > func.now(),
            ~User.disabled,
        )
    ).one_or_none()
    return SignedIn(*found) if found else None


# Calls a minute with one API key, and those of them that ask map services.
KEY_CALLS, KEY_LOOKS = 120, 30


# --- repeated attempts --------------------------------------------------------------------


class Attempts:
    """Counts attempts per key within a time. Kept in the memory of this server process:
    a restart forgets them, and several processes each count for themselves."""

    def __init__(
        self, limit: int, seconds: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit, self.seconds, self.clock = limit, seconds, clock
        self._times: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._next_cleaning = 0.0

    def take(self, key: str) -> int:
        """Count one attempt. 0 when it is allowed, otherwise the seconds to wait.
        Counted before the password is checked, so many at once do not slip through."""
        now = self.clock()
        with self._lock:
            if now >= self._next_cleaning:
                self._next_cleaning = now + self.seconds
                old = [k for k, t in self._times.items() if t[-1] <= now - self.seconds]
                for k in old:
                    del self._times[k]
            times = self._times.setdefault(key, deque())
            while times and times[0] <= now - self.seconds:
                times.popleft()
            if len(times) >= self.limit:
                return max(1, int(times[0] + self.seconds - now) + 1)
            times.append(now)
            return 0

    def give_back(self, key: str) -> None:
        """The attempt was a good one: it does not count."""
        with self._lock:
            times = self._times.get(key)
            if times:
                times.pop()
            if not times:
                self._times.pop(key, None)

    def forget(self, key: str) -> None:
        with self._lock:
            self._times.pop(key, None)


class Guard:
    """The limits on signing in and signing up."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        quarter = 15 * 60
        # Few tries for one account from one place. Many more for the account as a whole,
        # so that a stranger cannot easily lock its owner out.
        self.account_here = Attempts(10, quarter, clock)
        self.account = Attempts(100, quarter, clock)
        self.place = Attempts(50, quarter, clock)
        self.sign_ups = Attempts(10, 60 * 60, clock)
        # Codes of the second step. Whoever gets this far knows the password already, so
        # few tries for the account as a whole.
        self.codes = Attempts(10, quarter, clock)
        self.resets = Attempts(5, 60 * 60, clock)
        self.resets_here = Attempts(20, 60 * 60, clock)
        # Requests from visitors, from one place and to one company.
        self.requests_here = Attempts(10, 60 * 60, clock)
        self.requests_company = Attempts(200, 60 * 60, clock)
        # Links to open a customer account, for one email address.
        self.key_calls = Attempts(KEY_CALLS, 60, clock)
        self.key_looks = Attempts(KEY_LOOKS, 60, clock)
        # Exports of all data.
        self.exports = Attempts(5, 24 * 60 * 60, clock)
        # Companies that a partner adds.
        self.brought = Attempts(20, 24 * 60 * 60, clock)
        self.offers = Attempts(5, 60 * 60, clock)
        # Their address searches ask map services, which are not ours.
        self.looks = Attempts(60, 60 * 60, clock)
        self.photos = Attempts(120, 60 * 60, clock)
        # Asking a website for its proof file, by one company.
        self.checks = Attempts(10, 60, clock)

    def _all(self, email: str, place: str) -> list[tuple[Attempts, str]]:
        name = email.lower()
        return [
            (self.account_here, f"{place} {name}"),
            (self.place, place),
            (self.account, name),
        ]

    def before_sign_in(self, email: str, place: str) -> int:
        counted = []
        for attempts, key in self._all(email, place):
            wait = attempts.take(key)
            if wait:
                # A refused attempt never reached the password: it counts nowhere else.
                for other, k in counted:
                    other.give_back(k)
                return wait
            counted.append((attempts, key))
        return 0

    def signed_in(self, email: str, place: str) -> None:
        here, *others = self._all(email, place)
        here[0].forget(here[1])
        for attempts, key in others:
            attempts.give_back(key)


def place_of(host: str | None) -> str:
    """The network address that counts as one place. One IPv6 customer has a whole /64."""
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return host or "unknown"
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)
