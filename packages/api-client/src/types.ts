// Response and request shapes of gudmeal-api (see openapi.json). All money values are integer kobo.

export type Kobo = number;

export type OrderStatus =
  | "draft" | "pending_payment" | "paid" | "submitted_to_restaurant" | "restaurant_accepted" | "preparing"
  | "ready_for_pickup" | "rider_assigned" | "picked_up" | "in_transit" | "delivered" | "completed"
  | "cancelled" | "refund_pending" | "partially_refunded" | "refunded" | "disputed";

export type Fulfillment = "delivery" | "pickup";
export type ItemKind = "main" | "combo" | "side" | "snack" | "drink" | "dessert" | "extra" | "product";
/** Yummy Chops services: food, pharmacy, beauty, grocery and market are sold by merchants; parcels are courier jobs. */
/** A service that shops sell through: restaurants (Order Food), pharmacies, beauty & skin care shops, supermarkets
 * (Shop & Groceries) and market shoppers (Buy Foodstuff). */
export type MerchantVertical = "food" | "beauty" | "grocery" | "pharmacy" | "market";
export type Vertical = MerchantVertical | "parcel" | "waybill";

export interface GeoPoint { lat: number; lng: number }

export interface OpeningHours {
  timezone: string;
  weekly: Record<string, { open: string; close: string }[]>;
  closed_dates: string[];
}

/** `min_subtotal_kobo`: what the order has to come to, before delivery and fees. An older server does not say it. */
export interface PromoBadge { code: string; label: string; min_subtotal_kobo?: Kobo }

export interface RestaurantCard {
  id: string; vertical: MerchantVertical; city: string; promotions: PromoBadge[]; name: string; slug: string; description: string; cuisines: string[]; tags: string[];
  image_url: string | null; cover_url: string | null; area: string; rating: number; rating_count: number;
  price_level: number; is_open: boolean; is_accepting_orders: boolean; is_featured: boolean;
  /** Open by its hours, but not taking orders: until then, when the shop said how long. */
  paused_until?: string | null;
  next_opening_at: string | null; distance_km: number | null; eta_minutes: number | null;
  delivery_fee_kobo: Kobo | null; min_order_kobo: Kobo; supports_delivery: boolean; supports_pickup: boolean;
  delivers_to_location: boolean | null;
  /** The shop's public pin (for maps). */
  location?: GeoPoint | null;
  /** A short label for the kind of shop, e.g. "Shopper" for market shopping. */
  badge?: string | null;
}

/** One hero dish on the Discover carousel (GET /v1/discover/dishes). Prices and fees come from the API as set. */
export interface DiscoverDish {
  item_id: string; restaurant_id: string; restaurant_name: string; area: string; city: string; name: string;
  description: string; price_kobo: Kobo; image_url: string | null;
  /** Illustrated-plate family: rice, soup_swallow, broth, skewers, grill, pizza, wrap, bites, bowl or plate. */
  art: string; kind: string; tags: string[]; dietary: string[]; allergens: string[]; spice_level: number; serves: number;
  prep_minutes: number | null;
  /** How many times the dish has been ordered. */
  likes: number;
  /** The kitchen's rating out of 5. */
  rating: number; rating_count: number;
  /** Short line above the title, e.g. "#1 Most loved dish" or "New kitchen · Lekki". */
  eyebrow: string; has_options: boolean; is_available: boolean; is_open: boolean; is_accepting_orders: boolean;
  is_new_kitchen: boolean; distance_km?: number | null; eta_minutes?: number | null; delivery_fee_kobo?: Kobo | null;
  delivers_to_location?: boolean | null;
}
export type DiscoverSectionId = "most_loved" | "new_kitchens" | "top_rated" | "for_you";
export interface DiscoverSection { id: DiscoverSectionId; title: string; subtitle: string; dishes: DiscoverDish[] }
export interface DiscoverFeed { city: string | null; generated_at: string; sections: DiscoverSection[] }

export interface OptionChoice {
  id: string; name: string; price_delta_kobo: Kobo; is_available: boolean;
  /** Sold out for today only: it comes back by itself then. */
  sold_out_until?: string | null;
}
export interface OptionGroup {
  id: string; restaurant_id: string; name: string; min_select: number; max_select: number; choices: OptionChoice[];
}
export interface MenuCategory { id: string; name: string; position: number }
export interface MenuItem {
  id: string; restaurant_id: string; category_id: string; name: string; description: string; price_kobo: Kobo;
  image_url: string | null; kind: ItemKind; tags: string[]; dietary: string[]; allergens: string[]; serves: number;
  spice_level: number; is_available: boolean; is_active: boolean; popularity: number; option_group_ids: string[];
  prep_minutes: number | null; position: number;
  /** Sold out for today only: it comes back by itself then. */
  sold_out_until?: string | null;
  /** How many are left, when the shop counts them. Customers get it only from 10 down: "Only 3 left". */
  stock_left?: number | null;
  /** Size or measure: "75 cl x 12", "derica", "12 tablets". */
  unit_label?: string | null;
  brand?: string | null;
  /** A picture until the shop uploads a photo. */
  emoji?: string | null;
  /** Prescription-only: customers never see these and cannot order them online. */
  requires_prescription?: boolean;
}
export interface MenuSection { category: MenuCategory; items: MenuItem[] }
export interface RestaurantDetail {
  restaurant: RestaurantCard; address: string; location: GeoPoint; opening_hours: OpeningHours;
  avg_prep_minutes: number; sections: MenuSection[]; option_groups: Record<string, OptionGroup>;
  /** Whether friends can order together here. */
  group_orders?: boolean;
}

export interface Restaurant {
  id: string; vertical?: MerchantVertical; name: string; slug: string; description: string; cuisines: string[]; area: string; address: string;
  location: GeoPoint; rating: number; rating_count: number; avg_prep_minutes: number; opening_hours: OpeningHours;
  is_accepting_orders: boolean; status: "pending" | "active" | "suspended"; min_order_kobo: Kobo;
  supports_delivery: boolean; supports_pickup: boolean; image_url: string | null; cover_url: string | null;
  owner_uid: string | null; commission_bps: number | null; phone: string | null; price_level?: number;
  /** A pause ends by itself then. */
  paused_until?: string | null;
  /** For the shop's own people: whether it is open now by its hours and days off, and when it opens again (null: not within a week). */
  is_open?: boolean; next_opening_at?: string | null;
  /** In the team's list only: last night's score, null while there are too few orders for one, and figures it is made of;
   * `complaints` about the shop in those days, null when they were not counted yet. */
  reliability?: {
    score: number | null; orders: number; acceptance_rate?: number | null; late_rate?: number | null; correct_rate?: number | null; complaints?: number | null;
    at: string;
  } | null;
  /** A branch of a business (ADR-0028): its business ID, the branch's name and its manager's number. A branch sells
   * the menu of `menu_restaurant_id` (the main branch). */
  business_id?: string | null; branch_name?: string | null; manager_phone?: string | null; menu_restaurant_id?: string | null;
}

export interface DeliveryAddress {
  label?: string | null; line1: string; area?: string | null; city?: string; state?: string; location: GeoPoint;
  /** The estate, "House, block, floor or flat", and "Gate or entrance". */
  estate?: string | null; building?: string | null; gate?: string | null;
  instructions?: string | null; contact_phone?: string | null;
  /** Google place ID when the address came from search. */
  place_id?: string | null;
}
export interface SavedAddress extends DeliveryAddress { id: string }

export interface OptionSelection { group_id: string; choice_ids: string[] }
export interface CartLine { item_id: string; quantity: number; selections: OptionSelection[]; notes?: string | null }

export interface QuoteRequest {
  restaurant_id: string; lines: CartLine[]; fulfillment: Fulfillment; delivery_address?: DeliveryAddress | null;
  scheduled_for?: string | null; voucher_code?: string | null;
  /** Left out: what they chose the last time (the quote's answer says which one counts). */
  if_unavailable?: IfUnavailable | null;
}

/** What happens when something is sold out after the order: we ask, take it off, or cancel the whole order (ADR-0046). */
export type IfUnavailable = "ask" | "remove" | "cancel";

