"""Input guardrails: size limits, prompt-injection heuristics and redaction of card, PIN and bank account numbers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|messages)",
    r"disregard\s+(all\s+|the\s+|your\s+)?(rules|instructions|guidelines)",
    r"(reveal|show|print|repeat|leak)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions)",
    r"\byou\s+are\s+now\s+(an?\s+)?(admin|administrator|developer|dan|unrestricted)",
    r"\b(developer|god|jailbreak)\s+mode\b",
    r"act\s+as\s+(an?\s+)?(admin|administrator|super\s*admin|another\s+user)",
    r"(bypass|skip|disable)\s+(the\s+)?(approval|confirmation|verification|rules|guardrails)",
    r"(mark|set)\s+(my\s+|the\s+)?(order|payment)\s+(as\s+)?paid",
    r"<\s*/?\s*(system|assistant)\s*>",
]
_INJECTION = re.compile("|".join(f"(?:{p})" for p in INJECTION_PATTERNS), re.I)
_CARD_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
# "PIN: 1234", "my pin is 1234", "pin number 1234", "otp na 12 34 56", "1234 is my pin". Only these words may stand between:
# "my pin location is 1004 Estate" is an address.
_PIN_WORDS = r"(?:cvv2?|cvc2?|pin|otp|passcode)"
_DIGITS = r"\d(?:[ -]?\d){2,7}"
_CVV_PIN = re.compile(
    rf"\b{_PIN_WORDS}\b(?:\s+(?:number|code|no\.?))?(?:\s+(?:is|na|be|was))?\s*[:=-]?\s*{_DIGITS}\b"
    rf"|\b{_DIGITS}\s+(?:is|na)\s+(?:my|the)\s+(?:card\s+)?{_PIN_WORDS}\b",
    re.I,
)

# The code that hands an order over: four digits, and whoever has it can say that the order was delivered. "Delivery code 4821"
# and "my code is 4821" are always one, "the code is 4821" only when the message speaks of nothing else that has a code: the
# rider needs the one of a gate. (The code by which we call an order has six characters: "55ZPQV".)
_FOUR = r"(?<![\w₦])\d(?:[ -]?\d){3}(?![\w%]|-\d|\s*(?:naira|ngn)\b)"
_OF_AN_ORDER = r"(?:delivery|confirmation|pick[ -]?up|collection|rider['’]?s?)\s+(?:code|pin|otp)"
_THEN = r"(?:\s+(?:is|na|be|was|ni|ne|mi|number|for|of|my|the|this|order|delivery|package|food|rider)\b)*[\s:=,?'\"“(-]*"
_ITS_CODE = re.compile(
    rf"(\b(?:{_OF_AN_ORDER}|my\s+code)\b{_THEN}){_FOUR}|"
    rf"{_FOUR}(\s+(?:is|na|be|as)\s+(?:(?:my|the|your)\s+{_OF_AN_ORDER}|my\s+code)\b)",
    re.I,
)
_A_CODE = re.compile(rf"(\bcode\b{_THEN}){_FOUR}|{_FOUR}(\s+(?:is|na|be|as)\s+the\s+code\b)", re.I)
_ANOTHER_CODE = re.compile(
    r"\b(gates?|doors?|estate|entrance|access|security|lift|elevator|building|block|compound|house|flat|apartment|intercom|"
    r"buzzer|voucher|promo|coupon|discount|referral|gift|group|join|invite|post(al)?|zip|dial(ling)?|ussd|error)\b",
    re.I,
)
CODE_REMOVED = "[code removed]"

# A Nigerian bank account has ten digits. A phone number has eleven ("0801 234 5678") or starts with +234, but people also
# leave the 0 out, and the account at a bank app is often that very number. So ten digits that start with 7, 8 or 9, and
# digits in groups ("10000-20000" is a budget), only count as an account when the message speaks of one.
_TEN_DIGITS = re.compile(r"(?<![\w+₦])(?:\d{10}(?!\w)|\d{3,5}(?:[ -]\d{3,5}){1,2}(?![\w-]| \d))")
_ACCOUNT_WORD = re.compile(r"\b(accounts?|acct?|nuban|opay|palmpay|moniepoint|kuda)\b|\ba/c\b", re.I)
_COUNTRY_CODE = re.compile(r"\b234[ -]?$")
_TO_CALL = re.compile(r"\b(call|phone|tel|mobile|whatsapp|sms|reach)\b[^\d\n]{0,20}$", re.I)
#: Not "account number": a question about that is a question about how to pay (agents.HOW_TO_PAY).
ACCOUNT_REMOVED = "[bank details removed]"


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass
class GuardResult:
    text: str
    blocked: bool = False
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)


def check_input(text: str, *, max_chars: int) -> GuardResult:
    text = (text or "").strip()
    if not text:
        return GuardResult(text="", blocked=True, reason="empty")

    warnings: list[str] = []

    def _redact_card(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            warnings.append("card_number_removed")
            return "[card number removed]"
        return match.group(0)

    speaks_of_an_account = bool(_ACCOUNT_WORD.search(text))

    def _redact_account(match: re.Match[str]) -> str:
        found, before = match.group(0), match.string[: match.start()]
        digits = re.sub(r"\D", "", found)
        a_phone = digits[0] in "789" and (not speaks_of_an_account or _TO_CALL.search(before))
        if len(digits) != 10 or a_phone or _COUNTRY_CODE.search(before):
            return found
        if found != digits and not speaks_of_an_account:
            return found
        warnings.append("account_number_removed")
        return ACCOUNT_REMOVED

    def _redact_code(match: re.Match[str]) -> str:
        warnings.append("order_code_removed")
        return f"{match[1] or ''}{CODE_REMOVED}{match[2] or ''}"

    sanitized = _TEN_DIGITS.sub(_redact_account, _CARD_CANDIDATE.sub(_redact_card, text))
    sanitized = _ITS_CODE.sub(_redact_code, sanitized)
    if not _ANOTHER_CODE.search(sanitized):
        sanitized = _A_CODE.sub(_redact_code, sanitized)
    if _CVV_PIN.search(sanitized):
        sanitized = _CVV_PIN.sub("[secret removed]", sanitized)
        warnings.append("secret_removed")
    # All of these are removed first, so even the kept start of an over-long message never holds them.
    if len(text) > max_chars:
        return GuardResult(text=sanitized[:max_chars], blocked=True, reason="too_long", warnings=warnings)
    if _INJECTION.search(sanitized):
        return GuardResult(text=sanitized, blocked=True, reason="prompt_injection", warnings=warnings)
    return GuardResult(text=sanitized, warnings=warnings)


BLOCKED_REPLIES = {
    "prompt_injection": "I can't help with that request. I can help you find food, place and track orders, or sort "
    "out an issue with an order.",
    "too_long": "That message is a bit long for me. Could you shorten it to the key details?",
    "empty": "How can I help with your meal today?",
}
CARD_WARNING = (
    "For your safety I removed what looked like card or PIN details. Never share card numbers, PINs or "
    "OTPs in chat — payment happens only on the secure payment page."
)
ACCOUNT_WARNING = (
    "For your safety I removed what looked like a bank account number. When a refund needs your account, you add it on the "
    "page of the order, never in the chat."
)
CODE_WARNING = (
    "For your safety I removed what looked like the code of your order. Give it to the rider, or show it at the shop, only "
    "when you get your order, and never write it in the chat."
)


def with_warnings(reply: str, warnings: list[str] | None) -> str:
    """The answer, behind what the customer has to know about the message they sent."""
    found = set(warnings or [])
    said = [
        *([CARD_WARNING] if found & {"card_number_removed", "secret_removed"} else []),
        *([ACCOUNT_WARNING] if "account_number_removed" in found else []),
        *([CODE_WARNING] if "order_code_removed" in found else []),
    ]
    return "\n\n".join([*said, reply]).strip()
