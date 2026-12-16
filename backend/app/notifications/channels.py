"""Notification channel plug-ins (CORE-04). Free channels on by default; WhatsApp off (C4).

These channels deliver internal alerts to NovuLabs staff only. Messages to clients never go
through here (constraint C6).
"""

import smtplib
import ssl
from collections.abc import Callable
from email.message import EmailMessage
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.models.core import Notification, User
from app.services import mail_errors


class ChannelError(Exception):
    pass


class Channel(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    def send(self, user: User, notification: Notification) -> None: ...


def _text(n: Notification) -> str:
    settings = get_settings()
    link = f"\n{settings.app_base_url.rstrip('/')}{n.link}" if n.link else ""
    return f"{n.title}\n\n{n.body}{link}".strip()


def _smtp_connect() -> smtplib.SMTP:
    s = get_settings()
    assert s.smtp_host
    context = ssl.create_default_context()  # certificates are verified
    if s.smtp_ssl:
        return smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30, context=context)
    smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30)
    if s.smtp_starttls:
        smtp.starttls(context=context)
    return smtp


# Replaced in tests with a fake server.
smtp_connect: Callable[[], smtplib.SMTP] = _smtp_connect


def send_email(to: str, subject: str, body: str) -> None:
    """Send one plain-text alert e-mail from SMTP_FROM. Raises ChannelError with a message an
    Admin can act on (ENG-02)."""
    s = get_settings()
    if not s.smtp_host:
        raise ChannelError("SMTP_HOST is not set")
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtp_connect() as smtp:
            if s.smtp_username and s.smtp_password:
                smtp.login(s.smtp_username, s.smtp_password)
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        raise ChannelError(mail_errors.describe(exc, "SMTP", s.smtp_host, s.smtp_port)) from exc


class EmailChannel:
    name = "email"

    def is_configured(self) -> bool:
        return bool(get_settings().smtp_host)

    def send(self, user: User, notification: Notification) -> None:
        send_email(user.email, f"[Novu Deal Radar] {notification.title}", _text(notification))


class TelegramChannel:
    name = "telegram"
    api_base = "https://api.telegram.org"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=20)

    def is_configured(self) -> bool:
        return bool(get_settings().telegram_bot_token)

    def send(self, user: User, notification: Notification) -> None:
        token = get_settings().telegram_bot_token
        chat_id = (user.notification_prefs or {}).get("telegram_chat_id")
        if not token:
            raise ChannelError("TELEGRAM_BOT_TOKEN is not set")
        if not chat_id:
            raise ChannelError(f"User {user.email} has no telegram_chat_id")
        try:
            resp = self._client.post(
                f"{self.api_base}/bot{token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": _text(notification),
                    "disable_web_page_preview": True,
                },
            )
        except httpx.HTTPError as exc:
            raise ChannelError(f"Telegram request failed: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise ChannelError(f"Telegram HTTP {resp.status_code}: {resp.text[:200]}")


class SlackChannel:
    name = "slack"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=20)

    def is_configured(self) -> bool:
        return bool(get_settings().slack_webhook_url)

    def send(self, user: User, notification: Notification) -> None:
        url = get_settings().slack_webhook_url
        if not url:
            raise ChannelError("SLACK_WEBHOOK_URL is not set")
        try:
            resp = self._client.post(url, json={"text": f"@{user.name}: {_text(notification)}"})
        except httpx.HTTPError as exc:
            raise ChannelError(f"Slack request failed: {type(exc).__name__}") from exc
        if resp.status_code >= 300:
            raise ChannelError(f"Slack HTTP {resp.status_code}")


class WhatsAppChannel:
    """Paid channel placeholder (C4): disabled unless WHATSAPP_ENABLED and a plug-in is added."""

    name = "whatsapp"

    def is_configured(self) -> bool:
        return False

    def send(self, user: User, notification: Notification) -> None:
        raise ChannelError("WhatsApp plug-in is disabled (paid channel, off by default)")


def default_channels() -> dict[str, Channel]:
    return {
        c.name: c for c in (EmailChannel(), TelegramChannel(), SlackChannel(), WhatsAppChannel())
    }
