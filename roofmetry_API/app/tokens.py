"""Login tokens. The browser keeps the token; the database keeps only its hash."""

import hashlib
import secrets


def hash_token(token: str) -> bytes:
    """The value stored in login_sessions.token_hash."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def new_login_token() -> tuple[str, bytes]:
    """A new random token for the browser, and the hash to store."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)
