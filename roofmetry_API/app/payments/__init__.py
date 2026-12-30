"""Paying with Stripe or Razorpay (API-32, API-33). Both are off until their keys are set.

base.py      the one interface, and how a provider is asked
stripe.py    razorpay.py
book.py      what a message from a provider changes here
"""

from app.payments.base import (
    Asker,
    BadSignature,
    Happened,
    Order,
    PaymentProvider,
    PlanOrder,
    ProviderDown,
    Started,
    ask,
)
from app.payments.razorpay import Razorpay
from app.payments.stripe import Stripe
from app.settings import Settings

__all__ = [
    "Asker", "BadSignature", "Happened", "Order", "PaymentProvider", "PlanOrder", "ProviderDown",
    "Started", "ask", "providers_from",
]  # fmt: skip


def providers_from(settings: Settings, asker: Asker = ask) -> dict[str, PaymentProvider]:
    """The ones that are set up. A key without its webhook secret counts as not set up:
    money would arrive and nobody would notice."""
    found: dict[str, PaymentProvider] = {}
    if settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET:
        found["stripe"] = Stripe(
            settings.STRIPE_SECRET_KEY.get_secret_value(),
            [
                s.get_secret_value()
                for s in (settings.STRIPE_WEBHOOK_SECRET, settings.STRIPE_CONNECT_WEBHOOK_SECRET)
                if s
            ],
            asker,
            client_id=settings.STRIPE_CLIENT_ID,
        )
    if (
        settings.RAZORPAY_KEY_ID
        and settings.RAZORPAY_KEY_SECRET
        and settings.RAZORPAY_WEBHOOK_SECRET
    ):
        partner = settings.RAZORPAY_PARTNER_SECRET
        found["razorpay"] = Razorpay(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET.get_secret_value(),
            settings.RAZORPAY_WEBHOOK_SECRET.get_secret_value(),
            asker,
            own_account=settings.RAZORPAY_ACCOUNT_ID,
            partner_id=settings.RAZORPAY_PARTNER_ID,
            partner_secret=partner.get_secret_value() if partner else "",
        )
    return found
