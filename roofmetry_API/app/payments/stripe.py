"""Stripe, with its hosted Checkout page. Written from docs.stripe.com, December 2026."""

import base64
import json
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlencode

from app.payments.base import (
    Asker,
    BadSignature,
    Happened,
    Order,
    PlanOrder,
    ProviderDown,
    Started,
    our_id,
    part,
    same,
    sign,
)

API = "https://api.stripe.com/v1"
CONNECT = "https://connect.stripe.com/oauth"
VERSION = "2026-12-16.endive"
TOLERANCE_S = 300
# Without decimals, but Stripe wants two zeros behind them.
WITH_ZEROS = ("ISK", "UGX")
PLAN_STATES = {
    "incomplete": "pending",
    "incomplete_expired": "ended",
    "trialing": "active",
    "active": "active",
    "past_due": "past_due",
    "unpaid": "past_due",
    "paused": "past_due",
    "canceled": "ended",
}


def to_stripe(currency: str, amount: int) -> int:
    return amount * 100 if currency.upper() in WITH_ZEROS else amount


def from_stripe(currency: str | None, amount: int | None) -> int | None:
    if amount is not None and (currency or "").upper() in WITH_ZEROS:
        # Something that is no whole amount must not look like the right one.
        return amount // 100 if amount % 100 == 0 else -1
    return amount


def when(seconds: Any) -> datetime | None:
    return datetime.fromtimestamp(seconds, UTC) if isinstance(seconds, int) else None


