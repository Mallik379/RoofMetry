"""Two-step sign-in with an authenticator app (TOTP, RFC 6238) and recovery codes."""

import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from app.errors import ApiError
from app.models import User
from app.settings import get_settings
from app.tokens import hash_token

STEP_S = 30
DIGITS = 6
RECOVERY_CODES = 10
_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # none that look alike


def _box() -> Fernet:
    key = get_settings().SECRET_KEY
    if key is None:
        raise ApiError(
            503,
            "not_set_up",
            "Two-step sign-in is not set up on this server yet. SECRET_KEY is missing.",
        )
    digest = hashlib.sha256(b"two-step sign-in:" + key.get_secret_value().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def new_secret() -> bytes:
    return secrets.token_bytes(20)


def lock_up(secret: bytes) -> bytes:
    return _box().encrypt(secret)


def _open(user: User) -> bytes:
    try:
        return _box().decrypt(user.totp_secret)
    except InvalidToken:
        raise ApiError(
            503, "not_set_up", "The second step cannot be checked: SECRET_KEY was changed."
        ) from None


def as_text(secret: bytes) -> str:
    """For typing it into the app by hand."""
    return base64.b32encode(secret).decode()


def app_link(secret: bytes, email: str) -> str:
    """What the QR code holds. The authenticator app lists it under the product name."""
    name = quote(get_settings().PRODUCT_NAME)
    return (
        f"otpauth://totp/{name}:{quote(email)}?secret={as_text(secret)}&issuer={name}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_S}"
    )


def code_at(secret: bytes, step: int) -> str:
    digest = hmac.new(secret, step.to_bytes(8, "big"), hashlib.sha1).digest()
    at = digest[-1] & 15
    number = int.from_bytes(digest[at : at + 4], "big") & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def use_app_code(user: User, code: str, now: float | None = None) -> bool:
    """True once per code. Also takes the code just before and after, for slow fingers and
    clocks that are a little off."""
    code = re.sub(r"\s", "", code)
    if user.totp_secret is None or not re.fullmatch(r"[0-9]{6}", code):
        return False
    secret = _open(user)
    current = int((time.time() if now is None else now) // STEP_S)
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(code_at(secret, step), code) and step > user.totp_last_step:
            user.totp_last_step = step
            return True
    return False


def use_code(user: User, code: str) -> bool:
    """A code from the app or a recovery code; either works once. The caller has locked the
    user's row and commits."""
    if use_app_code(user, code):
        return True
    hashed = hash_token(_plain(code))
    left = [h for h in user.recovery_hashes if not hmac.compare_digest(h, hashed)]
    if len(left) == len(user.recovery_hashes):
        return False
    user.recovery_hashes = left
    return True


def _plain(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", code.lower())


def new_recovery_codes(user: User) -> list[str]:
    """Ten new codes; the ones before stop working. Shown once, only hashes are stored."""
    codes = []
    for _ in range(RECOVERY_CODES):
        letters = "".join(secrets.choice(_LETTERS) for _ in range(16))  # 79 bits
        codes.append("-".join(letters[i : i + 4] for i in range(0, 16, 4)))
    user.recovery_hashes = [hash_token(_plain(c)) for c in codes]
    return codes