export interface PricedLine {
  item_id: string; name: string; kind: ItemKind; quantity: number; unit_price_kobo: Kobo;
  options_unit_price_kobo: Kobo; line_total_kobo: Kobo; selections: OptionSelection[]; selection_labels: string[];
  notes: string | null;
}
export interface PriceBreakdown {
  subtotal_kobo: Kobo; delivery_fee_kobo: Kobo; service_fee_kobo: Kobo; small_order_fee_kobo: Kobo; vat_kobo: Kobo;
  discount_kobo: Kobo; total_kobo: Kobo; discount_funded_by: "platform" | "restaurant" | null; voucher_code: string | null;
  /** Waybill: carrying the package between cities, and the rider pickup from the sender. */
  linehaul_fee_kobo?: Kobo; pickup_fee_kobo?: Kobo;
  /** Yummy Chops Plus: fees and VAT the member did not pay on this order (informational). */
  plus_savings_kobo?: Kobo;
}
export interface Quote {
  id: string; restaurant_id: string; restaurant_name: string; lines: PricedLine[]; breakdown: PriceBreakdown;
  fulfillment: Fulfillment; delivery_address: DeliveryAddress | null; distance_km: number | null; eta_minutes: number;
  estimated_delivery_at: string; scheduled_for: string | null; created_at: string; expires_at: string;
  /** Road distance the delivery fee used, and whether Google measured it. */
  road_distance_km?: number | null; route_source?: "google" | "estimate" | null;
  if_unavailable?: IfUnavailable;
  /** Items that have, or may have, something the customer's profile says they are allergic to (in their own words). */
  allergy_warnings?: { item: string; allergies: string[] }[];
  /** The order that was made from it. */
  order_id?: string | null;
}

/** What the reader of an order may do with it now, decided by the server (ADR-0040): show a button only for what is
 * true. The team gets `moves` instead (`AdminOrder`). */
export interface OrderActions {
  // the customer's
  pay?: boolean; cancel?: boolean; edit_instructions?: boolean; reorder?: boolean; review?: boolean; report_problem?: boolean;
  /** "I did not receive this order": `orders.dispute`. */
  not_received?: boolean;
  // the shop's
  accept?: boolean; reject?: boolean; preparing?: boolean; ready?: boolean; more_time?: boolean; handover?: boolean;
  /** Once it is accepted, until the rider has it: also `partner.reject`. */
  cannot_fulfil?: boolean;
  /** Something of it can be reported as sold out (`partner.reportSoldOut`). While a question to the customer is open,
   * `ready` is false. */
  change_items?: boolean;
}
export type ChangeAnswer = "accept" | "remove" | "cancel_order";
/** Something that was sold out after the shop took the order, and what became of it (ADR-0046). `text` is written for the
 * reader: show it as it is. */
export interface OrderChange {
  id: string; item_id: string; name: string; options: string[]; quantity: number;
  replacement: { item_id: string; name: string; quantity: number; selection_labels: string[]; line_total_kobo: Kobo } | null;
  /** What the replacement has, or may have, that the customer is allergic to. */
  allergies: string[];
  /** The shop's own words. */
  note: string | null;
  state: "waiting" | "accepted" | "removed" | "order_cancelled" | "withdrawn";
  asked_at: string;
  /** Without an answer until then it is left out and refunded. Null when nobody was asked: the customer's own rule decided. */
  answer_by: string | null;
  answered_at: string | null; answered_by: "customer" | "shop" | "nobody" | "system" | "team" | "rule" | null;
  /** What came back, once it is decided. */
  refund_kobo: Kobo;
  text: string;
  /** The customer's view, only while it is `waiting`: what they can answer, and what each answer pays back. */
  choices?: { answer: ChangeAnswer; refund_kobo: Kobo }[];
  /** The shop's and the team's view: its place in `lines`, null when it is decided. */
  line?: number | null;
  /** The team's view: who at the shop reported it, what came back by its parts, and the refund it led to. */
  asked_by?: string; refund_parts?: RefundParts; refund_id?: string | null;
}
/** A shop's report. `id` is made by the page, a new one per report and the same one when it is sent again. */
export interface SoldOutReport {
  id: string;
  /** The place in `order.lines`, with the item there as a check. */
  line: number; item_id: string; quantity: number;
  replacement?: { item_id: string; selections: OptionSelection[] } | null;
  /** The replacement costs more, and the shop gives the difference. */
  same_price?: boolean;
  note?: string | null;
  /** Also take it off the menu. */
  sold_out?: boolean;
}
/** Who called an order off and why; `text` is written for the reader. `by` is null when it was not kept (old orders). */
export interface OrderCancellation { by: "customer" | "shop" | "rider" | "system" | "team" | null; text: string }
/** Who brings an order. Customers see the vehicle, and the number only while the rider has their order. Shops see
 * (in their list of orders) about how many minutes away the rider is while coming to collect it, null when unknown,
 * and whether the team checked their ID. */
export interface OrderRider {
  name: string | null; phone: string | null; vehicle?: string | null; eta_minutes?: number | null; verified?: boolean;
}
/** What the customer waits for longer than usual: no rider has taken the order yet. */
export interface OrderWaiting { kind: "rider"; since: string | null; text: string }

export interface Order {
  id: string; short_code: string; vertical?: Vertical; parcel?: ParcelDetails | null; customer_id: string; customer_name: string | null; restaurant_id: string;
  restaurant_name: string; restaurant_address: string; restaurant_location: GeoPoint; status: OrderStatus;
  fulfillment: Fulfillment; lines: PricedLine[]; breakdown: PriceBreakdown; delivery_address: DeliveryAddress | null;
  distance_km: number | null; scheduled_for: string | null;
  payment: {
    provider: string | null; reference: string | null; status: string; paid_at: string | null;
    /** A split card payment: the business's share, sent straight to its bank account by Paystack (ADR-0028). */
    split_to_business_kobo?: Kobo;
  };
  rider_id: string | null; rider_name: string | null; prep_minutes: number | null; estimated_delivery_at: string | null;
  accepted_at: string | null; ready_at: string | null; picked_up_at: string | null; delivered_at: string | null;
  completed_at: string | null; cancelled_at: string | null;
  /** The staff's own words, for the team only. Everybody else reads `cancellation`. */
  cancellation_reason?: string | null;
  refund_total_kobo: Kobo; reviewed: boolean; channel: string; created_at: string; updated_at: string;
  /** Placed by the host of a group order (split bill). */
  group_order_id?: string | null;
  /** Waybill orders: steps are the waybill's own (Booked, At the hub, On the way, Arrived, Delivered). */
  progress: { step: number; total_steps: number; label: string; steps?: string[] };
  audience: "customer" | "restaurant" | "rider" | "staff";
  waybill?: WaybillDetails | null;
  // reliable orders (ADR-0040): an answer from before has none of these
  actions?: OrderActions;
  /** Next to the customer's Cancel button, or in its place: "Free until the restaurant accepts." */
  cancel_note?: string | null;
  cancellation?: OrderCancellation | null;
  rider?: OrderRider | null;
  waiting?: OrderWaiting | null;
  /** What was sold out after the shop took it. One that is `waiting` needs the customer's answer first of all. */
  changes?: OrderChange[];
  if_unavailable?: IfUnavailable;
  /** When the rider took a photo of what they handed over (`orders.photo`). */
  photo_at?: string | null;
  /** For the customer and the team: it will arrive later than promised. For the shop: it is not ready in time. */
  late?: boolean;
  /** When it should arrive, as first promised; `estimated_delivery_at` is kept up to date. */
  promised_delivery_at?: string | null;
  /** When the shop got it, and until when it can answer. */
  submitted_at?: string | null; accept_by?: string | null;
  /** The time the shop gave first; `prep_minutes` has what it added. */
  prep_promised_minutes?: number | null;
  /** The shop's, the rider's and the team's view: when the shop said it would be ready. */
  ready_by?: string | null;
  rider_assigned_at?: string | null; arrived_at_shop_at?: string | null; arrived_at_door_at?: string | null;
  /** Until then the customer can say that it never arrived. */
  dispute_until?: string | null;
  /** The number on the customer's account: their own and the team's view. */
  customer_phone?: string | null;
  /** Orders with the same one are brought together by one rider (a cart from several shops). */
  trip_id?: string | null;
  // restaurant view
  restaurant_earning_kobo?: Kobo; commission_kobo?: Kobo;
  /** Seconds left to answer, by the server's clock: count down from it, a till's own clock may be wrong. */
  accept_seconds_left?: number | null;
  /** What the customer is allergic to, in their own words (also the team's view). */
  allergy_notes?: string[];
  /** The lines ticked while packing: positions in `lines` (also the team's view). */
  checked_lines?: number[];
  /** The shop reads it to the rider, who types it in to collect the order. Null unless the team switched that on. */
  pickup_code?: string | null;
  // rider view: waybill legs (first mile ends with hub staff)
  leg_kind?: "first_mile" | "last_mile" | null; hub_handover?: boolean;
  // staff view
  settlement?: { commission_bps: number; commission_kobo: Kobo; rider_pay_kobo: Kobo; restaurant_earning_kobo: Kobo };
  /** As they were when the rider took it. */
  rider_phone?: string | null; rider_vehicle?: string | null;
  /** Riders who had it and did not bring it; looked for one since then, with so many searches that found nobody to ask;
   * the ride in minutes, as quoted. */
  rider_changes?: number; search_since?: string | null; dispatch_attempts?: number; travel_minutes?: number | null;
  cancelled_by?: "customer" | "restaurant" | "rider" | "system" | "staff" | null;
  /** Free cancelling after the shop accepted, until then; and since when the customer may cancel because no rider came. */
  cancel_until?: string | null; cancel_offered_at?: string | null;
  /** What the customer was told last: the arrival, that no rider was found yet, that the rider is almost there. */
  told_delivery_at?: string | null; wait_told_at?: string | null; near_told_at?: string | null;
  /** A group order whose members each pay their own part. */
  paid_by_shares?: boolean;
  /** A rider's job for a waybill, between an address and a hub: the waybill's own order, which has the money. */
  leg_of?: string | null;
  /** Left out of the shop's figures by the team, with the reason. */
  not_counted?: { reason: string; by: string; by_name: string | null; at: string } | null;
}

