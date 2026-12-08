"""Outgoing email: a Mailer protocol, a fake for tests and an SMTP implementation."""

import re
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from audit.config import Settings, is_gmail


_ADDRESS = re.compile(r"[^\s<>()\[\]\"',;:]+@[^\s<>()\[\]\"',;:]+")


def describe_error(exc: BaseException) -> str:
    """A log line for a failed send: the error type and, for an SMTP reply, the server's code and
    text, so the log says why (e.g. "530 5.7.0 Authentication Required"). Addresses are masked, and
    no setting or secret is ever part of it."""
    name = type(exc).__name__
    if isinstance(exc, smtplib.SMTPResponseException):
        reply = exc.smtp_error
        if isinstance(reply, bytes):
            reply = reply.decode("utf-8", "replace")
        reply = _ADDRESS.sub("[address]", " ".join(str(reply).split()))[:300]
        return f"{name} {exc.smtp_code} {reply}"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = sorted({code for code, _ in exc.recipients.values()})
        return f"{name} {', '.join(str(c) for c in codes)}"
    return name


class Mailer(Protocol):
    def send(
        self, *, to: str, subject: str, text: str,
        attachments: list[tuple[str, bytes, str]] = (),
    ) -> None: ...


def build_message(
    *, sender: str, to: str, subject: str, text: str, attachments=(),
) -> EmailMessage:
    """attachments: (filename, content, mime type like "application/pdf")."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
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

    def send(self, *, to, subject, text, attachments=()):
        s = self.settings
        msg = build_message(
            sender=s.mail_from, to=to, subject=subject, text=text, attachments=attachments,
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
                password = s.smtp_password
                if is_gmail(s):  # Google shows app passwords in groups of four: "abcd efgh ijkl mnop"
                    password = password.replace(" ", "")
                server.login(s.smtp_user.strip(), password)
            server.send_message(msg)
