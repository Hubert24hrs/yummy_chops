// Yummy Chops API models (mirrors services/api JSON). All money values are integer kobo.
import 'package:freezed_annotation/freezed_annotation.dart';

part 'models.freezed.dart';
part 'models.g.dart';

@freezed
abstract class GeoPoint with _$GeoPoint {
  const factory GeoPoint({required double lat, required double lng}) = _GeoPoint;
  factory GeoPoint.fromJson(Map<String, dynamic> json) => _$GeoPointFromJson(json);
}

@freezed
abstract class RestaurantCard with _$RestaurantCard {
  const factory RestaurantCard({
    required String id,
    @Default('food') String vertical,
    @Default('lagos') String city,
    required String name,
    @Default('') String description,
    @Default(<String>[]) List<String> cuisines,
    @Default('') String area,
    @Default(0) double rating,
    @Default(0) int ratingCount,
    @Default(false) bool isOpen,
    @Default(true) bool isAcceptingOrders,
    /// Open by its hours but not taking orders ([isAcceptingOrders] is false): until then, when the shop said how long.
    DateTime? pausedUntil,
    /// Closed by its hours: when it opens again.
    DateTime? nextOpeningAt,
    /// 1 (₦) to 4; 0 when the server does not say.
    @Default(0) int priceLevel,
    @Default(false) bool isFeatured,
    String? coverUrl,
    double? distanceKm,
    int? etaMinutes,
    int? deliveryFeeKobo,
    bool? deliversToLocation,
    @Default(true) bool supportsPickup,
    @Default(true) bool supportsDelivery,
    @Default(<PromoBadge>[]) List<PromoBadge> promotions,
    /// e.g. "Shopper" on a market: someone buys the items for the customer.
    String? badge,
  }) = _RestaurantCard;
  factory RestaurantCard.fromJson(Map<String, dynamic> json) => _$RestaurantCardFromJson(json);
}

@freezed
abstract class OptionChoice with _$OptionChoice {
  const factory OptionChoice({
    required String id,
    required String name,
    @Default(0) int priceDeltaKobo,
    @Default(true) bool isAvailable,
    /// Sold out for today only: it comes back then.
    DateTime? soldOutUntil,
  }) = _OptionChoice;
  factory OptionChoice.fromJson(Map<String, dynamic> json) => _$OptionChoiceFromJson(json);
}

@freezed
abstract class OptionGroup with _$OptionGroup {
  const factory OptionGroup({
    required String id,
    required String name,
    @Default(0) int minSelect,
    @Default(1) int maxSelect,
    @Default(<OptionChoice>[]) List<OptionChoice> choices,
  }) = _OptionGroup;
  factory OptionGroup.fromJson(Map<String, dynamic> json) => _$OptionGroupFromJson(json);
}

@freezed
abstract class MenuItem with _$MenuItem {
  const factory MenuItem({
    required String id,
    required String restaurantId,
    required String name,
    @Default('') String description,
    required int priceKobo,
    @Default('main') String kind,
    @Default(<String>[]) List<String> allergens,
    @Default(<String>[]) List<String> dietary,
    @Default(1) int serves,
    @Default(0) int spiceLevel,
    @Default(true) bool isAvailable,
    /// Sold out for today only: it comes back then.
    DateTime? soldOutUntil,
    /// Only when there are 10 or fewer and the shop counts them: "Only 3 left".
    int? stockLeft,
    @Default(<String>[]) List<String> optionGroupIds,
    String? unitLabel,
    /// Products (shops, pharmacies, markets): brand, a picture placeholder and how popular the product is.
    String? brand,
    String? emoji,
    /// The shop's own photo (partner dashboard), served by the API; null until the shop adds one.
    String? imageUrl,
    @Default(0) int popularity,
  }) = _MenuItem;
  factory MenuItem.fromJson(Map<String, dynamic> json) => _$MenuItemFromJson(json);
}

@freezed
abstract class MenuCategory with _$MenuCategory {
  const factory MenuCategory({required String id, required String name}) = _MenuCategory;
  factory MenuCategory.fromJson(Map<String, dynamic> json) => _$MenuCategoryFromJson(json);
}

@freezed
abstract class MenuSection with _$MenuSection {
  const factory MenuSection({required MenuCategory category, @Default(<MenuItem>[]) List<MenuItem> items}) = _MenuSection;
  factory MenuSection.fromJson(Map<String, dynamic> json) => _$MenuSectionFromJson(json);
}

@freezed
abstract class RestaurantDetail with _$RestaurantDetail {
  const factory RestaurantDetail({
    required RestaurantCard restaurant,
    @Default('') String address,
    @Default(20) int avgPrepMinutes,
    @Default(<MenuSection>[]) List<MenuSection> sections,
    @Default(<String, OptionGroup>{}) Map<String, OptionGroup> optionGroups,

    /// Whether friends can order together here. An older server doesn't say.
    @Default(true) bool groupOrders,
  }) = _RestaurantDetail;
  factory RestaurantDetail.fromJson(Map<String, dynamic> json) => _$RestaurantDetailFromJson(json);
}

@freezed
abstract class OptionSelection with _$OptionSelection {
  const factory OptionSelection({required String groupId, @Default(<String>[]) List<String> choiceIds}) = _OptionSelection;
  factory OptionSelection.fromJson(Map<String, dynamic> json) => _$OptionSelectionFromJson(json);
}

@freezed
abstract class CartLine with _$CartLine {
  const factory CartLine({
    required String itemId,
    required int quantity,
    @Default(<OptionSelection>[]) List<OptionSelection> selections,
    String? notes,
  }) = _CartLine;
  factory CartLine.fromJson(Map<String, dynamic> json) => _$CartLineFromJson(json);
}

@freezed
abstract class DeliveryAddress with _$DeliveryAddress {
  const factory DeliveryAddress({
    String? label,
    required String line1,
    String? area,
    @Default('Lagos') String city,
    @Default('Lagos') String state,
    required GeoPoint location,
    /// The estate, "House, block, floor or flat", and "Gate or entrance".
    String? estate,
    String? building,
    String? gate,
    String? instructions,
    String? contactPhone,
    /// The id of an address saved in the customer's address book (`GET /v1/me/addresses`); never sent back with a
    /// quote or a saved address (the id goes in the path of `PUT /v1/me/addresses/{id}`).
    @JsonKey(includeToJson: false) String? id,
  }) = _DeliveryAddress;
  factory DeliveryAddress.fromJson(Map<String, dynamic> json) => _$DeliveryAddressFromJson(json);
}

