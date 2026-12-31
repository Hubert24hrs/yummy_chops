"""Paystack adapter (https://paystack.com/docs/api/).

- Amounts are sent and received in the currency subunit (kobo for NGN).
- Webhooks are signed: `x-paystack-signature` = hex(HMAC-SHA512(secret_key, raw_body)).
- A successful charge is never trusted from the webhook alone: we always call Verify Transaction.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from ..errors import PaymentProviderError
from ..security.compare import same_secret
from .base import (
    InitializeResult,
    ProviderCharge,
    ProviderOutcomeUnknown,
    ProviderRefund,
    RefundResult,
    RefundStatus,
    SplitInstruction,
    VerifyResult,
    VerifyStatus,
    WebhookEvent,
)

# The request never left this server, so nothing happened at the provider.
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)

_STATUS_MAP: dict[str, VerifyStatus] = {
    "success": "success",
    "failed": "failed",
    "abandoned": "abandoned",
    "reversed": "reversed",
    "ongoing": "pending",
    "pending": "pending",
    "processing": "pending",
    "queued": "pending",
}

_EVENT_MAP = {
    "charge.success": "charge.success",
    "charge.failed": "charge.failed",
    "refund.processed": "refund.processed",
    "refund.failed": "refund.failed",
    "refund.pending": "refund.pending",
    "refund.processing": "refund.pending",
    "refund.needs-attention": "refund.needs_attention",
    # The customer asked their bank for the money back.
    "charge.dispute.create": "dispute.opened",
    "charge.dispute.remind": "dispute.reminder",
    "charge.dispute.resolve": "dispute.closed",
}
PER_PAGE = 100
MOST_PAGES = 200

# Paystack's own words for a refund that has ended or stopped; anything else is still on its way.
_REFUND_MAP: dict[str, RefundStatus] = {
    "processed": "processed",
    "failed": "failed",
    "needs-attention": "needs_attention",
}


class PaystackProvider:
    name = "paystack"
    supports_split = True
    supports_lists = True

    def __init__(
        self,
        secret_key: str,
        *,
        http: httpx.AsyncClient,
        base_url: str = "https://api.paystack.co",
        ip_allowlist: list[str] | None = None,
    ) -> None:
        if not secret_key:
            raise ValueError("Paystack secret key is required")
        self._secret = secret_key
        self._http = http
        self._base = base_url.rstrip("/")
        self._ip_allowlist = set(ip_allowlist or [])

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._secret}", "Content-Type": "application/json"}

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            resp = await self._http.request(method, f"{self._base}{path}", headers=self._headers(), **kwargs)
        except NOT_SENT as exc:
            raise PaymentProviderError(
                "Paystack is unreachable", details={"error": type(exc).__name__}
            ) from exc
        except httpx.HTTPError as exc:  # sent, then no answer: Paystack may have done what was asked
            raise ProviderOutcomeUnknown(
                "Paystack did not answer", details={"error": type(exc).__name__}
            ) from exc
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderOutcomeUnknown(
                "Invalid response from Paystack", details={"status": resp.status_code}
            ) from exc
        if not isinstance(body, dict) or resp.status_code >= 500:
            raise ProviderOutcomeUnknown(
                "Paystack had an error", details={"status": resp.status_code, "path": path}
            )
        if resp.status_code >= 400 or not body.get("status"):
            raise PaymentProviderError(
                body.get("message") or "Paystack request failed",
                details={"status": resp.status_code, "path": path},
            )
        return body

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
        payload = {
            "email": email,
            "amount": str(amount_kobo),
            "currency": currency,
            "reference": reference,
            "callback_url": callback_url,
            "metadata": json.dumps({**metadata, "cancel_action": callback_url}),
        }
        if split is not None:
            # The business's share goes to its subaccount; Yummy Chops keeps a flat amount and bears Paystack's fee.
            payload |= {
                "subaccount": split.subaccount,
                "transaction_charge": split.platform_kobo,
                "bearer": "account",
            }
        body = await self._request("POST", "/transaction/initialize", json=payload)
        data = body.get("data") or {}
        if not data.get("authorization_url"):
            raise PaymentProviderError("Paystack did not return an authorization URL")
        return InitializeResult(
            reference=data.get("reference", reference),
            authorization_url=data["authorization_url"],
            access_code=data.get("access_code"),
        )

    # ---- businesses' bank accounts (split payments) ----------------------------------------------------------------
    async def list_banks(self) -> list[dict[str, str]]:
        """Nigerian banks with their codes, for people to pick theirs. `id` is what Paystack's refunds go by."""
        body = await self._request(
            "GET", "/bank", params={"country": "nigeria", "currency": "NGN", "perPage": 100}
        )
        return [
            {"code": str(b["code"]), "name": str(b["name"]), "id": str(b.get("id") or "")}
            for b in body.get("data") or []
            if b.get("code") and b.get("name") and b.get("active", True) and not b.get("is_deleted")
        ]

    async def resolve_account(self, *, account_number: str, bank_code: str) -> str:
        """The name on a bank account, as the bank has it (so the owner can see it is theirs)."""
        body = await self._request(
            "GET", "/bank/resolve", params={"account_number": account_number, "bank_code": bank_code}
        )
        return str((body.get("data") or {}).get("account_name") or "")

    async def save_subaccount(
        self,
        *,
        code: str | None,
        business_name: str,
        bank_code: str,
        account_number: str,
        email: str | None = None,
        phone: str | None = None,
    ) -> str:
        """Creates (or, with `code`, updates) the business's subaccount; returns its code (ACCT_...)."""
        payload = {
            "business_name": business_name,
            "settlement_bank": bank_code,
            "account_number": account_number,
            # Each payment says what Yummy Chops keeps (transaction_charge), so the default share is never used.
            "percentage_charge": 0,
            "description": "Yummy Chops business",
            "primary_contact_email": email,
            "primary_contact_phone": phone,
        }
        payload = {k: v for k, v in payload.items() if v not in (None, "")}
        if code:
            body = await self._request("PUT", f"/subaccount/{code}", json=payload)
        else:
            body = await self._request("POST", "/subaccount", json=payload)
        saved = str((body.get("data") or {}).get("subaccount_code") or code or "")
        if not saved:
            raise PaymentProviderError("Paystack did not return a subaccount code")
        return saved

    async def verify(self, reference: str) -> VerifyResult:
        body = await self._request("GET", f"/transaction/verify/{reference}")
        data = body.get("data") or {}
        return VerifyResult(
            reference=str(data.get("reference", "")),
            status=_STATUS_MAP.get(str(data.get("status", "")).lower(), "unknown"),
            amount_kobo=int(data.get("amount") or 0),
            currency=str(data.get("currency", "")).upper(),
            provider_transaction_id=str(data["id"]) if data.get("id") is not None else None,
            channel=data.get("channel"),
            paid_at=_moment(data.get("paid_at") or data.get("paidAt")),
            gateway_message=data.get("gateway_response"),
            raw={
                k: data.get(k)
                for k in ("id", "status", "reference", "amount", "currency", "channel", "paid_at")
            },
        )

    async def refund(
        self, *, reference: str, provider_transaction_id: str | None, amount_kobo: int
    ) -> RefundResult:
        body = await self._request(
            "POST",
            "/refund",
            json={"transaction": provider_transaction_id or reference, "amount": str(amount_kobo)},
        )
        return self._refund_result(body.get("data") or {})

    async def refund_status(self, provider_refund_id: str) -> RefundResult:
        body = await self._request("GET", f"/refund/{quote(provider_refund_id, safe='')}")
        return self._refund_result(body.get("data") or {})

    async def refund_to_account(
        self, provider_refund_id: str, *, account_number: str, bank_id: str
    ) -> RefundResult:
        body = await self._request(
            "POST",
            f"/refund/retry_with_customer_details/{quote(provider_refund_id, safe='')}",
            json={
                "refund_account_details": {
                    "currency": "NGN",
                    "account_number": account_number,
                    "bank_id": bank_id,
                }
            },
        )
        return self._refund_result(body.get("data") or {})

    async def _list(self, path: str, since: datetime, until: datetime, **params: Any) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for page in range(1, MOST_PAGES + 1):
            body = await self._request(
                "GET",
                path,
                params={
                    "perPage": PER_PAGE,
                    "page": page,
                    "from": since.isoformat(),
                    "to": until.isoformat(),
                    **params,
                },
            )
            found = body.get("data") or []
            rows += found
            pages = (body.get("meta") or {}).get("pageCount")
            if not found or (len(found) < PER_PAGE if pages is None else page >= int(pages)):
                return rows
        raise PaymentProviderError("Paystack's list is longer than we can read", details={"path": path})

    async def charges_between(self, since: datetime, until: datetime) -> list[ProviderCharge]:
        # Paystack looks at when a payment was started; a bank transfer can arrive hours later. One that was refunded, or
        # that the customer's bank took back, is not a "success" any more.
        rows = [
            row
            for status in ("success", "reversed")
            for row in await self._list("/transaction", since - timedelta(days=2), until, status=status)
        ]
        charges = [
            ProviderCharge(
                reference=str(row.get("reference") or ""),
                amount_kobo=int(row.get("amount") or 0),
                currency=str(row.get("currency") or "").upper(),
                fee_kobo=int(row.get("fees") or 0),
                paid_at=paid_at,
                went_back=row.get("status") == "reversed",
            )
            for row in rows
            if (paid_at := _moment(row.get("paid_at") or row.get("paidAt"))) is not None
        ]
        return [c for c in charges if since <= c.paid_at < until]

    async def refunds_between(self, since: datetime, until: datetime) -> list[ProviderRefund]:
        return [
            ProviderRefund(
                provider_refund_id=str(row["id"]),
                reference=str(row.get("transaction_reference") or ""),
                amount_kobo=int(row.get("amount") or 0),
                status=_REFUND_MAP.get(str(row.get("status", "")).lower(), "pending"),
                created_at=_moment(row.get("createdAt") or row.get("created_at")) or since,
                dispute=bool(row.get("dispute")),
            )
            for row in await self._list("/refund", since, until)
            if row.get("id") is not None
        ]

    @staticmethod
    def _refund_result(data: dict[str, Any]) -> RefundResult:
        # The payment is a number next to its reference, or (when the refund is made) an object with both.
        payment = data.get("transaction")
        if not isinstance(payment, dict):
            payment = {"id": payment, "reference": data.get("transaction_reference")}
        return RefundResult(
            provider_refund_id=str(data["id"]) if data.get("id") is not None else None,
            status=_REFUND_MAP.get(str(data.get("status", "")).lower(), "pending"),
            raw={k: data.get(k) for k in ("id", "status", "amount", "currency")},
            amount_kobo=int(data["amount"]) if data.get("amount") is not None else None,
            reference=str(payment["reference"]) if payment.get("reference") else None,
            transaction_id=str(payment["id"]) if payment.get("id") is not None else None,
        )

    def verify_webhook(self, raw_body: bytes, headers: Mapping[str, str], client_ip: str | None) -> bool:
        if self._ip_allowlist and client_ip not in self._ip_allowlist:
            return False
        signature = headers.get("x-paystack-signature") or ""
        expected = hmac.new(self._secret.encode(), raw_body, hashlib.sha512).hexdigest()
        return bool(signature) and same_secret(expected, signature)

    def parse_webhook(self, raw_body: bytes) -> WebhookEvent:
        event = json.loads(raw_body)
        name = str(event.get("event", ""))
        data = event.get("data") or {}
        transaction = data.get("transaction")
        reference = data.get("reference") or (
            transaction.get("reference") if isinstance(transaction, dict) else None
        )
        digest = hashlib.sha256(raw_body).hexdigest()[:32]
        if name.startswith("refund."):
            # Refund events name the payment they belong to (transaction_reference) and have no id of their own:
            # the processor's refund_reference tells two refunds of one payment apart.
            reference = data.get("transaction_reference") or reference
            ident = data.get("id") or data.get("refund_reference") or digest
        elif name.startswith("charge.dispute."):
            # A dispute keeps its id: a second reminder, or an answer after it was opened again, is news all the same.
            ident = f"{data.get('id')}:{digest}"
        else:
            ident = data.get("id") or reference or digest
        keys = (
            "id",
            "status",
            "reference",
            "amount",
            "currency",
            "transaction_reference",
            "refund_reference",
        )
        if name.startswith("charge.dispute."):
            keys = ("id", "refund_amount", "currency", "status", "resolution", "category", "dueAt", "due_at")
        return WebhookEvent(
            provider=self.name,
            event_type=_EVENT_MAP.get(name, "other"),
            raw_event=name,
            dedupe_key=f"{name}:{ident}",
            reference=str(reference) if reference else None,
            data={k: data.get(k) for k in keys},
        )


def _moment(value: Any) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
