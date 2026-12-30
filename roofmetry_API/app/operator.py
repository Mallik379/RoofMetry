"""For the person who runs the platform. On the server, in the folder of the API:

    python -m app.operator --help
    python -m app.operator grant "Alder Roofing" 50 --reason "Thank you for testing"

Every change is written to the activity log. A company is given by its id or its exact
name."""

import argparse
import sys
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounts import find_user
from app.audit import log_automatic
from app.credits import balance, charge_ref, lock_credits
from app.db import get_engine
from app.models import (
    Commission,
    Company,
    CreditEntry,
    CreditPack,
    CreditPrice,
    Membership,
    Payment,
    PaymentAccount,
    Plan,
    Project,
    Subscription,
)
from app.payments import ProviderDown, providers_from
from app.receipts import money
from app.settings import get_settings

PRODUCTS = ("roof", "commercial", "gutter", "fascia", "siding", "drawing")
PROVIDERS = ("stripe", "razorpay")


class Wrong(Exception):
    """Told to the operator in one line."""


def find_company(db: Session, text: str) -> Company:
    try:
        row = db.get(Company, uuid.UUID(text))
        rows = [row] if row else []
    except ValueError:
        rows = list(
            db.execute(select(Company).where(func.lower(Company.name) == text.lower())).scalars()
        )
    if not rows:
        raise Wrong(f'There is no company "{text}".')
    if len(rows) > 1:
        ids = ", ".join(str(r.id) for r in rows)
        raise Wrong(f"{len(rows)} companies have this name. Use the id: {ids}")
    return rows[0]


def _log(db: Session, company: Company | None, action: str, target: str, **detail) -> None:
    log_automatic(db, company.id if company else None, "operator", action, target, **detail)


def _reason(args) -> str:
    if not args.reason.strip():
        raise Wrong("Give a reason.")
    return args.reason.strip()[:300]


# --- what it can do -------------------------------------------------------------------------


def companies(db: Session, args) -> str:
    question = select(Company).order_by(Company.name, Company.created_at)
    if args.search:
        question = question.where(Company.name.icontains(args.search, autoescape=True))
    rows = db.execute(question).scalars()
    return "\n".join(f"{c.id}  {balance(db, c.id):>7}  {c.name}" for c in rows) or "None."


def grant(db: Session, args) -> str:
    company, reason = find_company(db, args.company), _reason(args)
    if args.credits == 0:
        raise Wrong("Zero credits change nothing.")
    lock_credits(db, company.id)
    if balance(db, company.id) + args.credits < 0:
        raise Wrong(f"The company only has {balance(db, company.id)} credits.")
    db.add(
        CreditEntry(
            company_id=company.id, delta=args.credits, reason="grant", ref=str(uuid.uuid4())
        )
    )
    _log(db, company, "credits_granted", reason, credits=args.credits)
    db.flush()
    return f"{company.name} now has {balance(db, company.id)} credits."


def give_back(db: Session, args) -> str:
    """The credits of one measurement. Once."""
    company, reason = find_company(db, args.company), _reason(args)
    try:
        ref = charge_ref(uuid.UUID(args.project), args.product)
    except ValueError:
        raise Wrong("The project needs its id.") from None
    lock_credits(db, company.id)
    found = {
        row.reason: row.delta
        for row in db.execute(
            select(CreditEntry).where(CreditEntry.company_id == company.id, CreditEntry.ref == ref)
        ).scalars()
    }
    if "measurement" not in found:
        raise Wrong("Nothing was charged for this.")
    if "returned" in found:
        raise Wrong("These credits were given back already.")
    back = -found["measurement"]
    db.add(CreditEntry(company_id=company.id, delta=back, reason="returned", ref=ref))
    _log(db, company, "credits_returned", reason, credits=back, project_id=args.project)
    db.flush()
    return f"{back} credits given back. {company.name} now has {balance(db, company.id)}."


