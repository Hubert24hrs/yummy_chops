"""Local payment sandbox — a test double for offline development and automated tests.

It mimics a hosted checkout: `initialize` returns a URL served by this API (`/v1/dev/sandbox-checkout/...`),
the page lets a developer approve or decline, and approval delivers an HMAC-signed webhook through the
same verification → ledger → order pipeline as Paystack. It can only be constructed when
ENVIRONMENT is `local` or `test` (enforced in the container), so it can never handle real money.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from ..errors import NotFound, PaymentProviderError
from ..security.compare import same_secret
from .base import (
    InitializeResult,
    ProviderCharge,
    ProviderRefund,
    RefundResult,
    RefundStatus,
    SplitInstruction,
    VerifyResult,
    WebhookEvent,
)

Channel = Literal["card", "bank_transfer"]


@dataclass
class _SandboxCharge:
    reference: str
    amount_kobo: int
    currency: str
    callback_url: str
    status: str = "pending"
    paid_at: datetime | None = None
    channel: Channel = "card"

    @property
    def fee_kobo(self) -> int:
        """About what Paystack keeps: 1.5 % and ₦100, at most ₦2,000."""
        return min(self.amount_kobo * 15 // 1000 + 10_000, 200_000)


class LocalSandboxProvider:
    name = "local_sandbox"
    supports_split = True  # stands in for Paystack, splits included (nothing really moves)
    supports_lists = True

    def __init__(self, *, public_base_url: str | Callable[[], str], signing_secret: str) -> None:
        # A function is asked again for every checkout: in a phone test this computer's address changes with
        # the Wi-Fi it joins, and the page must open at the address the computer has now.
        self._base_url: Callable[[], str] = (
            public_base_url if callable(public_base_url) else lambda: public_base_url
        )
        self._secret = signing_secret
        self.started_at = datetime.now(UTC)
        self.charges: dict[str, _SandboxCharge] = {}
        self.refunds: list[dict[str, Any]] = []
        self._made: dict[str, ProviderRefund] = {}

    async def initialize(
        self,
        *,
        reference: str,
        amount_kobo: int,
        email: str,
        currency: str,
        callback_url: str,
        metadata: Mapping[str, Any],
        customer_name: str | None = None,
        customer_phone: str | None = None,
        split: SplitInstruction | None = None,
    ) -> InitializeResult:
        self.charges[reference] = _SandboxCharge(reference, amount_kobo, currency, callback_url)
        return InitializeResult(
            reference=reference,
            authorization_url=f"{self._base_url().rstrip('/')}/v1/dev/sandbox-checkout/{reference}",
        )

    def complete(self, reference: str, *, success: bool, channel: Channel = "card") -> tuple[bytes, str, str]:
        """Simulate the customer finishing checkout. Returns (webhook_body, signature, callback_url).
        A refund of a `bank_transfer` waits for the customer's bank details, as some do at Paystack."""
        charge = self.charges.get(reference)
        if charge is None:
            raise NotFound("Unknown sandbox payment")
        charge.status = "success" if success else "failed"
        charge.paid_at = datetime.now(UTC) if success else None
        charge.channel = channel
        body = json.dumps(
            {
                "event": "charge.success" if success else "charge.failed",
                "data": {
                    "id": f"sbx_{reference}",
                    "reference": reference,
                    "status": charge.status,
                    "amount": charge.amount_kobo,
                    "currency": charge.currency,
                },
            }
        ).encode()
        return body, self.sign(body), charge.callback_url

    def sign(self, body: bytes) -> str:
        return hmac.new(self._secret.encode(), body, hashlib.sha512).hexdigest()

    async def verify(self, reference: str) -> VerifyResult:
        charge = self.charges.get(reference)
        if charge is None:
            return VerifyResult(reference=reference, status="unknown", amount_kobo=0, currency="NGN")
        return VerifyResult(
            reference=reference,
            status="success"
            if charge.status == "success"
            else "failed"
            if charge.status == "failed"
            else "pending",
            amount_kobo=charge.amount_kobo,
            currency=charge.currency,
            provider_transaction_id=f"sbx_{reference}",
            channel=charge.channel,
            paid_at=charge.paid_at,
        )

    async def refund(
        self, *, reference: str, provider_transaction_id: str | None, amount_kobo: int
    ) -> RefundResult:
        self.refunds.append({"reference": reference, "amount_kobo": amount_kobo})
        charge = self.charges.get(reference)
        no_account = charge is not None and charge.channel == "bank_transfer"
        return self._refund_is(
            f"sbx_rf_{len(self.refunds)}",
            "needs_attention" if no_account else "processed",
            ProviderRefund("", reference, amount_kobo, "pending", datetime.now(UTC)),
        )

    def _refund_is(self, refund_id: str, status: RefundStatus, made: ProviderRefund) -> RefundResult:
        self._made[refund_id] = replace(made, provider_refund_id=refund_id, status=status)
        return self._result(self._made[refund_id])

    @staticmethod
    def _result(made: ProviderRefund) -> RefundResult:
        return RefundResult(
            made.provider_refund_id, made.status, amount_kobo=made.amount_kobo, reference=made.reference
        )

    async def refund_status(self, provider_refund_id: str) -> RefundResult:
        made = self._made.get(provider_refund_id)
        if made is None:  # from before this server was started again: it was made
            return RefundResult(provider_refund_id, "processed")
        return self._result(made)

    async def refund_to_account(
        self, provider_refund_id: str, *, account_number: str, bank_id: str
    ) -> RefundResult:
        made = self._made.get(provider_refund_id)
        if made is None or made.status != "needs_attention":
            raise PaymentProviderError("This refund does not need attention")
        return self._refund_is(provider_refund_id, "processed", made)

    async def charges_between(self, since: datetime, until: datetime) -> list[ProviderCharge]:
        if since < self.started_at:  # an empty list would say that nobody paid that day
            raise PaymentProviderError("the sandbox forgets every payment when the server stops")
        return [
            ProviderCharge(c.reference, c.amount_kobo, c.currency, c.fee_kobo, c.paid_at)
            for c in self.charges.values()
            if c.status == "success" and c.paid_at is not None and since <= c.paid_at < until
        ]

    async def refunds_between(self, since: datetime, until: datetime) -> list[ProviderRefund]:
        return [r for r in self._made.values() if since <= r.created_at < until]

    def verify_webhook(self, raw_body: bytes, headers: Mapping[str, str], client_ip: str | None) -> bool:
        signature = headers.get("x-sandbox-signature") or ""
        return bool(signature) and same_secret(self.sign(raw_body), signature)

    def parse_webhook(self, raw_body: bytes) -> WebhookEvent:
        event = json.loads(raw_body)
        data = event.get("data") or {}
        name = str(event.get("event"))
        return WebhookEvent(
            provider=self.name,
            event_type=name if name in ("charge.success", "charge.failed") else "other",
            raw_event=name,
            dedupe_key=f"{name}:{data.get('id')}",
            reference=data.get("reference"),
            data=data,
        )
