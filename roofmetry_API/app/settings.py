"""Settings, read from environment variables and the file `.env`."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote

from pydantic import SecretStr, field_validator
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

    # Where people open the app. Links in emails start with it.
    APP_URL: str = "http://localhost:5173"
    # Encrypts the secrets of two-step sign-in. Without it that cannot be switched on.
    SECRET_KEY: SecretStr | None = None

    # Without SMTP_HOST, emails are written to `data/mail` (only in development).
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_SECURITY: Literal["starttls", "tls", "none"] = "starttls"
    SMTP_USER: str = ""
    SMTP_PASSWORD: SecretStr = SecretStr("")
    # The sender, such as hello@example.com.
    SMTP_FROM: str = ""

    # The virus scanner ClamAV (clamd). Without a host, uploads are not scanned.
    CLAMAV_HOST: str = ""
    CLAMAV_PORT: int = 3310

    # Results without a person. Switch it on only after the comparison with roofs measured
    # by hand (API-39) shows that they are good enough. Companies then still choose.
    AUTO_RESULTS_ALLOWED: bool = False

    # The photo of Alachua County, Florida. Only for tests until the county allows its use in
    # reports that are sold.
    ALACHUA_PHOTOS: bool = False

    # Off: everything is free, and no screen speaks of credits.
    BILLING_ENABLED: bool = False
    # Who writes the receipts: name, address and tax number, separated by |.
    SELLER: str = ""

    # Payment providers. Each is off until its key and its webhook secret are set.
    STRIPE_SECRET_KEY: SecretStr | None = None
    STRIPE_WEBHOOK_SECRET: SecretStr | None = None
    # Of the second webhook, for the accounts of companies ("Connected accounts").
    STRIPE_CONNECT_WEBHOOK_SECRET: SecretStr | None = None
    # Lets companies connect their own account; found in the Connect settings of Stripe.
    STRIPE_CLIENT_ID: str = ""
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: SecretStr | None = None
    RAZORPAY_WEBHOOK_SECRET: SecretStr | None = None
    # For payments into the accounts of companies: our own account and the partner keys.
    RAZORPAY_ACCOUNT_ID: str = ""
    RAZORPAY_PARTNER_ID: str = ""
    RAZORPAY_PARTNER_SECRET: SecretStr | None = None

    # The second look at the borders by an AI service. Off until both are set.
    AI_SERVICE: Literal["", "claude", "openai", "gemini"] = ""
    AI_API_KEY: SecretStr | None = None
    # Empty: the usual model of the service (app/second_look/services.py).
    AI_MODEL: str = ""
    # Dollars for a million tokens, such as 4/20 (sent/answered). Only for another model.
    AI_PRICE: str = ""
    # For each company.
    AI_LOOKS_PER_DAY: int = 20

    # The folder with the backups of the database. The newest has to be from the last day.
    BACKUP_DIR: Path | None = None
    # How large the database may grow, if there is a limit. 0: no limit.
    DATABASE_MAX_GB: float = 0
    # The worker shows its numbers for Prometheus there, such as 127.0.0.1:9100.
    METRICS_ADDRESS: str = ""

    @field_validator("BACKUP_DIR", mode="before")
    @classmethod
    def _no_folder(cls, value: object) -> object:
        return value or None

    @field_validator("SECRET_KEY")
    @classmethod
    def _long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value():
            return None
        if len(value.get_secret_value()) < 32:
            raise ValueError("SECRET_KEY needs at least 32 random characters.")
        return value

    @field_validator(
        "STRIPE_SECRET_KEY",
        "STRIPE_WEBHOOK_SECRET",
        "STRIPE_CONNECT_WEBHOOK_SECRET",
        "RAZORPAY_KEY_SECRET",
        "RAZORPAY_WEBHOOK_SECRET",
        "RAZORPAY_PARTNER_SECRET",
        "AI_API_KEY",
    )
    @classmethod
    def _empty_is_not_set(cls, value: SecretStr | None) -> SecretStr | None:
        return value if value is not None and value.get_secret_value() else None

    @field_validator("AI_PRICE")
    @classmethod
    def _two_prices(cls, value: str) -> str:
        if value and not re.fullmatch(r"\d+(\.\d+)?/\d+(\.\d+)?", value):
            raise ValueError("AI_PRICE must look like 4/20: dollars for tokens sent and answered.")
        return value

    @property
    def ai_prices(self) -> tuple[float, float] | None:
        if not self.AI_PRICE:
            return None
        sent, answered = self.AI_PRICE.split("/")
        return float(sent), float(answered)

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
