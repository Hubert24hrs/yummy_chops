"""Domain models shared by services, repositories and the HTTP layer.

Conventions: money fields are integer kobo and end in `_kobo`; datetimes are timezone-aware UTC.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self, get_args

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from .geo import GeoPoint
from .hours import OpeningHours
from .notices import Way
from .order_state import ActorType, OrderStatus


def utcnow() -> datetime:
    return datetime.now(UTC)


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


def no_markup(value: str | None) -> str | None:
    """Refuse the characters < and >, so a name or an address can never carry markup onto a page or a map."""
    if value is not None and ("<" in value or ">" in value):
        raise ValueError("Please remove the characters < and >")
    return value


#: What people type for a shop's or branch's name and address. Use these on request models only: stored documents
#: are read with the plain models below, so a document saved before this rule still loads.
PlainText = Annotated[str, AfterValidator(no_markup)]
OptionalPlainText = Annotated[str | None, AfterValidator(no_markup)]


# ----------------------------------------------------------------------------------------------
# Catalog
# ----------------------------------------------------------------------------------------------


class RestaurantStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"


class Vertical(StrEnum):
    """Yummy Chops services. Food, pharmacy items, beauty & skin care products, groceries and market foodstuff
    are sold by merchants; parcels are courier jobs."""

    FOOD = "food"
    BEAUTY = "beauty"
    GROCERY = "grocery"  # supermarkets and convenience stores
    PHARMACY = "pharmacy"  # over-the-counter medicines, health and personal care (no prescription medicines)
    MARKET = "market"  # foodstuff from an open market, bought by a shopper
    PARCEL = "parcel"
    WAYBILL = "waybill"  # interstate: rider/hub first mile, partner line haul, rider/hub last mile


MERCHANT_VERTICALS = (
    Vertical.FOOD,
    Vertical.BEAUTY,
    Vertical.GROCERY,
    Vertical.PHARMACY,
    Vertical.MARKET,
)
#: Shops that sell products by the aisle (ADR-0018): their pages show aisles, sizes and stock, not a menu.
RETAIL_VERTICALS = (Vertical.GROCERY, Vertical.PHARMACY, Vertical.MARKET)


class Restaurant(Model):
    """A merchant: a restaurant (food), a beauty shop, a supermarket (grocery), a pharmacy, or a market
    shopper (market). The name is historical: every merchant is stored as a `Restaurant`."""

    id: str
    vertical: Vertical = Vertical.FOOD
    city: str = Field(default="lagos", pattern=r"^[a-z][a-z-]{1,30}$")
    name: str = Field(min_length=2, max_length=80)
    slug: str = Field(pattern=r"^[a-z0-9-]{2,80}$")
    description: str = Field(default="", max_length=500)
    cuisines: list[str] = Field(default_factory=list, max_length=10)
    tags: list[str] = Field(default_factory=list, max_length=20)
    image_url: str | None = None
    cover_url: str | None = None
    location: GeoPoint
    geohash: str = ""
    address: str = Field(max_length=200)
    area: str = ""
    zone_id: str = "lagos"
    rating: float = Field(default=0.0, ge=0, le=5)
    rating_count: int = Field(default=0, ge=0)
    rating_sum: int | None = None  # all stars together: the average alone loses them to rounding
    price_level: int = Field(default=2, ge=1, le=4)
    avg_prep_minutes: int = Field(default=20, ge=1, le=180)  # what the shop says it needs
    # What it needed lately, from taking an order until it was ready (every night, services/shop_records.py). None: too few
    # orders to say.
    measured_prep_minutes: int | None = Field(default=None, ge=1, le=180)
    opening_hours: OpeningHours = Field(default_factory=OpeningHours)
    is_accepting_orders: bool = True
    paused_until: datetime | None = None  # a pause that ends by itself
    status: RestaurantStatus = RestaurantStatus.ACTIVE
    commission_bps: int | None = Field(default=None, ge=0, le=5000)
    delivery_radius_km: float = Field(default=8.0, gt=0, le=40)
    min_order_kobo: int = Field(default=0, ge=0)
    supports_delivery: bool = True
    supports_pickup: bool = True
    is_featured: bool = False
    phone: str | None = None
    owner_uid: str | None = None
    created_at: datetime | None = None
    # Businesses with branches (docs/adr/0028-business-branches-and-split-payments.md): every branch is a merchant of
    # its own (address, hours, orders) under one business; branches share the main branch's menu.
    business_id: str | None = None
    menu_restaurant_id: str | None = None  # where this branch's menu lives (None: its own)
    branch_name: str | None = Field(default=None, max_length=60)
    manager_phone: str | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _pause_ends(self) -> Restaurant:
        """A pause that is over is over wherever the shop is read; nobody has to switch it on again."""
        if self.paused_until is not None and (self.is_accepting_orders or self.paused_until <= utcnow()):
            self.is_accepting_orders, self.paused_until = True, None
        return self

    @property
    def expected_prep_minutes(self) -> int:
        """What customers are told before they order. A shop that is slower than it says is counted on as it is; one that is
        faster (or presses Ready at once) has its own word for it."""
        return max(self.avg_prep_minutes, self.measured_prep_minutes or 0)

    @property
    def menu_id(self) -> str:
        """The merchant whose menu (items, shelves, options) this one sells."""
        return self.menu_restaurant_id or self.id


class ShopRecord(Model):
    """How a shop did lately (domain/reliability.py), for our team only: kept apart from the shop, which others read."""

    id: str  # the shop's
    score: int | None = None  # 0 to 100; none with too few orders
    orders: int = 0
    acceptance_rate: float | None = None
    late_rate: float | None = None
    correct_rate: float | None = None
    complaints: int | None = None  # None: worked out before this was counted
    at: datetime


class RiderRecord(Model):
    """How a rider did lately (domain/rider_record.py), worked out every night for the team's list."""

    id: str  # the rider's
    days: int = 30
    offers: int = 0
    accepted: int = 0
    declined: int = 0
    missed: int = 0
    handed_back: int = 0
    taken_away: int = 0
    delivered: int = 0
    acceptance_rate: float | None = None
    on_time_rate: float | None = None
    to_shop_minutes: float | None = None
    wait_at_shop_minutes: float | None = None
    complaints: int = 0
    at: datetime


