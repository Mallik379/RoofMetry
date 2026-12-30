"""Send one test email with the SMTP settings from `.env`, to see that they work.

uv run python scripts/send_test_mail.py you@example.com
"""

import argparse
import sys
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.mail import smtp_sender
from app.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("to")
    to = parser.parse_args().to
    settings = get_settings()
    if not settings.SMTP_HOST or not settings.SMTP_FROM:
        raise SystemExit("Fill in SMTP_HOST and SMTP_FROM in .env first (see .env.example).")
    message = EmailMessage()
    message["From"], message["To"] = settings.SMTP_FROM, to
    message["Subject"] = f"{settings.PRODUCT_NAME}: test email"
    message.set_content("The email settings work.\n")
    smtp_sender(settings)(message)
    print("The mail server accepted the email. Now look in the mailbox, also under spam.")


if __name__ == "__main__":
    main()
