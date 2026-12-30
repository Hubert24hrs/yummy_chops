"""Payment provider port. Adapters translate provider APIs into these provider-neutral types."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from ..errors import PaymentProviderError

VerifyStatus = Literal["success", "failed", "abandoned", "pending", "reversed", "unknown"]
# needs_attention: the provider cannot go on without the customer's bank details
RefundStatus = Literal["pending", "processing", "processed", "failed", "needs_attention"]


#: What people call the providers. The sandbox of a test server is none, so it has no name of its own.
NAMES = {"paystack": "Paystack", "flutterwave": "Flutterwave", "local_sandbox": "The test sandbox"}


def name_of(provider: str) -> str:
    return NAMES.get(provider) or provider.replace("_", " ").capitalize()


class ProviderOutcomeUnknown(PaymentProviderError):
    """The provider may have received the request but gave no usable answer (a timeout, a dropped connection, a
    server error): what was asked may or may not have happened, so the caller must not treat it as refused."""


def has_none(exc: PaymentProviderError) -> bool:
    """The provider answered, and knows of nothing by this reference or number. (No answer at all, or an error of its own,
    says nothing; nor does a page in between that is not theirs.)"""
    return not isinstance(exc, ProviderOutcomeUnknown) and exc.details.get("status") in (400, 404, 422)


@dataclass(frozen=True)
class InitializeResult:
    reference: str
    authorization_url: str
    access_code: str | None = None


@dataclass(frozen=True)
class SplitInstruction:
    """Send a business's share of a card payment straight to its own bank account through the provider (Paystack: a
    subaccount; docs/adr/0028-business-branches-and-split-payments.md). Yummy Chops keeps `platform_kobo` and bears
    the provider's fee; the business gets the rest of the amount."""

    subaccount: str
    platform_kobo: int


@dataclass(frozen=True)
class VerifyResult:
    reference: str
    status: VerifyStatus
    amount_kobo: int
    currency: str
    provider_transaction_id: str | None = None
    channel: str | None = None
    paid_at: datetime | None = None
    gateway_message: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RefundResult:
    provider_refund_id: str | None
    status: RefundStatus
    raw: dict[str, Any] = field(default_factory=dict)
    # When the provider says so: how much it is, and which payment it is about (by our reference, and by its own number).
    amount_kobo: int | None = None
    reference: str | None = None
    transaction_id: str | None = None


@dataclass(frozen=True)
class ProviderCharge:
    """A payment that succeeded, as the provider's own list has it."""

    reference: str
    amount_kobo: int
    currency: str
    fee_kobo: int  # what the provider kept of it
    paid_at: datetime
    went_back: bool = False  # it was refunded since, or the customer's bank took it


@dataclass(frozen=True)
class ProviderRefund:
    """A refund, as the provider's own list has it."""

    provider_refund_id: str
    reference: str  # of the payment
    amount_kobo: int
    status: RefundStatus
    created_at: datetime
    dispute: bool = False  # the customer's bank took the money back


@dataclass(frozen=True)
class WebhookEvent:
    provider: str
    # normalised: charge.success | charge.failed | refund.processed | refund.failed | refund.needs_attention |
    # dispute.opened | dispute.reminder | dispute.closed | other
    event_type: str
    dedupe_key: str
    reference: str | None
    raw_event: str
    data: dict[str, Any] = field(default_factory=dict)


class PaymentProvider(Protocol):
    name: str
    supports_split: bool  # can send a business's share straight to its account (SplitInstruction)
    supports_lists: (
        bool  # can list its payments and refunds, and send a refund to an account the customer names
    )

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
    ) -> InitializeResult: ...

    async def verify(self, reference: str) -> VerifyResult: ...

    async def refund(
        self, *, reference: str, provider_transaction_id: str | None, amount_kobo: int
    ) -> RefundResult: ...

    async def refund_status(self, provider_refund_id: str) -> RefundResult:
        """How a refund made earlier is getting on (asked when the provider's message about it never came)."""
        ...

    async def refund_to_account(
        self, provider_refund_id: str, *, account_number: str, bank_id: str
    ) -> RefundResult:
        """Go on with a refund that needs attention: into the bank account the customer named."""
        ...

    async def charges_between(self, since: datetime, until: datetime) -> list[ProviderCharge]:
        """Every payment that succeeded in this time."""
        ...

    async def refunds_between(self, since: datetime, until: datetime) -> list[ProviderRefund]:
        """Every refund asked for in this time, also by hand on the provider's own pages."""
        ...

    def verify_webhook(self, raw_body: bytes, headers: Mapping[str, str], client_ip: str | None) -> bool: ...

    def parse_webhook(self, raw_body: bytes) -> WebhookEvent: ...