class Business(Model):
    """A business on Yummy Chops: one owner, one or more branches (each a `Restaurant`), one menu, one bank account.

    `id` is the business's unique ID (e.g. YCB-7K3Q9P): shown to the owner, tagged on every item it lists and used
    for its split card payments."""

    id: str
    name: str = Field(min_length=2, max_length=80)
    owner_uid: str
    vertical: Vertical = Vertical.FOOD
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=120)
    main_restaurant_id: str
    # Split card payments (Paystack subaccount): the business's share goes straight to its bank account.
    paystack_subaccount_code: str | None = None
    settlement_bank_code: str | None = None
    settlement_bank_name: str | None = None
    settlement_account_name: str | None = None
    settlement_account_last4: str | None = None  # never the full account number
    settlement_changed_at: datetime | None = (
        None  # shown next to it: a change the owner did not make stands out
    )
    created_at: datetime


class MenuCategory(Model):
    id: str
    name: str = Field(min_length=1, max_length=60)
    position: int = 0


class ItemKind(StrEnum):
    MAIN = "main"
    COMBO = "combo"
    SIDE = "side"
    SNACK = "snack"
    DRINK = "drink"
    DESSERT = "dessert"
    EXTRA = "extra"
    PRODUCT = "product"  # non-food merchandise (beauty & skin care)


class SoldOut(Model):
    """Something a shop can have no more of: until it says otherwise, or only for today."""

    is_available: bool = True
    sold_out_until: datetime | None = None  # it comes back by itself then

    @model_validator(mode="after")
    def _is_back(self) -> Self:
        if self.sold_out_until is not None and (self.is_available or self.sold_out_until <= utcnow()):
            self.is_available, self.sold_out_until = True, None
        return self


class OptionChoice(SoldOut):
    id: str
    name: str = Field(min_length=1, max_length=60)
    price_delta_kobo: int = Field(default=0, ge=0)


class OptionGroup(Model):
    id: str
    restaurant_id: str
    name: str = Field(min_length=1, max_length=60)
    min_select: int = Field(default=0, ge=0, le=20)
    max_select: int = Field(default=1, ge=1, le=20)
    choices: list[OptionChoice] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _bounds(self) -> OptionGroup:
        if self.min_select > self.max_select:
            raise ValueError("min_select cannot exceed max_select")
        return self


class MenuItem(SoldOut):
    id: str
    restaurant_id: str
    business_id: str | None = None  # the business's unique ID, tagged on everything it lists
    category_id: str
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=400)
    price_kobo: int = Field(gt=0, le=100_000_000)
    image_url: str | None = None
    kind: ItemKind = ItemKind.MAIN
    tags: list[str] = Field(default_factory=list, max_length=15)
    dietary: list[str] = Field(default_factory=list, max_length=10)
    allergens: list[str] = Field(default_factory=list, max_length=15)
    serves: int = Field(default=1, ge=1, le=20)
    spice_level: int = Field(default=0, ge=0, le=3)
    is_active: bool = True
    popularity: int = Field(default=0, ge=0)
    option_group_ids: list[str] = Field(default_factory=list, max_length=10)
    prep_minutes: int | None = Field(default=None, ge=1, le=180)
    unit_label: str | None = Field(default=None, max_length=30)  # e.g. "250 ml", "50cl", "half paint"
    brand: str | None = Field(default=None, max_length=40)
    emoji: str | None = Field(default=None, max_length=8)  # picture placeholder until the shop adds a photo
    # Pharmacies sell over-the-counter products only: a prescription-only item is hidden from customers and
    # can never be ordered (ADR-0018).
    requires_prescription: bool = False
    search_keywords: list[str] = Field(default_factory=list)
    position: int = 0
    stock_left: int | None = Field(default=None, ge=0, le=100_000)  # None: the shop does not count them

    @model_validator(mode="after")
    def _none_left(self) -> Self:
        if self.stock_left == 0:
            self.is_available = False
        return self


# ----------------------------------------------------------------------------------------------
# Cart, quotes and orders
# ----------------------------------------------------------------------------------------------


class Fulfillment(StrEnum):
    DELIVERY = "delivery"
    PICKUP = "pickup"


class OptionSelection(Model):
    group_id: str
    choice_ids: list[str] = Field(default_factory=list, max_length=20)


class CartLine(Model):
    item_id: str
    quantity: int = Field(ge=1, le=50)
    selections: list[OptionSelection] = Field(default_factory=list, max_length=10)
    notes: str | None = Field(default=None, max_length=200)


