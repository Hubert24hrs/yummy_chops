"""Refunds for the people concerned (ADR-0041): the customer who waits for one, and the team that works out what it should
be. The rules are in domain/refunds.py; the money moves in services/payments.py."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import Field

from ..domain.models import Order
from ..domain.money import format_naira
from ..domain.notices import Notice, Way
from ..domain.order_rules import NOT_PAID, no_refund_now
from ..domain.refunds import (
    ABOUT_ITEMS,
    IN_WORDS,
    PARTS,
    ReasonCode,
    RefundLine,
    Taken,
    left_of,
    line_values,
    paid_parts,
    propose,
    reason_label,
    reasons_for,
)
from ..domain.wording import REFUND_STEP, back_to, paid_all_the_same, refund_news, refund_text
from ..errors import NotFound, ValidationFailed
from ..repositories import Repositories
from ..security.rbac import Permission, Principal, require
from .business import BankInput, BusinessService
from .notices import Notifier
from .orders import OrderService, why_it_ends
from .payments import PaymentService, Wanted, refund_key


class RefundAccount(BankInput):
    """The bank account that a refund should go to. Without `confirm` nothing is sent: the name on the account comes back,
    for the person to check."""

    confirm: bool = Field(default=False)


class RefundService:
    def __init__(
        self,
        repos: Repositories,
        payments: PaymentService,
        orders: OrderService,
        businesses: BusinessService,
        notifier: Notifier,
    ) -> None:
        self.repos = repos
        self.payments = payments
        self.orders = orders
        self.businesses = businesses
        self.notifier = notifier

    # ============================================================================ events
    async def from_event(self, payload: dict[str, Any]) -> None:
        """An order was called off, or a payment came that no order needs: the refund goes on record, and out when nobody
        has to agree to it."""
        meta = payload.get("metadata") or payload
        if "refund_amount_kobo" not in meta:
            return
        order_id, event_id, by = str(payload["order_id"]), payload.get("event_id"), payload.get("actor_type")
        reason = str(meta.get("reason") or payload.get("reason") or "Order refund")
        if by == "customer":  # what they wrote stays with the order: this record is kept for years
            reason = IN_WORDS.get(meta.get("refund_reason_code") or "other", "Cancelled by the customer")
        made = await self.payments.give_back(
            Wanted(
                order_id=order_id,
                reason=reason,
                liability=meta.get("refund_liability", "platform"),
                stage=meta.get("refund_stage", "before_completion"),
                requested_by=str(payload.get("actor_id") or "staff")
                if by == "staff"
                else str(by or "system"),
                requested_by_name=meta.get("refund_asked_by"),
                reason_code=meta.get("refund_reason_code"),
                lines=tuple(meta.get("refund_lines") or ()),
                shop_kobo=int(meta.get("refund_shop_kobo") or 0),
                rider_kobo=int(meta.get("refund_rider_kobo") or 0),
                ticket_id=meta.get("ticket_id"),
            ),
            int(meta["refund_amount_kobo"] or 0),
            refund_key(order_id, str(event_id or payload.get("payment_id"))),
            auto_approve=bool(meta.get("refund_auto_approve")),
            payment_id=None if event_id else payload.get("payment_id"),
            parts=meta.get("refund_parts"),
        )
        if (
            made is None and event_id
        ):  # all of its money had gone back before: the customer's bank had taken it
            await self.orders.refunds_over(order_id)

    async def tell(self, step: str, payload: dict[str, Any]) -> None:
        """Whoever paid hears how their refund is getting on: approved, sent, held up, or not agreed to."""
        order = await self.repos.orders.get(str(payload["order_id"])) if payload.get("order_id") else None
        if step == "rejected" and order is not None and order.completed_at is None:
            return  # an order that never arrived is under review now, and says so itself
        if "customer_id" not in payload:
            return  # written by the version before this one, which told nobody: the order's page shows it
        payer = str(payload["customer_id"])
        news = refund_news(
            step,
            payload.get("reason_code"),
            format_naira(int(payload["amount_kobo"])),
            _what(order, payload.get("payment_purpose")),
            back_to(payload.get("channel"), payload.get("sent_to")),
            page=order is not None,
            shared=order is not None and bool(order.group_order_id),
            pay_again=order.status in NOT_PAID if order else payload.get("payment_purpose") == "plus",
        )
        if news is None:
            return
        kind, data = Notice.ORDER, {"order_id": order.id, "status": order.status.value} if order else {}
        if order is not None and payer != order.customer_id and order.group_order_id:
            kind, data = Notice.GROUP_ORDER, {"group_order_id": order.group_order_id}
        # One that was tried again can be held up again: that is news on another day, not a minute later.
        again = f":{payload.get('sent_to')}" if step == "needs_details" else ""
        await self.notifier.notify_user(
            payer,
            *news,
            data,
            kind=kind,
            once=f"refund:{payload['refund_id']}:{step}{again}",
            also=(Way.SMS, Way.EMAIL) if step == "needs_details" else (Way.EMAIL,),
        )

    async def tell_who_is_paid(self, payload: dict[str, Any]) -> None:
        """The shop that prepared an order which came to nothing, and the rider who came for it, hear that they are paid."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None:
            return
        once = f"{order.id}:paid:{payload['with_before']}"
        if shop_kobo := int(payload["shop_kobo"]):
            await self.notifier.notify_restaurant(
                order.restaurant_id,
                *paid_all_the_same(order, shop_kobo, "shop"),
                {"order_id": order.id},
                once=once,
            )
        if (rider_kobo := int(payload["rider_kobo"])) and payload.get("rider_id"):
            await self.notifier.notify_user(
                str(payload["rider_id"]),
                *paid_all_the_same(order, rider_kobo, "rider"),
                kind=Notice.RIDER_PAYOUT,
                once=once,
            )

    # ============================================================================ the customer
    async def of_payer(self, principal: Principal, order_id: str) -> list[dict[str, Any]]:
        """The refunds of an order that go to this customer: its own, or their part of a group's bill."""
        rows = await self.payments.refunds_for(order_id, principal.uid)
        if not rows:
            order = await self.orders.get(order_id)
            if order.customer_id != principal.uid and not await self.payments.paid_for(
                order_id, principal.uid
            ):
                raise NotFound("Order not found")
        # One that was called off is not theirs to wait for: what went back instead is on the list.
        return [_for_payer(row) for row in rows if row["status"] != "called_off"]

    async def all_of_payer(self, uid: str) -> list[dict[str, Any]]:
        """Every refund of somebody's own payments, the newest first."""
        rows = await self.payments.refunds_to(uid)
        return [
            {**_for_payer(row), "order_id": row["order_id"]} for row in rows if row["status"] != "called_off"
        ]

    async def account_of_payer(
        self, principal: Principal, order_id: str, refund_id: str, data: RefundAccount
    ) -> dict[str, Any]:
        rows = await self.payments.refunds_for(order_id, principal.uid)
        if refund_id not in [r["id"] for r in rows]:
            raise NotFound("Refund not found")
        answer = await self._to_account(principal, refund_id, data, payer=principal.uid)
        if "refund" in answer:
            rows = await self.payments.refunds_for(order_id, principal.uid)
            answer["refund"] = next(_for_payer(r) for r in rows if r["id"] == refund_id)
        return answer

    async def account_by_team(
        self, principal: Principal, refund_id: str, data: RefundAccount
    ) -> dict[str, Any]:
        """The customer told us their account on the phone."""
        require(principal, Permission.REFUNDS_APPROVE)
        return await self._to_account(principal, refund_id, data)

    async def _to_account(
        self, principal: Principal, refund_id: str, data: RefundAccount, *, payer: str | None = None
    ) -> dict[str, Any]:
        refund = await self.payments.refund(refund_id)
        if refund["status"] != "needs_attention":  # nobody can use this to look up whose account a number is
            raise ValidationFailed("This refund does not need bank details")
        bank_name, account_name = await self.businesses.check_account(data, sandbox_name="Refund")
        found = {"bank_name": bank_name, "account_name": account_name, "sent": data.confirm}
        if not data.confirm:
            return found
        bank = next(b for b in await self.businesses.banks() if b["code"] == data.bank_code)
        sent = await self.payments.refund_to_account(
            principal,
            refund_id,
            bank=bank,
            account_number=data.account_number,
            account_name=account_name,
            payer=payer,
        )
        return {**found, "refund": sent}

    # ============================================================================ the team
    async def proposal(
        self,
        principal: Principal,
        order_id: str,
        reason_code: ReasonCode | None,
        lines: Sequence[RefundLine] = (),
    ) -> dict[str, Any]:
        """What the rules give back for this reason, what is left of the order, and the reasons to choose from."""
        require(principal, Permission.REFUNDS_REQUEST)
        order = await self.orders.get(order_id)
        rules = (await self.repos.get_pricing_config()).refunds
        why_not = no_refund_now(order)
        if why_not is None:
            taken = await self.payments.taken(order)
        else:
            things = {at: line.quantity for at, line in enumerate(order.lines)}
            taken = Taken(parts=paid_parts(order), lines=things)
        reasons = reasons_for(order)
        code = reason_code or why_it_ends(order)
        if code not in reasons:
            raise ValidationFailed("This reason does not fit the order now", details={"field": "reason_code"})
        left, values = left_of(order, taken), line_values(order)
        plan = propose(order, code, rules, taken=taken, lines=() if why_not else lines)
        if why_not:
            plan = plan.model_copy(update={"shop_kobo": 0, "rider_kobo": 0})
        return {
            "why_not": why_not,  # then nothing is left, and the form has nothing to send
            "reason_code": code,
            "plan": plan.model_dump(),
            "paid": paid_parts(order),
            "left": left,
            "left_kobo": sum(left[part] for part in PARTS),
            # It stops the order, and everything goes back.
            "in_full": why_not is None and order.completed_at is None,
            "reasons": [
                {"code": r, "label": reason_label(r, order), "about_items": r in ABOUT_ITEMS} for r in reasons
            ],
            "lines": [
                {
                    "line": at,
                    "name": line.name,
                    "quantity": line.quantity,
                    "left": max(0, line.quantity - taken.lines.get(at, 0)),
                    "paid_kobo": values[at],
                }
                for at, line in enumerate(order.lines)
            ],
        }


def _what(order: Order | None, purpose: str | None = None) -> str:
    if order is None:
        return "Yummy Chops Plus" if purpose == "plus" else "your payment"
    if order.is_parcel or order.is_waybill:
        return f"your {'package' if order.is_parcel else 'waybill'} booking {order.short_code}"
    return f"order {order.short_code} from {order.restaurant_name}"


def _for_payer(row: dict[str, Any]) -> dict[str, Any]:
    destination = back_to(row["channel"], row["sent_to"])
    status = row["status"]
    return {
        "id": row["id"],
        "amount_kobo": row["amount_kobo"],
        "status": REFUND_STEP[status],
        "text": refund_text(
            status,
            destination,
            sent_at=row["sent_at"],
            paid_at=row["completed_at"],
            reason_code=row["reason_code"],
        ),
        "destination": destination,
        "parts": row["parts"],
        "requested_at": row["created_at"],
        "completed_at": row["completed_at"],
    }