@freezed
abstract class PricedLine with _$PricedLine {
  const factory PricedLine({
    required String itemId,
    required String name,
    required int quantity,
    required int lineTotalKobo,
    @Default(<String>[]) List<String> selectionLabels,
    /// To put the same into the cart again: the price of one, what its choices add to that, the choices and the note.
    @Default(0) int unitPriceKobo,
    @Default(0) int optionsUnitPriceKobo,
    @Default(<OptionSelection>[]) List<OptionSelection> selections,
    String? notes,
  }) = _PricedLine;
  factory PricedLine.fromJson(Map<String, dynamic> json) => _$PricedLineFromJson(json);
}

/// An item a rider collects: name and quantity only.
@freezed
abstract class OrderItem with _$OrderItem {
  const factory OrderItem({required String name, @Default(1) int quantity}) = _OrderItem;
  factory OrderItem.fromJson(Map<String, dynamic> json) => _$OrderItemFromJson(json);
}

@freezed
abstract class PriceBreakdown with _$PriceBreakdown {
  const factory PriceBreakdown({
    required int subtotalKobo,
    @Default(0) int deliveryFeeKobo,
    @Default(0) int serviceFeeKobo,
    @Default(0) int smallOrderFeeKobo,
    @Default(0) int vatKobo,
    @Default(0) int discountKobo,
    @Default(0) int linehaulFeeKobo,
    @Default(0) int pickupFeeKobo,
    /// Yummy Chops Plus: fees and VAT the member did not pay (informational).
    @Default(0) int plusSavingsKobo,
    required int totalKobo,
    String? voucherCode,
  }) = _PriceBreakdown;
  factory PriceBreakdown.fromJson(Map<String, dynamic> json) => _$PriceBreakdownFromJson(json);
}

@freezed
abstract class Quote with _$Quote {
  const factory Quote({
    required String id,
    required String restaurantName,
    @Default(<PricedLine>[]) List<PricedLine> lines,
    required PriceBreakdown breakdown,
    required String fulfillment,
    required int etaMinutes,
    required DateTime estimatedDeliveryAt,
    required DateTime expiresAt,
    /// Items that have, or may have, something the customer's profile says they are allergic to.
    @Default(<AllergyWarning>[]) List<AllergyWarning> allergyWarnings,
    /// "Order again" (`GudMealApi.reorder`): the shop it is from, and the names of what the shop no longer sells.
    @Default('') String restaurantId,
    @Default(<String>[]) List<String> missing,
    /// What happens when something is sold out after the order: one of `ifUnavailableChoices`. The server fills in what
    /// the customer chose the last time.
    @Default('ask') String ifUnavailable,
  }) = _Quote;
  factory Quote.fromJson(Map<String, dynamic> json) => _$QuoteFromJson(json);
}

/// One item of a quote and the customer's own words for what it may contain.
@freezed
abstract class AllergyWarning with _$AllergyWarning {
  const factory AllergyWarning({required String item, @Default(<String>[]) List<String> allergies}) = _AllergyWarning;
  factory AllergyWarning.fromJson(Map<String, dynamic> json) => _$AllergyWarningFromJson(json);
}

@freezed
abstract class OrderProgress with _$OrderProgress {
  const factory OrderProgress({
    required int step,
    @Default(5) int totalSteps,
    required String label,
    /// Waybills use their own steps (Booked, At the hub, On the way, Arrived, Delivered).
    @Default(<String>[]) List<String> steps,
  }) = _OrderProgress;
  factory OrderProgress.fromJson(Map<String, dynamic> json) => _$OrderProgressFromJson(json);
}

/// What the customer may do with an order now, decided by the server (ADR-0040): a button is shown only for what is
/// true. An answer that says nothing about it allows nothing.
@freezed
abstract class OrderActions with _$OrderActions {
  const factory OrderActions({
    @Default(false) bool pay,
    @Default(false) bool cancel,
    @Default(false) bool editInstructions,
    @Default(false) bool reorder,
    @Default(false) bool review,
    @Default(false) bool reportProblem,
    /// "I did not receive this order" (`GudMealApi.dispute`).
    @Default(false) bool notReceived,
  }) = _OrderActions;
  factory OrderActions.fromJson(Map<String, dynamic> json) => _$OrderActionsFromJson(json);
}

/// Why an order was called off, in words for its reader. [by]: 'customer', 'shop', 'rider', 'system' or 'team'; null
/// when it was not kept (old orders).
@freezed
abstract class OrderCancellation with _$OrderCancellation {
  const factory OrderCancellation({String? by, @Default('') String text}) = _OrderCancellation;
  factory OrderCancellation.fromJson(Map<String, dynamic> json) => _$OrderCancellationFromJson(json);
}

/// Who brings an order. The customer gets the [phone] only while the rider has their order.
@freezed
abstract class OrderRider with _$OrderRider {
  const factory OrderRider({String? name, String? phone, String? vehicle}) = _OrderRider;
  factory OrderRider.fromJson(Map<String, dynamic> json) => _$OrderRiderFromJson(json);
}

/// What the customer waits for longer than usual ('rider': no rider has taken the order yet), in the server's words.
@freezed
abstract class OrderWaiting with _$OrderWaiting {
  const factory OrderWaiting({@Default('rider') String kind, DateTime? since, @Default('') String text}) = _OrderWaiting;
  factory OrderWaiting.fromJson(Map<String, dynamic> json) => _$OrderWaitingFromJson(json);
}

/// A line of an order's history. [kind]: 'step' for a new status, 'note' for something that happened in between (the
/// rider arrived, the shop needs longer). [text] is ready to show; empty on servers from before ADR-0040.
@freezed
abstract class OrderEvent with _$OrderEvent {
  const factory OrderEvent({
    @Default('') String id,
    @Default('') String toStatus,
    @Default('step') String kind,
    DateTime? at,
    @Default('') String text,
  }) = _OrderEvent;
  factory OrderEvent.fromJson(Map<String, dynamic> json) => _$OrderEventFromJson(json);
}

/// Something that was sold out after the shop took the order, and what became of it (ADR-0046). [text] is ready to show.
/// [state]: 'waiting' (the customer has to choose), 'accepted', 'removed', 'order_cancelled' or 'withdrawn'.
@freezed
abstract class OrderChange with _$OrderChange {
  const OrderChange._();
  const factory OrderChange({
    required String id,
    @Default('') String name,
    @Default(1) int quantity,
    @Default(<String>[]) List<String> options,
    ChangeReplacement? replacement,
    /// What the replacement has, or may have, that the customer is allergic to.
    @Default(<String>[]) List<String> allergies,
    /// The shop's own words.
    String? note,
    @Default('') String state,
    DateTime? askedAt,
    /// Without an answer until then it is left out and refunded.
    DateTime? answerBy,
    /// What came back, once it is decided.
    @Default(0) int refundKobo,
    @Default('') String text,
    /// Only while it is waiting.
    @Default(<ChangeChoice>[]) List<ChangeChoice> choices,
  }) = _OrderChange;
  factory OrderChange.fromJson(Map<String, dynamic> json) => _$OrderChangeFromJson(json);

