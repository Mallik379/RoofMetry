"""What the app needs from a payment provider."""

import hmac
import http.client
import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from typing import Any, Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from app.sources.http import secure

# Method, address, headers and body; the status and the JSON of the answer.
Asker = Callable[[str, str, dict[str, str], bytes | None], tuple[int, Any]]


class ProviderDown(Exception):
    """It did not answer, or refused. The text is for our log and holds no key."""


class BadSignature(Exception):
    """The message is not from the provider."""


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None  # the key must not travel to another address


def ask(
    method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float = 20
) -> tuple[int, Any]:
    opener = build_opener(HTTPSHandler(context=secure()), _NoRedirects)
    request = Request(url, data=body, headers=headers, method=method)
    try:
        try:
            with opener.open(request, timeout=timeout) as answer:
                status, data = answer.status, answer.read(2_000_000)
        except HTTPError as error:
            status, data = error.code, error.read(2_000_000)
        return status, json.loads(data)
    except (URLError, OSError, ValueError, http.client.HTTPException) as error:
        raise ProviderDown(type(error).__name__) from None


@dataclass(frozen=True)
class Order:
    """One payment. `account`: the company's own account, for payments of its customers."""

    payment_id: uuid.UUID
    what: str
    currency: str
    amount_minor: int
    return_url: str
    account: str | None = None
    # Another one asks for a new payment page for the same payment.
    attempt: str = ""


@dataclass(frozen=True)
class PlanOrder:
    subscription_id: uuid.UUID
    plan_ref: str  # the price or plan at the provider
    period: str
    return_url: str


@dataclass(frozen=True)
class Started:
    ref: str
    url: str  # the provider's own payment page


@dataclass(frozen=True)
class Happened:
    """A message of a provider in our words. Ids that are not ours are left empty."""

    kind: Literal["paid", "failed", "renewal", "plan", "refund", "refund_failed", "gone", "nothing"]
    event_id: str
    type: str  # as the provider calls it
    account: str | None = None  # None: our own account
    payment_id: uuid.UUID | None = None
    ref: str | None = None  # the payment at the provider
    currency: str | None = None
    # For a refund: everything that was refunded of this payment so far.
    amount_minor: int | None = None
    subscription_id: uuid.UUID | None = None
    subscription_ref: str | None = None
    status: str | None = None  # of the plan: pending, active, past_due or ended
    period_end: datetime | None = None
    ends_at_period_end: bool | None = None

    def facts(self) -> dict[str, Any]:
        """What is stored: no names, emails or cards."""
        return {
            k: v if isinstance(v, str | int | bool) else str(v)
            for k, v in asdict(self).items()
            if v is not None
        }


class PaymentProvider(Protocol):
    name: str
    for_customers: bool  # can it send money to the account of a company?
    can_connect: bool  # can a company connect its account by itself?

    def start_payment(self, order: Order) -> Started: ...

    def start_plan(self, order: PlanOrder) -> Started: ...

    def end_plan(self, subscription_ref: str) -> None:
        """At the end of the paid period."""

    def refund(self, ref: str, amount_minor: int, key: str, account: str | None) -> None: ...

    def read(self, headers: Mapping[str, str], body: bytes) -> Happened:
        """Raises BadSignature. May ask the provider how things stand now, because messages
        can arrive in the wrong order."""


def same(ours: str, theirs: str) -> bool:
    return hmac.compare_digest(ours.encode(), theirs.encode())


def sign(secret: str, content: bytes) -> str:
    return hmac.new(secret.encode(), content, sha256).hexdigest()


def our_id(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except (TypeError, ValueError, AttributeError):
        return None


def part(data: Any, *path: str | int) -> Any:
    """A value deep inside JSON, or None when something on the way is missing."""
    for step in path:
        try:
            data = data[step]
        except (KeyError, IndexError, TypeError):
            return None
    return data