def refund(db: Session, args) -> str:
    """Asks the provider. The credits go when its message arrives."""
    reason = _reason(args)
    try:
        row = db.get(Payment, uuid.UUID(args.payment), with_for_update=True)
    except ValueError:
        row = None
    if row is None or row.kind != "platform" or row.status != "paid":
        raise Wrong("There is no such payment that could be refunded.")
    amount = row.amount_minor if args.amount is None else args.amount
    if not 0 < amount <= row.amount_minor:
        raise Wrong(f"The amount is between 1 and {row.amount_minor}.")
    provider = args.providers.get(row.provider)
    if provider is None:
        raise Wrong(f"{row.provider} is not set up on this server.")
    before = db.execute(
        select(func.count()).where(
            CreditEntry.company_id == row.company_id,
            CreditEntry.reason == "refund",
            CreditEntry.ref.startswith(f"{row.id}:"),
        )
    ).scalar_one()
    try:
        # The same command twice in a row refunds once.
        provider.refund(row.provider_ref, amount, f"{row.id.hex}-{before}", None)
    except ProviderDown as error:
        raise Wrong(f"The refund was not taken: {error}") from None
    company = db.get(Company, row.company_id) if row.company_id else None
    _log(db, company, "payment_refunded", reason, payment_id=str(row.id), amount=amount)
    return f"{money(row.currency, amount)} is on its way back. The credits go when it is done."


