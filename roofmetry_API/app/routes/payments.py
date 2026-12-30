"""Buying credits, plans, and the messages of the payment providers."""

import logging
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit import log as log_action
from app.deps import OWNER, Db, Owner, require
from app.errors import ApiError
from app.models import CreditPack, Payment, Plan, Subscription
from app.payments import BadSignature, Order, PaymentProvider, PlanOrder, ProviderDown
from app.payments.book import store
from app.receipts import money
from app.request_projects import prepare_by_itself
from app.routes.address import Finder
from app.routes.billing import must_be_on
from app.routes.projects import Storage
from app.settings import get_settings

log = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/billing",
    tags=["billing"],
    dependencies=[Depends(require(*OWNER)), Depends(must_be_on)],
)
messages = APIRouter(prefix="/api/payments", tags=["payments"])

Name = Literal["stripe", "razorpay"]
MOST_BYTES = 1024 * 1024


def get_providers(request: Request) -> dict[str, PaymentProvider]:
    return request.app.state.payment_providers


Providers = Annotated[dict[str, PaymentProvider], Depends(get_providers)]


class PackOut(BaseModel):
    id: str
    credits: int
    price: str


class PlanOut(PackOut):
    title: str
    period: str
    providers: list[str]


class MyPlan(BaseModel):
    plan: str
    title: str
    status: str
    period_end: str | None
    ends_at_period_end: bool


class Offers(BaseModel):
    providers: list[str]
    packs: list[PackOut]
    plans: list[PlanOut]
    my_plan: MyPlan | None


class Buy(BaseModel):
    provider: Name
    pack: str | None = None
    plan: str | None = None

    @model_validator(mode="after")
    def _one(self) -> "Buy":
        if (self.pack is None) == (self.plan is None):
            raise ValueError("choose a pack or a plan")
        return self


class PayAt(BaseModel):
    url: str  # the provider's own page. Coming back from it proves nothing.


def provider_named(providers: dict[str, PaymentProvider], name: str) -> PaymentProvider:
    if name not in providers:
        raise ApiError(503, "not_set_up", f"Paying with {name.title()} is not set up.")
    return providers[name]


def no_answer(error: ProviderDown) -> ApiError:
    log.warning("a payment provider refused or did not answer: %s", error)
    return ApiError(
        503, "payment_down", "The payment service does not answer right now. Try again later."
    )


def _live(db: Session, company_id: uuid.UUID, lock: bool = False) -> Subscription | None:
    question = select(Subscription).where(
        Subscription.company_id == company_id, Subscription.status.in_(("active", "past_due"))
    )
    return db.execute(question.with_for_update() if lock else question).scalar_one_or_none()


def _plan_ref(plan: Plan, provider: str) -> str | None:
    return plan.stripe_price if provider == "stripe" else plan.razorpay_plan


@router.get("/offers", summary="Packs and plans to buy")
def offers(db: Db, user: Owner, providers: Providers) -> Offers:
    packs = db.execute(select(CreditPack).where(CreditPack.active).order_by(CreditPack.credits))
    plans = db.execute(select(Plan).where(Plan.active).order_by(Plan.credits, Plan.id))
    live = _live(db, user.company_id)
    mine = None
    if live is not None:
        mine = MyPlan(
            plan=live.plan_id,
            title=db.get(Plan, live.plan_id).title,
            status=live.status,
            period_end=live.period_end.date().isoformat() if live.period_end else None,
            ends_at_period_end=live.ends_at_period_end,
        )
    return Offers(
        providers=list(providers),
        packs=[
            PackOut(id=p.id, credits=p.credits, price=money(p.currency, p.amount_minor))
            for p in packs.scalars()
        ],
        plans=[
            PlanOut(
                id=p.id,
                credits=p.credits,
                price=money(p.currency, p.amount_minor),
                title=p.title,
                period=p.period,
                providers=[n for n in providers if _plan_ref(p, n)],
            )
            for p in plans.scalars()
        ],
        my_plan=mine,
    )


