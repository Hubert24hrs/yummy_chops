"""Finding a person from what they say on the phone: their number, their name, the code of an order."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator

from .logistics import TRACKING_PATTERN
from .models import CustomerProfile
from .search import words_of

WORDS = 6
SHORTEST, LONGEST = 2, 12  # beginnings of a word that can be searched for
ORDER_CODE = re.compile(r"[2-9A-HJKMNP-Z]{6}")


def search_names(name: str | None) -> list[str]:
    """The beginnings of every word of a name, which are kept next to it to be searched for."""
    return sorted(
        {word[:n] for word in words_of(name)[:WORDS] for n in range(SHORTEST, min(len(word), LONGEST) + 1)}
    )


def first_profile(
    uid: str, name: str | None, phone: str | None, email: str | None, now: datetime, **chosen: Any
) -> dict[str, Any]:
    """The document of a customer we have none of yet: how they sign in, and what they have just chosen."""
    profile = CustomerProfile(
        uid=uid, display_name=name, phone=phone, email=email, created_at=now, updated_at=now, **chosen
    )
    return {**profile.model_dump(), "search_names": search_names(name)}


def name_matches(name: str | None, asked: list[str]) -> bool:
    """Whether every word that was asked for begins a word of the name."""
    words = words_of(name)
    return bool(asked) and all(any(word.startswith(part) for word in words) for part in asked)


def phone_forms(text: str) -> list[str]:
    """How a phone number may be written in our records; empty when it is none. Nigerian numbers are found with and without
    the country's code: 0803 123 4567 is +234 803 123 4567."""
    if re.search(r"[^\d\s()+.-]", text):
        return []
    digits = re.sub(r"\D", "", text)
    if not 7 <= len(digits) <= 15:
        return []
    forms = [text.strip(), digits, f"+{digits}"]
    own = digits.removeprefix("234").removeprefix("0")
    if len(own) == 10 and digits in (own, f"0{own}", f"234{own}", f"2340{own}"):
        forms += [f"+234{own}", f"234{own}", f"0{own}", own]
    return list(dict.fromkeys(forms))


def international(phone: str | None) -> str | None:
    """A number as phone companies want it: digits with the country's code. 0803 123 4567 is 2348031234567."""
    forms = phone_forms(phone or "")
    ours = next((f for f in forms if re.fullmatch(r"234\d{10}", f)), None)
    return ours or (forms[1] if forms and (phone or "").strip().startswith("+") else None)


def _number_to_call(text: str | None) -> str | None:
    if not (text or "").strip():
        return None
    if not text or not phone_forms(text):
        raise ValueError("Enter a phone number, like 0803 000 0000")
    full = international(text)
    return f"+{full}" if full else text.strip()


#: A number that somebody calls, a rider at the shop's door for example. An empty one takes it away.
OptionalPhone = Annotated[str | None, AfterValidator(_number_to_call)]


def dialled(phone: str) -> str:
    """Only what is dialled, in 0 to 9, as the address of a package keeps it: "+234 (0) 803 555-0199" → "+2348035550199"."""
    digits = "".join(str(int(c)) for c in phone.replace("(0)", "") if c.isdecimal())
    return f"+{digits}" if phone.strip().startswith("+") else digits


def order_code(text: str) -> str | None:
    """An order's code as it is on the screens and the receipts: K7M2QX, also typed as #k7m2qx."""
    code = re.sub(r"[\s#]", "", text).upper()
    return code if ORDER_CODE.fullmatch(code) else None


def waybill_code(text: str) -> str | None:
    code = re.sub(r"\s", "", text).upper()
    return code if re.fullmatch(TRACKING_PATTERN, code) else None
