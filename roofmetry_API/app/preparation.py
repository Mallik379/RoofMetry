"""Claiming preparation work for address projects.

The work is a row in `locations`. A worker claims the oldest waiting row with
FOR UPDATE SKIP LOCKED, so two workers started together never take the same project.
"""

import uuid
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

# A row stays `running` while a worker prepares it. If the worker died, the row is
# taken again once it has not changed for this long.
STALE_AFTER = timedelta(minutes=10)

_CLAIM = text(
    """
    UPDATE locations
       SET prep_status = 'running',
           prep_attempts = prep_attempts + 1,
           prep_error = NULL,
           prep_changed_at = now()
     WHERE project_id = (
             SELECT project_id
               FROM locations
              WHERE prep_status = 'queued'
                 OR (prep_status = 'running' AND prep_changed_at < now() - :stale_after)
              ORDER BY prep_changed_at
              LIMIT 1
                FOR UPDATE SKIP LOCKED
           )
    RETURNING project_id
    """
)


def claim_next_location(session: Session, stale_after: timedelta = STALE_AFTER) -> uuid.UUID | None:
    """Mark the oldest waiting project as running and return its id, or None.

    The caller commits. Until then the row stays locked, and other workers skip it.
    """
    return session.execute(_CLAIM, {"stale_after": stale_after}).scalar_one_or_none()