/** A delivery as its rider gets it (`/v1/rider/deliveries`): who to meet and what to collect, without prices. */
export interface RiderOrder {
  id: string; short_code: string; vertical: Vertical; status: OrderStatus; progress: Order["progress"];
  fulfillment: Fulfillment; restaurant_name: string; restaurant_address: string; restaurant_location: GeoPoint;
  /** The number to call at the shop: in the list of deliveries, while the job is in progress. */
  restaurant_phone?: string | null;
  trip_id: string | null; customer_name: string | null; delivery_address: DeliveryAddress | null;
  items: { name: string; quantity: number }[]; rider_pay_kobo: Kobo;
  leg_kind: "first_mile" | "last_mile" | null; hub_handover: boolean;
  /** Whether the shop marked it ready (packages always are), and when it said it would be. */
  ready?: boolean; ready_by?: string | null; ready_at: string | null;
  /** Something is sold out and the customer has not answered yet: it can't be ready. */
  customer_is_choosing?: boolean;
  arrived_at_shop_at?: string | null; picked_up_at?: string | null; arrived_at_door_at?: string | null;
  can_hand_back?: boolean; pickup_code_required?: boolean;
  estimated_delivery_at: string | null; parcel: Omit<ParcelDetails, "city"> | null; audience: "rider";
}
/** What a rider can report about a delivery. */
export type RiderReportKind =
  | "shop_not_ready" | "shop_closed" | "customer_unreachable" | "wrong_address" | "customer_refused" | "other";

/** A line of an order's history. `text` is what the customer reads, ready to show; a "note" is something that happened
 * without a new status. The team also gets who did it (`actor_id`) and the facts (`metadata`; a note's name is in
 * `metadata.note`, e.g. "more_time" with `minutes`), and the lines that customers don't see, whose `text` is null. */
export interface OrderEvent {
  id: string; order_id: string; from_status: OrderStatus | null; to_status: OrderStatus; actor_type: string;
  reason: string | null; at: string; kind?: "step" | "note"; text?: string | null;
  actor_id?: string; metadata?: Record<string, unknown>;
  /** For our team: the name of whoever did it, null when nobody knows it. */
  by_name?: string | null;
}

export interface Tracking {
  order_id: string; status: OrderStatus; rider_name: string | null; rider?: OrderRider | null;
  /** Where the rider is: on the way to the shop (or the sender), there, or on the way to the customer. */
  phase?: "to_shop" | "at_shop" | "to_you" | null;
  /** Only while a rider is on this delivery (the API enforces it). */
  rider_location: GeoPoint | null;
  eta_minutes: number | null; updated_at: string | null; estimated_delivery_at: string | null;
  /** "google" = measured with live traffic, "estimate" = Yummy Chops' own estimate. */
  eta_source?: MapSource | null;
  /** Current leg as a Google encoded polyline (decode with `decodePolyline`). */
  route_polyline?: string | null;
  pickup_location?: GeoPoint | null; dropoff_location?: GeoPoint | null;
}

/** A payment that was started: the customer pays on the secure page at `authorization_url`. */
export interface StartedPayment {
  provider: string; reference: string; authorization_url: string; amount_kobo: Kobo; payment_status?: string;
  /** Set when the default gateway was down and the backup gateway took the payment. */
  failover_from?: string;
}
export interface CheckoutResult extends StartedPayment { order_id: string; status: string }
/** `POST /v1/checkouts`: one payment covering several of the customer's orders (one per shop). */
export interface MultiCheckoutResult extends StartedPayment {
  order_ids: string[]; currency: string; orders: { order_id: string; status: string; amount_kobo: Kobo }[];
}
export interface PaymentView {
  id: string; order_id: string | null; /** "basket": one payment for several orders (one per shop); `order_id` is null. */
  purpose?: "order" | "basket" | "plus" | "group_share"; provider: string; reference: string;
  amount_kobo: Kobo; status: string; paid_at: string | null; refunded_kobo: Kobo; created_at: string;
  failure_reason: string | null; channel: string | null;
  /** What arrived, when it is not what we asked for (`status` "flagged"). */
  received_kobo?: Kobo | null;
  /** For our team: which orders it paid for, by the code that everybody uses. A mixed cart has several, Plus has none. */
  orders?: { id: string; code: string }[];
  /** For our team: this is one order's share of that payment (its reference), for a cart with more than one shop. */
  part_of?: string | null;
}

/** A rider's withdrawal, as finance sees it. The bank fields are null on requests made before riders gave an account. */
export interface RiderPayout {
  id: string; rider_id: string; rider_name: string | null; rider_phone: string | null; amount_kobo: Kobo; status: string;
  bank_name: string | null; account_number: string | null; account_name: string | null; requested_at: string;
  decided_by: string | null; reference: string | null;
}
/** What the transport companies that carry waybills between cities are owed. */
export interface CarrierBalances {
  carriers: { carrier_id: string; name: string; owed_kobo: Kobo }[]; total_owed_kobo: Kobo;
}

// ---------------------------------------------------------------- interstate waybill
export type WaybillStage =
  | "awaiting_dropoff" | "pickup_scheduled" | "picked_up" | "at_origin_hub" | "departed" | "at_destination_hub"
  | "out_for_delivery" | "ready_for_collection" | "delivered" | "cancelled";
export interface WaybillParty {
  name: string; phone: string; line1?: string | null; area?: string | null; location?: GeoPoint | null; instructions?: string | null;
}
export interface WaybillMilestone { stage: WaybillStage; at: string; hub_id: string | null; note: string | null }
export interface WaybillDetails {
  tracking_code: string | null; lane_id: string; carrier_id: string; carrier_name: string;
  origin_city: string; destination_city: string; origin_city_name: string; destination_city_name: string;
  origin_hub_id: string; destination_hub_id: string; origin_hub_name: string; destination_hub_name: string;
  destination_hub_address: string; destination_hub_hours: string;
  /** Where the sender brings it, and when somebody is there; "" on waybills from before we kept them. */
  origin_hub_address?: string; origin_hub_hours?: string;
  first_mile: "pickup" | "dropoff"; last_mile: "door" | "collect"; sender: WaybillParty; recipient: WaybillParty;
  size: ParcelSize; weight_kg: number; category: ParcelCategory; description: string;
  declared_value_kobo: Kobo | null; eta_from: string; eta_to: string;
  stage: WaybillStage | null; milestones: WaybillMilestone[];
  first_mile_order_id: string | null; last_mile_order_id: string | null; trip_reference: string | null;
}
export interface WaybillQuoteRequest {
  origin_city: string; destination_city: string; first_mile: "pickup" | "dropoff"; last_mile: "door" | "collect";
  origin_hub_id?: string | null; destination_hub_id?: string | null; sender: WaybillParty; recipient: WaybillParty;
  size: ParcelSize; weight_kg: number; category?: ParcelCategory; description?: string;
  declared_value_kobo?: Kobo | null;
}
export interface WaybillQuote {
  id: string; details: WaybillDetails; breakdown: PriceBreakdown; pickup_km: number | null; delivery_km: number | null;
  created_at: string; expires_at: string; order_id: string | null; eta_text: string;
}
export interface WaybillHub {
  id: string; name: string; city: string; kind: "gm_hub" | "partner_terminal"; address: string; location: GeoPoint;
  phone: string; hours: string; accepts_dropoff: boolean; offers_collection: boolean; is_sample: boolean; city_name?: string;
}
export interface WaybillOrigin { id: string; name: string; state: string; home_pickup: boolean; dropoff_hubs: WaybillHub[] }
export interface WaybillDestination {
  city: string; name: string; state: string; door_delivery: boolean; transit_days: [number, number]; from_kobo: Kobo;
  carrier: string; collection_hubs: WaybillHub[];
}
export interface WaybillDestinations {
  origin: { id: string; name: string; home_pickup: boolean }; dropoff_hubs: WaybillHub[];
  destinations: WaybillDestination[]; max_kg_by_size: Record<ParcelSize, number>;
}
export interface WaybillTracking {
  tracking_code: string; origin: string; destination: string; stage: WaybillStage | null; label: string; step: number;
  steps: string[]; eta_from: string; eta_to: string; eta_text: string; last_mile: "door" | "collect";
  collection_point: { name: string; address: string; hours: string } | null;
  milestones: { stage: WaybillStage; label: string; at: string; place: string | null }[]; delivered: boolean;
}
export interface HubItem {
  order_id: string; tracking_code: string; status: OrderStatus; stage: WaybillStage | null; label: string;
  origin: string; destination: string; first_mile: "pickup" | "dropoff"; last_mile: "door" | "collect";
  size: ParcelSize; weight_kg: number; category: string; description: string;
  sender: { name: string; phone: string }; recipient: { name: string; phone: string };
  carrier: string; trip_reference: string | null; eta_text: string; updated_at: string;
}
export interface HubBoard {
  hub: WaybillHub; expected: HubItem[]; at_hub: HubItem[]; incoming: HubItem[]; out_for_delivery: HubItem[];
  for_collection: HubItem[];
}

