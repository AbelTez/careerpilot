"""Outbound email over our own SMTP server.

Registration sends its own verification codes rather than leaning on
Supabase's mailer, so the template, the sender and the send rate are all ours.
Supabase remains the user store; it just never sends anything.

stdlib smtplib rather than an async client: it is one blocking call per
message, already present, and a worker thread keeps the event loop free
without adding a dependency.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

import anyio

from app.core.config import settings

logger = logging.getLogger("careerpilot.notifications.email")

TIMEOUT_SECONDS = 20.0


class EmailError(RuntimeError):
    """Raised when a message could not be handed to the SMTP server."""


def is_configured() -> bool:
    return settings.smtp_configured


def build_message(*, to: str, subject: str, text: str, html: str | None = None) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((settings.smtp_from_name, settings.mail_sender))
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    return message


def _send_blocking(message: EmailMessage) -> None:
    context = ssl.create_default_context()
    host, port = settings.smtp_host, settings.smtp_port
    try:
        # 465 is implicit TLS; everything else negotiates STARTTLS, which is
        # what 587 expects. Sending credentials before the upgrade would put
        # them on the wire in clear text.
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=context, timeout=TIMEOUT_SECONDS) as server:
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(message)
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        raise EmailError(str(exc)) from exc


async def send(*, to: str, subject: str, text: str, html: str | None = None) -> None:
    """Send one message. Raises EmailError so the caller can decide what to do.

    Unlike the webhook emitter, this one does not swallow failures: a
    verification code that was never delivered must not look like success, or
    the person waits for an email that is not coming.
    """
    if not is_configured():
        raise EmailError("SMTP is not configured (set SMTP_HOST, SMTP_USER, SMTP_PASSWORD)")
    message = build_message(to=to, subject=subject, text=text, html=html)
    await anyio.to_thread.run_sync(_send_blocking, message)
    logger.info("sent %r to %s", subject, to)
