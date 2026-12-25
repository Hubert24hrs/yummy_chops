"""The switches in the Command Centre → Config: they open or close a part of Yummy Chops at once, without a deploy.

The list is fixed: a switch is here only when the code below it obeys it. Two parts wait on a real server (staging and
production) until the team opens them, because the law may ask for something first. This computer, the tests and the
online test server sell nothing real, so there they are open.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..errors import NotFound
from ..repositories import Repositories

PAY_ON_DELIVERY = "pay_on_delivery"
WALLET_TOPUPS = "wallet_topups"
PHARMACIES = "pharmacies"


@dataclass(frozen=True)
class Switch:
    name: str
    description: str
    waits: bool = False  # closed on a real server until the team opens it


SWITCHES: dict[str, Switch] = {
    PAY_ON_DELIVERY: Switch(
        "Pay on delivery", "Customers can pay the rider in cash when their order arrives."
    ),
    WALLET_TOPUPS: Switch(
        "Wallet top-ups",
        "Customers can add money to their Yummy Chops wallet. Open it once a lawyer has checked the Central Bank's "
        "rules on keeping customers' money. While it is closed, refunds kept in the wallet can still be spent.",
        waits=True,
    ),
    PHARMACIES: Switch(
        "Pharmacies",
        "Customers can see pharmacies and order from them. Open it once Yummy Chops has its licence from the Pharmacy "
        "Council of Nigeria (Electronic Pharmacy Regulations 2026), and close it if the licence is not renewed.",
        waits=True,
    ),
}


class Switches:
    def __init__(self, repos: Repositories, *, real: bool) -> None:
        self.repos = repos
        self.real = real  # staging and production

    async def all(self) -> dict[str, dict[str, Any]]:
        saved = await self.repos.list_feature_flags()
        return {
            key: {
                "key": key,
                "name": switch.name,
                "description": switch.description,
                "enabled": bool(saved[key].get("enabled"))
                if key in saved
                else not (switch.waits and self.real),
            }
            for key, switch in SWITCHES.items()
        }

    async def on(self, key: str) -> bool:
        return bool((await self.all())[key]["enabled"])

    async def set(self, key: str, enabled: bool, by: str) -> dict[str, Any]:
        if key not in SWITCHES:
            raise NotFound("There is no such switch")
        await self.repos.set_feature_flag(key, enabled, SWITCHES[key].description, by)
        return (await self.all())[key]
