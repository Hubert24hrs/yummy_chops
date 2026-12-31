"""Deterministic pricing engine. Pure functions, integer kobo, no I/O.

Quotes, orders, the AI meal planner and the ledger all use these functions, so the number a customer
sees is exactly the number charged and settled.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from ..errors import ItemUnavailable, ValidationFailed, VoucherInvalid
from .geo import GeoPoint, haversine_km
from .growth import PlusConfig
from .models import (
    CartLine,
    Fulfillment,
    MenuItem,
    OptionGroup,
    ParcelSize,
    PriceBreakdown,
    PricedLine,
    Restaurant,
    SettlementTerms,
    Voucher,
)
from .money import allocate, apply_bps, clamp, format_naira, multiply_decimal
from .refunds import RefundConfig, check_refund_rules

if TYPE_CHECKING:
    from .logistics import WaybillLane


class DeliveryFeeConfig(BaseModel):
    base_kobo: int = Field(default=50_000, ge=0)  # ₦500
    per_km_kobo: int = Field(default=15_000, ge=0)  # ₦150 per road km
    min_kobo: int = Field(default=60_000, ge=0)  # ₦600
    max_kobo: int = Field(default=400_000, ge=0)  # ₦4,000
    road_factor: Decimal = Field(default=Decimal("1.35"), ge=1, le=5)  # straight line → road (Lagos average)
    round_to_kobo: int = Field(default=5_000, ge=1)  # customer-facing fee rounded to ₦50


class RiderPayConfig(BaseModel):
    base_kobo: int = Field(default=40_000, ge=0)  # ₦400
    per_km_kobo: int = Field(default=10_000, ge=0)  # ₦100 per road km
    min_kobo: int = Field(default=50_000, ge=0)  # ₦500


class ParcelFeeConfig(BaseModel):
    """Package Delivery (courier) pricing. Customer fee = base for the size + per road km, rounded to ₦50."""

    base_by_size_kobo: dict[ParcelSize, int] = Field(
        default_factory=lambda: {
            ParcelSize.SMALL: 100_000,  # ₦1,000
            ParcelSize.MEDIUM: 150_000,  # ₦1,500
            ParcelSize.LARGE: 250_000,  # ₦2,500
        }
    )
    per_km_kobo: int = Field(default=15_000, ge=0)  # ₦150 per road km
    min_kobo: int = Field(default=100_000, ge=0)  # ₦1,000
    max_kobo: int = Field(default=1_500_000, ge=0)  # ₦15,000
    round_to_kobo: int = Field(default=5_000, ge=1)  # ₦50
    service_fee_kobo: int = Field(default=10_000, ge=0)  # ₦100 booking fee
    rider_bonus_by_size_kobo: dict[ParcelSize, int] = Field(
        default_factory=lambda: {ParcelSize.SMALL: 0, ParcelSize.MEDIUM: 20_000, ParcelSize.LARGE: 50_000}
    )
    max_distance_km: float = Field(default=40.0, gt=0)  # straight-line, within one city
    pickup_eta_minutes: int = Field(default=25, ge=0)  # typical time for a rider to reach the sender


class ZoneConfig(BaseModel):
    id: str
    name: str
    city: str = "lagos"
    center: GeoPoint
    radius_km: float = Field(gt=0)
    is_active: bool = True
    surge_bps: int = Field(default=10_000, ge=10_000, le=30_000)  # 1.0x – 3.0x


def launch_zones() -> list[ZoneConfig]:
    """Where Yummy Chops delivers. Shops, packages and riders depend on these areas, so the platform starts with them:
    until the team publishes prices of its own in the Command Centre, this is what counts."""
    return [
        ZoneConfig(
            id="lagos-island",
            name="Lagos Island & Lekki",
            center=GeoPoint(lat=6.4450, lng=3.4600),
            radius_km=14,
        ),
        ZoneConfig(
            id="lagos-mainland", name="Lagos Mainland", center=GeoPoint(lat=6.5450, lng=3.3550), radius_km=16
        ),
        ZoneConfig(
            id="lagos-lekki-ajah", name="Lekki to Ajah", center=GeoPoint(lat=6.4700, lng=3.5800), radius_km=12
        ),
        ZoneConfig(id="lagos-ikorodu", name="Ikorodu", center=GeoPoint(lat=6.6194, lng=3.5105), radius_km=9),
        ZoneConfig(
            id="enugu", name="Enugu", city="enugu", center=GeoPoint(lat=6.4550, lng=7.5150), radius_km=15
        ),
    ]


class PricingConfig(BaseModel):
    version: int = 1
    service_fee_bps: int = Field(default=500, ge=0, le=3_000)
    service_fee_min_kobo: int = Field(default=10_000, ge=0)
    service_fee_max_kobo: int = Field(default=150_000, ge=0)
    small_order_threshold_kobo: int = Field(default=300_000, ge=0)
    small_order_fee_kobo: int = Field(default=30_000, ge=0)
    vat_bps: int = Field(default=750, ge=0, le=5_000)  # VAT on platform fees
    default_commission_bps: int = Field(default=1_500, ge=0, le=5_000)
    delivery: DeliveryFeeConfig = Field(default_factory=DeliveryFeeConfig)
    rider_pay: RiderPayConfig = Field(default_factory=RiderPayConfig)
    parcel: ParcelFeeConfig = Field(default_factory=ParcelFeeConfig)
    plus: PlusConfig = Field(default_factory=PlusConfig)  # Yummy Chops Plus plan and member benefits
    refunds: RefundConfig = Field(default_factory=RefundConfig)  # what goes back for which reason (ADR-0041)
    avg_speed_kmh: Decimal = Field(default=Decimal("18"), gt=0)
    dispatch_buffer_minutes: int = Field(default=8, ge=0)
    zones: list[ZoneConfig] = Field(default_factory=launch_zones)

    def zone_for(self, point: GeoPoint) -> ZoneConfig | None:
        best: tuple[float, ZoneConfig] | None = None
        for zone in self.zones:
            if not zone.is_active:
                continue
            d = haversine_km(point, zone.center)
            if d <= zone.radius_km and (best is None or d < best[0]):
                best = (d, zone)
        return best[1] if best else None


def check_prices(cfg: PricingConfig) -> None:
    """Refuse settings no order could be priced with (a lowest fee above the highest one, a package size without a
    price). Checked when the team publishes prices; what was published before stays in use until then."""
    for name, least, most in (
        ("service fee", cfg.service_fee_min_kobo, cfg.service_fee_max_kobo),
        ("delivery fee", cfg.delivery.min_kobo, cfg.delivery.max_kobo),
        ("package price", cfg.parcel.min_kobo, cfg.parcel.max_kobo),
    ):
        if least > most:
            raise ValidationFailed(
                f"The lowest {name} ({format_naira(least)}) is above the highest one ({format_naira(most)}). "
                "Change one of them.",
                details={"lowest_kobo": least, "highest_kobo": most},
            )
    for name, by_size in (
        ("a start price", cfg.parcel.base_by_size_kobo),
        ("the extra for the rider", cfg.parcel.rider_bonus_by_size_kobo),
    ):
        for size in ParcelSize:
            if by_size.get(size, -1) < 0:
                raise ValidationFailed(f"Give {name} for {size.value} packages: 0 or more")
    check_refund_rules(cfg.refunds)


# ---------------------------------------------------------------------------------------------
# Line pricing
# ---------------------------------------------------------------------------------------------


def _how_many(group: OptionGroup) -> str:
    """ "1", "up to 3", "2 to 4": how many choices of a group there have to be."""
    if group.min_select == group.max_select:
        return str(group.min_select)
    return f"{group.min_select} to {group.max_select}" if group.min_select else f"up to {group.max_select}"


def price_line(line: CartLine, item: MenuItem, groups: Mapping[str, OptionGroup]) -> PricedLine:
    if not item.is_active or not item.is_available:
        raise ItemUnavailable(f"{item.name} is not available right now", details={"item_id": item.id})

    selections_by_group: dict[str, list[str]] = {}
    for sel in line.selections:
        if sel.group_id in selections_by_group:
            raise ValidationFailed("Duplicate option group in selection", details={"group_id": sel.group_id})
        if sel.group_id not in item.option_group_ids:
            raise ValidationFailed(
                f"Something you chose for {item.name} is not offered any more. Please choose again.",
                details={"group_id": sel.group_id, "item_id": item.id},
            )
        if len(set(sel.choice_ids)) != len(sel.choice_ids):
            raise ValidationFailed("Duplicate option choice", details={"group_id": sel.group_id})
        selections_by_group[sel.group_id] = sel.choice_ids

    options_unit = 0
    labels: list[str] = []
    for group_id in item.option_group_ids:
        group = groups.get(group_id)
        if group is None:
            raise ItemUnavailable(f"Options for {item.name} are unavailable", details={"group_id": group_id})
        chosen = selections_by_group.get(group_id, [])
        if not (group.min_select <= len(chosen) <= group.max_select):
            raise ValidationFailed(
                f"{item.name}: please choose {_how_many(group)} for {group.name}",
                details={"group_id": group_id, "item_id": item.id},
            )
        by_id = {c.id: c for c in group.choices}
        for choice_id in chosen:
            choice = by_id.get(choice_id)
            if choice is None:
                raise ValidationFailed(
                    f"Something you chose for {item.name} is not offered any more. Please choose again.",
                    details={"choice_id": choice_id, "item_id": item.id},
                )
            if not choice.is_available:
                raise ItemUnavailable(f"{choice.name} is unavailable", details={"choice_id": choice_id})
            options_unit += choice.price_delta_kobo
            labels.append(f"{group.name}: {choice.name}")

    unit_total = item.price_kobo + options_unit
    return PricedLine(
        item_id=item.id,
        name=item.name,
        kind=item.kind,
        quantity=line.quantity,
        unit_price_kobo=item.price_kobo,
        options_unit_price_kobo=options_unit,
        line_total_kobo=unit_total * line.quantity,
        selections=line.selections,
        selection_labels=labels,
        notes=line.notes,
    )


def wanted(lines: Iterable[CartLine | PricedLine]) -> Counter[str]:
    """How many of each item, over all lines: the same dish can be in there with different sides."""
    counts: Counter[str] = Counter()
    for line in lines:
        counts[line.item_id] += line.quantity
    return counts


def too_few(lines: Iterable[CartLine | PricedLine], items: Mapping[str, MenuItem]) -> list[MenuItem]:
    """The items the shop counts and has fewer of than somebody wants."""
    return [
        item
        for item_id, number in wanted(lines).items()
        if (item := items.get(item_id)) is not None
        and item.stock_left is not None
        and item.stock_left < number
    ]


def still_sold(line: PricedLine, item: MenuItem | None, groups: Mapping[str, OptionGroup]) -> bool:
    """Whether the shop still has what an order was made for, with the choices the customer took."""
    if item is None or not item.is_active or not item.is_available:
        return False
    for selection in line.selections:
        group = groups.get(selection.group_id)
        on_offer = {c.id for c in group.choices if c.is_available} if group else set()
        if not on_offer.issuperset(selection.choice_ids):
            return False
    return True


def menu_fingerprint(lines: list[PricedLine]) -> str:
    raw = "|".join(f"{ln.item_id}:{ln.unit_price_kobo}:{ln.options_unit_price_kobo}" for ln in lines)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------------------------
# Fees
# ---------------------------------------------------------------------------------------------


def road_km(distance_km: float, cfg: PricingConfig, measured_km: float | None = None) -> Decimal:
    """Kilometres to price: the measured road route (Google Routes) when known, else straight line x road factor."""
    if measured_km is not None:
        return Decimal(str(round(measured_km, 3))).quantize(Decimal("0.001"))
    return (Decimal(str(round(distance_km, 3))) * cfg.delivery.road_factor).quantize(Decimal("0.001"))


def round_to(amount_kobo: int, step_kobo: int) -> int:
    """Round half-up to a multiple of `step_kobo` (e.g. ₦50)."""
    return ((amount_kobo + step_kobo // 2) // step_kobo) * step_kobo


def delivery_fee(
    distance_km: float, cfg: PricingConfig, surge_bps: int = 10_000, *, measured_km: float | None = None
) -> int:
    d = cfg.delivery
    fee = d.base_kobo + multiply_decimal(d.per_km_kobo, road_km(distance_km, cfg, measured_km))
    fee = clamp(fee, d.min_kobo, d.max_kobo)
    # Shops deliver anywhere in their city (ADR-0033): on long trips the capped fee would be less than the rider is
    # paid for the distance, so the fee is never below the rider's pay (normal distances are unchanged).
    fee = max(fee, rider_pay(distance_km, cfg, measured_km=measured_km))
    return round_to(apply_bps(fee, surge_bps), d.round_to_kobo)


def rider_pay(distance_km: float, cfg: PricingConfig, *, measured_km: float | None = None) -> int:
    r = cfg.rider_pay
    return max(
        r.min_kobo, r.base_kobo + multiply_decimal(r.per_km_kobo, road_km(distance_km, cfg, measured_km))
    )


def _percent(bps: int) -> str:
    return f"{bps / 100:g}%"


def fees_in_words(cfg: PricingConfig) -> str:
    """How the fees work, for the help pages of the website and the app and for Yummy: they show this text, so it always
    says what the settings charge."""
    text = ["Delivery fees depend on distance and are shown before you pay."]
    least, most = cfg.service_fee_min_kobo, cfg.service_fee_max_kobo
    service = small = ""
    if cfg.service_fee_bps > 0:
        limits = [
            f"{word} {format_naira(kobo)}" for word, kobo in (("min", least), ("max", most)) if kobo > 0
        ]
        service = f"A {_percent(cfg.service_fee_bps)} service fee" + (
            f" ({', '.join(limits)})" if limits else ""
        )
    elif least > 0:
        service = f"A {format_naira(least)} service fee"
    if cfg.small_order_fee_kobo > 0 and cfg.small_order_threshold_kobo > 0:
        fee, under = format_naira(cfg.small_order_fee_kobo), format_naira(cfg.small_order_threshold_kobo)
        small = f"{fee} on delivery orders under {under}"
    if service:
        text.append(f"{service} applies{f', plus {small}' if small else ''}.")
    elif small:
        text.append(f"A fee of {small} applies.")
    if cfg.vat_bps > 0:
        text.append(f"VAT ({_percent(cfg.vat_bps)}) applies to these fees.")
    text.append("The total you approve is exactly what you pay.")
    return " ".join(text)


def service_fee(subtotal_kobo: int, cfg: PricingConfig) -> int:
    if subtotal_kobo <= 0:
        return 0
    return clamp(
        apply_bps(subtotal_kobo, cfg.service_fee_bps), cfg.service_fee_min_kobo, cfg.service_fee_max_kobo
    )


def voucher_discount(
    voucher: Voucher,
    *,
    subtotal_kobo: int,
    delivery_fee_kobo: int,
    restaurant_id: str,
    now: datetime,
) -> int:
    if not voucher.is_active:
        raise VoucherInvalid("This voucher is no longer active")
    if voucher.starts_at and now < voucher.starts_at:
        raise VoucherInvalid("This voucher is not active yet")
    if voucher.ends_at and now >= voucher.ends_at:
        raise VoucherInvalid("This voucher has expired")
    if voucher.usage_limit is not None and voucher.used_count >= voucher.usage_limit:
        raise VoucherInvalid("This voucher has been fully redeemed")
    if voucher.restaurant_id and voucher.restaurant_id != restaurant_id:
        raise VoucherInvalid("This voucher is not valid at this shop")
    if subtotal_kobo < voucher.min_subtotal_kobo:
        raise VoucherInvalid(
            f"This voucher works on orders of {format_naira(voucher.min_subtotal_kobo)} or more, before delivery and fees. "
            f"Yours is {format_naira(subtotal_kobo)}.",
            details={"min_subtotal_kobo": voucher.min_subtotal_kobo},
        )
    base = subtotal_kobo if voucher.target == "subtotal" else delivery_fee_kobo
    amount = apply_bps(base, voucher.value) if voucher.kind == "percent" else voucher.value
    if voucher.max_discount_kobo is not None:
        amount = min(amount, voucher.max_discount_kobo)
    return max(0, min(amount, base))


def ride_minutes(distance_km: float, cfg: PricingConfig, *, measured: int | None = None) -> int:
    """The ride alone: as Routes measured it, else estimated."""
    if measured is not None:
        return int(measured)
    travel = road_km(distance_km, cfg) / cfg.avg_speed_kmh * 60
    return int(travel.to_integral_value()) + 1


def estimate_minutes(
    prep_minutes: int, distance_km: float | None, cfg: PricingConfig, *, travel_minutes: int | None = None
) -> int:
    """Minutes to the door: prep + dispatch buffer + travel (measured by Routes when given, else estimated)."""
    if distance_km is None:
        return prep_minutes
    ride = ride_minutes(distance_km, cfg, measured=travel_minutes)
    return int(prep_minutes + cfg.dispatch_buffer_minutes + ride)


# ---------------------------------------------------------------------------------------------
# Full breakdown
# ---------------------------------------------------------------------------------------------


class PricingResult(BaseModel):
    breakdown: PriceBreakdown
    settlement: SettlementTerms


def compute_price(
    *,
    lines: list[PricedLine],
    restaurant: Restaurant,
    fulfillment: Fulfillment,
    distance_km: float | None,
    cfg: PricingConfig,
    surge_bps: int = 10_000,
    voucher: Voucher | None = None,
    now: datetime,
    measured_road_km: float | None = None,
    plus: PlusConfig | None = None,
) -> PricingResult:
    """Price an order. `plus` is the Plus plan when the customer is a member and the service qualifies;
    `measured_road_km` (Google Routes) replaces the straight-line x road-factor estimate when known."""
    subtotal = sum(ln.line_total_kobo for ln in lines)
    if subtotal <= 0:
        raise ValidationFailed("Order is empty")
    if subtotal < restaurant.min_order_kobo:
        raise ValidationFailed(
            "This order is below the shop's minimum", details={"min_order_kobo": restaurant.min_order_kobo}
        )

    is_delivery = fulfillment == Fulfillment.DELIVERY
    if is_delivery and distance_km is None:
        raise ValidationFailed("Distance is required for delivery pricing")

    d_full = (
        delivery_fee(distance_km or 0.0, cfg, surge_bps, measured_km=measured_road_km) if is_delivery else 0
    )
    s_full = service_fee(subtotal, cfg)
    small_fee = cfg.small_order_fee_kobo if is_delivery and subtotal < cfg.small_order_threshold_kobo else 0
    d_fee, s_fee = d_full, s_full
    if plus is not None:  # member benefits: free delivery above a minimum, a cheaper service fee
        if is_delivery and subtotal >= plus.free_delivery_min_subtotal_kobo:
            d_fee = 0
        s_fee = s_full - apply_bps(s_full, plus.service_fee_discount_bps)

    discount = 0
    funded_by: Literal["platform", "restaurant"] | None = None
    delivery_discount = 0
    if voucher is not None:
        if voucher.target == "delivery_fee" and d_full > 0 and d_fee == 0:
            raise VoucherInvalid("Delivery is already free with Yummy Chops Plus")
        discount = voucher_discount(
            voucher, subtotal_kobo=subtotal, delivery_fee_kobo=d_fee, restaurant_id=restaurant.id, now=now
        )
        funded_by = voucher.funded_by
        if voucher.target == "delivery_fee":
            delivery_discount = discount

    vat_base = s_fee + small_fee + (d_fee - delivery_discount)
    vat = apply_bps(vat_base, cfg.vat_bps)
    total = subtotal + d_fee + s_fee + small_fee + vat - discount
    plus_savings = 0
    if plus is not None:
        vat_full = apply_bps(s_full + small_fee + (d_full - delivery_discount), cfg.vat_bps)
        plus_savings = (d_full - d_fee) + (s_full - s_fee) + (vat_full - vat)
    if total <= 0:
        raise ValidationFailed("Order total must be positive")

    commission_bps = (
        restaurant.commission_bps if restaurant.commission_bps is not None else cfg.default_commission_bps
    )
    commission = apply_bps(subtotal, commission_bps)
    restaurant_funded = discount if funded_by == "restaurant" else 0
    platform_funded = discount if funded_by == "platform" else 0
    restaurant_earning = subtotal - commission - restaurant_funded
    if restaurant_earning < 0:
        raise ValidationFailed("The shop's own discount is more than it earns")

    breakdown = PriceBreakdown(
        subtotal_kobo=subtotal,
        delivery_fee_kobo=d_fee,
        service_fee_kobo=s_fee,
        small_order_fee_kobo=small_fee,
        vat_kobo=vat,
        discount_kobo=discount,
        delivery_discount_kobo=delivery_discount,
        plus_savings_kobo=plus_savings,
        total_kobo=total,
        discount_funded_by=funded_by,
        voucher_code=voucher.code if voucher else None,
    )
    settlement = SettlementTerms(
        commission_bps=commission_bps,
        commission_kobo=commission,
        rider_pay_kobo=rider_pay(distance_km or 0.0, cfg, measured_km=measured_road_km) if is_delivery else 0,
        restaurant_funded_discount_kobo=restaurant_funded,
        platform_funded_discount_kobo=platform_funded,
        restaurant_earning_kobo=restaurant_earning,
    )
    return PricingResult(breakdown=breakdown, settlement=settlement)


def _in_proportion(amount_kobo: int, part: int, whole: int, *, up: bool) -> int:
    """`amount x part / whole` in whole kobo."""
    if not whole:
        return amount_kobo
    return -(-amount_kobo * part // whole) if up else amount_kobo * part // whole


def after_change(
    before: PriceBreakdown, terms: SettlementTerms, lines: Sequence[PricedLine]
) -> PricingResult:
    """The price of an order that became smaller after it was paid: something was sold out, or something cheaper comes
    instead (ADR-0046). It follows from the price that was agreed, not from today's settings: the fees and a discount on
    the food shrink with the food, the delivery stays as it is, and nothing goes up. Parts of a kobo stay with the order: a
    friend in a group never gets back more than they paid."""
    old, new = before.subtotal_kobo, sum(line.line_total_kobo for line in lines)
    if new <= 0:
        raise ValidationFailed("Order is empty")
    if new > old:
        raise ValidationFailed("A change never makes an order dearer", details={"most_kobo": old})
    on_food = before.discount_kobo - before.delivery_discount_kobo
    discount = _in_proportion(on_food, new, old, up=False) + before.delivery_discount_kobo
    service = _in_proportion(before.service_fee_kobo, new, old, up=True)
    small = _in_proportion(before.small_order_fee_kobo, new, old, up=True)
    delivery = before.delivery_fee_kobo - before.delivery_discount_kobo
    taxed = before.service_fee_kobo + before.small_order_fee_kobo + delivery
    vat = _in_proportion(before.vat_kobo, service + small + delivery, taxed, up=True)
    less = (
        (old - new)
        + (before.service_fee_kobo - service)
        + (before.small_order_fee_kobo - small)
        + (before.vat_kobo - vat)
        - (before.discount_kobo - discount)
    )
    breakdown = before.model_copy(
        update={
            "subtotal_kobo": new,
            "service_fee_kobo": service,
            "small_order_fee_kobo": small,
            "vat_kobo": vat,
            "discount_kobo": discount,
            "total_kobo": before.total_kobo - less,
        }
    )
    commission = apply_bps(new, terms.commission_bps)
    # A shop that gave a discount on the delivery can have promised more than what is left earns it: we bear the rest.
    from_shop = min(discount, new - commission) if before.discount_funded_by == "restaurant" else 0
    settlement = terms.model_copy(
        update={
            "commission_kobo": commission,
            "restaurant_funded_discount_kobo": from_shop,
            "platform_funded_discount_kobo": discount - from_shop,
            "restaurant_earning_kobo": new - commission - from_shop,
        }
    )
    return PricingResult(breakdown=breakdown, settlement=settlement)


# ---------------------------------------------------------------------------------------------
# Package Delivery
# ---------------------------------------------------------------------------------------------


def parcel_fee(
    distance_km: float,
    size: ParcelSize,
    cfg: PricingConfig,
    surge_bps: int = 10_000,
    *,
    measured_km: float | None = None,
) -> int:
    p = cfg.parcel
    fee = p.base_by_size_kobo[size] + multiply_decimal(p.per_km_kobo, road_km(distance_km, cfg, measured_km))
    fee = clamp(fee, p.min_kobo, p.max_kobo)
    return round_to(apply_bps(fee, surge_bps), p.round_to_kobo)


def parcel_rider_pay(
    distance_km: float, size: ParcelSize, cfg: PricingConfig, *, measured_km: float | None = None
) -> int:
    return rider_pay(distance_km, cfg, measured_km=measured_km) + cfg.parcel.rider_bonus_by_size_kobo.get(
        size, 0
    )


def compute_parcel_price(
    *,
    distance_km: float,
    size: ParcelSize,
    cfg: PricingConfig,
    surge_bps: int = 10_000,
    measured_road_km: float | None = None,
) -> PricingResult:
    """Price a courier job. There is no merchant: the whole fee is platform revenue less rider pay."""
    if distance_km > cfg.parcel.max_distance_km:
        raise ValidationFailed(
            "Pickup and drop-off are too far apart for bike delivery",
            details={"distance_km": round(distance_km, 2), "max_km": cfg.parcel.max_distance_km},
        )
    fee = parcel_fee(distance_km, size, cfg, surge_bps, measured_km=measured_road_km)
    s_fee = cfg.parcel.service_fee_kobo
    vat = apply_bps(fee + s_fee, cfg.vat_bps)
    breakdown = PriceBreakdown(
        subtotal_kobo=0,
        delivery_fee_kobo=fee,
        service_fee_kobo=s_fee,
        vat_kobo=vat,
        total_kobo=fee + s_fee + vat,
    )
    settlement = SettlementTerms(
        commission_bps=0,
        commission_kobo=0,
        rider_pay_kobo=parcel_rider_pay(distance_km, size, cfg, measured_km=measured_road_km),
        restaurant_earning_kobo=0,
    )
    return PricingResult(breakdown=breakdown, settlement=settlement)


def parcel_minutes(distance_km: float, cfg: PricingConfig, *, travel_minutes: int | None = None) -> int:
    """Minutes from booking to drop-off for an on-demand parcel (rider reaches sender, then rides)."""
    return int(cfg.parcel.pickup_eta_minutes + ride_minutes(distance_km, cfg, measured=travel_minutes))


# ---------------------------------------------------------------------------------------------
# Interstate waybill
# ---------------------------------------------------------------------------------------------


def waybill_linehaul_fee(lane: WaybillLane, size: ParcelSize, weight_kg: float) -> int:
    """Lane price for the size, plus a per-kg charge above the weight the size includes (whole kg, rounded up)."""
    included = Decimal(str(lane.included_kg_by_size[size]))
    extra = max(Decimal(0), Decimal(str(weight_kg)) - included)
    extra_kg = int(extra.to_integral_value(rounding=ROUND_CEILING))
    return lane.base_by_size_kobo[size] + extra_kg * lane.per_extra_kg_kobo


def compute_waybill_price(
    *,
    lane: WaybillLane,
    size: ParcelSize,
    weight_kg: float,
    max_weight_kg: float,
    service_fee_kobo: int,
    pickup_km: float | None,
    delivery_km: float | None,
    cfg: PricingConfig,
) -> PricingResult:
    """Price an interstate shipment: line haul + optional home pickup + optional door delivery + booking fee, with
    VAT on all of it. Home pickup and door delivery are priced like a same-city package (`parcel_fee`), and the
    riders who do them are paid like package riders (`parcel_rider_pay`)."""
    if weight_kg > max_weight_kg:
        raise ValidationFailed(
            f"A {size.value} package can weigh up to {max_weight_kg:g} kg; choose a bigger size",
            details={"weight_kg": weight_kg, "max_kg": max_weight_kg},
        )
    for km in (pickup_km, delivery_km):
        if km is not None and km > cfg.parcel.max_distance_km:
            raise ValidationFailed(
                "The address is too far from the hub for a bike pickup or delivery",
                details={"distance_km": round(km, 2), "max_km": cfg.parcel.max_distance_km},
            )
    linehaul = waybill_linehaul_fee(lane, size, weight_kg)
    pickup = parcel_fee(pickup_km, size, cfg) if pickup_km is not None else 0
    delivery = parcel_fee(delivery_km, size, cfg) if delivery_km is not None else 0
    taxable = linehaul + pickup + delivery + service_fee_kobo
    vat = apply_bps(taxable, cfg.vat_bps)
    breakdown = PriceBreakdown(
        subtotal_kobo=0,
        linehaul_fee_kobo=linehaul,
        pickup_fee_kobo=pickup,
        delivery_fee_kobo=delivery,
        service_fee_kobo=service_fee_kobo,
        vat_kobo=vat,
        total_kobo=taxable + vat,
    )
    riders = (parcel_rider_pay(pickup_km, size, cfg) if pickup_km is not None else 0) + (
        parcel_rider_pay(delivery_km, size, cfg) if delivery_km is not None else 0
    )
    settlement = SettlementTerms(
        commission_bps=0,
        commission_kobo=0,
        rider_pay_kobo=riders,  # estimate; each rider leg is paid from its own job when it completes
        carrier_cost_kobo=apply_bps(linehaul, lane.carrier_share_bps),
        restaurant_earning_kobo=0,
    )
    return PricingResult(breakdown=breakdown, settlement=settlement)


# ---------------------------------------------------------------------------------------------
# Yummy Chops Plus and group orders (ADR-0016)
# ---------------------------------------------------------------------------------------------


def vat_inclusive_split(gross_kobo: int, vat_bps: int) -> tuple[int, int]:
    """Split a VAT-inclusive price into (net, VAT), VAT rounded half-up to the kobo."""
    if gross_kobo <= 0:
        raise ValidationFailed("Price must be positive")
    denominator = 10_000 + vat_bps
    vat = (gross_kobo * vat_bps * 2 + denominator) // (2 * denominator)
    return gross_kobo - vat, vat


def split_bill(items_by_member: dict[str, int], total_kobo: int) -> dict[str, int]:
    """Group order shares: each member pays for their own items, and fees, VAT and discounts are shared in
    proportion to those items. Shares add up exactly to the order total and are all positive."""
    if not items_by_member or any(v <= 0 for v in items_by_member.values()):
        raise ValidationFailed("Everyone sharing the bill needs at least one item")
    if total_kobo <= 0:
        raise ValidationFailed("Order total must be positive")
    shares = allocate(items_by_member, total_kobo)
    if any(v <= 0 for v in shares.values()):
        raise ValidationFailed("The bill is too small to split")
    return shares
