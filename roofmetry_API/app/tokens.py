"""Login tokens and API keys. Their owner keeps them; the database keeps only a hash."""

import hashlib
import secrets


def hash_token(token: str) -> bytes:
    """The value stored in login_sessions.token_hash."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def new_login_token() -> tuple[str, bytes]:
    """A new random token for the browser, and the hash to store."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def new_api_key() -> tuple[str, str, bytes]:
    """A new API key: the key itself, shown once; its first letters, to tell keys apart; and
    the hash to store. The first letters leave about 200 random bits unknown."""
    key = "rk_" + secrets.token_urlsafe(32)
    return key, key[:12], hash_token(key)