  bool get isWaiting => state == 'waiting';
}

/// What a shop offers instead.
@freezed
abstract class ChangeReplacement with _$ChangeReplacement {
  const factory ChangeReplacement({
    @Default('') String itemId,
    required String name,
    @Default(1) int quantity,
    @Default(<String>[]) List<String> selectionLabels,
    @Default(0) int lineTotalKobo,
  }) = _ChangeReplacement;
  factory ChangeReplacement.fromJson(Map<String, dynamic> json) => _$ChangeReplacementFromJson(json);
}

/// One answer a customer can give ('accept', 'remove' or 'cancel_order'), and what it pays back.
@freezed
abstract class ChangeChoice with _$ChangeChoice {
  const factory ChangeChoice({required String answer, @Default(0) int refundKobo}) = _ChangeChoice;
  factory ChangeChoice.fromJson(Map<String, dynamic> json) => _$ChangeChoiceFromJson(json);
}

/// A refund as the person who paid sees it. [status]: 'reviewing', 'on_the_way', 'needs_details' (the bank account has to
/// be given), 'paid_back' or 'declined'. [text] is one or two finished sentences: show it as it is, and no own promise
/// next to it.
@freezed
abstract class CustomerRefund with _$CustomerRefund {
  const CustomerRefund._();
  const factory CustomerRefund({
    required String id,
    @Default(0) int amountKobo,
    @Default('') String status,
    @Default('') String text,
    String? destination,
    DateTime? requestedAt,
    DateTime? completedAt,
  }) = _CustomerRefund;
  factory CustomerRefund.fromJson(Map<String, dynamic> json) => _$CustomerRefundFromJson(json);

  bool get needsDetails => status == 'needs_details';
}

/// Whose account a refund would go to; [refund] once it was [sent] there.
@freezed
abstract class RefundAccount with _$RefundAccount {
  const factory RefundAccount({
    @Default('') String bankName,
    @Default('') String accountName,
    @Default(false) bool sent,
    CustomerRefund? refund,
  }) = _RefundAccount;
  factory RefundAccount.fromJson(Map<String, dynamic> json) => _$RefundAccountFromJson(json);
}

/// "Order again": what the shop still sells of an order, for the cart. [missing] names the rest.
@freezed
abstract class ReorderLines with _$ReorderLines {
  const factory ReorderLines({
    required String restaurantId,
    @Default('') String restaurantName,
    @Default('food') String vertical,
    @Default(<CartLine>[]) List<CartLine> lines,
    @Default(<String>[]) List<String> missing,
  }) = _ReorderLines;
  factory ReorderLines.fromJson(Map<String, dynamic> json) => _$ReorderLinesFromJson(json);
}

/// One line of the list of notices. [data] says which page it opens, like a tap on a notice of the phone.
@freezed
abstract class PersonalNotice with _$PersonalNotice {
  const factory PersonalNotice({
    required String id,
    @Default('') String kind,
    @Default('') String title,
    @Default('') String body,
    @Default(<String, dynamic>{}) Map<String, dynamic> data,
    DateTime? createdAt,
    DateTime? readAt,
  }) = _PersonalNotice;
  factory PersonalNotice.fromJson(Map<String, dynamic> json) => _$PersonalNoticeFromJson(json);
}

/// A rider's own figures over some days (ADR-0043): rates from 0 to 1, null when there is nothing to work them out from.
@freezed
abstract class RiderRecord with _$RiderRecord {
  const factory RiderRecord({
    @Default(30) int days,
    @Default(0) int offers,
    @Default(0) int accepted,
    @Default(0) int declined,
    @Default(0) int missed,
    @Default(0) int handedBack,
    @Default(0) int takenAway,
    @Default(0) int delivered,
    double? acceptanceRate,
    double? onTimeRate,
    double? toShopMinutes,
    double? waitAtShopMinutes,
    @Default(<RecordReason>[]) List<RecordReason> reasons,
    @Default(0) int complaints,
    @Default(0) double rating,
    @Default(0) int ratingCount,
  }) = _RiderRecord;
  factory RiderRecord.fromJson(Map<String, dynamic> json) => _$RiderRecordFromJson(json);
}

@freezed
abstract class RecordReason with _$RecordReason {
  const factory RecordReason({@Default('') String text, @Default(0) int count}) = _RecordReason;
  factory RecordReason.fromJson(Map<String, dynamic> json) => _$RecordReasonFromJson(json);
}

@freezed
abstract class Order with _$Order {
  const factory Order({
    required String id,
    required String shortCode,
    @Default('food') String vertical,
    required String status,
    required String restaurantName,
    @Default('delivery') String fulfillment,
    @Default(<PricedLine>[]) List<PricedLine> lines,
    /// The rider's view: what to collect, as names and quantities (riders never see prices, so no `lines`).
    @Default(<OrderItem>[]) List<OrderItem> items,
    PriceBreakdown? breakdown,
    DeliveryAddress? deliveryAddress,
    OrderProgress? progress,
    String? riderName,
    String? customerName,
    String? restaurantAddress,
    GeoPoint? restaurantLocation,
    DateTime? estimatedDeliveryAt,
    /// The time the customer chose, for an order that is not for right away.
    DateTime? scheduledFor,
    DateTime? readyAt,
    DateTime? createdAt,
    int? riderPayKobo,
    @Default(false) bool reviewed,
    ParcelDetails? parcel,
    @Default(0) int refundTotalKobo,
    @Default(OrderPayment()) OrderPayment payment,
    /// Interstate waybill details (vertical 'waybill').
    WaybillDetails? waybill,
    /// Rider view of a waybill's rider job: 'first_mile' ends with hub staff, 'last_mile' at the door.
    String? legKind,
    @Default(false) bool hubHandover,
    /// Placed by the host of a group order.
    String? groupOrderId,
    /// Rider view: the number to call at the shop (branch manager, else the shop, else the business).
    String? restaurantPhone,
    /// Orders paid together from one mixed cart share a trip: one rider, one delivery code (ADR-0030).
    String? tripId,
    // Reliable orders (ADR-0040): missing in answers from before.
    /// The customer's view: which buttons there are, and the words next to Cancel or in its place.
    OrderActions? actions,
    String? cancelNote,
    OrderCancellation? cancellation,
    OrderRider? rider,
    OrderWaiting? waiting,
    /// It will arrive later than promised.
    @JsonKey(name: 'late') @Default(false) bool isLate,
    /// When it should arrive, as first promised; [estimatedDeliveryAt] is kept up to date.
    DateTime? promisedDeliveryAt,
    /// Until then the shop can answer.
    DateTime? acceptBy,
    /// Until then the customer can say that it never arrived.
    DateTime? disputeUntil,
    /// When the rider got to the shop (or the sender), and to the customer's door.
    DateTime? arrivedAtShopAt,
    DateTime? arrivedAtDoorAt,
    /// Rider view: whether the shop marked it ready, and when it said it would be. Null when the server does not say:
    /// only `ready == false` means that the rider has to wait.
    bool? ready,
    DateTime? readyBy,
    DateTime? pickedUpAt,
    /// Rider view: the job can be given back (until the order is collected).
    @Default(false) bool canHandBack,
    /// Rider view: collecting needs the code that the shop reads to the rider.
    @Default(false) bool pickupCodeRequired,
    /// What was sold out after the shop took it (ADR-0046). One that is waiting needs the customer's answer first of all.
    @Default(<OrderChange>[]) List<OrderChange> changes,
    /// What the customer chose for that case: one of `ifUnavailableChoices`.
    String? ifUnavailable,
    /// Rider view: something is sold out and the customer has not answered yet, so it can't be ready.
    @Default(false) bool customerIsChoosing,
    /// For its rider: whether they can take it with them now. Null from a server that does not say; then [ready] counts.
    bool? canCollect,
    /// For the rider of a waybill that was stopped: the package goes to the hub ([parcel]'s drop-off is the hub then).
    @Default(false) bool calledBack,
    /// What they should do, ready to show.
    String? calledBackText,
    /// When the rider took a photo of what they handed over (`GudMealApi.orderPhoto`).
    DateTime? photoAt,
    DateTime? deliveredAt,
    /// For its rider: what is on our books for them for this job. 0 until it is booked, a moment after the delivery,
    /// and for one that ended early and paid nothing; null from a server that does not say.
    int? earnedKobo,
  }) = _Order;
  factory Order.fromJson(Map<String, dynamic> json) => _$OrderFromJson(json);
}