class Stripe:
    name = "stripe"

    def __init__(
        self,
        key: str,
        secrets: Sequence[str],
        asker: Asker,
        clock: Callable[[], float] = time.time,
        client_id: str = "",
    ) -> None:
        # Messages about the accounts of companies have a webhook and a secret of their own.
        self.for_customers = len(secrets) > 1
        self.client_id, self.can_connect = client_id, bool(client_id and self.for_customers)
        self.key, self.secrets, self.asker, self.clock = key, secrets, asker, clock

    def _ask(
        self,
        method: str,
        path: str,
        fields: dict[str, Any] | None = None,
        *,
        once: str = "",
        account: str | None = None,
    ) -> Any:
        headers = {"Authorization": f"Bearer {self.key}", "Stripe-Version": VERSION}
        if once:
            headers["Idempotency-Key"] = once
        if account:
            headers["Stripe-Account"] = account
        body = None
        if fields is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(fields).encode()
        status, answer = self.asker(method, f"{API}{path}", headers, body)
        if status != 200:
            raise ProviderDown(f"stripe {status} {part(answer, 'error', 'code') or ''}".strip())
        return answer

    def start_payment(self, order: Order) -> Started:
        ours = str(order.payment_id)
        item = "line_items[0][price_data]"
        answer = self._ask(
            "POST",
            "/checkout/sessions",
            {
                "mode": "payment",
                "client_reference_id": ours,
                "metadata[payment_id]": ours,
                "payment_intent_data[metadata][payment_id]": ours,
                f"{item}[currency]": order.currency.lower(),
                f"{item}[unit_amount]": to_stripe(order.currency, order.amount_minor),
                f"{item}[product_data][name]": order.what,
                "line_items[0][quantity]": 1,
                "success_url": order.return_url,
                "cancel_url": order.return_url,
            },
            once=f"payment-{ours}-{order.attempt}",
            account=order.account,
        )
        return Started(answer["id"], answer["url"])

    def start_plan(self, order: PlanOrder) -> Started:
        ours = str(order.subscription_id)
        answer = self._ask(
            "POST",
            "/checkout/sessions",
            {
                "mode": "subscription",
                "client_reference_id": ours,
                "metadata[subscription_id]": ours,
                "subscription_data[metadata][subscription_id]": ours,
                "line_items[0][price]": order.plan_ref,
                "line_items[0][quantity]": 1,
                "success_url": order.return_url,
                "cancel_url": order.return_url,
            },
            once=f"plan-{ours}",
        )
        return Started(answer["id"], answer["url"])

    def end_plan(self, subscription_ref: str) -> None:
        path = f"/subscriptions/{quote(subscription_ref, safe='')}"
        self._ask("POST", path, {"cancel_at_period_end": "true"})

    def refund(self, ref: str, amount_minor: int, key: str, account: str | None) -> None:
        fields = {"payment_intent": ref, "amount": amount_minor}
        self._ask("POST", "/refunds", fields, once=key, account=account)

    # --- the accounts of companies ------------------------------------------------------------

    def connect_url(self, state: str, back: str) -> str:
        asked = {
            "response_type": "code",
            "client_id": self.client_id,
            "scope": "read_write",
            "redirect_uri": back,
            "state": state,
        }
        return f"{CONNECT}/authorize?{urlencode(asked)}"

    def _connect(self, path: str, fields: dict[str, str]) -> Any:
        token = base64.b64encode(f"{self.key}:".encode()).decode()
        headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        url = f"{CONNECT}/{path}"
        status, answer = self.asker("POST", url, headers, urlencode(fields).encode())
        if status != 200:
            raise ProviderDown(f"stripe connect {status} {part(answer, 'error') or ''}".strip())
        return answer

    def connected(self, code: str) -> str:
        """Asked once only: a code used twice ends the connection."""
        answer = self._connect("token", {"grant_type": "authorization_code", "code": code})
        ref = answer.get("stripe_user_id")
        if not isinstance(ref, str) or not ref:
            raise ProviderDown("stripe connect: no account in the answer")
        return ref

    def disconnect(self, account: str) -> None:
        self._connect("deauthorize", {"client_id": self.client_id, "stripe_user_id": account})

    # --- messages ---------------------------------------------------------------------------

    def _check(self, header: str, body: bytes) -> None:
        parts = [p.partition("=") for p in header.split(",")]
        stamp = next((v for k, _, v in parts if k.strip() == "t"), "")
        seals = [v for k, _, v in parts if k.strip() == "v1"]
        if not stamp.isascii() or not stamp.isdecimal() or len(stamp) > 12:
            raise BadSignature
        if abs(self.clock() - int(stamp)) > TOLERANCE_S:
            raise BadSignature
        content = stamp.encode() + b"." + body
        good = [same(sign(secret, content), seal) for secret in self.secrets for seal in seals[:10]]
        if not any(good):
            raise BadSignature

    def read(self, headers: Mapping[str, str], body: bytes) -> Happened:
        self._check(headers.get("stripe-signature", ""), body)
        event = json.loads(body)
        kind, thing = event["type"], part(event, "data", "object") or {}
        about = {"event_id": event["id"], "type": kind, "account": event.get("account") or None}
        if kind.startswith("checkout.session."):
            return self._checkout(kind, thing, about)
        if kind == "invoice.paid":
            return self._invoice(thing, about)
        if kind == "invoice.payment_failed":
            details = part(thing, "parent", "subscription_details") or {}
            if details.get("subscription"):
                return self._plan(details["subscription"], about)
        if kind.startswith("customer.subscription.") and thing.get("id"):
            return self._plan(thing["id"], about)
        if kind == "charge.refunded":
            return Happened(
                "refund",
                **about,
                payment_id=our_id(part(thing, "metadata", "payment_id")),
                ref=thing.get("payment_intent"),
                currency=(thing.get("currency") or "").upper(),
                amount_minor=from_stripe(thing.get("currency"), thing.get("amount_refunded")),
            )
        if kind == "refund.failed":
            return Happened("refund_failed", **about, ref=thing.get("payment_intent"))
        if kind == "account.application.deauthorized" and about["account"]:
            return Happened("gone", **about)
        return Happened("nothing", **about)

    def _checkout(self, kind: str, thing: dict, about: dict) -> Happened:
        if thing.get("mode") == "subscription":
            ref = thing.get("subscription")
            return self._plan(ref, about) if ref else Happened("nothing", **about)
        ours = our_id(part(thing, "metadata", "payment_id"))
        what = kind.removeprefix("checkout.session.")
        paid = thing.get("payment_status") == "paid"
        if what in ("completed", "async_payment_succeeded") and paid:
            return Happened(
                "paid",
                **about,
                payment_id=ours,
                ref=thing.get("payment_intent"),
                currency=(thing.get("currency") or "").upper(),
                amount_minor=from_stripe(thing.get("currency"), thing.get("amount_total")),
            )
        if what in ("expired", "async_payment_failed"):
            return Happened("failed", **about, payment_id=ours)
        return Happened("nothing", **about)  # completed, and the money comes later

    def _invoice(self, thing: dict, about: dict) -> Happened:
        details = part(thing, "parent", "subscription_details") or {}
        if not details.get("subscription"):
            return Happened("nothing", **about)
        # The message does not say which payment it was.
        path = f"/invoices/{quote(thing['id'], safe='')}?expand[]=payments"
        full = self._ask("GET", path, account=about["account"])
        payments = part(full, "payments", "data") or []
        ref = next(
            (
                part(p, "payment", "payment_intent")
                for p in payments
                if p.get("status") == "paid" and part(p, "payment", "payment_intent")
            ),
            None,
        )
        ends = [
            e for line in part(full, "lines", "data") or [] if (e := part(line, "period", "end"))
        ]
        return Happened(
            "renewal",
            **about,
            ref=ref or thing["id"],
            currency=(full.get("currency") or "").upper(),
            amount_minor=from_stripe(full.get("currency"), full.get("amount_paid")),
            subscription_id=our_id(part(details, "metadata", "subscription_id")),
            subscription_ref=details["subscription"],
            period_end=when(max(ends, default=None)),
        )

    def _plan(self, ref: str, about: dict) -> Happened:
        """As it is now, not as it was when the message was written."""
        now = self._ask("GET", f"/subscriptions/{quote(ref, safe='')}", account=about["account"])
        return Happened(
            "plan",
            **about,
            subscription_id=our_id(part(now, "metadata", "subscription_id")),
            subscription_ref=ref,
            status=PLAN_STATES.get(now.get("status"), "past_due"),
            period_end=when(part(now, "items", "data", 0, "current_period_end")),
            ends_at_period_end=bool(now.get("cancel_at_period_end")),
        )
