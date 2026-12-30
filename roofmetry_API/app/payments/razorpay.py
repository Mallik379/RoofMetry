"""Razorpay, with its own payment pages: Payment Links and Subscriptions. Written from
razorpay.com/docs, December 2026."""

import base64
import hashlib
import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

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

API = "https://api.razorpay.com/v1"
A_DAY = 24 * 60 * 60
# A plan needs an end here. Ten years; it can be started again.
CYCLES = {"month": 120, "year": 10}
PLAN_STATES = {
    "created": "pending",
    "authenticated": "pending",
    "active": "active",
    "pending": "past_due",
    "halted": "past_due",
    "paused": "past_due",
    "cancelled": "ended",
    "completed": "ended",
    "expired": "ended",
}


def note(thing: Any, name: str) -> Any:
    """`notes` is an object, or an empty list when there are none."""
    return part(thing, "notes", name)


class Razorpay:
    name = "razorpay"
    can_connect = False

    def __init__(
        self,
        key_id: str,
        key_secret: str,
        webhook_secret: str,
        asker: Asker,
        own_account: str = "",
        partner_id: str = "",
        partner_secret: str = "",
    ) -> None:
        self.keys, self.webhook_secret, self.asker = (key_id, key_secret), webhook_secret, asker
        self.own_account, self.partner = own_account, (partner_id, partner_secret)
        # Every message names an account. Without knowing our own, a message about the
        # account of a company could pass as one about ours.
        self.for_customers = bool(own_account and partner_id and partner_secret)

    def _ask(self, method: str, path: str, fields=None, *, account: str | None = None, **headers):
        user, secret = self.keys
        if account:
            if not self.for_customers:
                raise ProviderDown("razorpay: the partner keys are not set")
            (user, secret), headers["X-Razorpay-Account"] = self.partner, account
        token = base64.b64encode(f"{user}:{secret}".encode()).decode()
        headers |= {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        body = json.dumps(fields).encode() if fields is not None else None
        status, answer = self.asker(method, f"{API}{path}", headers, body)
        if not 200 <= status < 300:
            raise ProviderDown(f"razorpay {status} {part(answer, 'error', 'code') or ''}".strip())
        return answer

    def start_payment(self, order: Order) -> Started:
        ours = str(order.payment_id)
        answer = self._ask(
            "POST",
            "/payment_links/",
            {
                "amount": order.amount_minor,
                "currency": order.currency,
                "description": order.what[:2000],
                "reference_id": order.attempt or ours,
                "expire_by": int(time.time()) + A_DAY,
                "notes": {"payment_id": ours},
                "notify": {"sms": False, "email": False},
                "reminder_enable": False,
                "callback_url": order.return_url,
                "callback_method": "get",
            },
            account=order.account,
        )
        return Started(answer["id"], answer["short_url"])

    def start_plan(self, order: PlanOrder) -> Started:
        answer = self._ask(
            "POST",
            "/subscriptions",
            {
                "plan_id": order.plan_ref,
                "total_count": CYCLES[order.period],
                "quantity": 1,
                "customer_notify": True,
                "notes": {"subscription_id": str(order.subscription_id)},
            },
        )
        return Started(answer["id"], answer["short_url"])

    def end_plan(self, subscription_ref: str) -> None:
        path = f"/subscriptions/{quote(subscription_ref, safe='')}/cancel"
        self._ask("POST", path, {"cancel_at_cycle_end": True})

    def refund(self, ref: str, amount_minor: int, key: str, account: str | None) -> None:
        path = f"/payments/{quote(ref, safe='')}/refund"
        fields = {"amount": amount_minor, "receipt": key[:40]}
        self._ask("POST", path, fields, account=account)

    # --- messages ---------------------------------------------------------------------------

    def read(self, headers: Mapping[str, str], body: bytes) -> Happened:
        if not same(sign(self.webhook_secret, body), headers.get("x-razorpay-signature", "")):
            raise BadSignature
        event = json.loads(body)
        kind, payload = event["event"], event.get("payload") or {}
        account = event.get("account_id") or None
        if not self.for_customers or account == self.own_account:
            account = None
        # This header is not signed. It only saves work: what a message changes is
        # counted once by the id of the payment as well.
        event_id = headers.get("x-razorpay-event-id") or hashlib.sha256(body).hexdigest()
        about = {"event_id": event_id[:200], "type": kind, "account": account}
        payment = part(payload, "payment", "entity") or {}
        link = part(payload, "payment_link", "entity") or {}
        plan = part(payload, "subscription", "entity") or {}
        paid = {"ref": payment.get("id"), "currency": payment.get("currency")}
        if kind == "payment_link.paid":
            return Happened(
                "paid",
                **about,
                **paid,
                payment_id=our_id(note(link, "payment_id") or link.get("reference_id")),
                amount_minor=payment.get("amount"),
            )
        if kind in ("payment_link.expired", "payment_link.cancelled"):
            ours = our_id(note(link, "payment_id") or link.get("reference_id"))
            return Happened("failed", **about, payment_id=ours)
        if kind == "subscription.charged" and plan.get("id"):
            return Happened(
                "renewal",
                **about,
                **paid,
                amount_minor=payment.get("amount"),
                subscription_id=our_id(note(plan, "subscription_id")),
                subscription_ref=plan["id"],
                period_end=_when(plan.get("current_end")),
            )
        if kind.startswith("subscription.") and plan.get("id"):
            return self._plan(plan["id"], about)
        if kind == "refund.processed":
            total = payment.get("amount_refunded")
            return Happened("refund", **about, **paid, amount_minor=total)
        if kind == "refund.failed":
            return Happened("refund_failed", **about, ref=payment.get("id"))
        return Happened("nothing", **about)

    def _plan(self, ref: str, about: dict) -> Happened:
        now = self._ask("GET", f"/subscriptions/{quote(ref, safe='')}", account=about["account"])
        return Happened(
            "plan",
            **about,
            subscription_id=our_id(note(now, "subscription_id")),
            subscription_ref=ref,
            status=PLAN_STATES.get(now.get("status"), "past_due"),
            period_end=_when(now.get("current_end")),
        )


def _when(seconds: Any) -> datetime | None:
    return datetime.fromtimestamp(seconds, UTC) if isinstance(seconds, int) else None