/// The payment of an order: the gateway behind the payment page (paystack, flutterwave…) and where it stands.
@freezed
abstract class OrderPayment with _$OrderPayment {
  const factory OrderPayment({String? provider, String? reference, @Default('unpaid') String status, DateTime? paidAt}) =
      _OrderPayment;
  factory OrderPayment.fromJson(Map<String, dynamic> json) => _$OrderPaymentFromJson(json);
}

@freezed
abstract class CheckoutResult with _$CheckoutResult {
  const factory CheckoutResult({
    required String orderId,
    @Default('') String status,
    required String reference,
    /// The secure payment page (card, bank transfer or USSD).
    required String authorizationUrl,
    required int amountKobo,
    required String provider,
    String? failoverFrom,
  }) = _CheckoutResult;
  factory CheckoutResult.fromJson(Map<String, dynamic> json) => _$CheckoutResultFromJson(json);
}

/// One payment covering several orders (`POST /v1/checkouts`), made on the payment page at [authorizationUrl].
@freezed
abstract class MultiCheckoutResult with _$MultiCheckoutResult {
  const factory MultiCheckoutResult({
    required List<String> orderIds,
    required String provider,
    required String reference,
    required String authorizationUrl,
    required int amountKobo,
    @Default('') String paymentStatus,
    @Default([]) List<MultiCheckoutOrder> orders,
  }) = _MultiCheckoutResult;
  factory MultiCheckoutResult.fromJson(Map<String, dynamic> json) => _$MultiCheckoutResultFromJson(json);
}

@freezed
abstract class MultiCheckoutOrder with _$MultiCheckoutOrder {
  const factory MultiCheckoutOrder({
    required String orderId,
    @Default('') String status,
    @Default(0) int amountKobo,
  }) = _MultiCheckoutOrder;
  factory MultiCheckoutOrder.fromJson(Map<String, dynamic> json) => _$MultiCheckoutOrderFromJson(json);
}

// ------------------------------------------------------------------------------------------ waybill

@freezed
abstract class WaybillParty with _$WaybillParty {
  const factory WaybillParty({
    required String name,
    required String phone,
    String? line1,
    String? area,
    GeoPoint? location,
    String? instructions,
  }) = _WaybillParty;
  factory WaybillParty.fromJson(Map<String, dynamic> json) => _$WaybillPartyFromJson(json);
}

@freezed
abstract class WaybillDetails with _$WaybillDetails {
  const factory WaybillDetails({
    String? trackingCode,
    @Default('') String originCity,
    @Default('') String destinationCity,
    @Default('') String originCityName,
    @Default('') String destinationCityName,
    @Default('') String originHubId,
    @Default('') String destinationHubId,
    @Default('') String originHubName,

    /// Where the sender brings it, and when somebody is there. Empty from an older server.
    @Default('') String originHubAddress,
    @Default('') String originHubHours,
    @Default('') String destinationHubName,
    @Default('') String destinationHubAddress,
    @Default('') String destinationHubHours,
    @Default('pickup') String firstMile,
    @Default('door') String lastMile,
    required WaybillParty sender,
    required WaybillParty recipient,
    @Default('small') String size,
    @Default(1) double weightKg,
    @Default('other') String category,
    @Default('') String description,
    @Default('') String carrierName,
    String? stage,
    String? etaFrom,
    String? etaTo,
  }) = _WaybillDetails;
  factory WaybillDetails.fromJson(Map<String, dynamic> json) => _$WaybillDetailsFromJson(json);
}

@freezed
abstract class WaybillQuote with _$WaybillQuote {
  const factory WaybillQuote({
    required String id,
    required WaybillDetails details,
    required PriceBreakdown breakdown,
    @Default('') String etaText,
    required DateTime expiresAt,
  }) = _WaybillQuote;
  factory WaybillQuote.fromJson(Map<String, dynamic> json) => _$WaybillQuoteFromJson(json);
}

@freezed
abstract class WaybillHub with _$WaybillHub {
  const factory WaybillHub({
    required String id,
    required String name,
    required String city,
    @Default('') String address,
    @Default('') String hours,

    /// Null from a server that does not say it.
    GeoPoint? location,
    @Default(true) bool isSample,
  }) = _WaybillHub;
  factory WaybillHub.fromJson(Map<String, dynamic> json) => _$WaybillHubFromJson(json);
}

@freezed
abstract class WaybillOrigin with _$WaybillOrigin {
  const factory WaybillOrigin({
    required String id,
    required String name,
    @Default(false) bool homePickup,
    @Default(<WaybillHub>[]) List<WaybillHub> dropoffHubs,
  }) = _WaybillOrigin;
  factory WaybillOrigin.fromJson(Map<String, dynamic> json) => _$WaybillOriginFromJson(json);
}