class DeliveryAddress(Model):
    label: str | None = Field(default=None, max_length=40)
    line1: str = Field(min_length=3, max_length=200)
    area: str | None = Field(default=None, max_length=80)
    city: str = Field(default="Lagos", max_length=60)
    state: str = Field(default="Lagos", max_length=60)
    location: GeoPoint
    # What a rider looks for when the pin is reached. All optional: older apps put everything into the instructions.
    estate: str | None = Field(default=None, max_length=80)  # estate, close or compound
    building: str | None = Field(default=None, max_length=80)  # house or block, floor, flat or office
    gate: str | None = Field(default=None, max_length=120)  # gate code, or what to tell the gate
    instructions: str | None = Field(default=None, max_length=300)
    contact_phone: str | None = Field(default=None, max_length=20)
    # Google place ID when the address came from search (IDs may be stored indefinitely; the pin is the user's).
    place_id: str | None = Field(default=None, max_length=300)


#: What to do when the shop runs out of something after it took the order (ADR-0046).
IfUnavailable = Literal["ask", "remove", "cancel"]


class QuoteRequest(Model):
    restaurant_id: str
    lines: list[CartLine] = Field(min_length=1, max_length=50)
    fulfillment: Fulfillment = Fulfillment.DELIVERY
    delivery_address: DeliveryAddress | None = None
    scheduled_for: datetime | None = None
    voucher_code: str | None = Field(default=None, max_length=40)
    if_unavailable: IfUnavailable | None = None  # None: what this customer chose the last time

    @model_validator(mode="after")
    def _address_required(self) -> QuoteRequest:
        if self.fulfillment == Fulfillment.DELIVERY and self.delivery_address is None:
            raise ValueError("delivery_address is required for delivery orders")
        return self


class ParcelSize(StrEnum):
    SMALL = "small"  # fits in a bike box: documents, phones, a pair of shoes (up to 5 kg)
    MEDIUM = "medium"  # a shoebox to a small carton (up to 10 kg)
    LARGE = "large"  # bulky but bike-portable (up to 20 kg)


ParcelCategory = Literal["documents", "clothing", "electronics", "food", "cosmetics", "household", "other"]


class ParcelStop(Model):
    """Where a package is collected or dropped, and who to meet there."""

    name: str = Field(min_length=2, max_length=80)
    phone: str = Field(pattern=r"^\+?[0-9 ]{7,20}$")
    line1: str = Field(min_length=3, max_length=200)
    area: str | None = Field(default=None, max_length=80)
    city: str = Field(default="Lagos", max_length=60)
    location: GeoPoint
    instructions: str | None = Field(default=None, max_length=300)


class ParcelQuoteRequest(Model):
    pickup: ParcelStop
    dropoff: ParcelStop
    size: ParcelSize = ParcelSize.SMALL
    category: ParcelCategory = "other"
    description: str = Field(default="", max_length=200)
    declared_value_kobo: int | None = Field(default=None, ge=0, le=50_000_000)  # max ₦500,000
    scheduled_for: datetime | None = None  # pickup time; None = as soon as possible
    cod_amount_kobo: int | None = None  # refused: apps from before ADR-0038 may still ask for it


class ParcelDetails(Model):
    pickup: ParcelStop
    dropoff: ParcelStop
    size: ParcelSize
    category: ParcelCategory
    description: str = ""
    declared_value_kobo: int | None = None
    city: str = "lagos"


# ----------------------------------------------------------------------------------------------
# Interstate waybill
# ----------------------------------------------------------------------------------------------

WaybillFirstMile = Literal[
    "pickup", "dropoff"
]  # rider collects from the sender, or the sender drops at a hub
WaybillLastMile = Literal["door", "collect"]  # rider delivers to the door, or the recipient collects at a hub
WaybillLegKind = Literal["first_mile", "last_mile"]


class WaybillStage(StrEnum):
    AWAITING_DROPOFF = "awaiting_dropoff"
    PICKUP_SCHEDULED = "pickup_scheduled"
    PICKED_UP = "picked_up"
    AT_ORIGIN_HUB = "at_origin_hub"
    DEPARTED = "departed"
    AT_DESTINATION_HUB = "at_destination_hub"
    OUT_FOR_DELIVERY = "out_for_delivery"
    READY_FOR_COLLECTION = "ready_for_collection"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class WaybillParty(Model):
    """Sender or recipient. The address is required only where a rider goes (home pickup, door delivery)."""

    name: str = Field(min_length=2, max_length=80)
    phone: str = Field(pattern=r"^\+?[0-9 ]{7,20}$")
    line1: str | None = Field(default=None, min_length=3, max_length=200)
    area: str | None = Field(default=None, max_length=80)
    location: GeoPoint | None = None
    instructions: str | None = Field(default=None, max_length=300)


class WaybillQuoteRequest(Model):
    origin_city: str = Field(pattern=r"^[a-z][a-z-]{1,30}$")
    destination_city: str = Field(pattern=r"^[a-z][a-z-]{1,30}$")
    first_mile: WaybillFirstMile = "pickup"
    last_mile: WaybillLastMile = "door"
    origin_hub_id: str | None = Field(default=None, max_length=40)  # drop-off hub (nearest hub when omitted)
    destination_hub_id: str | None = Field(
        default=None, max_length=40
    )  # collection hub (nearest when omitted)
    sender: WaybillParty
    recipient: WaybillParty
    size: ParcelSize = ParcelSize.SMALL
    weight_kg: float = Field(gt=0, le=50)
    category: ParcelCategory = "other"
    description: str = Field(default="", max_length=200)
    declared_value_kobo: int | None = Field(default=None, ge=0, le=50_000_000)
    cod_amount_kobo: int | None = None  # refused: apps from before ADR-0038 may still ask for it


