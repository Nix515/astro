from __future__ import annotations

import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path


class AlertMailer:
    def __init__(self, recipient: str = "nddnix124@gmail.com") -> None:
        self.recipient = recipient

    def send(self, subject: str, body: str) -> bool:
        import os

        host = os.getenv("ASTRO_SMTP_HOST", "")
        port = int(os.getenv("ASTRO_SMTP_PORT", "587"))
        username = os.getenv("ASTRO_SMTP_USERNAME", "")
        password = os.getenv("ASTRO_SMTP_PASSWORD", "")
        sender = os.getenv("ASTRO_ALERT_FROM", username)
        if not host or not username or not password:
            return False

        message = EmailMessage()
        message["Subject"] = f"ASTRO SECURITY ALERT: {subject}"
        message["From"] = sender
        message["To"] = self.recipient
        message.set_content(body)

        context = ssl.create_default_context()
        try:
            with smtplib.SMTP(host, port, timeout=10) as smtp:
                smtp.starttls(context=context)
                smtp.login(username, password)
                smtp.send_message(message)
            return True
        except (smtplib.SMTPException, OSError, TimeoutError):
            return False


def alert_severity(event: str) -> str:
    if any(word in event for word in ("attack", "injection", "code", "binary", "breach", "exploit")):
        return "critical"
    return "high"