@freezed
abstract class WaybillDestination with _$WaybillDestination {
  const factory WaybillDestination({
    required String city,
    required String name,
    @Default(false) bool doorDelivery,
    @Default(<int>[1, 2]) List<int> transitDays,
    @Default(0) int fromKobo,
    @Default('') String carrier,
    @Default(<WaybillHub>[]) List<WaybillHub> collectionHubs,
  }) = _WaybillDestination;
  factory WaybillDestination.fromJson(Map<String, dynamic> json) => _$WaybillDestinationFromJson(json);
}

@freezed
abstract class WaybillDestinations with _$WaybillDestinations {
  const factory WaybillDestinations({
    @Default(<WaybillHub>[]) List<WaybillHub> dropoffHubs,
    @Default(<WaybillDestination>[]) List<WaybillDestination> destinations,
  }) = _WaybillDestinations;
  factory WaybillDestinations.fromJson(Map<String, dynamic> json) => _$WaybillDestinationsFromJson(json);
}

@freezed
abstract class WaybillScan with _$WaybillScan {
  const factory WaybillScan({required String stage, required String label, required DateTime at, String? place}) =
      _WaybillScan;
  factory WaybillScan.fromJson(Map<String, dynamic> json) => _$WaybillScanFromJson(json);
}

@freezed
abstract class WaybillTracking with _$WaybillTracking {
  const factory WaybillTracking({
    required String trackingCode,
    @Default('') String origin,
    @Default('') String destination,
    @Default('') String label,
    @Default(0) int step,
    @Default(<String>[]) List<String> steps,
    @Default('') String etaText,
    @Default('door') String lastMile,
    @Default(<WaybillScan>[]) List<WaybillScan> milestones,
    @Default(false) bool delivered,
  }) = _WaybillTracking;
  factory WaybillTracking.fromJson(Map<String, dynamic> json) => _$WaybillTrackingFromJson(json);
}

// ------------------------------------------------------------------------------------------ growth (phase 4)

@freezed
abstract class PlusPlan with _$PlusPlan {
  const factory PlusPlan({
    @Default(true) bool enabled,
    required int priceKobo,
    @Default(0) int vatKobo,
    @Default(30) int periodDays,
    @Default(0) int freeDeliveryMinSubtotalKobo,
    @Default(0) int serviceFeeDiscountBps,
    @Default(1) int pointsMultiplier,
    @Default(<String>[]) List<String> benefits,
  }) = _PlusPlan;
  factory PlusPlan.fromJson(Map<String, dynamic> json) => _$PlusPlanFromJson(json);
}

@freezed
abstract class PlusMembership with _$PlusMembership {
  const factory PlusMembership({
    @Default('active') String status,
    required DateTime paidThrough,
    @Default('') String paidThroughText,
    @Default(0) int daysLeft,
    @Default(false) bool canRenew,
    @Default(0) int periods,
    @Default(0) int savingsKobo,
  }) = _PlusMembership;
  factory PlusMembership.fromJson(Map<String, dynamic> json) => _$PlusMembershipFromJson(json);
}

@freezed
abstract class PlusOverview with _$PlusOverview {
  const factory PlusOverview({required PlusPlan plan, @Default(false) bool member, PlusMembership? membership}) =
      _PlusOverview;
  factory PlusOverview.fromJson(Map<String, dynamic> json) => _$PlusOverviewFromJson(json);
}

@freezed
abstract class RewardVoucher with _$RewardVoucher {
  const factory RewardVoucher({
    required String code,
    @Default('') String description,
    required int valueKobo,
    @Default(0) int minSubtotalKobo,
    DateTime? endsAt,
    @Default('points') String source,
  }) = _RewardVoucher;
  factory RewardVoucher.fromJson(Map<String, dynamic> json) => _$RewardVoucherFromJson(json);
}

@freezed
abstract class PointsEntry with _$PointsEntry {
  const factory PointsEntry({
    required String id,
    required String kind,
    required int points,
    String? orderId,

    /// Which order it was, as people know it: its code, and the shop (null for a package).
    String? orderCode,
    String? shop,
    String? voucherCode,
    @Default('') String note,
    required DateTime at,
  }) = _PointsEntry;
  factory PointsEntry.fromJson(Map<String, dynamic> json) => _$PointsEntryFromJson(json);
}

@freezed
abstract class RewardsRedeem with _$RewardsRedeem {
  const factory RewardsRedeem({
    @Default(true) bool enabled,
    @Default(500) int stepPoints,
    @Default(50000) int stepValueKobo,
    @Default(0) int redeemablePoints,
    @Default(0) int pointsToNext,
    @Default(0) int minSubtotalKobo,
    @Default(90) int validDays,
  }) = _RewardsRedeem;
  factory RewardsRedeem.fromJson(Map<String, dynamic> json) => _$RewardsRedeemFromJson(json);
}

@freezed
abstract class RewardsReferral with _$RewardsReferral {
  const factory RewardsReferral({
    @Default(true) bool enabled,
    @Default('') String code,
    @Default(0) int friendGetsKobo,
    @Default(0) int youGetKobo,
    @Default(0) int minSubtotalKobo,
    @Default(0) int friendsRewarded,
    @Default(false) bool applied,
    @Default(false) bool canApply,
    @Default('') String shareText,
    /// Who gets what and how many friends count in a month, ready to show; empty from an older server.
    @Default('') String terms,
  }) = _RewardsReferral;
  factory RewardsReferral.fromJson(Map<String, dynamic> json) => _$RewardsReferralFromJson(json);
}

/// How points are earned, as the Command Centre sets it.
@freezed
abstract class RewardsEarn with _$RewardsEarn {
  const factory RewardsEarn({
    @JsonKey(name: 'points_per_100_naira') @Default(1) int pointsPer100Naira,
    @Default(1) int plusMultiplier,
    @Default(false) bool member,
  }) = _RewardsEarn;
  factory RewardsEarn.fromJson(Map<String, dynamic> json) => _$RewardsEarnFromJson(json);
}

@freezed
abstract class RewardsOverview with _$RewardsOverview {
  const factory RewardsOverview({
    @Default(0) int points,
    @Default(0) int lifetimePoints,
    @Default(0) int pointsValueKobo,
    @Default(RewardsEarn()) RewardsEarn earn,
    required RewardsRedeem redeem,
    required RewardsReferral referral,
    @Default(<RewardVoucher>[]) List<RewardVoucher> vouchers,
    @Default(<PointsEntry>[]) List<PointsEntry> history,
  }) = _RewardsOverview;
  factory RewardsOverview.fromJson(Map<String, dynamic> json) => _$RewardsOverviewFromJson(json);
}

@freezed
abstract class GroupMemberView with _$GroupMemberView {
  const factory GroupMemberView({
    required String uid,
    required String name,
    @Default(false) bool isHost,
    @Default(false) bool me,
    @Default(false) bool ready,
    @Default(0) int items,
    @Default(0) int itemsKobo,
  }) = _GroupMemberView;
  factory GroupMemberView.fromJson(Map<String, dynamic> json) => _$GroupMemberViewFromJson(json);
}