class WaybillMilestone(Model):
    stage: WaybillStage
    at: datetime
    hub_id: str | None = None
    note: str | None = None


class WaybillDetails(Model):
    tracking_code: str | None = None  # set when the order is created; also the public tracking number
    lane_id: str
    carrier_id: str
    carrier_name: str
    origin_city: str
    destination_city: str
    origin_city_name: str = ""
    destination_city_name: str = ""
    origin_hub_id: str
    destination_hub_id: str
    origin_hub_name: str = ""
    origin_hub_address: str = ""  # where the sender brings it (first_mile = dropoff)
    origin_hub_hours: str = ""
    destination_hub_name: str = ""
    destination_hub_address: str = ""  # where the recipient collects (last_mile = collect)
    destination_hub_hours: str = ""
    first_mile: WaybillFirstMile
    last_mile: WaybillLastMile
    sender: WaybillParty
    recipient: WaybillParty
    size: ParcelSize
    weight_kg: float
    category: ParcelCategory = "other"
    description: str = ""
    declared_value_kobo: int | None = None
    eta_from: date
    eta_to: date
    stage: WaybillStage | None = None  # set once paid
    milestones: list[WaybillMilestone] = Field(default_factory=list)
    first_mile_order_id: str | None = None
    last_mile_order_id: str | None = None
    pickup_taken: bool = False  # a rider took the job of collecting it from the sender
    trip_reference: str | None = None  # carrier trip / manifest reference recorded at departure


class PricedLine(Model):
    item_id: str
    name: str
    kind: ItemKind = ItemKind.MAIN
    quantity: int
    unit_price_kobo: int
    options_unit_price_kobo: int = 0
    line_total_kobo: int
    selections: list[OptionSelection] = Field(default_factory=list)
    selection_labels: list[str] = Field(default_factory=list)
    notes: str | None = None
    member_uid: str | None = None  # whose it is, in a group order


class PriceBreakdown(Model):
    subtotal_kobo: int
    delivery_fee_kobo: int = 0
    service_fee_kobo: int = 0
    small_order_fee_kobo: int = 0
    vat_kobo: int = 0
    discount_kobo: int = 0
    delivery_discount_kobo: int = (
        0  # how much of the discount was on the delivery fee, the rest is on the food
    )
    linehaul_fee_kobo: int = 0  # waybill: carrying the package between cities
    pickup_fee_kobo: int = 0  # waybill: rider collects from the sender's address
    plus_savings_kobo: int = 0  # Yummy Chops Plus: fees and VAT the member did not pay (informational)
    total_kobo: int
    discount_funded_by: Literal["platform", "restaurant"] | None = None
    voucher_code: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _what_the_discount_was_for(cls, data: Any) -> Any:
        """Orders from before the upgrade don't say it, but their VAT does: it is taken on the fees, less a discount on the
        delivery. (Two sums to choose from, so the rate only has to be about right.)"""
        if not isinstance(data, dict) or not data.get("discount_kobo") or "delivery_discount_kobo" in data:
            return data
        fees = sum(
            data.get(k) or 0 for k in ("delivery_fee_kobo", "service_fee_kobo", "small_order_fee_kobo")
        )
        discount, vat = data["discount_kobo"], data.get("vat_kobo") or 0
        for_delivery = discount <= (data.get("delivery_fee_kobo") or 0) and (
            abs(vat - (fees - discount) * 0.075) < abs(vat - fees * 0.075)
        )
        return {**data, "delivery_discount_kobo": discount if for_delivery else 0}


class SettlementTerms(Model):
    """Internal money split, frozen at quote time. Never shown to customers."""

    commission_bps: int
    commission_kobo: int
    rider_pay_kobo: int = 0
    restaurant_funded_discount_kobo: int = 0
    platform_funded_discount_kobo: int = 0
    restaurant_earning_kobo: int
    carrier_cost_kobo: int = 0  # waybill: owed to the line-haul carrier when the shipment completes


class Quote(Model):
    id: str
    customer_id: str
    vertical: Vertical = Vertical.FOOD
    restaurant_id: str
    restaurant_name: str
    lines: list[PricedLine]
    breakdown: PriceBreakdown
    settlement: SettlementTerms
    fulfillment: Fulfillment
    delivery_address: DeliveryAddress | None = None
    distance_km: float | None = None  # straight line, kitchen to door (delivery radius checks)
    road_distance_km: float | None = None  # what the delivery fee was priced on
    route_source: Literal["google", "estimate"] | None = None  # measured by Google Routes, or estimated
    eta_minutes: int
    travel_minutes: int | None = None  # the ride alone, for deliveries
    estimated_delivery_at: datetime
    scheduled_for: datetime | None = None
    pricing_version: int
    menu_fingerprint: str
    created_at: datetime
    expires_at: datetime
    order_id: str | None = None  # set once an order has been created from the quote
    # Lines with something the customer told us they are allergic to: [{"item": name, "allergies": [their words]}].
    allergy_warnings: list[dict[str, Any]] = Field(default_factory=list)
    if_unavailable: IfUnavailable = "ask"


