from __future__ import annotations

import smtplib
from datetime import date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from .config import Settings
from .logging_config import get_logger
from .models import Topic

logger = get_logger(__name__)


class Mailer:
    """Gmail SMTP mailer using smtplib.SMTP_SSL on port 465.

    Send-to and send-from are both the user's Gmail — highest-trust delivery path.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send_digest(self, topic: Topic, markdown_body: str, html_body: str | None) -> None:
        """Send the digest email with multipart text/plain + text/html."""
        subject = f"ResearchOps — {topic.title} — {date.today().isoformat()}"
        self._send(subject=subject, plain=markdown_body, html=html_body)

    def send_plain(self, subject: str, body: str) -> None:
        """Send a simple plaintext email (used for failure and budget notices)."""
        self._send(subject=subject, plain=body, html=None)

    def _send(self, subject: str, plain: str, html: str | None) -> None:
        s = self._settings
        addr = s.gmail_address
        password = s.gmail_app_password.get_secret_value()

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = addr
        msg["To"] = addr

        msg.attach(MIMEText(plain, "plain", "utf-8"))
        if html:
            msg.attach(MIMEText(html, "html", "utf-8"))

        try:
            with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30) as server:
                server.login(addr, password)
                server.sendmail(addr, [addr], msg.as_string())
            logger.info("Email sent: %s", subject)
        except smtplib.SMTPException as exc:
            logger.error("Failed to send email '%s': %s", subject, exc)
            raise
