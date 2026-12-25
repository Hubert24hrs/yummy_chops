"""Text messages, e-mail and WhatsApp templates (services/channels.py): what is sent, and what a refusal means."""

from __future__ import annotations

import json
import smtplib

import httpx
import pytest

from gudmeal_api.config import Settings
from gudmeal_api.domain.notices import Way, page_for, sms_text
from gudmeal_api.domain.people import international
from gudmeal_api.services import channels
from gudmeal_api.services.channels import NotSent, SmtpEmail, TermiiSms, WhatsAppNotices, channels_from
from gudmeal_api.services.whatsapp import CloudApiSender, SandboxSender


def test_a_text_message_is_short_and_plain():
    text = sms_text("Order cancelled", "Mama Put can’t make it – ₦4,500 goes back to you. Ọ̀fàdá is sold out")
    assert text == (
        "Yummy Chops: Order cancelled. Mama Put can't make it - N4,500 goes back to you. Ofada is sold out"
    )
    assert sms_text("Where should your refund go?", "Tell us").startswith(
        "Yummy Chops: Where should your refund go? Tell"
    )
    long = sms_text("News", "word " * 200)
    assert len(long) <= 306 and long.endswith("...") and long.isascii()


@pytest.mark.parametrize(
    ("typed", "number"),
    [
        ("0803 123 4567", "2348031234567"),
        ("+234 803 123 4567", "2348031234567"),
        ("2348031234567", "2348031234567"),
        ("+234 0803 123 4567", "2348031234567"),
        ("+44 20 7946 0958", "442079460958"),
        ("12345", None),
        ("call me", None),
        ("", None),
        (None, None),
    ],
)
def test_a_number_as_phone_companies_want_it(typed, number):
    assert international(typed) == number


def test_the_page_that_belongs_to_the_news():
    assert page_for({"order_id": "o1", "status": "delivered"}) == "/orders/o1"
    assert page_for({"ticket_id": "t1", "order_id": "o1"}) == "/support"
    assert page_for({"group_order_id": "g1"}) == "/group/g1"
    assert page_for({}) == "/account"


def termii(answer) -> TermiiSms:
    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return TermiiSms(http, base_url="https://sms.example/", api_key="test-key", sender_id="YummyChops")


async def test_termii_gets_a_service_message():
    asked = []

    def answer(request):
        asked.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"code": "ok", "message_id": "1", "message": "Successfully Sent"})

    await termii(answer).send("2348031234567", "Hello")
    assert asked == [
        (
            "https://sms.example/api/sms/send",
            {
                "api_key": "test-key",
                "to": "2348031234567",
                "from": "YummyChops",
                "sms": "Hello",
                "type": "plain",
                "channel": "dnd",
            },
        )
    ]


@pytest.mark.parametrize(
    ("status", "body", "again"),
    [
        (500, {}, True),
        (429, {}, True),
        (400, {"message": "Insufficient balance"}, False),
        (200, {"code": "failed"}, False),
        (200, "not json", False),
    ],
)
async def test_termii_refuses(status, body, again):
    def answer(request):
        return httpx.Response(status, text=body if isinstance(body, str) else json.dumps(body))

    with pytest.raises(NotSent) as refused:
        await termii(answer).send("2348031234567", "Hello")
    assert refused.value.again is again and "test-key" not in str(refused.value)


@pytest.mark.parametrize(("error", "again"), [(httpx.ConnectError, True), (httpx.ReadTimeout, False)])
async def test_no_second_message_when_the_first_may_have_gone_out(error, again):
    def answer(request):
        raise error("no")

    with pytest.raises(NotSent) as refused:
        await termii(answer).send("2348031234567", "Hello")
    assert refused.value.again is again


class FakePost:
    """Stands in for a mail server; `problem` is what it says to the letter."""

    letters: list = []
    steps: list = []
    problem: Exception | None = None

    def __init__(self, host, port, timeout, context=None):
        FakePost.steps = [f"{host}:{port}", *(["encrypted"] if context else [])]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def starttls(self, context):
        FakePost.steps.append("encrypted")

    def login(self, username, password):
        FakePost.steps.append(f"login {username}")

    def send_message(self, message):
        if FakePost.problem:
            raise FakePost.problem
        FakePost.letters.append(message)


@pytest.fixture
def post(monkeypatch):
    FakePost.letters, FakePost.problem = [], None
    monkeypatch.setattr(channels.smtplib, "SMTP", FakePost)
    monkeypatch.setattr(channels.smtplib, "SMTP_SSL", FakePost)
    return FakePost