class ParcelQuote(Model):
    id: str
    customer_id: str
    details: ParcelDetails
    breakdown: PriceBreakdown
    settlement: SettlementTerms
    distance_km: float
    road_distance_km: float | None = None
    route_source: Literal["google", "estimate"] | None = None
    eta_minutes: int
    travel_minutes: int | None = None
    estimated_delivery_at: datetime
    scheduled_for: datetime | None = None
    pricing_version: int
    created_at: datetime
    expires_at: datetime
    order_id: str | None = None


class WaybillQuote(Model):
    id: str
    customer_id: str
    details: WaybillDetails
    breakdown: PriceBreakdown
    settlement: SettlementTerms
    pickup_km: float | None = None  # sender → origin hub (home pickup)
    delivery_km: float | None = None  # destination hub → recipient (door delivery)
    network_version: int
    created_at: datetime
    expires_at: datetime
    order_id: str | None = None


class PaymentSummary(Model):
    provider: str | None = None
    reference: str | None = None
    status: Literal["unpaid", "pending", "paid", "failed", "refunded", "partially_refunded"] = "unpaid"
    paid_at: datetime | None = None
    # A split card payment: the business's share, sent straight to its bank account by the provider.
    split_to_business_kobo: int = 0


class ProofPhoto(Model):
    """What the rider handed over at the door (services/proofs.py)."""

    path: str
    at: datetime


class NotCounted(Model):
    """Our team looked into it: what happened to this order was not the shop's doing."""

    reason: str = Field(max_length=500)
    by: str
    by_name: str | None = None
    at: datetime


class OrderChange(Model):
    """Something the shop ran out of after it took the order, and what became of it (domain/changes.py)."""

    id: str
    line: int  # its place in the order; it only counts until this is decided
    item_id: str
    name: str
    options: list[str] = Field(default_factory=list)
    quantity: int
    member_uid: str | None = None  # whose it was, in a group order
    replacement: PricedLine | None = None  # what the shop offers instead, at the price the customer would pay
    allergies: list[str] = Field(
        default_factory=list
    )  # the customer's own words, for what the offer may contain
    note: str | None = None  # what the shop says about it
    # The report took it off the menu as well, where the shop counted this many (None: it does not count them).
    taken_off: bool = False
    had_left: int | None = None
    # withdrawn: the shop had it after all, or the order ended before anybody answered
    state: Literal["waiting", "accepted", "removed", "order_cancelled", "withdrawn"] = "waiting"
    asked_at: datetime
    asked_by: str
    answer_by: datetime | None = None
    answered_at: datetime | None = None
    # rule: what the customer chose at checkout; nobody: the time to answer was over
    answered_by: Literal["customer", "nobody", "rule", "shop"] | None = None
    refund_kobo: int = 0  # what the customer gets back for it, with its part of the fees
    refund_parts: dict[str, int] = Field(default_factory=dict)
    refund_id: str | None = None


class Order(Model):
    id: str
    short_code: str
    vertical: Vertical = Vertical.FOOD
    customer_id: str
    customer_name: str | None = None
    customer_phone: str | None = None
    restaurant_id: str
    restaurant_name: str
    restaurant_location: GeoPoint
    restaurant_address: str = ""
    status: OrderStatus
    fulfillment: Fulfillment
    lines: list[PricedLine]
    breakdown: PriceBreakdown
    settlement: SettlementTerms
    delivery_address: DeliveryAddress | None = None
    distance_km: float | None = None
    scheduled_for: datetime | None = None  # when the customer wants it (packages: when to collect it)
    release_at: datetime | None = (
        None  # scheduled shop orders: when the shop gets it, to have it there in time
    )
    quote_id: str
    payment: PaymentSummary = Field(default_factory=PaymentSummary)
    rider_id: str | None = None
    rider_name: str | None = None
    rider_phone: str | None = None  # as it was when they took the order; shown while they are on it
    call_number: str | None = None  # what customer and rider call instead of each other's own number
    rider_vehicle: str | None = None
    rider_assigned_at: datetime | None = None
    assignment_id: str | None = None
    rider_changes: int = 0  # riders who had it and did not bring it
    dispatch_attempts: int = 0
    dispatch_due_at: datetime | None = None  # when the next step of the search for a rider is due
    search_since: datetime | None = None  # looked for a rider since then (when there is one: for this one)
    submitted_at: datetime | None = None  # when the shop got it
    accept_by: datetime | None = None  # without an answer by then it is refunded
    prep_minutes: int | None = None
    prep_promised_minutes: int | None = None  # the first time the shop gave, before it asked for more
    travel_minutes: int | None = None  # the ride, as quoted
    checked_lines: list[int] = Field(default_factory=list)  # the items the shop ticked off before "Ready"
    stock_taken: dict[str, int] | None = (
        None  # what it took of the things the shop counts (services/stock.py)
    )
    if_unavailable: IfUnavailable = "ask"
    changes: list[OrderChange] = Field(
        default_factory=list
    )  # what was sold out after the shop took it (ADR-0046)
    change_due_at: datetime | None = (
        None  # when one of them needs its next step: time is up, or its refund has to be made
    )
    # When it should arrive (ADR-0040): as we know it now, as it was first promised, and as the customer was last told.
    estimated_delivery_at: datetime | None = None
    promised_delivery_at: datetime | None = None
    told_delivery_at: datetime | None = None
    accepted_at: datetime | None = None
    ready_at: datetime | None = None
    arrived_at_shop_at: datetime | None = None  # the rider, at the shop (or the sender)
    picked_up_at: datetime | None = None
    near_told_at: datetime | None = None  # the customer heard that the rider is almost there
    arrived_at_door_at: datetime | None = None
    delivered_at: datetime | None = None
    proof_photo: ProofPhoto | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancelled_by: Literal["customer", "restaurant", "rider", "system", "staff"] | None = None
    cancellation_reason: str | None = None
    cancel_until: datetime | None = (
        None  # the customer may still call it off for free after the shop accepted
    )
    wait_told_at: datetime | None = None  # the customer heard that no rider has been found yet
    cancel_offered_at: datetime | None = (
        None  # no rider for long: the customer may cancel and gets everything back
    )
    dispute_until: datetime | None = None  # until then the customer may say that it never arrived
    refund_total_kobo: int = 0
    settled_at: datetime | None = None
    not_counted: NotCounted | None = None  # left out of the shop's figures
    reviewed: bool = False
    channel: Literal["app", "web", "ai_agent", "whatsapp", "admin"] = "app"
    parcel: ParcelDetails | None = None  # set for vertical == parcel
    waybill: WaybillDetails | None = None  # set for vertical == waybill
    # Internal rider job that moves a waybill between an address and a hub (no payment of its own).
    leg_of: str | None = None
    group_order_id: str | None = None  # placed by the host of a group order (split bill)
    paid_by_shares: bool = False  # everybody of the group pays their own part, on the group's page
    # Orders of one mixed cart paid together (ADR-0030): one rider collects them all and delivers them in one trip.
    trip_id: str | None = None
    leg_kind: WaybillLegKind | None = None
    recalled_at: datetime | None = None  # its waybill was stopped: the rider brings the package to the hub
    back_at_hub: bool = False  # and the hub took it in, so it did not reach its recipient
    created_at: datetime
    updated_at: datetime
    version: int = 0

    @property
    def is_parcel(self) -> bool:
        return self.vertical == Vertical.PARCEL

    @property
    def is_waybill(self) -> bool:
        return self.vertical == Vertical.WAYBILL

    @property
    def is_leg(self) -> bool:
        return self.leg_of is not None


