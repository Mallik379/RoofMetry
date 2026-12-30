"""The logo of a company."""

import logging
import uuid

from sqlalchemy.orm import Session

from app.models import Company
from app.storage import LocalStorage
from app.uploads import clean_logo

log = logging.getLogger(__name__)


def set_logo(session: Session, storage: LocalStorage, company: Company, data: bytes | None) -> None:
    """Stores the logo, or removes it, and commits. Reports made before keep the logo they
    have. Only the pixels are taken over, so nothing else in the file survives."""
    before, key = company.logo_key, None
    if data is not None:
        key = f"companies/{company.id}/logo-{uuid.uuid4()}.png"
        storage.put(key, clean_logo(data))
    company.logo_key = key
    try:
        session.commit()
    except BaseException:
        session.rollback()
        if key:
            storage.delete(key)
        raise
    if before:
        try:
            storage.delete(before)
        except OSError:  # nobody uses the file any more
            log.exception("an old logo could not be deleted")
