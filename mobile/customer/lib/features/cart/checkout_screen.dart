import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../shops.dart' show possibleWay;
import '../../ui/gm_map.dart';
import '../../ui/payment_picker.dart';
import '../../widgets.dart' show WholeText;
import '../location/address_fields.dart';
import '../location/address_picker.dart';
import '../orders/payment_watch.dart';
import 'cart_controller.dart';
import 'contact_phone.dart';
import 'widgets/cart_widgets.dart';
import 'widgets/checkout_sheets.dart';
import 'widgets/order_summary.dart';
import 'widgets/sold_out_choice.dart';

/// What was ordered when paying did not get through is off, because they chose something else since.
const calledOffNotice = 'We cancelled the order that was not paid. Nothing was charged.';

/// Paying did not get through, and by the time they tried again the order was off.
const notPaidInTimeNotice =
    'This order was not paid in time, so it is cancelled. Check the new price and order again. Nothing was charged.';

/// What was ordered here was paid on another phone or on the website: its page opens.
const paidAlreadyNotice = 'You have paid for this order already.';

/// What became of an order that was made at checkout. [gone]: it is off already, or was never made.
enum _Became { unpaid, paid, gone }

/// Checkout for the whole cart: each shop becomes its own order (one quote per shop) and one payment covers them
/// all (`POST /v1/checkouts`, ADR-0030). The price is asked for by itself whenever something it depends on
/// changes (address, delivery or pickup, time, voucher, the cart, what happens when something is sold out).
class CheckoutScreen extends ConsumerStatefulWidget {
  const CheckoutScreen({super.key});

  /// How long checkout waits after a change before asking for the price (typing a street asks once, at the end).
  static const quoteDelay = Duration(milliseconds: 600);

  /// "Far from current location": the delivery address is further than this from the phone.
  static const farKm = 1.0;

  /// The most orders (one for each shop) that one payment can cover.
  static const maxShops = 10;

  @override
  ConsumerState<CheckoutScreen> createState() => _CheckoutScreenState();
}

class _CheckoutScreenState extends ConsumerState<CheckoutScreen> {
  final _line1 = TextEditingController();
  final _voucher = TextEditingController();

  /// How they want to get it. With a shop that does not have this way it goes the other one ([_fulfillment]).
  String _wanted = 'delivery';

  /// What each shop (by its id) says about itself on its menu, which the cart has read. One that is missing may do both.
  final _shopCards = <String, RestaurantCard>{};

  /// Applied voucher code ('' = none): typing in the field changes nothing until "Apply".
  String _appliedVoucher = '';

  /// The number the rider calls, as typed. Required for delivery (the rider must be able to reach the customer);
  /// filled in from the address, the number used last time, the Home address or the account.
  String? _phone;
  String? _allergies;

  /// For the rider; sent as the address's instructions. Null: as they are on the address. '': none.
  String? _instructions;

  /// The way to the door, for this order. Null: as it is on the address.
  Door? _door;

  /// What they chose here for when something is sold out. Null: as the last time, which the price says ([_soldOutNow]).
  String? _ifSoldOut;
  String? _soldOutNow;

  /// A later time for the order (UTC); null = as soon as possible.
  DateTime? _scheduledFor;
  bool _optionsOpen = false;
  bool _promoOpen = false;

  /// Exact address from the map picker (search, GPS or a saved address). Without it the neighbourhood centre is used.
  PickedAddress? _picked;

  /// The street field shows when there is no exact address yet, or the GPS found only the neighbourhood.
  bool _needsStreet = true;
  bool _locating = false;

  /// How often they have chosen an address themselves.
  int _addressesChosen = 0;

  /// Why "Use my current location" did not work (shown by the address).
  String? _addressError;

  /// Where the phone is, when known (a GPS fix from "Use my current location", or location already allowed).
  GeoPoint? _here;

  /// One price per shop in the cart, in the cart's shop order. Null while there is none (being asked, or missing).
  List<(CartShop, Quote)>? _quotes;
  bool _quoting = false;

  /// Why there is no price, and the shop that gives none.
  (ApiException, CartShop)? _quoteProblem;
  ApiException? _payProblem;
  bool _busy = false;
  Timer? _debounce;

  /// Only the latest request for a price is shown: an older answer arriving late is ignored.
  int _quoteRound = 0;

  /// One key per shop's order; it is renewed by itself for a new price.
  final _orderKeys = <String, IdempotencyKey>{};

  /// The price and the order (its id) of every shop (by its id) that was ordered from when paying did not get through.
  /// Without an id nobody knows whether it was made: the answer did not arrive. Paying again goes on with them, also when
  /// another shop needs a new price. As soon as they choose something else these are called off: nobody gets a thing
  /// twice, and nothing waits for a payment on Orders.
  final _placed = <String, (Quote, String?)>{};

  /// By the price they were made for, the orders to call off before there is a new one (an order that is not paid holds on
  /// to the voucher), with the reason for our team.
  final _unwanted = <String, ({String shop, String? order, String why})>{};