@freezed
abstract class GroupLineView with _$GroupLineView {
  const factory GroupLineView({
    required String id,
    required String memberUid,
    @Default('') String member,
    required String itemId,
    required String name,
    required int quantity,
    @Default(<OptionSelection>[]) List<OptionSelection> selections,
    @Default(<String>[]) List<String> options,
    String? notes,
    @Default(0) int lineTotalKobo,
    String? problem,

    /// On the reader's own items: what in them they told their account that they are allergic to.
    @Default(<String>[]) List<String> allergies,
  }) = _GroupLineView;
  factory GroupLineView.fromJson(Map<String, dynamic> json) => _$GroupLineViewFromJson(json);
}

@freezed
abstract class GroupShareView with _$GroupShareView {
  const factory GroupShareView({
    required String uid,
    required String name,
    @Default(false) bool me,
    @Default(0) int itemsKobo,
    required int amountKobo,
    @Default('unpaid') String status,
    @Default(false) bool paidByHost,
  }) = _GroupShareView;
  factory GroupShareView.fromJson(Map<String, dynamic> json) => _$GroupShareViewFromJson(json);
}

@freezed
abstract class GroupOrderRef with _$GroupOrderRef {
  const factory GroupOrderRef({
    required String id,
    @Default('') String shortCode,
    required String status,
    @Default(0) int totalKobo,

    /// What the total is made of: the things and every fee.
    PriceBreakdown? breakdown,

    /// Where the order is, in the words for customers, and when it arrives (null when it is over). For everybody in the
    /// group: only the host can open the order itself.
    OrderProgress? progress,
    DateTime? estimatedDeliveryAt,
  }) = _GroupOrderRef;
  factory GroupOrderRef.fromJson(Map<String, dynamic> json) => _$GroupOrderRefFromJson(json);
}

@freezed
abstract class GroupMyShare with _$GroupMyShare {
  const factory GroupMyShare({required int amountKobo, @Default(0) int itemsKobo, @Default('unpaid') String status}) =
      _GroupMyShare;
  factory GroupMyShare.fromJson(Map<String, dynamic> json) => _$GroupMyShareFromJson(json);
}

@freezed
abstract class GroupRestaurant with _$GroupRestaurant {
  const factory GroupRestaurant({required String id, required String name}) = _GroupRestaurant;
  factory GroupRestaurant.fromJson(Map<String, dynamic> json) => _$GroupRestaurantFromJson(json);
}

@freezed
abstract class GroupOrder with _$GroupOrder {
  const factory GroupOrder({
    required String id,
    required String code,
    required String status,
    @Default('each') String splitMode,
    @Default(false) bool isHost,
    @Default('') String hostName,
    required GroupRestaurant restaurant,
    @Default('food') String vertical,
    @Default('delivery') String fulfillment,
    String? deliveryArea,
    @Default(<GroupMemberView>[]) List<GroupMemberView> members,
    @Default(10) int maxMembers,
    @Default(<GroupLineView>[]) List<GroupLineView> lines,
    @Default(0) int estimatedItemsKobo,
    DateTime? expiresAt,
    GroupOrderRef? order,
    @Default(0) int totalKobo,
    @Default(<GroupShareView>[]) List<GroupShareView> shares,
    GroupMyShare? myShare,
    @Default(0) int paidKobo,
    @Default(0) int remainingKobo,
    DateTime? payBy,
    @Default(false) bool canPay,
    @Default(false) bool canCoverRest,
    String? cancelReason,
  }) = _GroupOrder;
  factory GroupOrder.fromJson(Map<String, dynamic> json) => _$GroupOrderFromJson(json);
}

/// Shown on group cards and screens: what the group is waiting for, and where its order is once that is paid.
String groupStatusLabel(GroupOrder g) => switch (g.status) {
      'open' => 'Collecting orders',
      'locked' => 'Cart locked by the host',
      'cancelled' => 'Cancelled',
      'expired' => 'Expired',
      _ when groupIsUnpaid(g) => g.splitMode == 'host' ? 'Waiting for the host to pay' : 'Waiting for everyone to pay',
      _ => g.order?.progress?.label ?? g.order?.status.replaceAll('_', ' ') ?? 'Order placed',
    };

/// The order is placed, and nobody, or not everybody, has paid for it yet.
bool groupIsUnpaid(GroupOrder g) => const ['draft', 'pending_payment'].contains(g.order?.status);

// ------------------------------------------------------------------------------------------ WhatsApp (phase 5)

@freezed
abstract class WhatsAppStatus with _$WhatsAppStatus {
  const factory WhatsAppStatus({
    @Default(false) bool enabled,
    @Default(false) bool linked,
    String? number,
    DateTime? linkedAt,
    @Default('') String businessNumber,
    String? chatLink,
  }) = _WhatsAppStatus;
  factory WhatsAppStatus.fromJson(Map<String, dynamic> json) => _$WhatsAppStatusFromJson(json);
}

@freezed
abstract class WhatsAppLinkCode with _$WhatsAppLinkCode {
  const factory WhatsAppLinkCode({
    required String code,
    required DateTime expiresAt,
    @Default('') String businessNumber,
    required String waLink,
  }) = _WhatsAppLinkCode;
  factory WhatsAppLinkCode.fromJson(Map<String, dynamic> json) => _$WhatsAppLinkCodeFromJson(json);
}

/// A payment for Yummy Chops Plus or a share of a group order, made on the payment page at [authorizationUrl].
@freezed
abstract class StartedPayment with _$StartedPayment {
  const factory StartedPayment({
    required String reference,
    required String provider,
    required String authorizationUrl,
    required int amountKobo,
  }) = _StartedPayment;
  factory StartedPayment.fromJson(Map<String, dynamic> json) => _$StartedPaymentFromJson(json);
}

@freezed
abstract class Tracking with _$Tracking {
  const factory Tracking({
    required String status,
    String? riderName,
    GeoPoint? riderLocation,
    int? etaMinutes,
    DateTime? estimatedDeliveryAt,
  }) = _Tracking;
  factory Tracking.fromJson(Map<String, dynamic> json) => _$TrackingFromJson(json);
}

