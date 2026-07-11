from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage

_REQUIRED_ENV = (
    "SUPPORT_SMTP_HOST",
    "SUPPORT_SMTP_PORT",
    "SUPPORT_FROM_EMAIL",
    "SUPPORT_IT_EMAIL",
)


def notify_it(report_text: str) -> None:
    missing = [name for name in _REQUIRED_ENV if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"missing notification configuration: {', '.join(missing)}")

    host = os.environ["SUPPORT_SMTP_HOST"]
    port = int(os.environ["SUPPORT_SMTP_PORT"])
    sender = os.environ["SUPPORT_FROM_EMAIL"]
    recipient = os.environ["SUPPORT_IT_EMAIL"]
    username = os.getenv("SUPPORT_SMTP_USERNAME")
    password = os.getenv("SUPPORT_SMTP_PASSWORD")

    message = EmailMessage()
    message["Subject"] = "Support-Agent incident escalation"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(report_text)

    with smtplib.SMTP(host, port, timeout=10) as client:
        client.starttls()
        if username and password:
            client.login(username, password)
        client.send_message(message)