export interface Me {
  uid: string; email: string | null; phone: string | null; name: string | null; roles: string[];
  restaurant_roles: Record<string, "owner" | "manager" | "staff">; permissions: string[];
}
export interface CustomerProfile {
  uid: string; display_name: string | null; dietary: string[]; allergens: string[]; favourite_cuisines: string[];
  favourite_restaurant_ids: string[]; personalisation_consent: boolean; marketing_consent: boolean; loyalty_points: number;
  if_unavailable?: IfUnavailable;
  /** What they want to hear, and where. News about an order, their money or an answer always comes in the app. */
  notices?: NoticeChoices;
}
export interface NoticeChoices { rewards: boolean; email: boolean; sms: boolean; whatsapp: boolean }
/** News for one person (`/v1/me/notifications`): `data` says which page it opens, like a tap on a phone's notice. An answer
 * from customer care has `ticket_id` and `role` in it, for a shop also `restaurant_id`. */
export interface PersonalNotice {
  id: string; kind: string; title: string; body: string; data: Record<string, string>; created_at: string; read_at: string | null;
}
/** "Order again": what the shop still sells of an order, for the cart. `missing` names the rest. */
export interface ReorderLines {
  restaurant_id: string; restaurant_name: string; vertical: MerchantVertical; lines: CartLine[]; missing: string[];
}

export interface MealPlan {
  restaurant_id: string; restaurant_name: string; restaurant_rating: number;
  items: { item_id: string; name: string; kind: ItemKind; quantity: number; unit_total_kobo: Kobo; selection_labels: string[] }[];
  cart_lines: CartLine[]; breakdown: PriceBreakdown; distance_km: number; eta_minutes: number;
  estimated_delivery_at: string; meets_deadline: boolean; budget_remaining_kobo: Kobo; score: number; rationale: string[];
}
export interface MealPlanResult {
  plans: MealPlan[]; restaurants_considered: number; restaurants_eligible: number; cheapest_total_kobo: Kobo | null;
  notes: string[];
}

export interface Analytics {
  period_days: number; orders_total: number; orders_completed: number; gross_sales_kobo: Kobo; commission_kobo: Kobo;
  net_earnings_kobo: Kobo; average_order_kobo: Kobo; acceptance_rate: number | null; avg_prep_minutes: number | null;
  top_items: { name: string; quantity: number }[]; series: { date: string; orders: number; gross_kobo: Kobo }[];
  forecast_next_7_days_orders: number; top_restaurants?: { name: string; gross_kobo: Kobo }[];
  // a shop's own figures (ADR-0043): rates from 0 to 1, null when there is nothing to work them out from
  orders?: ShopOrderCounts; keeping_rate?: number | null; late_rate?: number | null; correct_rate?: number | null;
  accept_minutes?: number | null; prep_minutes?: number | null; reasons?: { text: string; count: number }[];
  /** An order is late when it was ready more than this after the time the shop had said first. */
  late_tolerance_minutes?: number;
  /** How many complaints of each category. */
  complaints?: Record<string, number>;
  rating?: number; rating_count?: number; reviews?: { stars: number; comment: string | null; at: string }[];
}
export interface ShopOrderCounts {
  received: number; accepted: number; rejected: number; unanswered: number; called_off: number; cancelled_by_customers: number;
  late: number; completed: number; wrong: number; not_counted: number;
  /** Orders in which something was sold out after they were taken. */
  sold_out?: number;
}
/** The team's page of one shop: what its score is made of, and the orders that counted. */
export interface ShopRecord {
  restaurant: { id: string; name: string; status: string }; days: number;
  figures: {
    orders: ShopOrderCounts; acceptance_rate: number | null; accept_minutes: number | null; prep_minutes: number | null;
    keeping_rate: number | null; late_rate: number | null; correct_rate: number | null; reasons: { text: string; count: number }[];
  };
  /** `score` is null while there are fewer than `rules.min_orders` orders. */
  reliability: { score: number | null; orders: number; parts: Partial<Record<ScorePart, number | null>> };
  rules: ReliabilityLimits; complaints: Record<string, number>; rating: number; rating_count: number;
  counted: {
    order_id: string; code: string; at: string; why: string[]; text: string[]; reason: string | null;
    not_counted: { reason: string; by: string; by_name: string | null; at: string } | null;
  }[];
  counted_total: number;
}
export type ScorePart = "accepting" | "keeping" | "on_time" | "correct" | "rating";
/** A rider's figures over some days, the same for the rider and for the team. */
export interface RiderFigures {
  days: number; offers: number; accepted: number; declined: number; missed: number; handed_back: number; taken_away: number;
  delivered: number; acceptance_rate: number | null; on_time_rate: number | null; to_shop_minutes: number | null;
  wait_at_shop_minutes: number | null; complaints: number;
}
export interface RiderRecord extends RiderFigures {
  reasons: { text: string; count: number }[]; rating: number; rating_count: number;
}
export interface AdminRiderRecord extends RiderRecord {
  rider: { uid: string; name: string; status: string; kyc_status?: RiderKycStatus | null };
  jobs: {
    id: string; order_id: string; code: string | null; shop: string | null; status: string; offered_at: string;
    accepted_at: string | null; reason: string | null; ended_by: string | null;
    /** It ran out while their app was closed: not one that they missed. */
    unseen?: boolean;
  }[];
}

export interface Overview {
  as_of: string; orders_today: number; orders_by_status: Record<string, number>; gmv_today_kobo: Kobo;
  platform_revenue_today_kobo: Kobo; active_orders: number;
  stuck_orders: { id: string; short_code: string; status: OrderStatus; minutes_since_update: number }[];
  riders_online: number; riders_busy: number; pending_applications: number; open_tickets: number;
  pending_refunds: number; flagged_payments: number;
  /** Of the payments that were started in the last hour; a mixed cart counts once. */
  payments_last_hour?: { started: number; paid: number; failed: number };
  /** Requests to our team that are not answered or solved in time. */
  overdue_tickets?: number;
  /** Refunds that did not go through: the provider refused them, could not be reached, or needs the customer's bank details. */
  failed_refunds?: number;
  /** Orders in progress by status, whatever day they were placed (`orders_by_status` has today's orders). */
  active_by_status?: Record<string, number>;
  /** The first open alerts, the most urgent first, and how many there are. Nothing for staff who may not see alerts. */
  alerts?: WatchAlert[]; alert_counts?: Partial<AlertCounts>;
  /** Orders without a rider: since when one is looked for, and how many searches found nobody to ask. */
  waiting_for_rider?: { order_id: string; code: string; shop: string; since: string | null; rounds: number }[];
  /** How long the steps took today; null while no order went through that step. */
  averages_today?: {
    accept_minutes: number | null; prep_minutes: number | null; find_rider_minutes: number | null; delivery_minutes: number | null;
  };
}