@freezed
abstract class DeliveryOffer with _$DeliveryOffer {
  const factory DeliveryOffer({
    required String id,
    required String orderId,
    required String restaurantName,

    /// Where the job starts, as the server words it in its notice ("Pickup at Suya Lane"); empty on older servers.
    @Default('') String job,
    /// How far the rider is from it; null when nobody knows where they are.
    double? distanceToRestaurantKm,
    required int payoutKobo,
    required DateTime expiresAt,
    required GeoPoint pickup,
    GeoPoint? dropoff,
    String? dropoffArea,
    /// Every order this offer covers: one for a normal job, several for a mixed cart (one trip, one rider).
    @Default(<String>[]) List<String> tripOrderIds,
    /// The places to collect from (one per order of the trip).
    @Default(<OfferPickup>[]) List<OfferPickup> pickups,
    /// Seconds left when the API answered, by the server's clock (apps count down from it; null on older servers).
    int? expiresInSeconds,
  }) = _DeliveryOffer;
  factory DeliveryOffer.fromJson(Map<String, dynamic> json) => _$DeliveryOfferFromJson(json);
}

/// One place an offer collects from.
@freezed
abstract class OfferPickup with _$OfferPickup {
  const factory OfferPickup({
    required String orderId,
    @Default('') String name,
    String? address,
    GeoPoint? location,
  }) = _OfferPickup;
  factory OfferPickup.fromJson(Map<String, dynamic> json) => _$OfferPickupFromJson(json);
}

/// Something the rider collects at a shop: quantity × name, with the options chosen.
@freezed
abstract class TripItem with _$TripItem {
  const factory TripItem({
    required String name,
    @Default(1) int quantity,
    @Default(<String>[]) List<String> options,
  }) = _TripItem;
  factory TripItem.fromJson(Map<String, dynamic> json) => _$TripItemFromJson(json);
}

/// A stop of the rider's planned trip: a shop to collect from (`kind: 'pickup'`, one order) or the customer
/// (`kind: 'dropoff'`, every order of the trip).
@freezed
abstract class TripStop with _$TripStop {
  const TripStop._();
  const factory TripStop({
    required String kind,
    String? orderId,
    @Default(<String>[]) List<String> orderIds,
    String? shortCode,
    @Default('') String name,
    String? vertical,
    String? address,
    GeoPoint? location,
    String? phone,
    @Default(<TripItem>[]) List<TripItem> items,
    String? status,
    @Default(false) bool ready,
    /// Whether the rider can take it with them now. Null from a server that does not say; then [ready] counts.
    bool? canCollect,
    /// When the shop said it would be ready.
    DateTime? readyBy,
    /// The rider is, or was, there.
    @Default(false) bool arrived,
    @Default(false) bool done,
    /// At the customer's: the estate, "House, block, floor or flat", and "Gate or entrance".
    String? estate,
    String? building,
    String? gate,
    String? instructions,
    double? legKm,
    int? legMinutes,
  }) = _TripStop;
  factory TripStop.fromJson(Map<String, dynamic> json) => _$TripStopFromJson(json);

  bool get isPickup => kind == 'pickup';
}

/// The rider's current work as one trip: shops in the planned (fastest) order, then the customer.
@freezed
abstract class RiderTrip with _$RiderTrip {
  const factory RiderTrip({
    required String tripId,
    @Default(<String>[]) List<String> orderIds,
    @Default(<TripStop>[]) List<TripStop> stops,
    @Default(0) int nextStop,
    double? totalKm,
    int? totalMinutes,
    String? routeSource,
    String? navigationUrl,
    int? payoutKobo,
  }) = _RiderTrip;
  factory RiderTrip.fromJson(Map<String, dynamic> json) => _$RiderTripFromJson(json);
}

@freezed
abstract class RiderProfile with _$RiderProfile {
  const factory RiderProfile({
    required String uid,
    required String name,
    @Default('motorcycle') String vehicle,
    @Default('pending') String status,
    @Default(false) bool isOnline,
    @Default(5) double rating,
    /// How many customers rated them. Before the first one [rating] is 5, which nobody gave.
    @Default(0) int ratingCount,
    @Default(<String>[]) List<String> activeOrderIds,
    @Default(0) int completedDeliveries,
  }) = _RiderProfile;
  factory RiderProfile.fromJson(Map<String, dynamic> json) => _$RiderProfileFromJson(json);
}

@freezed
abstract class Earnings with _$Earnings {
  const factory Earnings({
    required int balanceKobo,
    required int pendingPayoutsKobo,
    required int availableKobo,
    required int deliveriesCompleted,
    // The generated name would be `earned_last7_days_kobo`; the API sends `earned_last_7_days_kobo`.
    @JsonKey(name: 'earned_last_7_days_kobo') required int earnedLast7DaysKobo,
    /// The account withdrawals are paid into; null until the rider has given one.
    RiderBank? bank,
    /// The latest withdrawals, newest first.
    @Default(<RiderPayout>[]) List<RiderPayout> payouts,
  }) = _Earnings;
  factory Earnings.fromJson(Map<String, dynamic> json) => _$EarningsFromJson(json);
}

/// The bank account a rider is paid into, as they see it (never the whole number).
@freezed
abstract class RiderBank with _$RiderBank {
  const factory RiderBank({
    required String bankCode,
    required String bankName,
    required String accountName,
    required String accountLast4,
  }) = _RiderBank;
  factory RiderBank.fromJson(Map<String, dynamic> json) => _$RiderBankFromJson(json);
}

/// A withdrawal: `requested`, then `paid` or `rejected`.
@freezed
abstract class RiderPayout with _$RiderPayout {
  const factory RiderPayout({
    required String id,
    required int amountKobo,
    required String status,
    required DateTime requestedAt,
    DateTime? paidAt,
    String? bankName,
    String? accountLast4,
  }) = _RiderPayout;
  factory RiderPayout.fromJson(Map<String, dynamic> json) => _$RiderPayoutFromJson(json);
}

/// A bank to choose from, with the code the payment provider knows it by.
@freezed
abstract class BankOption with _$BankOption {
  const factory BankOption({
    required String code,
    required String name,

    /// The short names that people know it by ("GTB", "UBA"), for a search.
    @Default(<String>[]) List<String> also,
  }) = _BankOption;
  factory BankOption.fromJson(Map<String, dynamic> json) => _$BankOptionFromJson(json);
}

@freezed
abstract class ChatApproval with _$ChatApproval {
  const factory ChatApproval({
    required String tool,
    required String toolCallId,
    @Default(<String, dynamic>{}) Map<String, dynamic> preview,
  }) = _ChatApproval;
  factory ChatApproval.fromJson(Map<String, dynamic> json) => _$ChatApprovalFromJson(json);
}

@freezed
abstract class ChatResponse with _$ChatResponse {
  const factory ChatResponse({
    required String threadId,
    required String status,
    String? reply,
    String? agent,
    @Default(<Map<String, dynamic>>[]) List<Map<String, dynamic>> cards,
    ChatApproval? approval,
  }) = _ChatResponse;
  factory ChatResponse.fromJson(Map<String, dynamic> json) => _$ChatResponseFromJson(json);
}


