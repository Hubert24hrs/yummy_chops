"""Everything is paid in the app, on the payment provider's page (ADR-0038): the wallet, pay on delivery and collecting
cash for a sender are gone, and an app from before gets an answer it can show."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.domain.models import Order
from gudmeal_api.errors import PaymentProviderError
from gudmeal_api.ledger.tables import PaymentRecord, RefundRecord, utcnow

UPDATE = "Orders are paid by card, bank transfer or USSD now. Please update the app."
SENDER = {
    "name": "Ada Obi",
    "phone": "+2348022222222",
    "line1": "5 Bisola Durosinmi-Etti Drive",
    "area": "Lekki Phase 1",
    "location": {"lat": 6.4410, "lng": 3.4600},
}
RECIPIENT = {
    "name": "Tunde Bello",
    "phone": "+2348033333333",
    "line1": "7 Ajose Adeogun Street",
    "area": "Victoria Island",
    "location": {"lat": 6.4281, "lng": 3.4219},
}


async def checkout(client, order_id: str, provider: str | None = None, who: str = "customer"):
    body = {"provider": provider} if provider else {}
    return await client.post(f"/v1/orders/{order_id}/checkout", json=body, headers={**auth(who), **idem()})


async def payments_of(container, order_id: str) -> list[PaymentRecord]:
    async with container.db.session() as s:
        return list(
            (await s.execute(select(PaymentRecord).where(PaymentRecord.order_id == order_id))).scalars()
        )


@pytest.mark.parametrize("provider", ["wallet", "cash", "something-else"])
async def test_an_app_from_before_hears_how_to_pay_and_the_order_stays_payable(
    flow, client, container, provider
):
    order = await flow.order()
    r = await checkout(client, order["id"], provider)
    assert r.status_code == 422 and r.json()["error"]["message"] == UPDATE
    r = await client.post(
        "/v1/checkouts",
        json={"order_ids": [order["id"]], "provider": provider},
        headers={**auth("customer"), **idem()},
    )
    assert r.status_code == 422 and r.json()["error"]["message"] == UPDATE
    r = await client.post(
        "/v1/plus/subscribe", json={"provider": provider}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 422 and r.json()["error"]["message"] == UPDATE
    # Refused before anything changed.
    assert (await flow.get(order["id"]))["status"] == "draft"
    assert await payments_of(container, order["id"]) == []
    r = await checkout(client, order["id"])
    assert r.status_code == 200 and r.json()["provider"] == "local_sandbox"


async def test_what_is_gone_is_gone(flow, client):
    order = await flow.order()
    for method, path, who in (
        ("GET", "/v1/wallet", "customer"),
        ("GET", "/v1/wallet/transactions", "customer"),
        ("POST", "/v1/wallet/topups", "customer"),
        ("PUT", "/v1/wallet/settings", "customer"),
        ("GET", "/v1/seller/balance", "customer"),
        ("POST", "/v1/seller/payouts", "customer"),
        ("POST", "/v1/seller/move-to-wallet", "customer"),
        ("PUT", "/v1/plus/auto-renew", "customer"),
        ("GET", f"/v1/orders/{order['id']}/payment-options", "customer"),
        ("GET", "/v1/admin/cash", "finance"),
        ("POST", "/v1/admin/riders/demo-rider-1/cash-remittances", "finance"),
        ("PUT", "/v1/admin/customers/cust-1/pay-on-delivery", "support"),
        ("GET", "/v1/admin/seller-payouts", "finance"),
    ):
        r = await client.request(method, path, json={} if method != "GET" else None, headers=auth(who))
        assert r.status_code == 404, f"{method} {path}: {r.status_code}"

    config = (await client.get("/v1/config/public")).json()
    assert not {"wallet", "pay_on_delivery", "cash_on_delivery"} & set(config)
    assert list(config["features"]) == ["pharmacies"]
    services = {s["id"]: s for s in (await client.get("/v1/services?city=lagos")).json()}
    assert "cash_on_delivery" not in services["parcel"]["options"]


async def test_the_rider_collects_no_money_for_a_sender(client):
    package = {"pickup": SENDER, "dropoff": RECIPIENT, "size": "small", "category": "clothing"}
    waybill = {
        "origin_city": "lagos",
        "destination_city": "enugu",
        "first_mile": "pickup",
        "last_mile": "door",
        "sender": SENDER,
        "recipient": {**RECIPIENT, "location": {"lat": 6.4402, "lng": 7.4943}},
        "size": "small",
        "weight_kg": 1,
        "category": "clothing",
    }
    for path, body in (("/v1/parcels/quotes", package), ("/v1/waybills/quotes", waybill)):
        r = await client.post(path, json={**body, "cod_amount_kobo": 500_000}, headers=auth("customer"))
        assert r.status_code == 422, r.text
        assert r.json()["error"]["message"] == (
            "Riders do not collect money from your buyer. Ask your buyer to pay you directly."
        )
        for nothing in ({}, {"cod_amount_kobo": None}, {"cod_amount_kobo": 0}):  # apps from before send these
            r = await client.post(path, json={**body, **nothing}, headers=auth("customer"))
            assert r.status_code == 201, r.text
            assert not any(key.startswith("cod_") for key in (*r.json()["breakdown"], *r.json()["details"]))


async def test_a_delivery_needs_only_the_code(flow, client, container):
    order = await flow.paid_order()
    done = await flow.deliver(order["id"])
    assert done["status"] == "completed" and done["payment"]["status"] == "paid"
    rider = next(n for n, p in PRINCIPALS.items() if p.uid == done["rider_id"])
    seen = (await client.get(f"/v1/orders/{order['id']}", headers=auth(rider))).json()
    assert not {"payment_method", "collect_cash_kobo", "cash_to_collect_kobo", "cash_collected_at"} & set(
        seen
    )
    earnings = (await client.get("/v1/rider/earnings", headers=auth(rider))).json()
    assert "cash_held_kobo" not in earnings and earnings["available_kobo"] == earnings["balance_kobo"] > 0


async def test_paid_orders_are_refunded_never_just_cancelled(flow, client):
    paid = await flow.paid_order()
    r = await client.post(
        f"/v1/admin/orders/{paid['id']}/transition",
        json={"to": "cancelled", "reason": "Customer asked"},
        headers=auth("ops"),
    )
    assert r.status_code == 409, r.text
    assert (await flow.get(paid["id"]))["status"] == "submitted_to_restaurant"


# ------------------------------------------------------------------------------------------- the backup gateway
class DownGateway:
    name = "paystack"

    def __init__(self) -> None:
        self.calls = 0

    async def initialize(self, **_: object) -> None:
        self.calls += 1
        raise PaymentProviderError("Paystack is unreachable")


async def test_checkout_fails_over_to_the_backup_gateway(flow, client, container):
    down = DownGateway()
    container.payments.providers["paystack"] = down  # type: ignore[assignment]
    container.payments.default_provider = "paystack"
    container.payments.failover_provider = "local_sandbox"

    order = await flow.order()
    r = await checkout(client, order["id"])
    assert r.status_code == 200, r.text
    assert r.json()["provider"] == "local_sandbox" and r.json()["failover_from"] == "paystack"
    assert sorted((p.provider, p.status) for p in await payments_of(container, order["id"])) == [
        ("local_sandbox", "pending"),
        ("paystack", "failed"),
    ]
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    assert (await flow.get(order["id"]))["status"] == "submitted_to_restaurant"

    # A customer who picked a gateway explicitly gets its error instead of a silent switch.
    explicit = await flow.order()
    r = await checkout(client, explicit["id"], "paystack")
    assert r.status_code == 502

    # After three failures in a row the broken gateway is skipped until it recovers.
    r = await client.post("/v1/plus/subscribe", json={}, headers={**auth("customer"), **idem()})
    assert r.status_code == 201 and r.json()["payment"]["failover_from"] == "paystack", r.text
    assert down.calls == 3 and container.payments.health.degraded("paystack")
    later = await flow.order()
    r = await checkout(client, later["id"])
    assert (
        r.status_code == 200 and r.json()["provider"] == "local_sandbox" and "failover_from" not in r.json()
    )
    assert down.calls == 3


# --------------------------------------------------------------------------------- what was saved before ADR-0038
async def payment_from_before(container, **changes) -> str:
    row = PaymentRecord(
        **{
            "customer_id": "cust-1",
            "provider": "local_sandbox",
            "reference": "YC-OLD-1",
            "idempotency_key": "old-1",
            "amount_kobo": 500_000,
            "currency": "NGN",
            "status": "pending",
            "purpose": "order",
            "order_id": None,
            "created_at": utcnow() - timedelta(minutes=20),
            **changes,
        }
    )
    async with container.db.transaction() as s:
        s.add(row)
    return row.reference


async def test_a_top_up_that_is_paid_after_all_is_flagged_for_finance(client, container):
    """Somebody opened the page before the wallet went, and pays now. The money must be seen, not swallowed."""
    ref = await payment_from_before(container, purpose="wallet_topup")
    await container.sandbox.initialize(
        reference=ref, amount_kobo=500_000, email="a@b.co", currency="NGN", callback_url="", metadata={}
    )
    container.sandbox.complete(ref, success=True)
    view = await container.payments.verify_reference(ref, source="webhook")
    assert view["status"] == "flagged"
    flagged = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    assert [(p["reference"], p["amount_kobo"]) for p in flagged] == [(ref, 500_000)]
    overview = (await client.get("/v1/admin/overview", headers=auth("finance"))).json()
    assert overview["flagged_payments"] == 1
    ledger = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()
    assert not any("wallet" in a["account"] for a in ledger["accounts"])


async def test_a_payment_from_before_never_stops_the_check_of_the_others(flow, client, container):
    await payment_from_before(container, provider="cash", order_id="long-gone")
    order = await flow.order()
    ref = (await checkout(client, order["id"])).json()["reference"]
    container.sandbox.complete(ref, success=True)  # paid, and the message about it was lost
    result = await container.payments.reconcile_stale(older_than=timedelta(seconds=-60))
    assert result == {"checked": 1, "errors": 1, "unanswered": 0, "abandoned": 0}
    assert (await flow.get(order["id"]))["status"] == "submitted_to_restaurant"


async def test_a_refund_of_an_order_paid_in_a_way_we_no_longer_have_is_shown_as_failed(
    flow, client, container
):
    """Finance pays it back by bank transfer; it does not stay "processing" for ever."""
    order = await flow.paid_order()
    async with container.db.transaction() as s:
        row = await s.scalar(select(PaymentRecord).where(PaymentRecord.order_id == order["id"]))
        row.provider = "wallet"
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    async with container.db.session() as s:
        [refund] = (
            await s.execute(select(RefundRecord).where(RefundRecord.order_id == order["id"]))
        ).scalars()
    assert refund.status == "failed" and "wallet" in refund.provider_note


async def test_orders_and_settings_saved_before_can_still_be_read(flow, container):
    order = await container.repos.orders.get((await flow.paid_order())["id"])
    old = order.model_dump(mode="json")
    old["payment"] = {**old["payment"], "provider": "cash", "status": "paid"}
    old["breakdown"] = {**old["breakdown"], "cod_fee_kobo": 0}
    old |= {
        "id": "old-1",
        "cash_collected_at": datetime(2026, 12, 1, tzinfo=UTC).isoformat(),
        "parcel": {
            "pickup": SENDER,
            "dropoff": RECIPIENT,
            "size": "small",
            "category": "clothing",
            "cod_amount_kobo": 2_500_000,
        },
    }
    read = Order.model_validate(old)
    assert read.payment.provider == "cash" and read.breakdown.total_kobo == order.breakdown.total_kobo

    store = container.repos.store
    await store.set(
        "memberships/cust-1",
        {
            "uid": "cust-1",
            "member_since": "2026-12-01T00:00:00+00:00",
            "paid_through": "2026-12-31T00:00:00+00:00",
            "periods": 1,
            "auto_renew": True,
            "cancelled_at": None,
            "updated_at": "2026-12-01T00:00:00+00:00",
        },
    )
    assert (await container.repos.memberships.get("cust-1")).periods == 1
    rider = await store.get("rider_profiles/demo-rider-1")
    await store.set("rider_profiles/demo-rider-1", {**rider, "cash_held_kobo": 250_000})
    assert (await container.repos.riders.get("demo-rider-1")).uid == "demo-rider-1"
    pricing = (await container.repos.get_pricing_config()).model_dump(mode="json")
    pricing["parcel"] |= {"cod_fee_bps": 150, "cod_fee_min_kobo": 10_000, "cod_max_kobo": 10_000_000}
    assert type(await container.repos.get_pricing_config()).model_validate(pricing)
