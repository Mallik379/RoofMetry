"""Everything of a company as one ZIP: JSON, and the files as they were uploaded or made.

Secrets are left out: hashes of passwords and keys, and codes. They are of no use to
anybody but an attacker."""

import json
import re
import uuid
import zipfile
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from app.models import (
    AiCheck,
    ApiKey,
    ApiUsage,
    AuditEntry,
    BuildingGroup,
    CheckedValue,
    Commission,
    Company,
    CreditEntry,
    CreditPrice,
    CustomerPrice,
    CustomerRequest,
    Image,
    Invite,
    Location,
    Measurement,
    Membership,
    Outline,
    Payment,
    PaymentAccount,
    Project,
    Report,
    SidePhoto,
    Subscription,
    Takeoff,
    User,
    WebhookEndpoint,
    Website,
)
from app.storage import LocalStorage

SECRET = {"token_hash", "secret_hash", "password_hash", "totp_secret", "totp_last_step",
          "recovery_hashes", "verify_token"}  # fmt: skip

# One file each, for the whole company.
WHOLE = {
    "invites": Invite,
    "prices": CustomerPrice,
    "websites": Website,
    "api-keys": ApiKey,
    "api-usage": ApiUsage,
    "webhooks": WebhookEndpoint,
    "credits": CreditEntry,
    "credit-prices": CreditPrice,
    "plans": Subscription,
    "payments": Payment,
    "payment-accounts": PaymentAccount,
    "log": AuditEntry,
}
OF_PROJECT = {
    "place": Location,
    "images": Image,
    "drawing": Outline,
    "measurements": Measurement,
    "side_photos": SidePhoto,
    "reports": Report,
    "second_looks": AiCheck,
}
OF_MEASUREMENT = {"checked_values": CheckedValue, "takeoffs": Takeoff}

# Not in it, each for a reason. A test looks that no table is forgotten.
LEFT_OUT = {
    "login_sessions": "only hashes",
    "password_resets": "only hashes",
    "idempotency_keys": "answers that were given already",
    "webhook_deliveries": "messages; what they say is in the projects",
    "emails": "sent emails are not kept",
    "exports": "this file itself",
    "file_deletions": "work of the server",
    "payment_events": "of the platform",
    "credit_packs": "of the platform",
    "plans": "of the platform",
    "schedules": "of the platform",
    "check_runs": "of the platform",
    "alerts": "of the platform",
}

README = """Everything {company} has stored, made on {day} (UTC).

company.json         the company, its team and customers
projects/            one folder for each project, with project.json and its files
groups/              buildings that belong together, and their reports
requests/            what customers asked for, and the files they sent
other/               prices, websites, payments, credits and the log of actions

Lengths are in metres, areas in square metres, and money is in the smallest unit, such as
cents. Aerial photos keep the credit that stands with each image.
"""


def _plain(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, timedelta):
        return value.total_seconds()
    return value if isinstance(value, str | int | float | bool | dict | list) else None


def _dict(row) -> dict[str, Any]:
    table: Table = row.__table__
    return {c.name: _plain(getattr(row, c.key)) for c in table.c if c.name not in SECRET}


def _name(words: str, row_id: uuid.UUID) -> str:
    """A folder name that every system can open. The id keeps two alike apart."""
    words = re.sub(r"[^\w -]+", "", words).strip(" .")[:50].strip()
    return f"{words or 'no name'} {str(row_id)[:8]}"


class Bundle:
    def __init__(self, path: Path, storage: LocalStorage) -> None:
        self.zip = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, allowZip64=True)
        self.storage = storage
        self.missing: list[str] = []

    def json(self, name: str, content: Any) -> None:
        self.zip.writestr(name, json.dumps(content, ensure_ascii=False, indent=1))

    def files(self, folder: str, into: str) -> None:
        for key in self.storage.keys(folder):
            name = f"{into}/{key.removeprefix(folder).lstrip('/')}"
            try:
                data = self.storage.get(key)
            except FileNotFoundError:
                self.missing.append(name)
                continue
            # Pictures and PDFs are packed already.
            self.zip.writestr(name, data, zipfile.ZIP_STORED)


def write_export(
    db: Session, storage: LocalStorage, company_id: uuid.UUID, path: Path, still: Any = None
) -> None:
    """`still` is called between projects: the job is alive."""
    company = db.get(Company, company_id)

    def rows(model, *order) -> Iterator:
        question = select(model).where(model.company_id == company_id)
        return db.execute(question.order_by(*(order or model.__table__.primary_key))).scalars()

    bundle = Bundle(path, storage)
    with bundle.zip:
        day = f"{datetime.now():%Y-%m-%d}"
        bundle.zip.writestr("README.txt", README.format(company=company.name, day=day))
        people = db.execute(
            select(User.email, Membership.role, Membership.created_at)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.company_id == company_id)
            .order_by(User.email)
        ).all()
        team = [{"email": e, "role": r, "since": _plain(s)} for e, r, s in people]
        bundle.json("company.json", _dict(company) | {"people": team})
        bundle.files(f"companies/{company_id}", "company")
        for name, model in WHOLE.items():
            bundle.json(f"other/{name}.json", [_dict(row) for row in rows(model)])
        shares = select(Commission).where(Commission.partner_id == company_id)
        bundle.json("other/commission.json", [_dict(c) for c in db.execute(shares).scalars()])

        for group in list(rows(BuildingGroup)):
            folder = f"groups/{_name(group.name, group.id)}"
            reports = db.execute(select(Report).where(Report.group_id == group.id)).scalars()
            bundle.json(
                f"{folder}/group.json", _dict(group) | {"reports": [_dict(r) for r in reports]}
            )
            bundle.files(f"groups/{group.id}", f"{folder}/files")
        for request in list(rows(CustomerRequest)):
            folder = f"requests/{_name(request.contact_name, request.id)}"
            bundle.json(f"{folder}/request.json", _dict(request))
            bundle.files(f"requests/{request.id}", f"{folder}/files")

        ids = list(
            db.execute(
                select(Project.id).where(Project.company_id == company_id).order_by(Project.id)
            ).scalars()
        )
        for project_id in ids:
            project = db.get(Project, project_id)
            about = _dict(project)
            for name, model in OF_PROJECT.items():
                found = db.execute(select(model).where(model.project_id == project_id)).scalars()
                about[name] = [_dict(row) for row in found]
            for name, model in OF_MEASUREMENT.items():
                found = db.execute(
                    select(model)
                    .join(Measurement, Measurement.id == model.measurement_id)
                    .where(Measurement.project_id == project_id)
                ).scalars()
                about[name] = [_dict(row) for row in found]
            folder = f"projects/{_name(project.name, project.id)}"
            bundle.json(f"{folder}/project.json", about)
            bundle.files(str(project_id), f"{folder}/files")
            db.expunge_all()  # one project at a time in memory
            if still is not None:
                still()
        if bundle.missing:
            bundle.json("missing-files.json", bundle.missing)