class OrderEvent(Model):
    id: str
    order_id: str
    from_status: OrderStatus | None
    to_status: OrderStatus
    actor_type: ActorType
    actor_id: str
    reason: str | None = None
    at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def note(
        cls, order: Order, what: str, *, actor_type: ActorType, actor_id: str, at: datetime, **facts: Any
    ) -> OrderEvent:
        """Something that happened without a new status: the rider arrived, the shop needs longer."""
        return cls(
            id=uuid.uuid4().hex,
            order_id=order.id,
            from_status=order.status,
            to_status=order.status,
            actor_type=actor_type,
            actor_id=actor_id,
            at=at,
            metadata={"note": what, **facts},
        )


# ----------------------------------------------------------------------------------------------
# Riders & dispatch
# ----------------------------------------------------------------------------------------------


class VehicleType(StrEnum):
    BICYCLE = "bicycle"
    MOTORCYCLE = "motorcycle"
    CAR = "car"


class RiderStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"


class RiderProfile(Model):
    uid: str
    name: str
    phone: str | None = None
    vehicle: VehicleType = VehicleType.MOTORCYCLE
    plate_number: str | None = None
    status: RiderStatus = RiderStatus.PENDING
    is_online: bool = False
    rating: float = Field(default=5.0, ge=0, le=5)
    rating_count: int = 0
    rating_sum: int | None = None
    acceptance_rate: float = Field(default=1.0, ge=0, le=1)
    offers_received: int = 0
    offers_accepted: int = 0
    active_order_ids: list[str] = Field(default_factory=list)
    completed_deliveries: int = 0
    zone_id: str = "lagos"
    last_location: GeoPoint | None = None
    last_location_at: datetime | None = None
    geohash: str | None = None
    heard_since: datetime | None = (
        None  # their phone has said where it is, without a longer silence, since then
    )
    missed_offer_at: datetime | None = None  # an offer ran out without an answer (services/dispatch.py)
    created_at: datetime | None = None
    # Set when the team has checked the rider's ID card: the Verified badge.
    verified_at: datetime | None = None
    suspended_from: RiderStatus | None = None  # what they were when our team suspended them


# ---- rider KYC: one valid ID card (docs/adr/0039-riders-one-id-card.md) ------------------------------------------
IdType = Literal["national_id", "drivers_licence", "voters_card", "passport"]
ID_TYPES: dict[IdType, str] = {
    "national_id": "National ID card or NIN slip",
    "drivers_licence": "Driver's licence",
    "voters_card": "Voter's card",
    "passport": "International passport",
}
ID_CARD = "id_card"  # its photo's name among a rider's documents
# What riders sent with the longer form before (ADR-0027). The team can still open these.
EARLIER_DOCUMENTS: dict[str, str] = {
    "plate_number": "Plate number",
    "hackney_permit": "Hackney permit",
    "riders_card": "Rider's card or licence",
    "bike": "Photo of the bike",
    "guarantor_1_form": "Guarantor 1: signed form",
    "guarantor_2_form": "Guarantor 2: signed form",
    "face": "Face verification (selfie)",
}