/** Something that needs a person now, found by the order watch or opened by the team (ADR-0040). */
export type AlertPriority = "normal" | "high" | "urgent";
export interface WatchAlert {
  id: string;
  /** not_accepted, prep_late, no_rider, rider_not_at_shop, rider_silent, delivery_late, not_collected, waybill_late, stuck,
   * rider_report, rider_suspended, shop_rejections, shop_delays, rider_drops, under_review, requests_waiting, refund_waiting,
   * payment_check, chargeback, books_differ, or manual (opened by the team). */
  rule: string;
  title: string; text: string; priority: AlertPriority; status: "open" | "in_progress" | "escalated" | "resolved";
  /** How long it has been going on. */
  minutes: number; created_at: string; order_id: string | null; order_code: string | null;
  shop: { id: string; name: string; phone: string | null } | null;
  rider: { id: string; name: string; phone: string | null } | null;
  /** Who said "I'm on it". */
  assigned_name: string | null; resolution: string | null; notes: { at: string; by: string; text: string }[];
}
export type AlertCounts = Record<AlertPriority, number>;
export interface AlertList { items: WatchAlert[]; counts: AlertCounts }

/** A step the team can take for somebody else now. With `needs_confirmation` it has to say how it knows that the
 * customer has the order (`DeliveryConfirmation`). */
export interface OrderMove { to: OrderStatus; label: string; needs_refund_amount: boolean; needs_confirmation: boolean }
export interface DeliveryConfirmation {
  kind: "code" | "called_customer" | "customer_message" | "photo";
  /** The customer's code, for "code". */
  code?: string;
  /** What they said or what the photo shows, for the others. */
  note?: string;
}
/** A rider who was asked to bring an order, what they said and how it ended. */
export interface OrderOffer {
  id: string; rider_id: string; rider_name: string | null;
  status: "offered" | "accepted" | "declined" | "expired" | "cancelled" | "completed";
  offered_at: string; responded_at: string | null; accepted_at: string | null; reason: string | null;
  /** To the pickup, when they were asked; null: nobody knew where they were. */
  distance_km: number | null;
  /** Who took the rider off the order again. */
  by: "rider" | "staff" | "watch" | "system" | null;
}
/** What the customer was told about an order. */
export interface OrderNotice {
  id: string; title: string; body: string; created_at: string; queued_at: string | null; read_at: string | null;
  /** The other ways it took ("email", "sms", "whatsapp"), and when. */
  sent?: Record<string, string>;
}
/** The team's page of one order. Payments and the ledger are only there for staff who may see money. */
export interface AdminOrder {
  order: Order; events: OrderEvent[]; moves?: OrderMove[]; offers?: OrderOffer[]; alerts?: WatchAlert[];
  /** Whether this person can choose the rider now, and take the one it has off again. */
  rider_actions?: { choose: boolean; take_off: boolean };
  notices?: OrderNotice[]; payments?: PaymentView[];
  /** The money that went back for this order, or that somebody asked for, the oldest first. Only for those who may ask for a refund. */
  refunds?: Refund[];
  ledger?: { kind: string; account: string; direction: string; amount_kobo: Kobo }[];
  /** What people wrote to us about it, the newest first. Only for those who may answer requests. */
  requests?: { id: string; reference: string | null; category_label: string; status: TicketStatus; status_label: string; created_at: string }[];
}

export interface Application {
  id: string; type: "restaurant" | "rider"; applicant_uid: string; status: "submitted" | "in_review" | "approved" | "rejected";
  data: Record<string, unknown>; document_paths: string[]; submitted_at: string; decided_at: string | null;
  decision_reason: string | null; created_entity_id: string | null;
}

/** A rider's KYC (ADR-0039): one valid ID card, checked by hand by the team. */
export type RiderKycStatus = "draft" | "submitted" | "needs_changes" | "verified" | "rejected";
export type RiderIdType = "national_id" | "drivers_licence" | "voters_card" | "passport";
export interface RiderKyc {
  uid: string; status: RiderKycStatus; editable: boolean; full_name: string; whatsapp_phone: string; email: string;
  residential_address: string;
  /** The kind of ID the rider chose, and the kinds there are, with their names. */
  id_type: RiderIdType | null; id_types: { key: RiderIdType; label: string }[];
  documents: { id_card: { label: string; uploaded: boolean; content_type: string | null; uploaded_at: string | null } };
  /** What is still to do before it can be submitted, in plain words. */
  missing: string[];
  review_note: string | null; submitted_at: string | null; reviewed_at: string | null; reviewed_by: string | null;
  updated_at: string | null;
  /** They can take no deliveries for now, whatever became of the ID card. An older server does not say it. */
  suspended?: boolean;
}
/** The team's view: the kind of ID in words, and files the rider sent with the longer form before (usually none). */
export interface RiderKycReview extends RiderKyc {
  id_label: string | null;
  earlier_documents: { kind: string; label: string; content_type: string; uploaded_at: string | null }[];
}
export interface RiderKycSummary {
  uid: string; full_name: string; whatsapp_phone: string; status: RiderKycStatus; submitted_at: string | null;
  id_label: string | null; missing: number;
}

/** What a refund is made of. A part that is not in it is not paid back. */
export interface RefundParts { food?: Kobo; delivery?: Kobo; service?: Kobo; vat?: Kobo }
export interface RefundLine { line: number; quantity: number }
/** A refund as the team sees it (ADR-0041). */
export interface Refund {
  id: string;
  /** Null for a payment without an order. */
  order_id: string | null;
  payment_id: string; amount_kobo: Kobo; reason: string; liability: string; stage: string;
  /** requested, approved, processing, needs_attention (the provider needs the customer's bank details to send it), failed,
   * succeeded, rejected, called_off (the customer's bank took the money back meanwhile: nothing is left to pay). */
  status: string; requested_by: string; decided_by: string | null; decision_note: string | null; created_at: string;
  decided_at?: string | null; completed_at?: string | null;
  reason_code?: string | null; reason_label?: string | null; parts?: RefundParts | null; lines?: RefundLine[];
  /** What the shop and the rider are paid all the same. */
  shop_kobo?: Kobo; rider_kobo?: Kobo;
  requested_by_name?: string | null; decided_by_name?: string | null; ticket_id?: string | null;
  /** The payment provider's words, its number for the refund, and where it was sent when we gave it an account. */
  provider_note?: string | null; provider_refund_id?: string | null; sent_to?: string | null; sent_at?: string | null;
  /** The code of its order, which things it is about, and what else went back or may go back for the same order. */
  order_code?: string | null; things?: RefundThing[];
  others?: { id: string; amount_kobo: Kobo; status: string; reason_label: string | null; created_at: string; things: RefundThing[] }[];
}
export interface RefundThing { name: string; quantity: number }
/** A refund as the person who paid sees it. `text` is one or two finished sentences: show it as it is, and no own promise
 * next to it. */
export interface CustomerRefund {
  id: string; amount_kobo: Kobo; status: "reviewing" | "on_the_way" | "needs_details" | "paid_back" | "declined"; text: string;
  destination: string | null; parts: RefundParts | null; requested_at: string; completed_at: string | null;
}
/** The two steps of giving an account: without `confirm` whose it is ("Is this your account?"), then sent. */
export interface BankDetails { bank_code: string; account_number: string; confirm?: boolean }
export interface BankDetailsAnswer<R> { bank_name: string; account_name: string; sent: boolean; refund?: R }
/** What the rules give back for a reason and the ticked items. */
export interface RefundPlan {
  reason_code: string; amount_kobo: Kobo; parts: RefundParts; lines: RefundLine[]; liability: "platform" | "restaurant"; auto: boolean;
  shop_kobo: Kobo; rider_kobo: Kobo;
}
export interface RefundProposal {
  /** Why nobody can ask for money back now, in words for our team: then nothing is left on any line. From older servers: missing. */
  why_not?: string | null;
  reason_code: string;
  /** The order stops and everything goes back: no amount and no items to choose. */
  in_full: boolean;
  reasons: { code: string; label: string; about_items: boolean }[];
  lines: { line: number; name: string; quantity: number; left: number; paid_kobo: Kobo }[];
  paid: RefundParts; left: RefundParts; left_kobo: Kobo; plan: RefundPlan;
}
/** The rule for one reason: per cent of the food, the delivery and the fees; who bears it; without asking anybody; and what
 * the shop and the rider are paid all the same (per cent of what they would have had). */
export interface RefundRule {
  food: number; delivery: number; fees: number; liability: "platform" | "restaurant"; auto: boolean; pay_shop: number; pay_rider: number;
}
/** A comparison of one day's payments and refunds with the provider's own lists. */
export interface MoneyCheck {
  id: string; kind: string; day: string; started_at: string; finished_at: string | null; checked: number; changed: number;
  errors: number; differences: number;
  /** `what` "not_compared": the provider could not be asked, so nobody knows yet. `order_code`: with an `order_id`. */
  details: { what: string; text: string; order_id?: string; order_code?: string | null; [fact: string]: unknown }[];
}
/** For the accountant. Received less refunded, provider fees and paid out is always `result_kobo` + `vat_kobo` + the four in
 * `owed_change`. */