def price(db: Session, args) -> str:
    company = find_company(db, args.company) if args.company else None
    row = db.execute(
        select(CreditPrice)
        .where(
            CreditPrice.product == args.product,
            CreditPrice.company_id == company.id if company else CreditPrice.company_id.is_(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    where = f"for {company.name}" if company else "in the list"
    if args.credits == "none":
        if row is None:
            raise Wrong(f"There is no price {where}.")
        db.delete(row)
        said = f"The price of {args.product} {where} is gone."
    else:
        if not args.credits.isdecimal() or int(args.credits) > 1_000_000:
            raise Wrong('The price is a whole number of credits, or "none".')
        if row is None:
            row = CreditPrice(company_id=company.id if company else None, product=args.product)
            db.add(row)
        row.credits = int(args.credits)
        said = f"{args.product} costs {row.credits} credits {where}."
    _log(db, company, "price_changed", args.product, credits=args.credits)
    return said


def _sale(row, args) -> None:
    for name in ("credits", "currency", "amount"):
        value = getattr(args, name)
        field = "amount_minor" if name == "amount" else name
        if value is not None:
            setattr(row, field, value.upper() if name == "currency" else value)
        elif getattr(row, field) is None:
            raise Wrong(f"A new one needs --{name}.")
    if not (len(row.currency) == 3 and row.currency.isascii() and row.currency.isalpha()):
        raise Wrong("The currency has three letters, such as USD.")
    if row.credits <= 0 or row.amount_minor <= 0:
        raise Wrong("Credits and amount are more than 0.")
    if args.active is not None:
        row.active = args.active == "yes"


def pack(db: Session, args) -> str:
    row = db.get(CreditPack, args.id, with_for_update=True) or CreditPack(id=args.id, active=False)
    _sale(row, args)
    db.add(row)
    _log(db, None, "pack_changed", row.id, credits=row.credits, amount=row.amount_minor)
    state = "for sale" if row.active else "not for sale"
    return f"Pack {row.id}: {row.credits} credits, {row.amount_minor} {row.currency}, {state}."


def plan(db: Session, args) -> str:
    row = db.get(Plan, args.id, with_for_update=True) or Plan(id=args.id, active=False)
    used = db.execute(select(Subscription.id).where(Subscription.plan_id == args.id)).first()
    new = (args.credits, args.currency, args.amount, args.period)
    if used is not None and any(v is not None for v in new):
        raise Wrong("Companies have this plan. Make a new one with the new price instead.")
    for name in ("title", "period"):
        if getattr(args, name) is not None:
            setattr(row, name, getattr(args, name))
        elif getattr(row, name) is None:
            raise Wrong(f"A new plan needs --{name}.")
    _sale(row, args)
    for name in ("stripe_price", "razorpay_plan"):
        if getattr(args, name) is not None:
            setattr(row, name, getattr(args, name) or None)
    db.add(row)
    _log(db, None, "plan_changed", row.id, credits=row.credits, amount=row.amount_minor)
    state = "for sale" if row.active else "not for sale"
    return (
        f"Plan {row.id}: {row.credits} credits every {row.period}, "
        f"{row.amount_minor} {row.currency}, {state}."
    )


def staff(db: Session, args) -> str:
    person = find_user(db, args.email)
    if person is None:
        raise Wrong("There is no account with this email. Sign up first.")
    person.platform_role = None if args.role == "none" else args.role
    _log(db, None, "platform_role_changed", person.email, role=args.role)
    if person.platform_role is None:
        return f"{person.email} is no longer platform staff."
    hint = "" if person.totp_on else " They must switch on two-step sign-in before it works."
    return f"{person.email} is now {person.platform_role}.{hint}"


def partner(db: Session, args) -> str:
    company = find_company(db, args.company)
    if args.of is not None:
        if args.of == "none":
            company.partner_id = None
            _log(db, company, "partner_changed", "none")
            return f"{company.name} has no partner."
        boss = find_company(db, args.of)
        if not boss.is_partner or boss.id == company.id:
            raise Wrong(f"{boss.name} is not a partner of this company. Make it one first.")
        company.partner_id = boss.id
        _log(db, company, "partner_changed", boss.name)
        return f"{company.name} was brought by {boss.name}."
    if args.share is None:
        raise Wrong("Give --share, or --of with the partner of this company.")
    if args.share == "none":
        company.is_partner = False
        _log(db, company, "partner_changed", "stopped")
        return f"{company.name} is no longer a partner."
    whole, _, rest = args.share.partition(".")
    if not (whole.isdecimal() and len(rest) <= 2 and (rest.isdecimal() or not rest)):
        raise Wrong("The share is a percentage such as 10 or 12.5.")
    share = int(whole) * 100 + int(rest.ljust(2, "0"))
    if share > 10_000:
        raise Wrong("The share is at most 100.")
    company.is_partner, company.commission_bp = True, share
    _log(db, company, "partner_changed", company.name, share_bp=share)
    return f"{company.name} is a partner and gets {args.share}% of new payments."


def partner_user(db: Session, args) -> str:
    company, person = find_company(db, args.company), find_user(db, args.email)
    if not company.is_partner:
        raise Wrong(f"{company.name} is not a partner. Make it one first.")
    if person is None:
        raise Wrong("There is no account with this email. Sign up first.")
    member = db.get(Membership, (company.id, person.id), with_for_update=True)
    if member is not None and member.role == "owner":
        busy = db.execute(select(Project.id).where(Project.company_id == company.id)).first()
        if busy is not None:
            raise Wrong(
                f"{person.email} owns {company.name}, which has projects. Use another account: "
                "a partner does not see projects."
            )
    if member is None:
        member = Membership(company_id=company.id, user_id=person.id)
        db.add(member)
    member.role = "partner"
    _log(db, company, "role_changed", person.email, after="partner")
    return f"{person.email} now sees the partner page of {company.name}."


def _open_shares(db: Session, partner_id: uuid.UUID, currency: str) -> tuple[list[Commission], int]:
    rows = list(
        db.execute(
            select(Commission)
            .where(
                Commission.partner_id == partner_id,
                Commission.currency == currency,
                Commission.status.in_(("due", "owed_back")),
            )
            .with_for_update()
        ).scalars()
    )
    return rows, sum(c.amount_minor if c.status == "due" else -c.amount_minor for c in rows)


def commissions(db: Session, args) -> str:
    company = find_company(db, args.partner)
    rows = db.execute(
        select(Commission.currency, Commission.status, func.sum(Commission.amount_minor))
        .where(Commission.partner_id == company.id)
        .group_by(Commission.currency, Commission.status)
        .order_by(Commission.currency, Commission.status)
    ).all()
    lines = [f"{status:>10}  {money(currency, amount)}" for currency, status, amount in rows]
    for currency in sorted({r[0] for r in rows}):
        _, net = _open_shares(db, company.id, currency)
        lines.append(f"to pay now: {money(currency, net)}, in the smallest unit {net}")
    return "\n".join(lines) or "No commission yet."


def settle(db: Session, args) -> str:
    """After the money was sent outside the app. The amount has to be exactly the open one,
    so nothing that came in meanwhile is settled by mistake."""
    company, reason = find_company(db, args.partner), _reason(args)
    currency = args.currency.upper()
    rows, net = _open_shares(db, company.id, currency)
    if not rows:
        raise Wrong("Nothing is open in this currency.")
    if net != args.amount:
        raise Wrong(f"The open amount is {net} ({money(currency, net)}), not {args.amount}.")
    for row in rows:
        # A part that was owed back is done with. What was left of its share was settled
        # before, but a later refund must not ask for the returned part again.
        payment = db.get(Payment, row.payment_id)
        if row.status == "due":
            row.status = "settled"
        elif payment.status == "refunded":
            row.status = "reversed"
        else:
            row.status = "settled"
            row.basis_minor = payment.amount_minor - row.basis_minor
            row.amount_minor = row.basis_minor * row.rate_bp // 10_000
    _log(db, company, "commission_settled", reason, amount=net, currency=currency)
    return f"{len(rows)} settled, {money(currency, net)} in all."


def account(db: Session, args) -> str:
    company = find_company(db, args.company)
    row = db.get(PaymentAccount, (company.id, args.provider), with_for_update=True)
    if args.ref == "none":
        if row is None:
            raise Wrong("There is no such account.")
        db.delete(row)
        _log(db, company, "payment_account_changed", args.provider, account="none")
        return f"{company.name} has no {args.provider} account any more."
    taken = db.execute(
        select(PaymentAccount).where(
            PaymentAccount.provider == args.provider,
            PaymentAccount.account_ref == args.ref,
            PaymentAccount.company_id != company.id,
        )
    ).scalar_one_or_none()
    if taken is not None:
        raise Wrong("Another company uses this account.")
    if row is None:
        row = PaymentAccount(company_id=company.id, provider=args.provider)
        db.add(row)
    row.account_ref = args.ref
    _log(db, company, "payment_account_changed", args.provider, account=args.ref)
    return f"{company.name} is paid through {args.provider} account {args.ref}."


# --- the command line --------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(
        prog="python -m app.operator", description="Runs the platform. See each one with --help."
    )
    several = main.add_subparsers(required=True, metavar="WHAT")

    def command(name: str, do, words: str) -> argparse.ArgumentParser:
        one = several.add_parser(name, help=words, description=words)
        one.set_defaults(do=do)
        return one

    one = command("companies", companies, "list companies with their credits")
    one.add_argument("search", nargs="?")

    one = command("grant", grant, "give credits, or take them with a negative number")
    one.add_argument("company")
    one.add_argument("credits", type=int)
    one.add_argument("--reason", required=True)

    one = command("give-back", give_back, "give back the credits of one measurement")
    one.add_argument("company")
    one.add_argument("project", help="the id of the project")
    one.add_argument("--product", choices=PRODUCTS[:-1], default="roof")
    one.add_argument("--reason", required=True)

    one = command("refund", refund, "pay back money, all of it or a part")
    one.add_argument("payment", help="the id of the payment")
    one.add_argument("--amount", type=int, help="in the smallest unit; without it, everything")
    one.add_argument("--reason", required=True)

    one = command("price", price, "what a product costs in credits")
    one.add_argument("product", choices=PRODUCTS)
    one.add_argument("credits", help='a number, or "none" to remove the price')
    one.add_argument("--company", help="an agreed price for this company only")

    for name, do, words in (
        ("pack", pack, "credits to buy once"),
        ("plan", plan, "credits every month or year"),
    ):
        one = command(name, do, words)
        one.add_argument("id")
        one.add_argument("--credits", type=int)
        one.add_argument("--currency")
        one.add_argument("--amount", type=int, help="in the smallest unit, such as cents")
        one.add_argument("--active", choices=("yes", "no"))
    one.add_argument("--title")
    one.add_argument("--period", choices=("month", "year"))
    one.add_argument("--stripe-price")
    one.add_argument("--razorpay-plan")

    one = command("staff", staff, "who may open the platform page")
    one.add_argument("email")
    one.add_argument("role", choices=("admin", "super_admin", "none"))

    one = command("partner", partner, "partners and the companies they brought")
    one.add_argument("company")
    one.add_argument("--share", help='make it a partner with this percentage, or "none"')
    one.add_argument("--of", help='the partner that brought this company, or "none"')

    one = command("partner-user", partner_user, "who sees the partner page")
    one.add_argument("email")
    one.add_argument("company")

    one = command("commissions", commissions, "what a partner earned, and what is open")
    one.add_argument("partner")

    one = command("settle", settle, "record that the open commission was paid")
    one.add_argument("partner")
    one.add_argument("currency")
    one.add_argument("amount", type=int, help="exactly the open amount, in the smallest unit")
    one.add_argument("--reason", required=True, help="such as the number of the transfer")

    one = command("account", account, "where the customers of a company pay")
    one.add_argument("company")
    one.add_argument("provider", choices=PROVIDERS)
    one.add_argument("ref", help='the account id of the provider, or "none"')
    return main


def run(db: Session, argv: list[str], providers: dict | None = None) -> str:
    args = parser().parse_args(argv)
    args.providers = providers_from(get_settings()) if providers is None else providers
    try:
        said = args.do(db, args)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return said


def main() -> int:
    try:
        with Session(get_engine(), expire_on_commit=False) as db:
            print(run(db, sys.argv[1:]))
    except Wrong as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
