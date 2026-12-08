"""Outgoing email: a Mailer protocol, a fake for tests and an SMTP implementation."""

import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from audit.config import Settings


class Mailer(Protocol):
    def send(
        self, *, to: str, subject: str, text: str, html: str | None = None,
        attachments: list[tuple[str, bytes, str]] = (),
    ) -> None: ...


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, *, to, subject, text, html=None, attachments=()):
        self.sent.append(
            {"to": to, "subject": subject, "text": text, "html": html,
             "attachments": list(attachments)}
        )


def build_message(
    *, sender: str, to: str, subject: str, text: str, html: str | None = None,
    attachments=(),
) -> EmailMessage:
    """attachments: (filename, content, mime type like "application/pdf")."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html is not None:
        msg.add_alternative(html, subtype="html")
    for filename, content, mime in attachments:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(
            content, maintype=maintype or "application", subtype=subtype or "octet-stream",
            filename=filename,
        )
    return msg


class SmtpMailer:
    def __init__(self, settings: Settings):
        self.settings = settings

    def send(self, *, to, subject, text, html=None, attachments=()):
        s = self.settings
        msg = build_message(
            sender=s.mail_from, to=to, subject=subject, text=text, html=html,
            attachments=attachments,
        )
        # Verify the server certificate and host name: without a context smtplib encrypts but accepts
        # any certificate, so anyone on the network could read the password, codes and reports.
        context = ssl.create_default_context()
        if s.smtp_port == 465:
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=20, context=context)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)
        with server:
            if s.smtp_port != 465:
                server.starttls(context=context)
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_password)
            server.send_message(msg)