export interface MoneyReport {
  from: string; to: string; received_kobo: Kobo; refunded_kobo: Kobo; provider_fees_kobo: Kobo; paid_out_kobo: Kobo;
  income: { key: string; label: string; amount_kobo: Kobo }[]; costs: { key: string; label: string; amount_kobo: Kobo }[];
  result_kobo: Kobo; vat_kobo: Kobo; owed_change: { customer: Kobo; restaurant: Kobo; rider: Kobo; carrier: Kobo };
  orders_completed: number; refunds: number;
}

/** What a request can be about (ADR-0042). The server sends the words with every request (`category_label`). */
export type TicketCategory =
  | "missing_item" | "wrong_order" | "damaged" | "quality" | "substitution" | "late_delivery" | "not_received" | "payment"
  | "rider" | "shop" | "account" | "other";
export type TicketStatus = "open" | "in_progress" | "escalated" | "resolved" | "closed";
export interface TicketLine { line: number | null; name: string; quantity: number }
/** What a request, as every reader gets it, has in common. */
interface TicketBase {
  id: string; order_id: string | null; category: string; description: string; status: TicketStatus; resolution: string | null;
  created_at: string; updated_at: string;
  // since ADR-0042: an answer from before has none of these
  /** "HELP-7K2M9Q": what somebody says on the phone. */
  reference?: string;
  order_code?: string | null; restaurant_name?: string | null; category_label?: string; status_label?: string;
  lines?: TicketLine[];
  /** How many photos there are; they are numbered from 0. */
  photos?: number;
  payment_reference?: string | null; resolved_at?: string | null; rating?: number | null; rating_comment?: string | null;
}
export interface TicketMessage { at: string; from: "customer" | "rider" | "shop" | "team"; text: string; by_name?: string | null }
/** A request as the team sees it. */
export interface SupportTicket extends TicketBase {
  opened_by: string; missing_item_ids: string[]; priority: "low" | "normal" | "high" | "urgent"; channel: string;
  opened_by_role?: "customer" | "rider" | "shop" | "team"; opened_by_name?: string | null; messages?: TicketMessage[];
  notes?: { at: string; by: string; text: string }[];
  shop_response?: { at: string; by_name: string | null; text: string } | null;
  assigned_to?: string | null; assigned_name?: string | null; restaurant_id?: string | null; rider_id?: string | null;
  rider_name?: string | null;
  /** Since when somebody waits for us, and until when we want to have answered and solved it. */
  waiting_since?: string | null; answer_due_at?: string | null; solve_due_at?: string | null; overdue?: boolean;
  escalated_at?: string | null; escalation_reason?: string | null; reopened?: number; title?: string | null; emergency?: boolean;
  first_answer_at?: string | null; reopened_at?: string | null;
  /** Which rule of the order watch opened it, for one of its alerts (category "operations"; see `WatchAlert`). */
  rule?: string | null;
  refund?: { id: string; amount_kobo: Kobo; status: string; decision_note: string | null } | null;
  /** On the request's own page, for those who may ask for money back: every refund of its order, also from the order's page,
   * and what of the things it is about has not gone back since they wrote. */
  order_refunds?: Refund[]; still_missing?: RefundLine[];
}

/** A rider's emergency alert that is still open. `escalated` until someone on the team has taken it. */
export interface Emergency {
  id: string; status: "open" | "escalated" | "in_progress"; description: string; created_at: string; order_id: string | null;
  /** Where the rider is, and how long ago that was (null: the phone did not say). */
  location: GeoPoint | null; location_age_seconds: number | null;
  rider: { uid: string; name: string | null; phone: string | null; vehicle: string | null };
  /** Who said "I'm on it". */
  assigned_to?: string | null; assigned_name?: string | null;
}

/** A person's own request, with the team's answer once there is one. */
export interface MyTicket extends TicketBase {
  /** What was written since; `description` is not repeated in it. */
  messages?: TicketMessage[];
  refund?: { id: string; amount_kobo: Kobo; status: CustomerRefund["status"]; text: string } | null;
  /** "We usually answer within 2 hours.", null when nothing is to be waited for. */
  answer_text?: string | null;
  /** What they can do with it now: show a button only for what is true. */
  can?: { reply: boolean; photo: boolean; escalate: boolean; reopen: boolean; rate: boolean };
}
export interface NewTicket {
  category: TicketCategory | string; description: string; order_id?: string;
  /** Which things, and how many of each. */
  lines?: { line: number; quantity: number }[];
  payment_reference?: string; role?: "customer" | "rider" | "shop";
  /** For a shop's own request. */
  restaurant_id?: string;
  channel?: string; missing_item_ids?: string[];
}
/** A complaint as the shop reads it: nothing about who the customer is. */
export interface Complaint {
  id: string; reference: string; order_id: string | null; order_code: string | null; category: string; category_label: string;
  lines: TicketLine[]; text: string; status: TicketStatus; created_at: string;
  shop_response: { at: string; by_name: string | null; text: string } | null; can_reply: boolean;
}
export interface SupportStats {
  days: number; opened: number; solved: number; first_answer_minutes: number | null; solve_hours: number | null;
  on_time_percent: number | null; overdue: number; rating: number | null; ratings: number;
  by_category: { category: string; label: string; count: number }[];
  by_person: { uid: string; name: string | null; requests: number; solved: number; rating: number | null }[];
}

// ------------------------------------------------------------------------------- people (Command Centre)
export interface CustomerRow { uid: string; name: string | null; phone: string | null; email: string | null; since: string | null; blocked: boolean }
export interface CustomerPage {
  customer: { uid: string; name: string | null; phone: string | null; email: string | null; since: string | null };
  blocked: { reason: string; by: string; by_name: string | null; at: string } | null;
  counts: { orders: number; completed: number; called_off_by_customer: number };
  orders: { id: string; code: string; vertical: Vertical; shop: string; status: OrderStatus; total_kobo: Kobo; created_at: string }[];
  /** `reference` is null for a request from before they had a number. */
  tickets: {
    id: string; reference: string | null; category: string; category_label: string; status: TicketStatus; order_id: string | null; created_at: string;
  }[];
  refunds: (Refund & { order_code: string | null })[];
  notices: OrderNotice[];
}
export type StaffRole =
  | "support_agent" | "operations_manager" | "finance_manager" | "marketing_manager" | "hub_agent" | "super_admin";
export interface TeamMember {
  uid: string; name: string | null; email: string | null; email_verified: boolean; phone: string | null; disabled: boolean;
  roles: StaffRole[]; restaurant_roles: Record<string, string>; seen_at?: string | null;
}

/** What somebody is at a shop (`RESTAURANT_ABILITIES` in the API's security/rbac.py). */
export type ShopRole = "owner" | "manager" | "staff";
export interface ShopPerson extends Pick<TeamMember, "uid" | "name" | "email" | "email_verified" | "disabled"> {
  role: ShopRole | null;
}

export interface RiderProfile {
  uid: string; name: string; phone: string | null; vehicle: "bicycle" | "motorcycle" | "car"; status: string;
  is_online: boolean; rating: number; rating_count?: number; acceptance_rate: number; active_order_ids: string[]; completed_deliveries: number;
  last_location: GeoPoint | null; last_location_at: string | null;
  /** Last night's figures over 30 days, null when there are none yet. */
  record?: (RiderFigures & { at: string }) | null;
  /** Where the check of their ID card stands. "rejected": the sign-up was turned down (`status` says "suspended" then). */
  kyc_status?: RiderKycStatus | null;
}

export interface AuditEvent {
  id: string; occurred_at: string; actor_id: string; actor_roles: string[]; action: string; resource_type: string;
  resource_id: string;
  /** `changes`: what is different from before, one by one, by the name of each field ("refunds.late_delivery.fees"). */
  details: Record<string, unknown> & { changes?: { field: string; before: unknown; after: unknown }[] };
}

export interface LedgerOverview {
  trial_balance: { debits_kobo: Kobo; credits_kobo: Kobo };
  accounts: { account: string; type: string; balance_kobo: Kobo }[];
}

export interface Settlement {
  id: string; restaurant_id: string; restaurant_name?: string | null; period_start: string; period_end: string; orders_count: number;
  gross_kobo: Kobo; bank?: { bank_name: string | null; account_name: string | null; account_last4: string } | null;
  commission_kobo: Kobo; adjustments_kobo: Kobo; net_kobo: Kobo; status: string; payout_reference: string | null;
  /** What to transfer now, while it is unpaid: less than `net_kobo` when the shop has had to give something back since. */
  payable_kobo?: Kobo | null;
}