  /// What they were ordered with: this page may be gone when they are called off.
  GudMealApi? _orderedWith;

  /// For the one payment of these orders.
  final _checkoutKey = IdempotencyKey('checkout');

  @override
  void initState() {
    super.initState();
    final user = ref.read(authRepositoryProvider).currentUser;
    _phone = initialContactPhone(remembered: ref.read(contactPhoneStoreProvider).phoneFor(user?.uid), account: user?.phone);
    _readWays();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _getQuote();
      _fromAddressBook();
    });
  }

  /// How the shops hand over. A menu that is still on its way may change it, and the price with it.
  void _readWays() {
    for (final shop in ref.read(cartProvider).shops) {
      final menu = restaurantDetailProvider(shop.restaurantId);
      if (!ref.read(menu.exists)) continue;
      if (ref.read(menu).value case final there?) {
        _shopCards[shop.restaurantId] = there.restaurant;
        continue;
      }
      ref.read(menu.future).then((there) {
        if (!mounted || _busy) return;
        final before = _fulfillment;
        setState(() => _shopCards[shop.restaurantId] = there.restaurant);
        if (_fulfillment != before) _changed(now: true);
      }, onError: (_) {});
    }
  }

  /// The saved addresses fill in what is still empty, as on the website: delivery starts at the first saved address
  /// (not the neighbourhood centre) unless the customer has typed a street or picked an address meanwhile; and with no
  /// number on this phone or the account, that address's number or the Home address's is used.
  Future<void> _fromAddressBook() async {
    List<DeliveryAddress> saved;
    try {
      saved = await ref.read(addressesProvider.future);
    } catch (_) {
      return;
    }
    if (!mounted || saved.isEmpty || _busy) return; // nothing changes while it is being ordered
    var changed = false;
    if (_picked == null && _line1.text.trim().isEmpty) {
      final first = saved.first;
      _picked = PickedAddress(address: first, serviceable: true); // as when it is chosen in the address picker
      _line1.text = first.line1;
      _needsStreet = false;
      changed = true;
    }
    if (_phone == null) {
      final phone = initialContactPhone(address: _picked?.address, saved: saved);
      if (phone != null) {
        _phone = phone;
        changed = true;
      }
    }
    if (changed) _changed(now: true); // the address and the number go on the quote
  }

  /// The number in E.164 (+234...), or null while it is missing or not a Nigerian phone number.
  String? get _contactPhone => riderContactPhone(_phone);

  /// Delivery needs a number the rider can call; pickup does not.
  bool get _phoneOk => _fulfillment != 'delivery' || _contactPhone != null;

  /// What is wrong with the phone number, or null. A delivery waits for it. An order that they collect goes without one.
  String? get _phoneProblem {
    if (_contactPhone != null) return null;
    if ((_phone ?? '').trim().isNotEmpty) return invalidPhoneMessage;
    return _phoneOk ? null : missingPhoneMessage;
  }

  @override
  void dispose() {
    _debounce?.cancel();
    if (!_busy) _callOffLater('Not paid at checkout'); // they leave without paying
    _line1.dispose();
    _voucher.dispose();
    super.dispose();
  }

  /// Something the price depends on changed: the old price is gone, a new one is asked for shortly.
  void _changed({bool now = false}) {
    _debounce?.cancel();
    _quoteRound++;
    _giveUp('Changed before it was paid');
    setState(() {
      _quotes = null;
      _quoteProblem = null;
      _payProblem = null;
    });
    if (now) {
      _getQuote();
    } else {
      _debounce = Timer(CheckoutScreen.quoteDelay, _getQuote);
    }
  }

  /// One tap: the phone's GPS position becomes the delivery address (the server finds the street, or the
  /// nearest neighbourhood when it has no street for that spot).
  Future<void> _useMyLocation() async {
    final before = _addressesChosen;
    setState(() {
      _locating = true;
      _addressError = null;
    });
    try {
      final here = await ref.read(customerLocationProvider).current();
      final lookup = await ref.read(apiProvider).reverseGeocode(here);
      if (!mounted) return;
      _here = here;
      if (_addressesChosen != before) return; // it took long, and they have chosen another address meanwhile
      if (!lookup.serviceable) {
        setState(() => _addressError = 'Yummy Chops does not deliver to where you are yet. Search for the address to deliver to.');
        return;
      }
      // Directions to another address don't lead here. Those typed before there was one stay.
      if (_picked != null) {
        _instructions = null;
        _door = null;
      }
      _picked = PickedAddress(
        address: lookup.toAddress(pin: here),
        serviceable: true,
        precise: lookup.place.isPrecise,
        placeId: lookup.place.placeId,
      );
      _line1.text = lookup.place.isPrecise ? lookup.place.formattedAddress : '';
      _needsStreet = !lookup.place.isPrecise;
      _changed(now: true);
    } on LocationUnavailable catch (e) {
      if (mounted) setState(() => _addressError = e.message);
    } on ApiException catch (e) {
      if (mounted) setState(() => _addressError = e.message);
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  /// The ways that every shop in the cart has.
  ({String way, Map<String, String> missing}) get _ways =>
      possibleWay(_wanted, [for (final shop in ref.read(cartProvider).shops) _shopCards[shop.restaurantId]]);

  /// 'delivery' or 'pickup': as they want it, or the only way that every shop has.
  String get _fulfillment => _ways.way;

  DeliveryAddress? get _address {
    if (_fulfillment == 'pickup') return null;
    final line1 = _line1.text.trim();
    if (line1.length < 3) return null;
    final area = ref.read(areaProvider);
    final address = _picked?.address ??
        DeliveryAddress(line1: line1, area: area.name, city: area.cityName, state: area.cityName, location: area.location);
    final instructions = _instructions ?? address.instructions;
    return address.withDoor(_door ?? address.door).copyWith(
          line1: line1,
          contactPhone: _contactPhone ?? address.contactPhone,
          instructions: instructions == '' ? null : instructions,
        );
  }

  Future<void> _pickAddress() async {
    final picked = await pickDeliveryAddress(context);
    if (picked == null || !mounted) return;
    _addressesChosen++;
    _picked = picked;
    _addressError = null;
    _line1.text = picked.address.line1;
    _needsStreet = false;
    // The new address brings its own directions.
    _instructions = null;
    _door = null;
    if (_phone == null && picked.address.contactPhone != null) _phone = picked.address.contactPhone;
    _changed(now: true);
  }

  /// A shop's lines, with the allergy note on one of them so the shop sees it.
  List<CartLine> _linesFor(CartShop shop) => withAllergies(shop.toLines(), _allergies);

  /// What the customer pays: every shop's total.
  int get _totalKobo => (_quotes ?? const <(CartShop, Quote)>[]).fold(0, (n, q) => n + q.$2.breakdown.totalKobo);

  Future<void> _getQuote() async {
    _debounce?.cancel();
    final shops = ref.read(cartProvider).shops;
    if (shops.isEmpty) return;
    final way = _fulfillment;
    final address = _address;
    if (way == 'delivery' && address == null) {
      if (_quoting) setState(() => _quoting = false);
      return;
    }
    final round = ++_quoteRound;
    setState(() {
      _quoting = true;
      _quoteProblem = null;
    });
    try {
      final api = ref.read(apiProvider);
      final quotes = <(CartShop, Quote)>[];
      for (final (i, shop) in shops.indexed) {
        try {
          if (i == 0) {
            final (:any, :paid) = await _callOff(api);
            if (!mounted) return;
            if (paid.isNotEmpty) return _paidAlready(paid);
            if (any) ScaffoldMessenger.maybeOf(context)?.showSnackBar(const SnackBar(content: Text(calledOffNotice)));
          }
          if (_placed[shop.restaurantId] case (final quote, _)?) {
            quotes.add((shop, quote)); // ordered already, for this price
            continue;
          }
          final q = await api.quote(
            restaurantId: shop.restaurantId,
            lines: _linesFor(shop),
            fulfillment: way,
            address: address,
            // A voucher is one discount: it goes with the first shop's order only.
            voucher: i == 0 && _appliedVoucher.isNotEmpty ? _appliedVoucher : null,
            scheduledFor: _scheduledFor,
            ifUnavailable: _ifSoldOut,
          );
          quotes.add((shop, q));
        } on ApiException catch (e) {
          if (!mounted || round != _quoteRound) return;
          setState(() => _quoteProblem = (_named(e, shop, shops.length), shop));
          return;
        }
      }
      if (!mounted || round != _quoteRound) return;
      setState(() {
        _quotes = quotes;
        _soldOutNow = quotes.first.$2.ifUnavailable;
      });
    } finally {
      if (mounted && round == _quoteRound) setState(() => _quoting = false);
    }
  }

  /// What the server says, with the shop it is about: when there are several, its own words often don't say which.
  static ApiException _named(ApiException e, CartShop shop, int shops) =>
      shops == 1 || e.status == 0 || e.message.contains(shop.restaurantName)
          ? e
          : ApiException(e.status, e.code, '${shop.restaurantName}: ${e.message}', e.details);

  /// "Far from current location": the phone knows where it is and the address is more than a kilometre away.
  bool get _far {
    final here = _here ?? ref.read(knownPositionProvider).asData?.value;
    final picked = _picked;
    if (_fulfillment != 'delivery' || here == null || picked == null) return false;
    return kmBetween(here, picked.address.location) > CheckoutScreen.farKm;
  }

  String get _payLabel => _quotes == null ? 'Pay to order' : 'Pay to order · ${formatNaira(_totalKobo)}';

  Future<void> _onPayPressed() async {
    if (ModalRoute.isCurrentOf(context) == false) return; // pressed twice: the question below is there already
    if (_far) {
      final choice = await showFarAddressSheet(context, address: _address ?? _picked!.address, payLabel: _payLabel);
      if (!mounted || choice == null) return;
      if (choice == FarAddressChoice.edit) {
        await _pickAddress();
        return;
      }
    }
    await _pay();
  }

  Future<void> _pay() async {
    final quotes = _quotes;
    if (quotes == null || _busy || !_phoneOk) return;
    setState(() {
      _busy = true;
      _payProblem = null;
    });
    // Read now: once the orders are placed the cart must be emptied and Orders refreshed even if this screen has
    // gone in the meantime (a `ref` can no longer be used then). A cart left full would place the orders again.
    final container = ProviderScope.containerOf(context, listen: false);
    final api = ref.read(apiProvider);
    _orderedWith = api;
    try {
      final phone = _contactPhone;
      // One order per shop. Each key goes with its price and this phone number: a retry keeps it, a changed
      // order gets a new one.
      final ids = <String>[];
      for (final (shop, quote) in quotes) {
        var id = _placed[shop.restaurantId]?.$2;
        if (id == null) {
          _placed[shop.restaurantId] = (quote, null); // before it is sent: the answer may get lost
          try {
            final order = await _orderKeys
                .putIfAbsent(shop.restaurantId, () => IdempotencyKey('order'))
                .send((quote.id, phone), (key) => api.createOrder(quote.id, key, contactPhone: phone));
            id = order.id;
            _placed[shop.restaurantId] = (quote, id);
          } on ApiException catch (e) {
            if (e.isFinalAnswer) _placed.remove(shop.restaurantId); // no order was made
            throw _named(e, shop, quotes.length);
          }
        }
        ids.add(id);
      }
      // ONE payment for every shop's order.
      final checkout = await _checkoutKey.send(ids.join(','), (key) => api.checkoutMany(ids, key));
      _placed.clear(); // from here on they are on Orders
      container.read(cartProvider.notifier).clear();
      // The new orders are on Orders straight away (an earlier, empty list is not kept).
      container.invalidate(myOrdersProvider);
      container.invalidate(orderSummaryProvider);
      container.invalidate(profileChoicesProvider); // what happens when something is sold out is remembered there
      // A voucher used here is used up: it is no longer offered at the next checkout.
      if (_appliedVoucher.isNotEmpty) container.invalidate(myVouchersProvider);
      if (phone != null && mounted) {
        unawaited(rememberContactPhone(ref, phone, deliveredTo: _fulfillment == 'delivery' ? _picked?.address : null));
      }
      // Provider-hosted payment page, inside the app: card data never touches the app. The order screen behind it
      // asks the server about the reference every 2 s, which marks every order of this payment paid, then closes
      // the page by itself.
      try {
        await container.read(paymentPageProvider).open(Uri.parse(checkout.authorizationUrl));
      } catch (_) {
        // The page could not open (no browser component): the orders are placed and the order screen offers to pay.
      }
      if (mounted) context.go('/orders/${ids.first}?ref=${checkout.reference}${ids.length > 1 ? '&many=1' : ''}');
    } on ApiException catch (e) {
      // Nothing was paid, and the cart is still full: they order from it again, so what was just ordered must not wait
      // for a payment on Orders, nor hold on to the voucher.
      if (e.isNoLongerAvailable) {
        _callOffLater('Sold out before it was paid');
      } else if (!mounted) {
        _callOffLater('Not paid at checkout');
      }
      final (:tooLate, :paid) = e.code == 'invalid_transition'
          ? await _whatBecame(api)
          : (tooLate: false, paid: const <String, String>{});
      if (!mounted) return;
      if (paid.isNotEmpty) return _paidAlready(paid);
      setState(() {
        _payProblem = tooLate ? ApiException(e.status, e.code, notPaidInTimeNotice) : e;
        // Nobody can pay this price any more.
        if (tooLate || e.needsNewQuote || e.isNoLongerAvailable) _quotes = null;
      });
      // The price is no longer held: a new one is asked for straight away (the message stays). A shop that was ordered
      // from already keeps its price and its order.
      if (tooLate || e.needsNewQuote) unawaited(_getQuote());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Nobody will pay for what was ordered so far: it is to be called off, because of [why].
  void _giveUp(String why) {
    for (final MapEntry(key: shop, value: (quote, order)) in _placed.entries) {
      _unwanted[quote.id] = (shop: shop, order: order, why: why);
    }
    _placed.clear();
  }

  /// Calls off what nobody wants any more; says whether there was any, and the orders (by their shop) that they have paid
  /// for after all: those are left alone.
  Future<({bool any, Map<String, String> paid})> _callOff(GudMealApi api) async {
    var any = false;
    final paid = <String, String>{};
    for (final MapEntry(key: price, value: (:shop, :order, :why)) in _unwanted.entries.toList()) {
      var became = _Became.gone;
      String? id;
      try {
        id = order ?? await api.orderOfQuote(price);
        if (id != null) became = await _look(api, id);
        if (became == _Became.unpaid) await api.cancel(id!, reason: why);
      } on ApiException catch (e) {
        if (!e.isFinalAnswer) {
          // It is tried again with the price, or when this page closes because of what they have paid for.
          if (paid.isEmpty) rethrow;
          break;
        }
        became = _Became.gone;
      }
      if (_unwanted.remove(price) == null) continue; // two changes in a row are both at it
      if (became == _Became.unpaid) any = true;
      if (became == _Became.paid) paid[shop] = id!;
    }
    return (any: any, paid: paid);
  }

  /// The server would also call off an order that is paid, and send the money back; and the payment company can know of a
  /// payment that has not reached the server yet. So both are asked before an order is called off.
  static Future<_Became> _look(GudMealApi api, String id) async {
    final order = await api.order(id);
    switch (order.status) {
      case 'draft' || 'pending_payment':
        final reference = order.payment.reference;
        return reference != null && await api.verifyPayment(reference) == 'succeeded' ? _Became.paid : _Became.unpaid;
      case 'cancelled' || 'refund_pending' || 'refunded' || 'partially_refunded':
        return _Became.gone;
      default:
        return _Became.paid;
    }
  }

  /// They have paid for these [orders] (by their shop) on another phone or on the website: what is in them leaves the cart,
  /// so that nobody orders it again, and the page of the order opens.
  void _paidAlready(Map<String, String> orders) {
    final cart = ref.read(cartProvider.notifier);
    for (final shop in ref.read(cartProvider).shops) {
      if (orders.containsKey(shop.restaurantId)) shop.items.map((i) => i.key).forEach(cart.remove);
    }
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(const SnackBar(content: Text(paidAlreadyNotice)));
    context.go('/orders/${orders.values.first}');
  }

  /// Calls it off without anybody waiting for it: the page is gone, or there is no new price to come.
  void _callOffLater(String why) {
    _giveUp(why);
    final api = _orderedWith;
    if (api != null) unawaited(_callOff(api).then((_) {}, onError: (_) {}));
  }

  /// One of the orders can't be paid any more. [tooLate]: it was not paid in time, or was called off on another phone, and
  /// is ordered again. [paid]: those that are paid already, by their shop.
  Future<({bool tooLate, Map<String, String> paid})> _whatBecame(GudMealApi api) async {
    var tooLate = false;
    final paid = <String, String>{};
    for (final MapEntry(key: shop, value: (_, id)) in _placed.entries.toList()) {
      if (id == null) continue;
      try {
        final became = await _look(api, id);
        if (became != _Became.unpaid) _placed.remove(shop);
        if (became == _Became.gone) tooLate = true;
        if (became == _Became.paid) paid[shop] = id;
      } on ApiException {
        // It is looked at again when they press Pay again.
      }
    }
    return (tooLate: tooLate, paid: paid);
  }

  /// Something can't be ordered any more: the cart says so, marks it, and reads what the shops have now.
  void _showInCart(ApiException problem, List<CartShop> shops) {
    ref.read(cartProvider.notifier).tell(CartNotice(problem.message, lines: linesMeant(problem, shops)));
    for (final shop in shops) {
      ref.invalidate(restaurantDetailProvider(shop.restaurantId));
    }
    _backToCart();
  }

  void _backToCart() {
    if (ModalRoute.of(context)?.isCurrent == false) return; // pressed twice: it is closing, and the cart must not
    if (Navigator.of(context).canPop()) {
      Navigator.of(context).pop();
    } else {
      GoRouter.maybeOf(context)?.go('/cart');
    }
  }

  @override
  Widget build(BuildContext context) {
    final cart = ref.watch(cartProvider);
    ref.listen(cartProvider.select((c) => c.items), (_, items) {
      if (items.isNotEmpty) _changed();
    });
    // Asked once (never prompts): only used to say when the address is far from the phone.
    ref.watch(knownPositionProvider);
    final theme = Theme.of(context);
    final appBar = AppBar(
      automaticallyImplyLeading: false,
      leading: const RoundBackButton(),
      leadingWidth: 64,
      centerTitle: true,
    );
    if (cart.isEmpty) {
      return Scaffold(
        appBar: appBar,
        body: ListView(padding: const EdgeInsets.all(20), children: const [BigTitle('Checkout'), SizedBox(height: 16), Text('Your cart is empty')]),
      );
    }
    final shops = cart.shops;
    final (:way, missing: notOffered) = _ways;
    final tooMany = shops.length - CheckoutScreen.maxShops;
    final quotes = _quotes;
    final delivery = way == 'delivery';
    final plus = ref.watch(plusProvider).asData?.value;
    // No leaving while the orders are being placed and paid: the answer must reach this screen (it empties the cart
    // and opens the payment page), or going back to the cart would place the same orders again.
    return PopScope(
      canPop: !_busy,
      child: Scaffold(
      appBar: appBar,
      body: ListView(padding: EdgeInsets.zero, children: [
        const Padding(padding: EdgeInsets.fromLTRB(20, 4, 20, 20), child: BigTitle('Checkout')),
        InkWell(
          key: const ValueKey('checkout-your-order'),
          onTap: _busy ? null : _backToCart,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 4, 20, 12),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Your order', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 2),
                  ProductsFrom(cart, style: theme.textTheme.bodyMedium),
                ]),
              ),
              Text(formatNaira(cart.subtotalKobo), style: theme.textTheme.bodyMedium),
              const Icon(Icons.chevron_right_rounded),
            ]),
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 8),
          child: PillToggle<String>(
            options: const [('delivery', 'Delivery', Icons.delivery_dining_rounded), ('pickup', 'Pickup', Icons.storefront_rounded)],
            value: way,
            off: {...notOffered.keys},
            onChanged: _busy
                ? null
                : (v) {
                    _wanted = v;
                    _changed(now: true);
                  },
          ),
        ),
        for (final why in notOffered.values)
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
            child: Text(why, style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
          ),
        ActionRow(
          key: const ValueKey('checkout-allergies'),
          icon: Icons.no_food_outlined,
          title: 'Any allergies?',
          subtitle: _allergies,
          onTap: _busy
              ? null
              : () async {
                  final text = await showTextFieldSheet(
                    context,
                    title: 'Any allergies?',
                    body: shops.length > 1 ? 'Every shop in your order sees this note.' : 'The shop sees this note with your order.',
                    label: 'Allergies or food needs',
                    initial: _allergies,
                    maxLength: allergiesMaxLength,
                  );
                  if (text == null || !mounted) return;
                  _allergies = text.isEmpty ? null : text;
                  _changed(now: true);
                },
        ),
        if (delivery) ..._deliveryAddress(context),
        ..._phoneRow(context),
        _timeOptions(context),
        if (_ifSoldOut ?? _soldOutNow case final choice?) ...[
          const SectionHeading(soldOutTitle, padding: EdgeInsets.fromLTRB(20, 28, 20, 4)),
          SoldOutChoice(
            value: choice,
            onChanged: _busy
                ? null
                : (choice) {
                    _ifSoldOut = choice;
                    _changed(now: true); // the order takes it from the price
                  },
          ),
        ],
        const SectionHeading('Payment'),
        if (plus != null && !plus.member && plus.plan.enabled)
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
            child: SoftBanner(
              icon: Icons.workspace_premium_rounded,
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Free delivery with Yummy Chops Plus', style: TextStyle(fontWeight: FontWeight.w700)),
                InkWell(
                  onTap: () => GoRouter.maybeOf(context)?.push('/plus'),
                  child: Container(
                    constraints: const BoxConstraints(minHeight: 48),
                    alignment: Alignment.centerLeft,
                    child: Text('More info',
                        style: TextStyle(color: theme.colorScheme.primary, fontWeight: FontWeight.w800, decoration: TextDecoration.underline)),
                  ),
                ),
              ]),
            ),
          ),
        const Padding(padding: EdgeInsets.symmetric(horizontal: 20), child: HowToPay()),
        ..._promo(context, shops),
        const SizedBox(height: 24),
        OrderSummaryPanel(
          quotes: quotes == null ? null : [for (final (shop, q) in quotes) (shop.restaurantName, q)],
          loading: _quoting,
          problem: _quoteProblem?.$1,
          toCart: () => _showInCart(_quoteProblem!.$1, [_quoteProblem!.$2]),
          withoutVoucher: () => _applyVoucher(''),
          again: _getQuote,
          message: delivery && _address == null ? 'Add your delivery address to see the total.' : null,
        ),
      ]),
      bottomNavigationBar: StickyBottomBar(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          PayProblem(_payProblem, toCart: () => _showInCart(_payProblem!, shops), withoutVoucher: () => _applyVoucher('')),
          if (tooMany > 0)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(
                'One payment can cover up to ${CheckoutScreen.maxShops} shops. Remove the items of $tooMany '
                '${tooMany == 1 ? 'shop' : 'shops'} to continue.',
                style: TextStyle(color: theme.colorScheme.error, fontWeight: FontWeight.w600),
              ),
            ),
          if (!_phoneOk && quotes != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: TextButton.icon(
                key: const ValueKey('checkout-pay-needs-phone'),
                onPressed: _busy ? null : _editPhone,
                icon: const Icon(Icons.phone_iphone_rounded),
                label: Text(_phoneProblem!, textAlign: TextAlign.center),
              ),
            ),
          FilledButton(
            key: const ValueKey('checkout-pay'),
            onPressed: _busy || quotes == null || _quoting || _locating || !_phoneOk || tooMany > 0 ? null : _onPayPressed,
            style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(54)),
            child: Text(_busy ? 'Please wait…' : _payLabel, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
          ),
        ]),
      ),
      ),
    );
  }

  List<Widget> _deliveryAddress(BuildContext context) {
    final theme = Theme.of(context);
    final picked = _picked;
    final pin = picked?.address.location ?? ref.watch(areaProvider).location;
    final door = _door ?? picked?.address.door ?? const (estate: null, building: null, gate: null);
    final instructions = _instructions ?? picked?.address.instructions ?? '';
    final far = _far;
    return [
      const SectionHeading('Delivery address'),
      Padding(
        padding: const EdgeInsets.symmetric(horizontal: 20),
        child: GmMap(pins: [MapPin(pin, PinKind.home, label: 'delivery address')], height: 150, connectKitchenToHome: false),
      ),
      InkWell(
        onTap: _busy ? null : _pickAddress,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 14, 12, 6),
          child: Row(children: [
            const Icon(Icons.location_on_outlined, size: 26),
            const SizedBox(width: 16),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                if (picked != null)
                  AddressText(_address ?? picked.address)
                else ...[
                  Text('Pin your exact address', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
                  Text('Delivering in ${ref.watch(areaProvider).name}. Search or use your location for a precise pin.',
                      style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                ],
                if (far)
                  Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Text('Far from current location', style: TextStyle(color: warningColor(context), fontWeight: FontWeight.w700)),
                  ),
              ]),
            ),
            RoundIconButton(icon: Icons.edit_outlined, tooltip: picked == null ? 'Find address' : 'Change address', onPressed: _busy ? null : _pickAddress),
          ]),
        ),
      ),
      Padding(
        padding: const EdgeInsets.only(left: 8),
        child: Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            key: const ValueKey('checkout-use-my-location'),
            onPressed: _busy || _locating ? null : _useMyLocation,
            icon: _locating
                ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.my_location_rounded),
            label: const Text('Use my current location'),
          ),
        ),
      ),
      if (_addressError != null)
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
          child: Text(_addressError!, style: TextStyle(color: theme.colorScheme.error)),
        ),
      if (_needsStreet)
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 4, 20, 8),
          child: TextField(
            controller: _line1,
            enabled: !_busy, // what is being ordered has this street
            decoration: const InputDecoration(labelText: 'Street address', hintText: 'House number and street'),
            onChanged: (_) => _changed(),
          ),
        ),
      ActionRow(
        key: const ValueKey('checkout-door'),
        icon: Icons.home_work_outlined,
        title: 'Estate, house and gate',
        subtitle: doorLine(door),
        onTap: _busy
            ? null
            : () async {
                final typed = await showDoorSheet(context, door);
                if (typed == null || typed == door || !mounted) return;
                _door = typed;
                _changed(now: true); // the order takes its address from the price
              },
      ),
      ActionRow(
        key: const ValueKey('checkout-instructions'),
        icon: Icons.sticky_note_2_outlined,
        title: 'Instructions for the rider',
        subtitle: instructions.isEmpty ? 'Gate code or landmark' : instructions,
        onTap: _busy
            ? null
            : () async {
                final text = await showTextFieldSheet(
                  context,
                  title: 'Instructions for the rider',
                  label: 'Gate code or landmark',
                  initial: instructions,
                  maxLength: 300,
                );
                if (text == null || text == instructions || !mounted) return;
                _instructions = text;
                _changed(now: true);
              },
      ),
    ];
  }

  /// Also for whoever collects their order: the shop calls it, and the server wants one for most vouchers.
  List<Widget> _phoneRow(BuildContext context) {
    final theme = Theme.of(context);
    return [
      ActionRow(
        key: const ValueKey('checkout-phone'),
        icon: Icons.phone_iphone_rounded,
        title: 'Phone number',
        subtitle: _phone ?? 'Add your phone number',
        onTap: _busy ? null : _editPhone,
      ),
      if (_phoneProblem != null)
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
          child: Text(_phoneProblem!,
              key: const ValueKey('checkout-phone-error'), style: TextStyle(color: theme.colorScheme.error, fontWeight: FontWeight.w600)),
        ),
    ];
  }

  Future<void> _editPhone() async {
    final text = await showTextFieldSheet(
      context,
      title: 'Phone number',
      body: _fulfillment == 'delivery' ? 'The rider calls this number if they cannot find you.' : collectorsPhoneNote,
      label: 'Phone number',
      initial: _phone,
      maxLength: 20,
      maxLines: 1,
      keyboardType: TextInputType.phone,
    );
    if (text == null || !mounted) return;
    final phone = text.trim().isEmpty ? null : text.trim();
    if (phone == _phone) return;
    _phone = phone;
    // The number is on the delivery address of the quote, so the price is asked for again (and a new number is a
    // new order, with a new key).
    _changed(now: true);
  }

  Widget _timeOptions(BuildContext context) {
    final theme = Theme.of(context);
    final delivery = _fulfillment == 'delivery';
    final eta = (_quotes ?? const <(CartShop, Quote)>[]).fold<int?>(null, (m, q) => m == null || q.$2.etaMinutes > m ? q.$2.etaMinutes : m);
    final standardNote = eta == null
        ? 'As soon as possible'
        : delivery
            ? 'About $eta min'
            : 'Ready in about $eta min';
    final scheduled = _scheduledFor;
    final now = DateTime.now();
    final summary = scheduled == null ? ('Standard', standardNote) : ('Scheduled', scheduleLabel(scheduled, now));
    Widget option(String title, String note, bool selected, VoidCallback? onTap, {Key? key}) => Padding(
          padding: const EdgeInsets.only(top: 10),
          child: InkWell(
            key: key,
            onTap: onTap,
            borderRadius: BorderRadius.circular(GmRadius.md),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(GmRadius.md),
                border: Border.all(color: selected ? theme.colorScheme.primary : theme.colorScheme.outline, width: selected ? 2 : 1),
              ),
              child: Row(children: [
                Text(title, style: const TextStyle(fontWeight: FontWeight.w800)),
                const SizedBox(width: 8),
                Expanded(child: Text(note, style: TextStyle(color: theme.colorScheme.onSurfaceVariant))),
              ]),
            ),
          ),
        );
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      SectionHeading(delivery ? 'Delivery options' : 'Pickup options'),
      Padding(
        padding: const EdgeInsets.symmetric(horizontal: 20),
        child: Container(
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(GmRadius.lg), border: Border.all(color: theme.colorScheme.outline)),
          padding: const EdgeInsets.fromLTRB(16, 4, 8, 12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            InkWell(
              key: const ValueKey('delivery-options'),
              onTap: () => setState(() => _optionsOpen = !_optionsOpen),
              child: Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Row(children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(summary.$1, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
                      Text(summary.$2),
                    ]),
                  ),
                  Icon(_optionsOpen ? Icons.keyboard_arrow_up_rounded : Icons.keyboard_arrow_down_rounded),
                ]),
              ),
            ),
            if (_optionsOpen)
              Padding(
                padding: const EdgeInsets.only(right: 8),
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  option('Standard', standardNote, scheduled == null, _busy || scheduled == null
                      ? null
                      : () {
                          _scheduledFor = null;
                          _changed(now: true);
                        }),
                  option(
                    'Schedule',
                    scheduled == null ? 'Choose a day and time' : scheduleLabel(scheduled, now),
                    scheduled != null,
                    _busy
                        ? null
                        : () async {
                            final at = await showScheduleSheet(context, now: DateTime.now(), initial: _scheduledFor);
                            if (at == null || !mounted) return;
                            _scheduledFor = at;
                            _changed(now: true);
                          },
                    key: const ValueKey('schedule-option'),
                  ),
                ]),
              ),
          ]),
        ),
      ),
    ]);
  }

  /// Asks for the price with this voucher ('' = without any).
  void _applyVoucher(String code) {
    _voucher.text = code;
    _appliedVoucher = code.trim().toUpperCase();
    FocusScope.of(context).unfocus();
    _changed(now: true);
  }

  List<Widget> _promo(BuildContext context, List<CartShop> shops) {
    final theme = Theme.of(context);
    final vouchers = ref.watch(myVouchersProvider).asData?.value ?? const <RewardVoucher>[];
    // What was refused with the order is not applied, whatever its price said.
    final applied = _payProblem?.code == 'voucher_invalid' ? null : _quotes?.first.$2.breakdown.voucherCode;

    return [
      ActionRow(
        key: const ValueKey('checkout-promo'),
        icon: Icons.local_offer_outlined,
        title: 'Got a promo code?',
        subtitle: applied == null ? null : '$applied applied',
        trailing: Icon(_promoOpen ? Icons.keyboard_arrow_up_rounded : Icons.keyboard_arrow_down_rounded),
        onTap: () => setState(() => _promoOpen = !_promoOpen),
      ),
      if (_promoOpen)
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 20),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [
              Expanded(
                child: TextField(
                  controller: _voucher,
                  enabled: !_busy, // a change calls off what was ordered, and just now the payment page opens for it
                  textCapitalization: TextCapitalization.characters,
                  decoration: const InputDecoration(label: WholeText('Promo or voucher code')),
                  onSubmitted: _applyVoucher,
                ),
              ),
              const SizedBox(width: 8),
              SoftPillButton(label: 'Apply', onPressed: _busy ? null : () => _applyVoucher(_voucher.text)),
            ]),
            if (shops.length > 1)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text("A code applies to one shop's order (${shops.first.restaurantName})", style: theme.textTheme.bodySmall),
              ),
            if (vouchers.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Wrap(spacing: 8, children: [
                  for (final v in vouchers)
                    ActionChip(
                      label: Text('${formatNaira(v.valueKobo)} off · ${v.code}'),
                      onPressed: _busy ? null : () => _applyVoucher(v.code),
                    ),
                ]),
              ),
          ]),
        ),
    ];
  }
}
