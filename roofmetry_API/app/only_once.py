"""`Idempotency-Key` (API-29): an order that is sent twice is carried out once.

The first request puts a row in `idempotency_keys` before it starts. The database lets only
one do that, so also of two requests at the same moment only one goes on; the other waits for
its answer. Only good answers are kept: after an error the same key can be tried again."""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import sessionmaker
from starlette.datastructures import UploadFile

from app.api_keys import identify
from app.errors import ApiError
from app.models import IdempotencyKey
from app.uploads import MAX_BYTES

HEADER = "Idempotency-Key"
CHANGES = ("POST", "PUT")
WRITE = "projects:write"  # the right that every one of them needs
KEPT = text("interval '7 days'")
# A row without an answer after this time was left by a server that stopped halfway.
GIVEN_UP = text("interval '10 minutes'")
WAIT_S = 30.0


async def fingerprint(request: Request) -> str:
    """The content, however it was packed: every upload has other marks between its parts."""
    seal = hashlib.sha256(f"{request.method} {request.url.path}?{request.url.query}".encode())

    def add(*parts: bytes) -> None:
        for part in parts:
            seal.update(len(part).to_bytes(8, "big") + part)

    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        form = await request.form()
        for name, value in sorted(form.multi_items(), key=lambda item: item[0]):
            if isinstance(value, UploadFile):
                data = await value.read(MAX_BYTES + 1)
                await value.seek(0)
                add(b"file", name.encode(), (value.filename or "").encode(), data)
            else:
                add(b"field", name.encode(), value.encode())
    else:
        body = await request.body()
        try:  # spaces and the order of the fields do not matter
            body = json.dumps(json.loads(body), sort_keys=True).encode()
        except (ValueError, RecursionError):
            pass
        add(b"body", body)
    return seal.hexdigest()


class Rows:
    def __init__(self, sessions: sessionmaker, company_id: uuid.UUID, key: str) -> None:
        self.sessions, self.company_id, self.key = sessions, company_id, key
        self.mine = (IdempotencyKey.company_id == company_id) & (IdempotencyKey.key == key)

    def claim(self, request_hash: str) -> bool:
        """True: this request is the first and has to do the work."""
        with self.sessions() as db:
            unfinished = IdempotencyKey.status_code.is_(None)
            old = IdempotencyKey.created_at < func.now() - KEPT
            left = self.mine & unfinished & (IdempotencyKey.created_at < func.now() - GIVEN_UP)
            db.execute(
                delete(IdempotencyKey).where(
                    left | ((IdempotencyKey.company_id == self.company_id) & old)
                )
            )
            first = db.execute(
                insert(IdempotencyKey)
                .values(company_id=self.company_id, key=self.key, request_hash=request_hash)
                .on_conflict_do_nothing()
                .returning(IdempotencyKey.key)
            ).scalar_one_or_none()
            db.commit()
            return first is not None

    def look(self) -> tuple[str, int | None, Any] | None:
        with self.sessions() as db:
            found = db.execute(
                select(
                    IdempotencyKey.request_hash,
                    IdempotencyKey.status_code,
                    IdempotencyKey.response,
                ).where(self.mine)
            ).one_or_none()
            return tuple(found) if found else None

    def finish(self, status: int, answer: Any) -> None:
        with self.sessions() as db:
            db.execute(
                update(IdempotencyKey)
                .where(self.mine)
                .values(status_code=status, response=answer)
                .execution_options(synchronize_session=False)
            )
            db.commit()

    def forget(self) -> None:
        with self.sessions() as db:
            db.execute(
                delete(IdempotencyKey).where(self.mine, IdempotencyKey.status_code.is_(None))
            )
            db.commit()


class OnlyOnce(APIRoute):
    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def once(request: Request) -> Response:
            key = request.headers.get(HEADER)
            if key is None or request.method not in CHANGES:
                return await handle(request)
            if not 1 <= len(key) <= 200 or not key.isprintable():
                raise ApiError(
                    422, "bad_idempotency_key", f"{HEADER} needs 1 to 200 plain characters."
                )
            kind, _, secret = request.headers.get("authorization", "").partition(" ")
            caller = await run_in_threadpool(
                identify, request, secret.strip() if kind.lower() == "bearer" else None
            )
            if WRITE not in caller.scopes:  # is told so, and never sees a kept answer
                return await handle(request)
            rows = Rows(request.app.state.session_factory, caller.user.company_id, key)
            content = await fingerprint(request)
            if not await run_in_threadpool(rows.claim, content):
                return await self._first_answer(rows, content)
            try:
                answer = await handle(request)
            except BaseException:
                await asyncio.shield(run_in_threadpool(rows.forget))
                raise
            # From here on the work is done, so the row stays even if keeping the answer fails.
            if answer.status_code < 300:
                kept = json.loads(answer.body) if answer.body else None
                await run_in_threadpool(rows.finish, answer.status_code, kept)
            else:
                await run_in_threadpool(rows.forget)
            return answer

        return once

    @staticmethod
    async def _first_answer(rows: Rows, content: str) -> Response:
        waited = 0.0
        while True:
            found = await run_in_threadpool(rows.look)
            if found is not None and found[0] != content:
                raise ApiError(
                    409,
                    "idempotency_key_reused",
                    f"This {HEADER} was used before with other content. Use a new one.",
                )
            if found is not None and found[1] is not None:
                headers = {"Idempotent-Replay": "true"}
                return JSONResponse(found[2], status_code=found[1], headers=headers)
            if found is None or waited >= WAIT_S:
                # The first one failed, or still works on it.
                raise ApiError(
                    409,
                    "still_working",
                    "The first request with this key is not finished, or failed. Send it again "
                    "in a moment.",
                    {"retry_after_s": 5},
                )
            await asyncio.sleep(0.2)
            waited += 0.2
