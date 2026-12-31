"""News by text message, e-mail and WhatsApp, next to the app's own notices (ADR-0044).

Each way needs an account with a provider and its settings (docs/DEPLOYMENT.md). Without them the way does not exist:
nothing is sent, and nobody is offered it."""

from __future__ import annotations

import asyncio
import html
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

import httpx

from ..config import Settings
from ..domain.notices import Way
from ..domain.whatsapp import template_message
from .whatsapp import WhatsAppSender, WhatsAppSendError


class NotSent(Exception):
    """A provider did not take a message. `again`: for a passing reason, and it surely did not go out."""

    def __init__(self, reason: str, *, again: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.again = again


class SmsSender(Protocol):
    async def send(self, to: str, text: str) -> None:
        """`to`: digits with the country's code, 2348031234567."""
        ...


class EmailSender(Protocol):
    async def send(self, to: str, subject: str, text: str, link: str | None) -> None: ...


class TemplateSender(Protocol):
    async def send(self, to: str, title: str, body: str) -> None: ...


class TermiiSms:
    """https://developers.termii.com/messaging-api. Its "dnd" route is the one for service messages: it reaches numbers on
    do-not-disturb, and MTN numbers at night. Termii has to switch it on for an account."""

    def __init__(self, http: httpx.AsyncClient, *, base_url: str, api_key: str, sender_id: str) -> None:
        self.http = http
        self.url = f"{base_url.rstrip('/')}/api/sms/send"
        self.api_key = api_key
        self.sender_id = sender_id

    async def send(self, to: str, text: str) -> None:
        body = {
            "api_key": self.api_key,
            "to": to,
            "from": self.sender_id,
            "sms": text,
            "type": "plain",
            "channel": "dnd",
        }
        r = await _post(self.http, self.url, body)
        if r.status_code >= 300 or _code(r) != "ok":
            raise NotSent(f"HTTP {r.status_code}", again=r.status_code == 429 or r.status_code >= 500)


async def _post(http: httpx.AsyncClient, url: str, body: dict[str, str]) -> httpx.Response:
    try:
        return await http.post(url, json=body, timeout=15)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
        raise NotSent(type(error).__name__, again=True) from error
    except httpx.HTTPError as error:  # it may have gone out: a second one would be worse than none
        raise NotSent(type(error).__name__, again=False) from error


def _code(r: httpx.Response) -> str | None:
    try:
        answer = r.json()
    except ValueError:
        return None
    return str(answer.get("code")) if isinstance(answer, dict) else None


class SmtpEmail:
    """Any mailbox or mail service that takes mail over SMTP, always encrypted."""

    def __init__(
        self, *, host: str, port: int, username: str, password: str, sender: str, reply_to: str = ""
    ) -> None:
        self.host, self.port = host, port
        self.username, self.password = username, password
        self.sender, self.reply_to = sender, reply_to

    async def send(self, to: str, subject: str, text: str, link: str | None) -> None:
        message = EmailMessage()
        message["Subject"] = " ".join(subject.split())
        message["From"] = self.sender
        message["To"] = to
        if self.reply_to:
            message["Reply-To"] = self.reply_to
        message["Auto-Submitted"] = "auto-generated"
        message.set_content(f"{text}\n\n{link}\n" if link else f"{text}\n")
        message.add_alternative(_page(subject, text, link), subtype="html")
        try:
            await asyncio.to_thread(self._hand_in, message)
        except smtplib.SMTPRecipientsRefused as error:
            passing = all(400 <= code < 500 for code, _ in error.recipients.values())
            raise NotSent("recipient refused", again=passing) from error
        except smtplib.SMTPResponseException as error:
            raise NotSent(f"SMTP {error.smtp_code}", again=400 <= error.smtp_code < 500) from error
        except (OSError, smtplib.SMTPException) as error:
            raise NotSent(type(error).__name__, again=True) from error

    def _hand_in(self, message: EmailMessage) -> None:
        secure = ssl.create_default_context()
        if self.port == 465:
            with smtplib.SMTP_SSL(self.host, self.port, timeout=15, context=secure) as server:
                server.login(self.username, self.password)
                server.send_message(message)
            return
        with smtplib.SMTP(self.host, self.port, timeout=15) as server:
            server.starttls(context=secure)
            server.login(self.username, self.password)
            server.send_message(message)


def _page(title: str, text: str, link: str | None) -> str:
    title, text = html.escape(title), html.escape(text)
    way_in = f'<a href="{html.escape(link, quote=True)}">Open in Yummy Chops</a>' if link else ""
    return (
        '<div style="font-family:Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;color:#222">'
        f'<h1 style="font-size:20px;margin:0 0 12px">{title}</h1>'
        f'<p style="font-size:16px;line-height:1.5;margin:0 0 20px">{text}</p>'
        f'<p style="margin:0">{way_in}</p></div>'
    )


class WhatsAppNotices:
    """News to a number that is connected to an account. Outside a chat WhatsApp only takes a template that Meta approved:
    ours has two gaps, the title and the text."""

    #: Too many messages at the moment (developers.facebook.com, WhatsApp error codes).
    PASSING = frozenset({4, 80007, 130429, 131056})

    def __init__(self, sender: WhatsAppSender, *, template: str, language: str) -> None:
        self.sender = sender
        self.template = template
        self.language = language

    async def send(self, to: str, title: str, body: str) -> None:
        try:
            await self.sender.send(to, template_message(self.template, self.language, [title, body]))
        except WhatsAppSendError as error:
            raise NotSent(
                f"WhatsApp {error.code or error.status}",
                again=error.status >= 500 or error.code in self.PASSING,
            ) from error
        except httpx.HTTPError as error:
            raise NotSent(type(error).__name__, again=isinstance(error, httpx.ConnectError)) from error


@dataclass(frozen=True)
class Channels:
    """The ways that are set up."""

    sms: SmsSender | None = None
    email: EmailSender | None = None
    whatsapp: TemplateSender | None = None

    @property
    def ways(self) -> frozenset[Way]:
        there = {Way.SMS: self.sms, Way.EMAIL: self.email, Way.WHATSAPP: self.whatsapp}
        return frozenset(way for way, sender in there.items() if sender is not None)


def channels_from(settings: Settings, http: httpx.AsyncClient, whatsapp: WhatsAppSender) -> Channels:
    s = settings
    sms: SmsSender | None = None
    email: EmailSender | None = None
    if s.sms_provider == "termii" and s.termii_api_key and s.termii_base_url and s.sms_sender_id:
        sms = TermiiSms(
            http,
            base_url=s.termii_base_url,
            api_key=s.termii_api_key.get_secret_value(),
            sender_id=s.sms_sender_id,
        )
    if s.smtp_host and s.smtp_username and s.smtp_password and s.email_from:
        email = SmtpEmail(
            host=s.smtp_host,
            port=s.smtp_port,
            username=s.smtp_username,
            password=s.smtp_password.get_secret_value(),
            sender=s.email_from,
            reply_to=s.support_email.strip(),
        )
    templates = (
        WhatsAppNotices(whatsapp, template=s.whatsapp_notice_template, language=s.whatsapp_notice_language)
        if s.whatsapp_enabled and s.whatsapp_notice_template
        else None
    )
    return Channels(sms=sms, email=email, whatsapp=templates)