class KycDocument(Model):
    path: str  # in the file store, under applications/{uid}/kyc/
    content_type: str
    size: int
    uploaded_at: datetime


class RiderBank(Model):
    """Where a rider's withdrawals are paid to. Kept apart from the rider's profile, which more of the team can see:
    the account number is shown in full only to finance, on the withdrawals to pay."""

    uid: str
    bank_code: str
    bank_name: str
    account_number: str
    account_name: str  # as the bank has it
    updated_at: datetime


class RiderKyc(Model):
    uid: str
    # draft → submitted → verified, or → needs_changes → (rider fixes) → submitted → ...
    status: Literal["draft", "submitted", "needs_changes", "verified", "rejected"] = "draft"
    # From the sign-up form.
    full_name: str = ""
    whatsapp_phone: str = ""
    email: str = ""
    residential_address: str = ""
    # From the rider app.
    id_type: IdType | None = None
    documents: dict[str, KycDocument] = Field(default_factory=dict)  # ID_CARD, and any of EARLIER_DOCUMENTS
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    review_note: str | None = None
    updated_at: datetime | None = None


class AssignmentStatus(StrEnum):
    OFFERED = "offered"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class DeliveryAssignment(Model):
    id: str
    order_id: str
    rider_id: str
    status: AssignmentStatus
    attempt: int
    score: float
    distance_to_restaurant_km: float | None  # None: nobody knew where the rider was when they got it
    restaurant_name: str
    pickup: GeoPoint
    dropoff_area: str | None = None  # not the door: riders who are only asked have no use for it
    payout_kobo: int
    offered_at: datetime
    expires_at: datetime
    responded_at: datetime | None = None
    accepted_at: datetime | None = None  # the job was theirs from here on (never set: they were only asked)
    decline_reason: str | None = None
    reason_code: str | None = None  # why the rider said no, or gave the job back (domain/rider_reasons.py)
    ended_by: Literal["rider", "staff", "watch", "system"] | None = None  # who took the rider off the order
    job: str = (
        ""  # what it is, in the words of the notice: "Pickup at Jollof Junction", "Package pickup in Ikate"
    )
    by_notice: bool = False  # the rider's app was closed: only a notice on their phone could tell them
    unseen: bool = (
        False  # ran out while the rider's app was closed: they may be asked again as soon as it is back
    )
    trip_id: str | None = None  # the orders of a trip are one job, taken and given back together
    # A mixed cart's trip (ADR-0031): every order the offer covers and the places to collect them from, in order.
    trip_order_ids: list[str] = Field(default_factory=list)
    pickups: list[dict[str, Any]] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------
# Customers, engagement, support
# ----------------------------------------------------------------------------------------------


class NoticeChoices(Model):
    """What somebody wants to hear, and how. News about their orders, money and questions always reaches the app."""

    rewards: bool = True  # points, vouchers, friends, Plus
    email: bool = True
    sms: bool = True
    whatsapp: bool = False  # Meta asks for a clear yes first


class CustomerProfile(Model):
    uid: str
    display_name: str | None = Field(default=None, max_length=80)
    phone: str | None = None
    email: str | None = None
    dietary: list[str] = Field(default_factory=list, max_length=10)
    allergens: list[str] = Field(default_factory=list, max_length=15)
    favourite_cuisines: list[str] = Field(default_factory=list, max_length=15)
    favourite_restaurant_ids: list[str] = Field(default_factory=list, max_length=100)
    personalisation_consent: bool = True
    marketing_consent: bool = False
    if_unavailable: IfUnavailable = "ask"  # what they chose the last time (ADR-0046)
    notices: NoticeChoices = Field(default_factory=NoticeChoices)
    loyalty_points: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class BlockedCustomer(Model):
    """Somebody who can't place orders any more. Kept apart from their profile, which they can read and change."""

    uid: str
    reason: str  # for our team only
    by: str
    by_name: str | None = None
    at: datetime
    marks: list[str] = Field(default_factory=list)  # of their number and e-mail address (services/blocks.py)


class SavedAddress(DeliveryAddress):
    id: str


VOUCHER_CODE_PATTERN = r"^[A-Z0-9_-]{3,40}$"


class Voucher(Model):
    code: str = Field(pattern=VOUCHER_CODE_PATTERN)
    description: str = ""
    kind: Literal["percent", "fixed"]
    value: int = Field(gt=0)  # bps for percent, kobo for fixed
    max_discount_kobo: int | None = Field(default=None, gt=0)
    target: Literal["subtotal", "delivery_fee"] = "subtotal"
    min_subtotal_kobo: int = Field(default=0, ge=0)
    funded_by: Literal["platform", "restaurant"] = "platform"
    restaurant_id: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    usage_limit: int | None = Field(default=None, gt=0)
    per_customer_limit: int = Field(default=1, gt=0)
    used_count: int = 0
    is_active: bool = True
    customer_id: str | None = None  # personal voucher (rewards): only this account can use it
    source: Literal["campaign", "points", "referral", "referrer"] = "campaign"


class Review(Model):
    id: str
    order_id: str
    restaurant_id: str
    customer_id: str
    rider_id: str | None = None
    food_rating: int = Field(ge=1, le=5)
    delivery_rating: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)
    created_at: datetime