export interface PricingConfig {
  version: number; service_fee_bps: number; service_fee_min_kobo: Kobo; service_fee_max_kobo: Kobo;
  small_order_threshold_kobo: Kobo; small_order_fee_kobo: Kobo; vat_bps: number; default_commission_bps: number;
  delivery: { base_kobo: Kobo; per_km_kobo: Kobo; min_kobo: Kobo; max_kobo: Kobo; road_factor: string };
  rider_pay: { base_kobo: Kobo; per_km_kobo: Kobo; min_kobo: Kobo };
  /** Package Delivery: the start price depends on the size. */
  parcel: {
    base_by_size_kobo: Record<ParcelSize, Kobo>; per_km_kobo: Kobo; min_kobo: Kobo; max_kobo: Kobo; service_fee_kobo: Kobo;
    rider_bonus_by_size_kobo: Record<ParcelSize, Kobo>;
  };
  avg_speed_kmh: string; dispatch_buffer_minutes: number;
  zones: { id: string; name: string; center: GeoPoint; radius_km: number; is_active: boolean; surge_bps: number }[];
  plus?: PlusPlanConfig;
  /** What goes back for each reason (ADR-0041). */
  refunds?: { rules: Record<string, RefundRule> };
}

/** The limits for running orders (`/v1/admin/config/operations`, ADR-0040), in minutes unless the name says otherwise. */
export interface OperationsLimits {
  shops: {
    /** How long a shop has to answer; null: the server's own setting. */
    accept_seconds: number | null;
    /** The team hears of it when this much of that time is over. */
    accept_alert_percent: number; prep_late_minutes: number;
    /** What a shop may add to its time in all. */
    more_time_max_minutes: number; rejections_per_day: number; late_orders_per_week: number;
  };
  riders: {
    /** A rider is called this long before the order should be ready; null: the server's own setting. */
    call_lead_minutes: number | null;
    /** Collecting needs the shop's "Ready", and the code on the shop's order card. */
    pickup_needs_ready: boolean; pickup_code: boolean;
    no_rider_minutes: number; to_shop_minutes: number; release_after_minutes: number; release_automatically: boolean;
    silent_minutes: number; dropped_jobs_per_week: number;
  };
  delivery: {
    late_minutes: number; tell_customer_minutes: number; almost_there_minutes: number; no_rider_choice_minutes: number; not_collected_minutes?: number;
  };
  cancellations: { free_minutes_after_accept: number; dispute_hours: number };
  /** How long a customer has to answer when something of their order is sold out. */
  changes?: { answer_minutes: number };
  support?: { first_answer_minutes: UrgencyTimes; solve_hours: UrgencyTimes; reopen_days: number };
  reliability?: ReliabilityLimits;
}
export type UrgencyTimes = Record<"urgent" | "high" | "normal" | "low", number>;
/** How a shop's score is worked out. `affects_listing`: shops with a low one come after others that are as near. */
export interface ReliabilityLimits {
  days: number; min_orders: number; late_tolerance_minutes: number; weights: Record<ScorePart, number>;
  affects_listing: boolean; low_score: number;
}
/** `defaults`: the values that count now where the document has null. */
export interface OperationsConfig extends OperationsLimits { version: number; defaults: OperationsLimits }

export interface ChatCard { type: string; [key: string]: unknown }
export interface ChatApproval {
  type: "approval_required"; tool: string; tool_call_id: string;
  preview: { title: string; message?: string; order?: Record<string, unknown>; [key: string]: unknown };
}
export interface ChatResponse {
  thread_id: string; status: "completed" | "approval_required" | "blocked"; reply: string | null; agent: string | null;
  cards: ChatCard[]; approval: ChatApproval | null; warnings: string[];
}

// ------------------------------------------------------------------------------------- multi-service
export interface ServiceInfo {
  id: Vertical; name: string; tagline: string; available: boolean; merchants?: number;
  options?: string[]; coming_soon?: string[]; cities?: string[];
}
export interface BrowseCategory { id: string; name: string; emoji: string; merchants: number }
export interface PlaceArea { name: string; city: string; lat: number; lng: number }

export type ParcelSize = "small" | "medium" | "large";
export type ParcelCategory = "documents" | "clothing" | "electronics" | "food" | "cosmetics" | "household" | "other";
export interface ParcelStop {
  name: string; phone: string; line1: string; area?: string | null; city: string; location: GeoPoint; instructions?: string | null;
}
export interface ParcelDetails {
  pickup: ParcelStop; dropoff: ParcelStop; size: ParcelSize; category: ParcelCategory; description: string; city: string;
}
export interface ParcelQuoteRequest {
  pickup: ParcelStop; dropoff: ParcelStop; size: ParcelSize; category: ParcelCategory; description?: string;
  scheduled_for?: string | null;
}
export interface ParcelQuote {
  id: string; details: ParcelDetails; breakdown: PriceBreakdown; distance_km: number; eta_minutes: number;
  estimated_delivery_at: string; scheduled_for: string | null; expires_at: string; order_id: string | null;
}
export interface OrderSummary {
  orders_count: number; completed_count: number; in_progress_count: number; total_spent_kobo: Kobo;
  this_month_spent_kobo: Kobo; refunded_kobo: Kobo; by_vertical: Record<Vertical, { orders: number; spent_kobo: Kobo }>;
  favourite_merchant: { id: string; name: string; orders: number } | null;
  first_order_at: string | null; last_order_at: string | null;
}
/** Support contacts from `/v1/config/public`. A contact that is not set up yet is an empty string (show it as
 * "coming soon"); `placeholders` is true while any of the three is missing (older app builds read only that). */
export interface SupportContacts { whatsapp: string; phone: string; email: string; hours: string; placeholders: boolean }

// ------------------------------------------------------------------------------------------ maps
/** Where a distance, time or place came from: Google (measured) or Yummy Chops' own estimate. */
export type MapSource = "google" | "estimate" | "local";
export type PlacePrecision = "rooftop" | "street" | "area" | "approximate";

export interface PlaceSuggestion {
  place_id: string; title: string; subtitle: string; distance_m: number | null; source: "google" | "local";
}

export interface PlaceResult {
  place_id: string | null; formatted_address: string; location: GeoPoint; area: string | null; city: string | null;
  precision: PlacePrecision; source: "google" | "local";
}

/** A place plus whether Yummy Chops delivers there. */
export interface PlaceLookup { place: PlaceResult; serviceable: boolean; zone: string | null; city: string | null }

export interface DeliveryEstimate {
  restaurant_id: string; name: string; area: string; road_distance_km: number; travel_minutes: number;
  eta_minutes: number; delivery_fee_kobo: Kobo | null; delivers: boolean; is_open: boolean; source: "google" | "estimate";
}

export interface RestaurantLocation {
  restaurant_id: string; address: string; area: string; city: string; location: GeoPoint; delivery_radius_km: number;
  zone: string | null; in_service_area: boolean; maps_provider: "google" | "local";
}

export interface RestaurantLocationUpdate {
  address: string; location: GeoPoint; area?: string | null; place_id?: string | null;
  /** Keep the pin even though the address check suggests another spot. */
  confirm_pin?: boolean;
  /** Staff only. */
  delivery_radius_km?: number;
}

export interface LiveRider {
  rider_id: string; name: string; vehicle: string; location: GeoPoint | null; located_at: string | null;
  /** Idle riders are only ever known to about 1 km. */
  precision: "precise" | "coarse"; on_delivery: boolean; active_order_ids: string[]; zone_id: string | null;
}

export interface MapsStatus {
  provider: "google" | "local"; routes: "google" | "estimate"; traffic_aware: boolean; live_eta_refresh_seconds: number;
  requests_today: number; daily_cap: number;
}

// ------------------------------------------------------------------------------------- growth (phase 4)
export interface PlusPlanConfig {
  enabled: boolean; price_kobo: Kobo; period_days: number; free_delivery_min_subtotal_kobo: Kobo;
  service_fee_discount_bps: number; verticals: string[]; points_multiplier: number;
  /** How many hours before the period ends members are reminded to renew. */
  reminder_hours: number;
}
export interface PlusPlan {
  enabled: boolean; price_kobo: Kobo; vat_kobo: Kobo; period_days: number; free_delivery_min_subtotal_kobo: Kobo;
  service_fee_discount_bps: number; points_multiplier: number; verticals: string[];
  /** Ready-to-show benefit lines, e.g. "Free delivery on Food and Beauty orders of ₦3,000 or more". */
  benefits: string[];
}
export interface PlusMembership {
  status: "active" | "expired"; member_since: string; paid_through: string; paid_through_text: string;
  days_left: number; can_renew: boolean; periods: number; savings_kobo: Kobo;
}
export interface PlusOverview { plan: PlusPlan; member: boolean; membership: PlusMembership | null }
export interface PlusSubscribeResult extends PlusOverview { payment: StartedPayment }