// ------------------------------------------------------------------------------------- multi-service
@freezed
abstract class PromoBadge with _$PromoBadge {
  const factory PromoBadge({
    required String code,
    required String label,

    /// What the things of an order have to cost for it, before delivery and fees (0: any amount).
    @Default(0) int minSubtotalKobo,
  }) = _PromoBadge;
  factory PromoBadge.fromJson(Map<String, dynamic> json) => _$PromoBadgeFromJson(json);
}

/// A Yummy Chops service: food (Order Food), pharmacy, beauty (Beauty & Skin Care), grocery (Shop & Groceries),
/// market (Buy Foodstuff) or parcel (Package Delivery): the home-screen bubbles.
@freezed
abstract class ServiceInfo with _$ServiceInfo {
  const factory ServiceInfo({
    required String id,
    required String name,
    @Default('') String tagline,
    @Default(true) bool available,
    int? merchants,
    @Default(<String>[]) List<String> options,
    @Default(<String>[]) List<String> comingSoon,
    @Default(<String>[]) List<String> cities,
  }) = _ServiceInfo;
  factory ServiceInfo.fromJson(Map<String, dynamic> json) => _$ServiceInfoFromJson(json);
}

@freezed
abstract class BrowseCategory with _$BrowseCategory {
  const factory BrowseCategory({required String id, required String name, @Default('') String emoji, @Default(0) int merchants}) =
      _BrowseCategory;
  factory BrowseCategory.fromJson(Map<String, dynamic> json) => _$BrowseCategoryFromJson(json);
}

/// A neighbourhood with an approximate centre, used for addresses without a map pin.
@freezed
abstract class PlaceArea with _$PlaceArea {
  const factory PlaceArea({required String name, required String city, required double lat, required double lng}) = _PlaceArea;
  factory PlaceArea.fromJson(Map<String, dynamic> json) => _$PlaceAreaFromJson(json);
}

@freezed
abstract class ParcelStop with _$ParcelStop {
  const factory ParcelStop({
    required String name,
    required String phone,
    required String line1,
    String? area,
    @Default('Lagos') String city,
    required GeoPoint location,
    String? instructions,
  }) = _ParcelStop;
  factory ParcelStop.fromJson(Map<String, dynamic> json) => _$ParcelStopFromJson(json);
}

@freezed
abstract class ParcelDetails with _$ParcelDetails {
  const factory ParcelDetails({
    required ParcelStop pickup,
    required ParcelStop dropoff,
    @Default('small') String size,
    @Default('other') String category,
    @Default('') String description,
    @Default('lagos') String city,
  }) = _ParcelDetails;
  factory ParcelDetails.fromJson(Map<String, dynamic> json) => _$ParcelDetailsFromJson(json);
}

@freezed
abstract class ParcelQuote with _$ParcelQuote {
  const factory ParcelQuote({
    required String id,
    required ParcelDetails details,
    required PriceBreakdown breakdown,
    required double distanceKm,
    required int etaMinutes,
    required DateTime estimatedDeliveryAt,
    DateTime? scheduledFor,
    required DateTime expiresAt,
  }) = _ParcelQuote;
  factory ParcelQuote.fromJson(Map<String, dynamic> json) => _$ParcelQuoteFromJson(json);
}

@freezed
abstract class VerticalSpend with _$VerticalSpend {
  const factory VerticalSpend({@Default(0) int orders, @Default(0) int spentKobo}) = _VerticalSpend;
  factory VerticalSpend.fromJson(Map<String, dynamic> json) => _$VerticalSpendFromJson(json);
}

@freezed
abstract class FavouriteMerchant with _$FavouriteMerchant {
  const factory FavouriteMerchant({required String id, required String name, @Default(0) int orders}) = _FavouriteMerchant;
  factory FavouriteMerchant.fromJson(Map<String, dynamic> json) => _$FavouriteMerchantFromJson(json);
}

/// Totals across a customer's paid orders (net of refunds), from /v1/me/order-summary.
@freezed
abstract class OrderSummary with _$OrderSummary {
  const factory OrderSummary({
    @Default(0) int ordersCount,
    @Default(0) int completedCount,
    @Default(0) int inProgressCount,
    @Default(0) int totalSpentKobo,
    @Default(0) int thisMonthSpentKobo,
    @Default(0) int refundedKobo,
    @Default(<String, VerticalSpend>{}) Map<String, VerticalSpend> byVertical,
    FavouriteMerchant? favouriteMerchant,
  }) = _OrderSummary;
  factory OrderSummary.fromJson(Map<String, dynamic> json) => _$OrderSummaryFromJson(json);
}

@freezed
abstract class SupportContacts with _$SupportContacts {
  const factory SupportContacts({
    @Default('') String whatsapp,
    @Default('') String phone,
    @Default('') String email,
    @Default('') String hours,
    @Default(true) bool placeholders,
  }) = _SupportContacts;
  factory SupportContacts.fromJson(Map<String, dynamic> json) => _$SupportContactsFromJson(json);
}

/// One thing bought, as a receipt prints it (ADR-0019).
@freezed
abstract class ReceiptLine with _$ReceiptLine {
  const factory ReceiptLine({
    required String name,
    @Default(1) int quantity,
    @Default(0) int amountKobo,
    @Default([]) List<String> details,
  }) = _ReceiptLine;
  factory ReceiptLine.fromJson(Map<String, dynamic> json) => _$ReceiptLineFromJson(json);
}

/// A fee, tax or discount row of a receipt; a discount is negative.
@freezed
abstract class ReceiptCharge with _$ReceiptCharge {
  const factory ReceiptCharge({required String label, @Default(0) int amountKobo}) = _ReceiptCharge;
  factory ReceiptCharge.fromJson(Map<String, dynamic> json) => _$ReceiptChargeFromJson(json);
}

/// What the customer paid for one order. [saved] is true once they have printed it (kept under "My receipts").
@freezed
abstract class Receipt with _$Receipt {
  const factory Receipt({
    required String id,
    required String number,
    required String orderId,
    @Default('') String orderCode,
    String? customerName,
    @Default('food') String service,
    @Default('') String serviceName,
    @Default('') String seller,
    @Default('') String sellerAddress,
    @Default([]) List<String> summary,
    @Default([]) List<ReceiptLine> lines,
    @Default([]) List<ReceiptCharge> charges,
    @Default(0) int totalKobo,
    @Default(0) int savingsKobo,
    @Default(0) int refundedKobo,
    @Default('') String paidWith,
    String? paymentReference,
    DateTime? paidAt,
    DateTime? orderedAt,
    DateTime? issuedAt,
    DateTime? printedAt,
    @Default(0) int printCount,
    @Default(false) bool saved,
  }) = _Receipt;
  factory Receipt.fromJson(Map<String, dynamic> json) => _$ReceiptFromJson(json);
}