@router.post("/buy", status_code=201, summary="Start paying for a pack or a plan")
def buy(body: Buy, db: Db, user: Owner, providers: Providers) -> PayAt:
    provider = provider_named(providers, body.provider)
    back = f"{get_settings().APP_URL.rstrip('/')}/settings/billing"
    if body.pack is not None:
        pack = db.get(CreditPack, body.pack)
        if pack is None or not pack.active:
            raise ApiError(404, "pack_not_found", "This pack is not for sale.")
        row = Payment(
            id=uuid.uuid4(),
            company_id=user.company_id,
            kind="platform",
            provider=provider.name,
            currency=pack.currency,
            amount_minor=pack.amount_minor,
            credits=pack.credits,
        )
        order = Order(row.id, f"{pack.credits:,} credits", row.currency, row.amount_minor, back)
        db.add(row)
        log_action(db, user, "payment_started", pack.id, payment_id=row.id)
        return begin(db, row, lambda: provider.start_payment(order))

    plan = db.get(Plan, body.plan)
    ref = _plan_ref(plan, provider.name) if plan is not None and plan.active else None
    if ref is None:
        raise ApiError(404, "plan_not_found", "This plan is not for sale here.")
    if _live(db, user.company_id) is not None:
        raise ApiError(409, "has_a_plan", "Your company has a plan already. End it first.")
    row = Subscription(
        id=uuid.uuid4(), company_id=user.company_id, plan_id=plan.id, provider=provider.name
    )
    db.add(row)
    log_action(db, user, "payment_started", plan.id, subscription_id=row.id)
    return begin(db, row, lambda: provider.start_plan(PlanOrder(row.id, ref, plan.period, back)))


def begin(db: Session, row: Payment | Subscription, start) -> PayAt:
    """Our row is stored first: a message can arrive before the provider's answer."""
    db.commit()
    try:
        started = start()
    except ProviderDown as error:
        row.status = "failed" if isinstance(row, Payment) else "ended"
        db.commit()
        raise no_answer(error) from None
    model = type(row)
    db.execute(
        update(model)
        .where(model.id == row.id, model.status == "pending", model.provider_ref.is_(None))
        .values(provider_ref=started.ref)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return PayAt(url=started.url)


@router.post("/plan/end", summary="End the plan with the paid period. Credits stay")
def end_plan(db: Db, user: Owner, providers: Providers) -> Offers:
    live = _live(db, user.company_id, lock=True)
    if live is None:
        raise ApiError(409, "no_plan", "Your company has no plan.")
    if not live.ends_at_period_end:
        try:
            provider_named(providers, live.provider).end_plan(live.provider_ref)
        except ProviderDown as error:
            db.rollback()
            raise no_answer(error) from None
        live.ends_at_period_end = True
        log_action(db, user, "plan_ended", live.plan_id)
    db.commit()
    return offers(db, user, providers)


# --- messages from the providers ------------------------------------------------------------------


async def _body(request: Request) -> bytes:
    data = bytearray()
    async for piece in request.stream():
        data += piece
        if len(data) > MOST_BYTES:
            raise ApiError(413, "too_large", "This message is too large.")
    return bytes(data)


@messages.post("/{provider}/events", summary="Signed messages of a payment provider")
async def events(
    provider: Name, request: Request, providers: Providers, storage: Storage, finder: Finder
) -> dict[str, bool]:
    """Only these add credits. A failure here makes the provider send it again later."""
    if provider not in providers:
        raise ApiError(404, "not_set_up", f"{provider.title()} is not set up.")
    asked = providers[provider]
    body = await _body(request)
    paid = await run_in_threadpool(_take, request, asked, dict(request.headers), body)
    if paid is not None:
        await run_in_threadpool(_begin_work, request, storage, finder, paid)
    return {"received": True}


def _take(
    request: Request, provider: PaymentProvider, headers: dict, body: bytes
) -> uuid.UUID | None:
    """The payment, when one has just arrived."""
    try:
        it = provider.read(headers, body)
    except BadSignature:
        raise ApiError(400, "bad_signature", "The signature is not right.") from None
    except ProviderDown as error:
        raise no_answer(error) from None
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError):
        log.exception("a signed message of %s could not be read", provider.name)
        raise ApiError(422, "not_understood", "This message was not understood.") from None
    with request.app.state.session_factory() as db:
        outcome = store(db, provider.name, it)
        db.commit()
    log.info("%s %s %s: %s", provider.name, it.type, it.event_id, outcome)
    return it.payment_id if outcome == "paid" else None


def _begin_work(request: Request, storage, finder, payment_id: uuid.UUID) -> None:
    """A request that was waiting for its payment starts, when its website does that by
    itself. Never fails: the payment is stored, and a person can still start it."""
    with request.app.state.session_factory() as db:
        row = db.get(Payment, payment_id)
        if row is not None and row.request_id is not None:
            prepare_by_itself(db, storage, finder, row.request_id)