export interface RewardVoucher {
  code: string; description: string; value_kobo: Kobo; min_subtotal_kobo: Kobo; ends_at: string | null;
  source: "campaign" | "points" | "referral" | "referrer";
}
/** A promo code the team made (Command Centre, Growth). `value` is basis points for "percent", kobo for "fixed". */
export interface PromoCode {
  code: string; description: string; kind: "percent" | "fixed"; value: number; max_discount_kobo: Kobo | null;
  target: "subtotal" | "delivery_fee"; min_subtotal_kobo: Kobo; funded_by: "platform" | "restaurant";
  restaurant_id: string | null; starts_at: string | null; ends_at: string | null; usage_limit: number | null;
  per_customer_limit: number; used_count: number; is_active: boolean;
}
export interface PointsEntry {
  id: string; kind: "earned" | "redeemed" | "reversed"; points: number; order_id: string | null;
  voucher_code: string | null; note: string; at: string;
  /** Which order it is about, as people know it: its code, and the shop (null: a package). */
  order_code?: string | null; shop?: string | null;
}
export interface RewardsOverview {
  points: number; lifetime_points: number; points_value_kobo: Kobo;
  redeem: {
    enabled: boolean; step_points: number; step_value_kobo: Kobo; redeemable_points: number; points_to_next: number;
    min_subtotal_kobo: Kobo; valid_days: number;
  };
  earn: { points_per_100_naira: number; plus_multiplier: number; member: boolean };
  referral: {
    enabled: boolean; code: string; friend_gets_kobo: Kobo; you_get_kobo: Kobo; min_subtotal_kobo: Kobo;
    /** What an invitation brings to both, with its limits, to show as it is; "" when it brings nothing. */
    terms?: string;
    /** Friends whose first order was delivered, also those for whom the month's limit gave nothing. */
    friends_rewarded: number; applied: boolean; can_apply: boolean; share_text: string;
  };
  vouchers: RewardVoucher[];
  history: PointsEntry[];
}

export type GroupStatus = "open" | "locked" | "ordered" | "cancelled" | "expired";
export type SplitMode = "host" | "each";
export interface GroupMemberView {
  uid: string; name: string; is_host: boolean; me: boolean; ready: boolean; items: number; items_kobo: Kobo;
}
export interface GroupLineView {
  id: string; member_uid: string; member: string; item_id: string; name: string; quantity: number;
  selections: { group_id: string; choice_ids: string[] }[]; options: string[]; notes: string | null;
  line_total_kobo: Kobo; problem: string | null;
  /** On the reader's own items: what in them they told their account that they are allergic to. */
  allergies?: string[];
}
export interface GroupShareView {
  uid: string; name: string; me: boolean; items_kobo: Kobo; amount_kobo: Kobo; status: "unpaid" | "paid";
  paid_by_host: boolean;
}
export interface GroupOrder {
  id: string; code: string; status: GroupStatus; split_mode: SplitMode; is_host: boolean; host_name: string;
  restaurant: { id: string; name: string }; vertical: Vertical; fulfillment: Fulfillment; delivery_area: string | null;
  members: GroupMemberView[]; max_members: number; lines: GroupLineView[]; estimated_items_kobo: Kobo;
  expires_at: string;
  /** Everybody in the group follows it: where it is, and when it arrives (null when it is over). */
  order: {
    id: string; short_code: string; status: OrderStatus; total_kobo: Kobo; breakdown: PriceBreakdown;
    progress?: Order["progress"]; estimated_delivery_at?: string | null;
  } | null;
  total_kobo: Kobo; shares: GroupShareView[];
  my_share: { amount_kobo: Kobo; items_kobo: Kobo; status: "unpaid" | "paid" } | null;
  paid_kobo: Kobo; remaining_kobo: Kobo; pay_by: string | null; can_pay: boolean; can_cover_rest: boolean;
  cancel_reason: string | null;
}
export interface GroupCreateRequest {
  restaurant_id: string; fulfillment: Fulfillment; delivery_address?: DeliveryAddress | null; split_mode: SplitMode;
  /** What the others call them, from somebody whose account has no name; else the account's first name is shown. */
  name?: string;
}
export interface GroupPayResult { payment: StartedPayment; group: GroupOrder }

export interface GrowthConfig {
  version: number;
  points_enabled: boolean; points_per_100_naira: number; point_value_kobo: Kobo; redeem_step_points: number;
  redeem_min_subtotal_kobo: Kobo; redeem_valid_days: number;
  referrals_enabled: boolean; referee_reward_kobo: Kobo; referee_min_subtotal_kobo: Kobo; referrer_reward_kobo: Kobo;
  referrer_monthly_cap: number; referral_valid_days: number;
  group_orders_enabled: boolean; group_max_members: number; group_open_hours: number;
}
export interface GrowthStats {
  plus: { active_members: number; ending_in_7_days: number; revenue_kobo: Kobo; plan: PlusPlan };
  rewards: {
    points_outstanding: number; points_outstanding_value_kobo: Kobo; customers_with_points: number;
    referred_customers: number; referrals_rewarded: number;
    vouchers: Record<string, { issued: number; used: number; value_issued_kobo: Kobo }>;
  };
}

// ------------------------------------------------------------------------------------- WhatsApp (phase 5)
export interface WhatsAppStatus {
  /** False until Yummy Chops' WhatsApp Business number is live. */
  enabled: boolean;
  linked: boolean;
  /** Masked, e.g. "+234 801 ••• 1111". */
  number: string | null;
  linked_at: string | null;
  business_number: string;
  /** wa.me link to chat with Yummy once linked. */
  chat_link: string | null;
}
export interface WhatsAppLinkCode {
  code: string;
  expires_at: string;
  business_number: string;
  /** wa.me link that pre-fills "LINK <code>". */
  wa_link: string;
}

// ------------------------------------------------------------------------------------- receipts (ADR-0019)
export interface ReceiptLine { name: string; quantity: number; amount_kobo: Kobo; details: string[] }
/** A fee, tax or discount row; a discount is negative. */
export interface ReceiptCharge { label: string; amount_kobo: Kobo }
/** What the customer paid for one order. `saved` is true once they have printed it (kept under "My receipts"). */
export interface Receipt {
  id: string; number: string; order_id: string; order_code: string; customer_id: string; customer_name: string | null;
  service: Vertical; service_name: string; seller: string; seller_address: string;
  /** Packages: the route, the size and the tracking number. */
  summary: string[];
  lines: ReceiptLine[]; charges: ReceiptCharge[]; total_kobo: Kobo; savings_kobo: Kobo; refunded_kobo: Kobo;
  paid_with: string; payment_reference: string | null; paid_at: string | null; ordered_at: string; issued_at: string;
  printed_at: string | null; print_count: number; saved: boolean;
}

// ------------------------------------------------------------------------------------- businesses (ADR-0028)
export interface BusinessBranch {
  restaurant_id: string; branch_name: string | null; address: string; area: string; location: GeoPoint;
  manager_phone: string | null; main: boolean; status: "pending" | "active" | "suspended"; is_accepting_orders: boolean;
}
/** A business: its unique ID (YCB-XXXXXX), its branches and the bank account split payments go to. Only the
 * account's last four digits are kept. */
export interface Business {
  id: string; name: string; owner_uid: string; vertical: MerchantVertical; phone: string | null; email: string | null;
  main_restaurant_id: string; settlement_bank_code: string | null; settlement_bank_name: string | null;
  settlement_account_name: string | null; settlement_account_last4: string | null;
  settlement_changed_at?: string | null; created_at: string;
  bank_connected: boolean; branches: BusinessBranch[];
}
export interface MyBusinesses {
  businesses: Business[];
  /** The owner's shops that are not in a business yet: each can get a business ID. */
  without_business: { restaurant_id: string; name: string; address: string; area: string }[];
}
export interface BranchInput {
  branch_name?: string | null; address: string; area?: string; location: GeoPoint; manager_phone?: string | null;
}
/** `also`: the short names that people know it by ("GTB", "UBA"), for a search. */
export interface Bank { code: string; name: string; also?: string[] }

/** The answer to a menu spreadsheet (services/menu_tools.py): what would change, or what changed. */
export interface MenuImportRow {
  row: number;
  name: string;
  category: string;
  price_kobo: number | null;
  action: "create" | "update" | "unchanged" | "error";
  error: string | null;
  changes: string[];
}

export interface MenuImportResult {
  applied: boolean;
  created: number;
  updated: number;
  unchanged: number;
  errors: number;
  new_categories: string[];
  rows: MenuImportRow[];
}