def mailbox(port: int = 587) -> SmtpEmail:
    return SmtpEmail(
        host="mail.example",
        port=port,
        username="orders",
        password="secret",
        sender="Yummy Chops <orders@example.com>",
        reply_to="help@example.com",
    )


@pytest.mark.parametrize("port", [587, 465])
async def test_an_e_mail_with_a_link(post, port):
    await mailbox(port).send(
        "ada@example.com",
        "Order\ncancelled",
        "Mama <b>Put</b> can't make it.",
        "https://web.example/orders/1",
    )
    [letter] = post.letters
    assert post.steps == [f"mail.example:{port}", "encrypted", "login orders"]
    assert letter["Subject"] == "Order cancelled" and letter["To"] == "ada@example.com"
    assert letter["Reply-To"] == "help@example.com" and letter["Auto-Submitted"] == "auto-generated"
    text = letter.get_body(("plain",)).get_content()
    page = letter.get_body(("html",)).get_content()
    assert "can't make it." in text and "https://web.example/orders/1" in text
    assert "<b>" not in page and "&lt;b&gt;Put" in page and 'href="https://web.example/orders/1"' in page


@pytest.mark.parametrize(
    ("problem", "again"),
    [
        (smtplib.SMTPRecipientsRefused({"a@example.com": (550, b"no such user")}), False),
        (smtplib.SMTPRecipientsRefused({"a@example.com": (451, b"try later")}), True),
        (smtplib.SMTPAuthenticationError(535, b"wrong password"), False),
        (smtplib.SMTPDataError(421, b"busy"), True),
        (TimeoutError(), True),
    ],
)
async def test_the_mail_server_refuses(post, problem, again):
    post.problem = problem
    with pytest.raises(NotSent) as refused:
        await mailbox().send("a@example.com", "Hello", "Text", "https://web.example")
    assert refused.value.again is again


async def test_a_whatsapp_template():
    asked = []

    def answer(request):
        asked.append(json.loads(request.content))
        return httpx.Response(200, json={"messages": [{"id": "wamid"}]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    sender = CloudApiSender(http, token="t", phone_number_id="1", version="v27.0")
    await WhatsAppNotices(sender, template="order_news", language="en").send(
        "234803", "On the way", "Musa\n has it"
    )
    assert asked == [
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": "234803",
            "type": "template",
            "template": {
                "name": "order_news",
                "language": {"code": "en"},
                "components": [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": "On the way"},
                            {"type": "text", "text": "Musa has it"},
                        ],
                    }
                ],
            },
        }
    ]


@pytest.mark.parametrize(
    ("status", "code", "again"),
    [(400, 132001, False), (400, 131026, False), (400, 130429, True), (429, 80007, True), (503, None, True)],
)
async def test_whatsapp_refuses(status, code, again):
    def answer(request):
        return httpx.Response(status, json={"error": {"code": code}})

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    sender = CloudApiSender(http, token="t", phone_number_id="1", version="v27.0")
    with pytest.raises(NotSent) as refused:
        await WhatsAppNotices(sender, template="order_news", language="en").send("234803", "a", "b")
    assert refused.value.again is again


def ways(**settings) -> set[Way]:
    s = Settings(environment="test", **settings)
    return set(channels_from(s, httpx.AsyncClient(), SandboxSender()).ways)


def test_a_way_exists_only_with_all_its_settings():
    termii_settings = {
        "sms_provider": "termii",
        "termii_base_url": "https://sms.example",
        "termii_api_key": "k",
        "sms_sender_id": "YummyChops",
    }
    mail = {
        "smtp_host": "mail.example",
        "smtp_username": "orders",
        "smtp_password": "p",
        "email_from": "orders@example.com",
    }
    assert ways() == set()
    assert ways(**termii_settings) == {Way.SMS}
    assert ways(**mail) == {Way.EMAIL}
    assert ways(whatsapp_enabled=True, whatsapp_notice_template="order_news") == {Way.WHATSAPP}
    for each in (termii_settings, mail):
        for left_out in each:
            assert ways(**{k: v for k, v in each.items() if k != left_out}) == set(), left_out


@pytest.mark.parametrize(
    ("settings", "problem"),
    [
        ({"sms_provider": "termii", "sms_sender_id": "YummyChops"}, "TERMII_API_KEY"),
        ({"smtp_host": "mail.example"}, "EMAIL_FROM"),
        ({"call_masking_number": "+2342012345678", "call_masking_secret": "short"}, "CALL_MASKING_SECRET"),
    ],
)
def test_a_server_in_the_cloud_does_not_start_half_set_up(settings, problem):
    assert any(problem in said for said in Settings(environment="test", **settings)._cloud_problems())