TicketCategory = Literal[
    "missing_item",
    "wrong_order",
    "damaged",
    "quality",
    "substitution",  # something was replaced without asking
    "late_delivery",
    "not_received",
    "payment",
    "rider",
    "shop",
    "account",
    "ai_answer",  # something Yummy, the assistant, wrote
    "operations",  # an alert of the order watch, or an incident the team opened (never a customer's own request)
    "other",
]
#: What people ask the team about; the alerts have their own page.
REQUESTS: tuple[str, ...] = tuple(c for c in get_args(TicketCategory) if c != "operations")


#: Who a request is from. The same person can order food, ride and work in a shop.
Requester = Literal["customer", "rider", "shop", "team", "watch"]


class TicketLine(Model):
    """Something of the order that the request is about."""

    line: int = Field(ge=0)  # its place in the order
    name: str
    quantity: int = Field(ge=1)


class TicketMessage(Model):
    """What the person who asked and our team wrote to each other."""

    at: datetime
    sender: Requester
    by_name: str | None = None  # who of our team wrote it; only the team sees that
    text: str = Field(max_length=2000)


class TicketPhoto(Model):
    path: str
    content_type: str
    at: datetime


class ShopResponse(Model):
    """What the shop says about a complaint. Our team reads it, not the customer."""

    at: datetime
    by_name: str | None = None
    text: str = Field(max_length=2000)


def _known_category(value: Any) -> Any:
    return value if value in get_args(TicketCategory) else "other"


#: On a request that is stored. A later version may have more categories: when the server goes back to this one, the list
#: of requests can still be read.
StoredCategory = Annotated[TicketCategory, BeforeValidator(_known_category)]


class SupportTicket(Model):
    """A request to our team (domain/support.py), or an alert of the order watch."""

    id: str
    reference: str | None = None  # what people read out on the phone: "HELP-7K2M9Q"
    opened_by: str
    opened_by_role: Requester = "customer"
    opened_by_name: str | None = None
    order_id: str | None = None
    order_code: str | None = None
    restaurant_name: str | None = None
    payment_reference: str | None = None
    category: StoredCategory
    description: str = Field(max_length=2000)
    missing_item_ids: list[str] = Field(default_factory=list)  # from before `lines`
    lines: list[TicketLine] = Field(default_factory=list)
    photos: list[TicketPhoto] = Field(default_factory=list)
    messages: list[TicketMessage] = Field(default_factory=list)  # after the description
    shop_response: ShopResponse | None = None
    # Since when they wait for our answer; None once we gave it. On tickets from before it was kept: see `waiting_since`
    # in domain/support.py.
    waits_since: datetime | None = None
    first_answer_at: datetime | None = None
    resolved_at: datetime | None = None
    reopened: int = 0
    reopened_at: datetime | None = None
    escalated_at: datetime | None = None
    escalation_reason: str | None = None
    rating: int | None = Field(default=None, ge=1, le=5)
    rating_comment: str | None = Field(default=None, max_length=1000)
    status: Literal["open", "in_progress", "escalated", "resolved", "closed"] = "open"
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    channel: Literal["app", "web", "ai_agent", "whatsapp", "phone"] = "app"
    assigned_to: str | None = None
    resolution: str | None = None
    refund_id: str | None = None
    refund_steps: list[str] = Field(default_factory=list)  # the steps of the order that asked for its money
    # A rider's emergency: where they are and when that was known (None: the phone did not say when).
    emergency: bool = False
    location: GeoPoint | None = None
    located_at: datetime | None = None
    # An alert of the order watch (category "operations", ADR-0040): which rule, what about, and what was done.
    rule: str | None = None
    title: str | None = None
    restaurant_id: str | None = None
    rider_id: str | None = None
    facts: dict[str, Any] = Field(default_factory=dict)
    notes: list[dict[str, Any]] = Field(default_factory=list)  # [{"at", "by", "text"}], staff only
    assigned_name: str | None = None
    created_at: datetime
    updated_at: datetime


class Application(Model):
    id: str
    type: Literal["restaurant", "rider"]
    applicant_uid: str
    status: Literal["submitted", "in_review", "approved", "rejected"] = "submitted"
    data: dict[str, Any] = Field(default_factory=dict)
    document_paths: list[str] = Field(default_factory=list, max_length=20)
    submitted_at: datetime
    deciding_since: datetime | None = None  # somebody of the team pressed Approve or Turn down just now
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_reason: str | None = None
    created_entity_id: str | None = None


class Notification(Model):
    id: str
    recipient_uid: str
    kind: str | None = None  # domain/notices.py Notice; None on notes from before ADR-0037
    title: str
    body: str
    data: dict[str, str] = Field(default_factory=dict)
    tag: str | None = None  # on a phone, a newer notice with the same tag takes this one's place
    created_at: datetime
    push_until: datetime | None = None  # no longer sent to phones after this
    ways: list[Way] | None = None  # how it goes out; None on notes from before ADR-0044: to the app
    queued_at: datetime | None = None  # when it was handed over for sending
    sent: dict[Way, datetime] = Field(default_factory=dict)  # when a provider took it
    read_at: datetime | None = None


class PushDevice(Model):
    """One of our apps on one phone, which may be sent notices. The id is a fingerprint of Google's installation ID,
    so an installation has one record and belongs to one account at a time: whoever signed in there last."""

    id: str
    uid: str
    app: str  # PhoneApp; one that a later version adds must not stop the notices to the others
    platform: str  # android, ios or web
    installation_id: str
    shops: list[str] = Field(default_factory=list)  # the shops' website: where this person works
    created_at: datetime
    seen_at: datetime
