"""Settings, read from environment variables and the file `.env`."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_DIR = Path(__file__).resolve().parent.parent


def normalize_database_url(url: str) -> str:
    """Make a database address safe to parse.

    A password may contain characters such as `@` or `:` that have a meaning in an
    address. The host always comes after the *last* `@`, so split there and escape
    the password. Passwords that are already escaped stay as they are.
    """
    url = url.strip()
    scheme, sep, rest = url.partition("://")
    if not sep or "@" not in rest:
        return url
    credentials, _, host_part = rest.rpartition("@")
    user, colon, password = credentials.partition(":")
    if not colon:
        return url
    password = quote(unquote(password), safe="")
    return f"{scheme}://{user}:{password}@{host_part}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=API_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    PRODUCT_NAME: str = "Roofmetry"
    # Only "development" lets the sign-in cookie travel without HTTPS.
    ENVIRONMENT: Literal["development", "production"] = "production"
    DATABASE_URL: str
    # All tables live in this schema, not in `public`.
    DB_SCHEMA: str = "roof"
    # Uploaded files and working images. The folder `data/` is ignored by git.
    STORAGE_DIR: Path = API_DIR.parent / "data"

    @field_validator("DATABASE_URL")
    @classmethod
    def _normalize(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator("DB_SCHEMA")
    @classmethod
    def _plain_name(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", value):
            raise ValueError(
                "DB_SCHEMA must be a plain name: small letters, digits and _ only, "
                "starting with a letter or _."
            )
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
