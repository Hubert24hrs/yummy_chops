import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/cart/cart_controller.dart';
import 'package:gud_meal_customer/features/cart/cart_screen.dart';
import 'package:gud_meal_customer/features/cart/checkout_draft.dart';
import 'package:gud_meal_customer/features/cart/checkout_screen.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart';
import 'package:gud_meal_customer/features/cart/widgets/cart_widgets.dart' show SoftPillButton, StickyBottomBar;
import 'package:gud_meal_customer/features/cart/widgets/voucher_line.dart';
import 'package:gud_meal_customer/features/location/address_picker.dart';
import 'package:gud_meal_customer/features/orders/payment_watch.dart';
import 'package:gud_meal_customer/features/restaurant/restaurant_screen.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:gud_meal_customer/shops.dart' show possibleWay;

import 'customer_test.dart' show FakePaymentPage;
import 'maps_test.dart' show FakeLocation, yaba;
import 'pages.dart' show comeBack;

/// The way from the menu to the payment page: a note for each thing, what is sold out by now, what happens when something
/// is sold out later, the way to the door, and why something can't be ordered.

const _noConnection = "We couldn't reach Yummy Chops. Check your connection and try again.";
final _offline = ApiException(0, 'network_error', _noConnection);

const _jollof = MenuItem(
  id: 'jollof',
  restaurantId: 'r-jollof',
  name: 'Party Jollof Rice',
  priceKobo: 550000,
  optionGroupIds: ['protein'],
);
const _moiMoi = MenuItem(id: 'moi', restaurantId: 'r-jollof', name: 'Moi Moi', priceKobo: 150000);
const _chapman = MenuItem(id: 'chapman', restaurantId: 'r-jollof', name: 'Chapman', priceKobo: 120000);
const _platter = MenuItem(id: 'platter', restaurantId: 'r-jollof', name: 'Assorted Pepper Soup Platter', priceKobo: 900000);
const _protein = OptionGroup(
  id: 'protein',
  name: 'Protein',
  minSelect: 1,
  choices: [
    OptionChoice(id: 'turkey', name: 'Turkey', priceDeltaKobo: 50000),
    OptionChoice(id: 'chicken', name: 'Chicken'),
  ],
);
const _withTurkey = [
  OptionSelection(groupId: 'protein', choiceIds: ['turkey']),
];

const _home = DeliveryAddress(
  id: 'a1',
  label: 'Home',
  line1: '5 Admiralty Way',
  area: 'Lekki Phase 1',
  city: 'Lagos',
  state: 'Lagos',
  location: GeoPoint(lat: 6.4478, lng: 3.4723),
  estate: 'Friends Colony Estate',
  building: 'Block C, flat 4',
  gate: 'Second gate, by the pharmacy',
);
const _work = DeliveryAddress(
  id: 'a2',
  label: 'Work',
  line1: '12 Herbert Macaulay Way',
  area: 'Yaba',
  city: 'Lagos',
  state: 'Lagos',
  location: GeoPoint(lat: 6.5095, lng: 3.3711),
);

/// The server: what the shops have now, what an order costs, and why it says no.
class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 'tok');

  List<MenuItem> dishes = const [_jollof, _moiMoi, _chapman];
  OptionGroup protein = _protein;
  int menuReads = 0;

  /// When the menus come. Null: at once.
  Future<void>? menuComes;

  List<DeliveryAddress> saved = const [_home, _work];
  List<RewardVoucher> vouchers = const [];

  /// What the customer chose the last time for when something is sold out. Null: a server that doesn't know about it.
  String? lastTime = 'ask';
  int smallOrderFeeKobo = 0;

  /// Below which sum orders pay it. Null: an older server, which does not say.
  int? smallOrderBelow;

  /// Where the shops are. Empty: they have not said.
  String shopAddress = '';
  bool plusMember = true;

  /// A friend's invitation code, and what it brings: a voucher (null: none), or why it does not count.
  String? invitation;
  RewardVoucher? gift;
  ApiException? notInvited;
  final invitedBy = <String>[];

  /// Why it says no.
  ApiException? noMenu, noPrice, noOrder, noPayment, noCancel;

  /// Why the next order of one shop is refused.
  final refuseNext = <String, ApiException>{};

  /// The shops that don't bring it, and those where it can't be collected.
  Set<String> noDelivery = const {}, noPickup = const {};

  /// What became of an order meanwhile. The others still wait for their payment.
  final became = <String, String>{};

  /// The payments that were begun, by their order, and what the payment company knows of them.
  final begun = <String, String>{};

  /// The next order is made, but the answer gets lost.
  bool loseNextOrder = false;

  /// When the payment page, and the street where the phone is, are known. Null: at once.
  Future<void>? pageComes, streetComes;

  /// The number that each order was placed with.
  final numbers = <String?>[];

  /// What the prices were asked for, what was ordered, paid for and called off, one after another.
  final asked =
      <({String shop, List<CartLine> lines, DeliveryAddress? address, String? ifSoldOut, String? voucher, String way})>[];
  final ordered = <String>[];
  final paid = <List<String>>[];
  final calledOff = <(String, String?)>[];
  int profileReads = 0;

  /// All of it, in the order it came.
  final done = <String>[];

  @override
  Future<RestaurantDetail> restaurant(String id, {GeoPoint? near}) async {
    menuReads++;
    await menuComes;
    if (noMenu != null) throw noMenu!;
    return RestaurantDetail(
      restaurant: RestaurantCard(
        id: id,
        name: id == 'r-jollof' ? 'Jollof Junction' : 'Suya Lane',
        area: 'Lekki Phase 1',
        rating: 4.6,
        isOpen: true,
        supportsDelivery: !noDelivery.contains(id),
        supportsPickup: !noPickup.contains(id),
      ),
      address: shopAddress,
      sections: [
        MenuSection(
          category: const MenuCategory(id: 'mains', name: 'Mains'),
          items: dishes,
        ),
      ],
      optionGroups: {'protein': protein},
    );
  }

  @override
  Future<Quote> quote({
    required String restaurantId,
    required List<CartLine> lines,
    required String fulfillment,
    DeliveryAddress? address,
    String? voucher,
    DateTime? scheduledFor,
    String? ifUnavailable,
  }) async {
    asked.add((
      shop: restaurantId,
      lines: lines,
      address: address,
      ifSoldOut: ifUnavailable,
      voucher: voucher,
      way: fulfillment,
    ));
    done.add('price $restaurantId');
    if (noPrice != null) throw noPrice!;
    if (voucher != null && voucher == invitation) {
      throw ApiException(422, 'voucher_invalid', "This is a friend's invitation code, not a promo code", {'invitation': voucher});
    }
    return Quote.fromJson({
      'id': 'q${asked.length}',
      'restaurant_id': restaurantId,
      'restaurant_name': restaurantId == 'r-jollof' ? 'Jollof Junction' : 'Suya Lane',
      'fulfillment': fulfillment,
      'eta_minutes': 40,
      'breakdown': {
        'subtotal_kobo': 750000,
        'delivery_fee_kobo': 80000,
        'service_fee_kobo': 37500,
        'small_order_fee_kobo': smallOrderFeeKobo,
        'vat_kobo': 8813,
        'total_kobo': 876313 + smallOrderFeeKobo,
        'voucher_code': ?voucher,
      },
      'estimated_delivery_at': '2099-01-08T13:40:00Z',
      'expires_at': '2099-01-08T13:10:00Z',
      if (lastTime != null) 'if_unavailable': ifUnavailable ?? lastTime,
    });
  }

  @override
  Future<Order> createOrder(String quoteId, String idempotencyKey, {String? contactPhone}) async {
    if (noOrder != null) throw noOrder!;
    if (refuseNext.remove(asked[int.parse(quoteId.substring(1)) - 1].shop) case final no?) throw no;
    done.add('order $quoteId');
    ordered.add(quoteId);
    numbers.add(contactPhone);
    if (loseNextOrder) {
      loseNextOrder = false;
      throw _offline;
    }
    return Order(id: 'o-$quoteId', shortCode: 'ABC123', status: 'pending_payment', restaurantName: 'Jollof Junction');
  }

  @override
  Future<MultiCheckoutResult> checkoutMany(List<String> orderIds, String idempotencyKey) async {
    await pageComes;
    if (noPayment != null) throw noPayment!;
    done.add('pay ${orderIds.join(' ')}');
    paid.add(orderIds);
    return MultiCheckoutResult(
      orderIds: orderIds,
      provider: 'paystack',
      reference: 'YC-B-1',
      amountKobo: 876313,
      authorizationUrl: 'https://checkout.example.com/abc',
      paymentStatus: 'pending',
    );
  }

  @override
  Future<Order> cancel(String id, {String? reason}) async {
    if (noCancel != null) throw noCancel!;
    done.add('off $id');
    calledOff.add((id, reason));
    return Order(id: id, shortCode: 'ABC123', status: 'cancelled', restaurantName: 'Jollof Junction');
  }

  @override
  Future<Order> order(String id) async => Order(
    id: id,
    shortCode: 'ABC123',
    status: became[id] ?? 'pending_payment',
    restaurantName: 'Jollof Junction',
    payment: OrderPayment(reference: begun.containsKey(id) ? 'ref-$id' : null),
  );

  @override
  Future<String?> orderOfQuote(String quoteId) async => ordered.contains(quoteId) ? 'o-$quoteId' : null;

  @override
  Future<String> verifyPayment(String reference) async {
    done.add('ask $reference');
    return begun[reference.substring('ref-'.length)]!;
  }

  @override
  Future<ProfileChoices> profileChoices() async {
    profileReads++;
    return ProfileChoices(ifUnavailable: lastTime ?? 'ask');
  }

  @override
  Future<PlaceLookup> reverseGeocode(GeoPoint point) async {
    await streetComes;
    return PlaceLookup(
      place: PlaceResult(
        formattedAddress: '3 Commercial Avenue, Yaba, Lagos',
        location: point,
        area: 'Yaba',
        city: 'lagos',
        precision: 'rooftop',
        source: 'google',
      ),
      serviceable: true,
      city: 'lagos',
    );
  }

  @override
  Future<List<DeliveryAddress>> addresses() async => saved;
  @override
  Future<List<Order>> myOrders() async => const [];
  @override
  Future<OrderSummary> orderSummary() async => const OrderSummary();
  @override
  Future<List<RewardVoucher>> myVouchers() async => vouchers;
  @override
  Future<PlusOverview> plus() async => PlusOverview(plan: const PlusPlan(priceKobo: 150000), member: plusMember);
  @override
  Future<int?> smallOrderBelowKobo() async => smallOrderBelow;
  @override
  Future<RewardVoucher?> applyReferral(String code) async {
    invitedBy.add(code);
    if (notInvited case final no?) throw no;
    return gift;
  }
}

/// Rice with turkey, and two Moi Moi.
void _fill(ProviderContainer app) {
  const rice = CartLine(itemId: 'jollof', quantity: 1, selections: _withTurkey);
  const moiMoi = CartLine(itemId: 'moi', quantity: 2);
  app.read(cartProvider.notifier)
    ..add('r-jollof', 'Jollof Junction', CartItem.of(rice, _jollof, const {'protein': _protein})!)
    ..add('r-jollof', 'Jollof Junction', CartItem.of(moiMoi, _moiMoi, const {})!);
}

/// Suya, and what [_fill] puts in: two shops, each with its own order.
void _twoShops(ProviderContainer app) {
  const suya = CartItem(itemId: 'suya', name: 'Beef Suya', unitPriceKobo: 450000, quantity: 1);
  app.read(cartProvider.notifier).add('r-suya', 'Suya Lane', suya);
  _fill(app);
}

/// Types a promo code at checkout and applies it.
Future<void> _applyCode(WidgetTester tester, String code) async {
  await _tap(tester, find.byKey(const ValueKey('checkout-promo')));
  await tester.enterText(find.widgetWithText(TextField, 'Promo or voucher code'), code);
  await _tap(tester, find.text('Apply'));
}

/// Gives another number for the rider at checkout.
Future<void> _changePhone(WidgetTester tester) async {
  await _tap(tester, find.byKey(const ValueKey('checkout-phone')));
  await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '0806 000 0000');
  await _tap(tester, find.text('Save'));
}

/// Opens a page of the app over another one, tall enough to see all of it unless [phone] says how big the phone is.
/// [letters]: how large its owner has set them. [here]: where the phone is, when it knows that. [number]: the one of the last
/// order.
Future<ProviderContainer> _open(
  WidgetTester tester,
  _Api api, {
  String at = '/cart',
  Size phone = const Size(420, 3000),
  double letters = 1,
  Brightness brightness = Brightness.light,
  GeoPoint? here,
  String? number = '08031234567',
  void Function(ProviderContainer app) cart = _fill,
}) async {
  tester.view
    ..physicalSize = phone
    ..devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = letters;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  final router = GoRouter(
    routes: [
      GoRoute(
        path: '/',
        builder: (_, _) => const Scaffold(body: Text('BEFORE')),
      ),
      GoRoute(path: '/cart', builder: (_, _) => const CartScreen()),
      GoRoute(path: '/checkout', builder: (_, _) => const CheckoutScreen()),
      GoRoute(
        path: '/restaurants/:id',
        builder: (_, s) => RestaurantScreen(id: s.pathParameters['id']!),
      ),
      for (final page in ['/support', '/orders/:id'])
        GoRoute(
          path: page,
          builder: (_, s) => Scaffold(body: Text('PAGE ${s.uri.path}')),
        ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
        apiProvider.overrideWithValue(api),
        contactPhoneStoreProvider.overrideWithValue(MemoryContactPhoneStore(number)),
        paymentPageProvider.overrideWithValue(FakePaymentPage()),
        customerLocationProvider.overrideWithValue(FakeLocation(yaba)),
        knownPositionProvider.overrideWith((ref) async => here),
      ],
      child: MaterialApp.router(theme: buildGudMealTheme(brightness), routerConfig: router),
    ),
  );
  final app = ProviderScope.containerOf(tester.element(find.text('BEFORE')), listen: false);
  cart(app);
  if (at == '/checkout') unawaited(router.push('/cart')); // the way there
  unawaited(router.push(at));
  await tester.pumpAndSettle();
  return app;
}

/// Taps what may be further down the page.
Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

/// Presses twice before the next frame, as with a finger, and then as a screen reader does it, which nothing holds up.
Future<void> _tapTwice(WidgetTester tester, Finder button) async {
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  final press = tester.widget<ButtonStyleButton>(button).onPressed!;
  await tester.tap(button);
  await tester.tap(button, warnIfMissed: false);
  press();
  await tester.pumpAndSettle();
}

/// The page goes, and its timers with it, before the test ends.
Future<void> _close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

final _pay = find.byKey(const ValueKey('checkout-pay'));
bool _canPay(WidgetTester tester) => tester.widget<FilledButton>(_pay).onPressed != null;

void main() {
  group('a note for each thing', () {
    testWidgets('is typed in the cart, goes with its line, and can be changed and taken away', (tester) async {
      final api = _Api();
      final app = await _open(tester, api);
      await _tap(tester, find.text('Add a note').last);
      expect(find.text('Notes for the kitchen'), findsOneWidget, reason: 'the shop sells food');
      expect(find.text('Moi Moi'), findsNWidgets(2), reason: 'the sheet says what the note is about');
      await tester.enterText(find.widgetWithText(TextField, 'Your note'), '  No egg, please ');
      await _tap(tester, find.text('Save'));
      expect(find.text('“No egg, please”'), findsOneWidget);

      await _tap(tester, find.text('Go to checkout'));
      expect(api.asked.single.lines.map((l) => (l.itemId, l.notes)), [('jollof', null), ('moi', 'No egg, please')]);
      await _tap(tester, find.byTooltip('Back'));

      await _tap(tester, find.text('Change'));
      expect(
        tester.widget<TextField>(find.widgetWithText(TextField, 'Your note')).controller!.text,
        'No egg, please',
        reason: 'what they wrote is there to change',
      );
      await tester.enterText(find.widgetWithText(TextField, 'Your note'), '');
      await _tap(tester, find.text('Save'));
      expect(find.text('Add a note'), findsNWidgets(2));
      expect(app.read(cartProvider).items.last.notes, isNull);
      await _close(tester);
    });

    testWidgets('can also be written where the thing is chosen', (tester) async {
      final app = await _open(tester, _Api(), at: '/restaurants/r-jollof', cart: (_) {});
      await _tap(tester, find.text('Moi Moi'));
      await tester.enterText(find.widgetWithText(TextField, 'Notes for the kitchen (optional)'), 'Soft, please');
      await _tap(tester, find.text('Add to cart · ₦1,500'));
      expect(find.text('“Soft, please”'), findsOneWidget, reason: 'the cart opens and shows it');
      expect(app.read(cartProvider).items.single.notes, 'Soft, please');
      await _close(tester);
    });

    testWidgets('is as long as the server takes, and pressing Save twice leaves the cart where it is', (tester) async {
      final app = await _open(tester, _Api());
      await _tap(tester, find.text('Add a note').first);
      await tester.enterText(find.widgetWithText(TextField, 'Your note'), 'a' * 260);
      await tester.tap(find.text('Save'));
      await tester.tap(find.text('Save'), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(app.read(cartProvider).items.first.notes, 'a' * 200);
      expect(find.byType(CartScreen), findsOneWidget);
      await _close(tester);
    });

    test('two lines of the same thing with the same note are one', () {
      final app = ProviderContainer();
      addTearDown(app.dispose);
      const moi = CartItem(itemId: 'moi', name: 'Moi Moi', unitPriceKobo: 150000, quantity: 1);
      final cart = app.read(cartProvider.notifier)
        ..add('r1', 'R1', moi.copyWith(notes: 'Soft'))
        ..add('r1', 'R1', moi.copyWith(quantity: 2));
      expect(app.read(cartProvider).items, hasLength(2), reason: 'the kitchen makes them differently');
      cart.setNote(app.read(cartProvider).items.last.key, 'Soft');
      final one = app.read(cartProvider).items.single;
      expect((one.quantity, one.notes), (3, 'Soft'));
    });
  });

  group('what the shop has now', () {
    testWidgets('the cart marks what can’t be ordered any more, and it can be taken out', (tester) async {
      final api = _Api();
      final app = await _open(
        tester,
        api,
        cart: (app) {
          _fill(app);
          app
              .read(cartProvider.notifier)
              .add(
                'r-jollof',
                'Jollof Junction',
                CartItem.of(const CartLine(itemId: 'chapman', quantity: 3), _chapman, const {})!,
              );
        },
      );
      const marks = ['Sold out', 'Not sold any more', 'What you chose for it is sold out', 'Only 2 left'];
      for (final mark in marks) {
        expect(find.text(mark), findsNothing);
      }

      Future<void> now(List<MenuItem> dishes, {OptionGroup protein = _protein}) async {
        api
          ..dishes = dishes
          ..protein = protein;
        await tester.pump(menuIsFreshFor);
        await tester.pumpAndSettle();
      }

      await now([_jollof, _moiMoi.copyWith(isAvailable: false), _chapman.copyWith(stockLeft: 2)]);
      expect(find.text('Sold out'), findsOneWidget);
      expect(find.text('Only 2 left'), findsOneWidget);

      await now(
        [_jollof, _moiMoi],
        protein: _protein.copyWith(
          choices: [_protein.choices.first.copyWith(isAvailable: false), _protein.choices.last],
        ),
      );
      expect(find.text('What you chose for it is sold out'), findsOneWidget);
      expect(find.text('Not sold any more'), findsOneWidget);
      expect(find.text('Sold out'), findsNothing, reason: 'the Moi Moi is back');

      await _tap(tester, find.text('Take it out').last);
      expect(app.read(cartProvider).items.map((i) => i.itemId), ['jollof', 'moi']);
      expect(find.text('Not sold any more'), findsNothing);
      await _close(tester);
    });

    testWidgets('a menu that can’t be read marks nothing: the server decides when it is ordered', (tester) async {
      final api = _Api()..noMenu = _offline;
      await _open(tester, api);
      expect(find.text('Take it out'), findsNothing);
      expect(find.text(_noConnection), findsNothing);
      await _tap(tester, find.text('Go to checkout'));
      expect(api.asked, hasLength(1));
      await _close(tester);
    });

    testWidgets('the menu is read again after two minutes and when the app comes back, without a jump', (tester) async {
      MenuItem dish(int i) =>
          MenuItem(id: 'd$i', restaurantId: 'r-jollof', name: 'Dish $i', priceKobo: 100000 + i * 1000);
      final api = _Api()..dishes = [for (var i = 0; i < 40; i++) dish(i)];
      await _open(tester, api, at: '/restaurants/r-jollof', phone: const Size(360, 640));
      await tester.drag(find.byType(CustomScrollView), const Offset(0, -900));
      await tester.pumpAndSettle();
      final middle = find.text('Dish 14');
      final at = tester.getTopLeft(middle);
      expect((api.menuReads, find.textContaining('Sold out').evaluate().length), (1, 0));

      api.dishes = [for (var i = 0; i < 40; i++) i == 14 ? dish(i).copyWith(isAvailable: false) : dish(i)];
      await tester.pump(menuIsFreshFor);
      await tester.pumpAndSettle();
      expect(api.menuReads, 2);
      expect(tester.getTopLeft(middle), at, reason: 'the page stays where they are reading');
      expect(find.text('₦1,140 · Sold out'), findsOneWidget);

      // No answer: what was there stays, and the next time it works again.
      api.noMenu = _offline;
      await tester.pump(menuIsFreshFor);
      await tester.pumpAndSettle();
      expect(api.menuReads, 3);
      expect(find.text(_noConnection), findsNothing);
      expect(tester.getTopLeft(middle), at);
      api
        ..noMenu = null
        ..dishes = [for (var i = 0; i < 40; i++) dish(i)];
      tester.binding
        ..handleAppLifecycleStateChanged(AppLifecycleState.inactive)
        ..handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(api.menuReads, 4);
      expect(tester.getTopLeft(middle), at);
      expect(find.textContaining('Sold out'), findsNothing);

      GoRouter.of(tester.element(middle)).pop();
      await tester.pumpAndSettle();
      await tester.pump(menuIsFreshFor * 3);
      expect(api.menuReads, 4, reason: 'nobody looks at it any more');
      await _close(tester);
    });

    testWidgets('a menu that was never read says what is wrong, and tries again', (tester) async {
      final api = _Api()..noMenu = _offline;
      await _open(tester, api, at: '/restaurants/r-jollof');
      expect(find.text(_noConnection), findsOneWidget);
      api.noMenu = null;
      await _tap(tester, find.text('Try again'));
      expect(find.text('Party Jollof Rice'), findsOneWidget);
      await _close(tester);
    });
  });

  group('if something is sold out later', () {
    RadioListTile<String> choice(WidgetTester tester, String which) =>
        tester.widget(find.byKey(ValueKey('sold-out-$which')));
    String? chosen(WidgetTester tester) =>
        tester.widget<RadioGroup<String>>(find.byType(RadioGroup<String>)).groupValue;

    testWidgets('it starts with what the server says, and a change asks for a new price', (tester) async {
      final api = _Api()..lastTime = 'remove';
      final app = await _open(tester, api, at: '/checkout');
      expect(find.text('If something is sold out'), findsOneWidget);
      expect(find.text('Ask me'), findsOneWidget);
      expect(find.text("We message you. If you don't answer in time, we take it off and refund it."), findsOneWidget);
      expect(find.text('Take it off and refund me'), findsOneWidget);
      expect(find.text('Cancel the whole order'), findsOneWidget);
      expect(chosen(tester), 'remove');
      expect(api.asked.single.ifSoldOut, isNull, reason: 'the server knows what they chose the last time');

      await _tap(tester, find.text('Cancel the whole order'));
      expect(chosen(tester), 'cancel');
      expect(api.asked, hasLength(2));
      expect(api.asked.last.ifSoldOut, 'cancel');
      await _tap(tester, find.text('Cancel the whole order'));
      expect(api.asked, hasLength(2), reason: 'nothing changed');

      // The order is made from the price that knows about it, and the account shows it from then on.
      app.listen(profileChoicesProvider, (_, _) {});
      await tester.pumpAndSettle();
      expect(api.profileReads, 1);
      await _tap(tester, _pay);
      expect(api.ordered, ['q2']);
      expect(find.text('PAGE /orders/o-q2'), findsOneWidget);
      expect(api.profileReads, 2);
      await _close(tester);
    });

    testWidgets('it stays as they chose it when there is no price for a moment', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      api.noPrice = _offline;
      await _tap(tester, find.text('Take it off and refund me'));
      expect(find.text(_noConnection), findsNWidgets(2), reason: 'where the price was, and above the grey button');
      expect(chosen(tester), 'remove');
      expect(choice(tester, 'ask').enabled, isTrue);
      expect(_canPay(tester), isFalse);

      api.noPrice = null;
      await _tap(tester, find.text('Ask me'));
      expect(find.text(_noConnection), findsNothing);
      expect((api.asked.last.ifSoldOut, chosen(tester)), ('ask', 'ask'));
      expect(_canPay(tester), isTrue);
      await _close(tester);
    });

    testWidgets('it can’t be changed before the server has said what counts', (tester) async {
      final api = _Api()..noPrice = _offline;
      await _open(tester, api, at: '/checkout');
      expect(find.text('If something is sold out'), findsNothing);
      await _close(tester);
    });
  });

  group('the bill', () {
    testWidgets('has the small order fee in its own row, only when there is one', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      expect(find.text('Small order fee'), findsNothing);
      expect(find.text('Service fee'), findsOneWidget);
      expect(find.text('₦375'), findsOneWidget);
      await _close(tester);

      api.smallOrderFeeKobo = 30000;
      await _open(tester, api, at: '/checkout');
      expect(find.text('Small order fee'), findsOneWidget);
      expect(find.text('₦300'), findsOneWidget);
      expect(find.text('₦375'), findsOneWidget, reason: 'the service fee is only the service fee');
      expect(find.text('Pay to order · ₦9,063.13'), findsOneWidget, reason: "the server's total");
      await _close(tester);

      api.smallOrderBelow = 300000;
      await _open(tester, api, at: '/checkout');
      expect(find.text('Small order fee (orders under ₦3,000)'), findsOneWidget, reason: 'they can add something instead');
      await _close(tester);
    });
  });

  group('the way to the door', () {
    testWidgets('the whole address is shown, not only its name, and goes with the order', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      expect(find.text('Home'), findsOneWidget);
      expect(find.text('Block C, flat 4, 5 Admiralty Way, Friends Colony Estate, Lekki Phase 1'), findsOneWidget);
      expect(find.text('Gate: Second gate, by the pharmacy'), findsOneWidget);
      // The letters of a test are as wide as large ones on a phone: the row has room for all of it.
      final door = find.text('Friends Colony Estate · Block C, flat 4 · Second gate, by the pharmacy');
      final line = find.descendant(of: door, matching: find.byType(RichText));
      expect(tester.renderObject<RenderParagraph>(line).didExceedMaxLines, isFalse);
      final sent = api.asked.single.address!;
      expect(
        (sent.estate, sent.building, sent.gate),
        ('Friends Colony Estate', 'Block C, flat 4', 'Second gate, by the pharmacy'),
      );
      await _close(tester);
    });

    testWidgets('it can be typed for this order, and another address brings its own', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      await _tap(tester, find.text('Estate, house and gate'));
      TextField field(String label) => tester.widget(find.widgetWithText(TextField, label));
      expect(field('Estate (optional)').controller!.text, 'Friends Colony Estate');
      await tester.enterText(find.widgetWithText(TextField, 'House, block, floor or flat (optional)'), ' Block D ');
      await tester.enterText(find.widgetWithText(TextField, 'Gate or entrance (optional)'), '');
      await _tap(tester, find.text('Save'));
      expect(api.asked, hasLength(2), reason: 'the order takes its address from the price');
      expect((api.asked.last.address!.building, api.asked.last.address!.gate), ('Block D', null));
      expect(find.text('Block D, 5 Admiralty Way, Friends Colony Estate, Lekki Phase 1'), findsOneWidget);
      expect(find.textContaining('Gate:'), findsNothing);

      // Nothing changed: nothing is asked.
      await _tap(tester, find.text('Estate, house and gate'));
      await _tap(tester, find.text('Save'));
      expect(api.asked, hasLength(2));

      await _tap(tester, find.byTooltip('Change address'));
      await _tap(tester, find.text('Work'));
      final work = api.asked.last.address!;
      expect(work.line1, '12 Herbert Macaulay Way');
      expect((work.estate, work.building, work.gate), (null, null, null), reason: 'that block is at Home');
      expect(find.text('They help the rider find your door'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('where the phone is, is another address: what was typed for Home does not go there', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      await _tap(tester, find.text('Estate, house and gate'));
      await tester.enterText(find.widgetWithText(TextField, 'House, block, floor or flat (optional)'), 'Block D');
      await _tap(tester, find.text('Save'));
      await _tap(tester, find.text('Instructions for the rider'));
      await tester.enterText(find.widgetWithText(TextField, 'Gate code or landmark'), 'Code 1234');
      await _tap(tester, find.text('Save'));
      expect((api.asked.last.address!.building, api.asked.last.address!.instructions), ('Block D', 'Code 1234'));

      await _tap(tester, find.text('Use my current location'));
      final here = api.asked.last.address!;
      expect((here.line1, here.location), ('3 Commercial Avenue, Yaba, Lagos', yaba));
      expect((here.estate, here.building, here.gate, here.instructions), (null, null, null, null));
      await _close(tester);
    });

    testWidgets('what was typed before there was an address stays', (tester) async {
      final api = _Api()..saved = const [];
      await _open(tester, api, at: '/checkout');
      expect(api.asked, isEmpty);
      await _tap(tester, find.text('Estate, house and gate'));
      await tester.enterText(find.widgetWithText(TextField, 'House, block, floor or flat (optional)'), 'Block D');
      await _tap(tester, find.text('Save'));
      await _tap(tester, find.text('Use my current location'));
      expect(api.asked.last.address!.building, 'Block D');
      expect(find.text('Block D, 3 Commercial Avenue, Yaba, Lagos'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('where the phone is comes late: the address that they have chosen meanwhile stays', (tester) async {
      final street = Completer<void>();
      final api = _Api()..streetComes = street.future;
      await _open(tester, api, at: '/checkout');
      await tester.tap(find.text('Use my current location'));
      await tester.pump(); // its button turns until then
      Future<void> tap(Finder it) async {
        await tester.tap(it);
        for (var i = 0; i < 3; i++) {
          await tester.pump(const Duration(milliseconds: 500));
        }
      }

      await tap(find.byTooltip('Change address'));
      await tap(find.text('Work'));
      street.complete();
      await tester.pumpAndSettle();
      expect(find.text('12 Herbert Macaulay Way, Yaba'), findsOneWidget);
      expect(api.asked.last.address!.line1, '12 Herbert Macaulay Way');
      await _close(tester);
    });

    testWidgets('an address from before all this is shown as it is', (tester) async {
      final api = _Api()..saved = const [_work];
      await _open(tester, api, at: '/checkout');
      expect(find.text('Work'), findsOneWidget);
      expect(find.text('12 Herbert Macaulay Way, Yaba'), findsOneWidget);
      expect(find.textContaining('null'), findsNothing);
      await _close(tester);
    });
  });

  group('a sheet or a question that is closed twice closes only itself', () {
    testWidgets('"Far from current location": the whole address, and one payment', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout', here: yaba);
      expect(find.text('Far from current location'), findsOneWidget);
      await _tapTwice(tester, _pay);
      final sheet = find.byType(BottomSheet);
      expect(sheet, findsOneWidget);
      for (final line in [
        'Is this address correct?',
        'Home',
        'Block C, flat 4, 5 Admiralty Way, Friends Colony Estate, Lekki Phase 1',
        'Gate: Second gate, by the pharmacy',
      ]) {
        expect(
          find.descendant(of: sheet, matching: find.text(line)),
          findsOneWidget,
          reason: line,
        );
      }
      expect(api.ordered, isEmpty);

      await _tapTwice(tester, find.widgetWithText(FilledButton, 'Edit address'));
      expect(find.text('Is this address correct?'), findsNothing);
      expect(find.byType(CheckoutScreen, skipOffstage: false), findsOneWidget);
      expect(find.widgetWithText(TextField, 'Search street, estate or landmark'), findsOneWidget);
      await _tap(tester, find.text('Home').last);

      await _tapTwice(tester, _pay);
      await _tapTwice(tester, find.byKey(const ValueKey('far-pay')));
      expect(api.ordered, hasLength(1));
      expect(api.paid, hasLength(1));
      await _close(tester);
    });

    testWidgets('the time of the order', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      await _tap(tester, find.byKey(const ValueKey('delivery-options')));
      await _tap(tester, find.byKey(const ValueKey('schedule-option')));
      await _tap(tester, find.text('Tomorrow'));
      final first = find.descendant(of: find.byType(SliverGrid), matching: find.byType(ChoiceChip)).first;
      // 12:00 AM; late in the evening 12:30 AM, because an order needs its 40 minutes.
      final time = tester.widget<Text>(find.descendant(of: first, matching: find.byType(Text))).data!;
      await _tap(tester, first);
      await _tapTwice(tester, find.widgetWithText(FilledButton, 'Schedule for Tomorrow, $time'));
      expect(find.byType(SliverGrid), findsNothing);
      expect(find.byType(CheckoutScreen), findsOneWidget);
      expect(find.text('Scheduled'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('emptying the cart', (tester) async {
      final app = await _open(tester, _Api());
      await tester.tap(find.byTooltip('Empty cart'));
      await tester.pumpAndSettle();
      await _tapTwice(tester, find.widgetWithText(TextButton, 'Keep'));
      expect(find.byType(CartScreen), findsOneWidget);
      expect(app.read(cartProvider).isEmpty, isFalse);

      await tester.tap(find.byTooltip('Empty cart'));
      await tester.pumpAndSettle();
      await _tapTwice(tester, find.widgetWithText(FilledButton, 'Empty cart'));
      expect(app.read(cartProvider).isEmpty, isTrue);
      expect(find.text('Your cart is empty'), findsOneWidget);
      await _close(tester);
    });
  });

  group('it can’t be ordered', () {
    final soldOut = ApiException(409, 'no_longer_available', 'Moi Moi is sold out. Please take it out of your cart.', {
      'items': ['Moi Moi'],
    });

    testWidgets('sold out before it was paid: the words of the server, and back to the cart, where it is marked', (
      tester,
    ) async {
      final api = _Api()..noPayment = soldOut;
      final app = await _open(tester, api, at: '/checkout');
      await _tap(tester, _pay);
      expect(find.text(soldOut.message), findsOneWidget);
      expect(api.ordered, ['q1']);
      expect(api.calledOff, [
        ('o-q1', 'Sold out before it was paid'),
      ], reason: 'nothing was paid, and it must not wait for a payment on Orders');
      expect(_canPay(tester), isFalse, reason: 'nobody can pay this price any more');
      expect(app.read(cartProvider).count, 3, reason: 'nothing they chose is lost');

      api.dishes = [_jollof, _moiMoi.copyWith(isAvailable: false)];
      await _tapTwice(tester, find.widgetWithText(OutlinedButton, 'Back to the cart'));
      expect(find.byType(CartScreen), findsOneWidget, reason: 'pressed twice, only the checkout closes');
      expect(find.text(soldOut.message), findsOneWidget);
      expect(find.text('Sold out'), findsOneWidget, reason: 'what the shop has now was read');

      await _tap(tester, find.text('Take it out'));
      expect(find.text(soldOut.message), findsNothing, reason: 'it is seen to');
      api.noPayment = null;
      await _tap(tester, find.text('Go to checkout'));
      await _tap(tester, _pay);
      expect(api.ordered, ['q1', 'q2'], reason: 'a new order, not the one that was called off');
      expect(api.paid, [
        ['o-q2'],
      ]);
      await _close(tester);
    });

    testWidgets('the mark stays also when the menu does not say so yet', (tester) async {
      final api = _Api()..noPayment = soldOut;
      await _open(tester, api, at: '/checkout');
      await _tap(tester, _pay);
      await _tap(tester, find.text('Back to the cart'));
      expect(find.text('Please check'), findsOneWidget);
      await _tap(tester, find.byTooltip('Close this message'));
      expect(find.text(soldOut.message), findsNothing);
      expect(find.text('Please check'), findsNothing);
      await _close(tester);
    });

    testWidgets('the shop is closed: it says so, and nothing is marked', (tester) async {
      final closed = ApiException(409, 'no_longer_available', 'Jollof Junction is closed right now.');
      final api = _Api()..noPayment = closed;
      await _open(tester, api, at: '/checkout');
      await _tap(tester, _pay);
      await _tap(tester, find.text('Back to the cart'));
      expect(find.text(closed.message), findsOneWidget);
      expect(find.text('Please check'), findsNothing);
      await _close(tester);
    });

    testWidgets('one of two shops: both unpaid orders are called off, and the right line is marked', (tester) async {
      final api = _Api()..noPayment = soldOut;
      await _open(tester, api, at: '/checkout', cart: _twoShops);
      await _tap(tester, _pay);
      expect(api.calledOff.map((c) => c.$1), ['o-q1', 'o-q2']);
      await _tap(tester, find.text('Back to the cart'));
      final line = find.ancestor(
        of: find.text('Please check'),
        matching: find.byWidgetPredicate((w) => '${w.key}'.contains('cart-line-')),
      );
      expect(find.descendant(of: line, matching: find.text('Moi Moi')), findsOneWidget);
      await _close(tester);
    });

    testWidgets('sold out before there is a price', (tester) async {
      final api = _Api()..noPrice = ApiException(409, 'item_unavailable', 'Moi Moi is sold out', {'item_id': 'moi'});
      await _open(tester, api, at: '/checkout');
      expect(find.text('Moi Moi is sold out'), findsNWidgets(2), reason: 'where the price was, and above the grey button');
      expect(_canPay(tester), isFalse);
      await _tap(tester, find.text('Back to the cart'));
      expect(find.text('Moi Moi is sold out'), findsOneWidget);
      expect(find.text('Please check'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('anything else stays at checkout and can be tried again', (tester) async {
      final api = _Api()..noOrder = _offline;
      await _open(tester, api, at: '/checkout');
      await _tap(tester, _pay);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Back to the cart'), findsNothing);
      expect(find.text('Write to Support'), findsNothing);
      api.noOrder = null;
      await _tap(tester, _pay);
      expect(api.paid, hasLength(1));
      await _close(tester);
    });

    testWidgets('a blocked account: the words of the server, and the way to our team', (tester) async {
      final blocked = ApiException(
        403,
        'account_blocked',
        "Your account can't place orders right now. Please write to us under Help, or to help@example.com.",
      );
      final api = _Api()..noOrder = blocked;
      final app = await _open(tester, api, at: '/checkout');
      await _tap(tester, _pay);
      expect(find.text(blocked.message), findsOneWidget);
      expect(app.read(cartProvider).count, 3);
      await _tap(tester, find.text('Write to Support'));
      expect(find.text('PAGE /support'), findsOneWidget);
      await _close(tester);
    });
  });

  testWidgets('nothing of an order can be changed while its payment page opens', (tester) async {
    final page = Completer<void>();
    final api = _Api()
      ..saved = const []
      ..vouchers = const [RewardVoucher(code: 'YCF-7Q2M', valueKobo: 100000)]
      ..pageComes = page.future;
    await _open(tester, api, at: '/checkout');
    await tester.enterText(find.widgetWithText(TextField, 'Street address'), '5 Test Close');
    await tester.pump(CheckoutScreen.quoteDelay);
    await _tap(tester, find.byKey(const ValueKey('checkout-promo')));
    List<bool> open() => [
      for (final label in ['Street address', 'Promo or voucher code'])
        tester.widget<TextField>(find.widgetWithText(TextField, label)).enabled!,
      tester.widget<SoftPillButton>(find.widgetWithText(SoftPillButton, 'Use it')).onPressed != null,
    ];
    expect(open(), [true, true, true]);
    await _tap(tester, _pay);
    expect(find.text('Please wait…'), findsOneWidget);
    expect(open(), [false, false, false]);
    page.complete();
    await tester.pumpAndSettle();
    expect(api.paid, hasLength(1));
    expect(api.calledOff, isEmpty);
    await _close(tester);
  });

  group('ordered, and paying did not get through', () {
    final dearer = ApiException(409, 'price_changed', 'Prices changed since your quote; please review your cart');

    for (final code in [null, 'SAVE500']) {
      testWidgets('the second shop has a new price: the first order is kept and paid, ${code ?? 'without a code'}', (
        tester,
      ) async {
        final api = _Api();
        await _open(tester, api, at: '/checkout', cart: _twoShops);
        if (code != null) await _applyCode(tester, code);
        api
          ..refuseNext['r-jollof'] = dearer
          ..done.clear();
        await _tap(tester, _pay);
        final first = api.ordered.single;
        expect(api.done, ['order $first', 'price r-jollof'], reason: 'only the shop with a new price is asked again');
        expect(find.text('Jollof Junction: ${dearer.message}'), findsOneWidget, reason: 'the server does not name it');
        expect(_canPay(tester), isTrue);

        await _tap(tester, _pay);
        final second = api.ordered.last;
        expect(api.ordered, [first, second], reason: 'nothing is ordered twice');
        expect(api.paid, [
          ['o-$first', 'o-$second'],
        ]);
        expect(api.calledOff, isEmpty);
        expect(api.asked.where((q) => q.voucher != null).map((q) => q.shop), [if (code != null) 'r-suya']);
        await _close(tester);
        expect(api.calledOff, isEmpty, reason: 'what goes to its payment is never called off');
      });
    }

    testWidgets('what they choose then is a new order: the old one is called off before there is a new price', (
      tester,
    ) async {
      final api = _Api()..noPayment = _offline;
      await _open(tester, api, at: '/checkout');
      await _tap(tester, _pay);
      expect(find.text(_noConnection), findsOneWidget);
      api
        ..noPayment = null
        ..done.clear();
      await _changePhone(tester);
      expect(api.done, ['off o-q1', 'price r-jollof'], reason: 'one that is not paid holds on to its voucher');
      expect(api.calledOff.single.$2, 'Changed before it was paid');
      expect(find.text(calledOffNotice), findsOneWidget);
      await _tap(tester, _pay);
      expect(api.paid, [
        ['o-q2'],
      ]);
      expect(api.calledOff, hasLength(1));
      await _close(tester);
    });

    testWidgets('as long as it can’t be called off there is no new price, and they can try again', (tester) async {
      final api = _Api()..noPayment = _offline;
      await _open(tester, api, at: '/checkout');
      await _tap(tester, _pay);
      api
        ..noPayment = null
        ..noCancel = _offline
        ..done.clear();
      await _changePhone(tester);
      expect(api.done, isEmpty);
      expect(_canPay(tester), isFalse);
      expect(find.text(_noConnection), findsNWidgets(2));

      api.noCancel = null;
      await _tap(tester, find.text('Try again'));
      expect(api.done, ['off o-q1', 'price r-jollof']);
      expect(find.text(_noConnection), findsNothing);
      await _tap(tester, _pay);
      expect(api.paid, [
        ['o-q2'],
      ]);
      await _close(tester);
    });

    testWidgets('they leave without paying: nothing waits for a payment on Orders, and the cart stays full', (
      tester,
    ) async {
      final api = _Api()..refuseNext['r-jollof'] = ApiException(409, 'item_unavailable', 'Moi Moi is sold out');
      final app = await _open(tester, api, at: '/checkout', cart: _twoShops);
      await _tap(tester, _pay);
      expect(api.calledOff, isEmpty, reason: 'they may still go on with it');
      await _tap(tester, find.byTooltip('Back'));
      expect(find.byType(CartScreen), findsOneWidget);
      expect(api.calledOff, [('o-q1', 'Not paid at checkout')]);
      expect(app.read(cartProvider).count, 4);
      await _close(tester);
    });

    testWidgets('one of the orders was not paid in time: only this one is made again', (tester) async {
      final api = _Api()..noPayment = _offline;
      await _open(tester, api, at: '/checkout', cart: _twoShops);
      await _tap(tester, _pay);
      expect(api.ordered, ['q1', 'q2']);
      api
        ..noPayment = ApiException(409, 'invalid_transition', 'Order ABC123 is already cancelled')
        ..became['o-q1'] = 'cancelled'
        ..done.clear();
      await _tap(tester, _pay);
      expect(find.text(notPaidInTimeNotice), findsOneWidget);
      expect(api.done, ['price r-suya']);
      api.noPayment = null;
      await _tap(tester, _pay);
      expect(api.paid, [
        ['o-q3', 'o-q2'],
      ]);
      expect(api.calledOff, isEmpty);
      await _close(tester);
    });

    testWidgets('one of them is paid already, on another phone: its page opens, and only the rest stays in the cart', (
      tester,
    ) async {
      final api = _Api()..noPayment = _offline;
      final app = await _open(tester, api, at: '/checkout', cart: _twoShops);
      await _tap(tester, _pay);
      api
        ..noPayment = ApiException(409, 'invalid_transition', 'Order ABC123 is already paid')
        ..became['o-q1'] = 'paid';
      await _tap(tester, _pay);
      expect(find.text('PAGE /orders/o-q1'), findsOneWidget);
      expect(find.text(paidAlreadyNotice), findsOneWidget);
      expect(app.read(cartProvider).shops.map((s) => s.restaurantId), ['r-jollof']);
      expect(api.ordered, ['q1', 'q2']);
      expect(api.calledOff.map((order) => order.$1), ['o-q2'], reason: 'its things are in the cart again');
      await _close(tester);
    });

    testWidgets('what they paid for on another phone is not called off, by a change nor by leaving', (tester) async {
      for (final leaves in [false, true]) {
        final api = _Api()..noPayment = _offline;
        final app = await _open(tester, api, at: '/checkout');
        await _tap(tester, _pay);
        api.became['o-q1'] = 'submitted_to_restaurant';
        if (leaves) {
          await _tap(tester, find.byTooltip('Back'));
        } else {
          await _changePhone(tester);
          expect(find.text('PAGE /orders/o-q1'), findsOneWidget);
          expect(app.read(cartProvider).isEmpty, isTrue, reason: 'nobody orders it again');
        }
        await _close(tester);
        expect(api.calledOff, isEmpty, reason: 'the server would send the money back');
      }
    });

    testWidgets('a payment that was begun: the payment company is asked before the order is called off', (tester) async {
      for (final (knows, paid) in [('succeeded', true), ('abandoned', false)]) {
        final api = _Api()..noPayment = _offline;
        await _open(tester, api, at: '/checkout');
        await _tap(tester, _pay);
        api
          ..begun['o-q1'] = knows
          ..done.clear();
        await _changePhone(tester);
        expect(api.done, ['ask ref-o-q1', if (!paid) ...['off o-q1', 'price r-jollof']]);
        expect(find.text('PAGE /orders/o-q1'), paid ? findsOneWidget : findsNothing);
        await _close(tester);
      }
    });

    testWidgets('the answer to the order gets lost: it is found and called off, and one that was never made is not', (
      tester,
    ) async {
      for (final made in [true, false]) {
        final api = _Api();
        await _open(tester, api, at: '/checkout');
        made ? api.loseNextOrder = true : api.noOrder = _offline;
        await _tap(tester, _pay);
        expect(find.text(_noConnection), findsOneWidget);
        api
          ..noOrder = null
          ..done.clear();
        await _changePhone(tester);
        expect(api.done, [if (made) 'off o-q1', 'price r-jollof']);
        expect(find.text(calledOffNotice), made ? findsOneWidget : findsNothing);
        await _tap(tester, _pay);
        expect(api.paid, [
          ['o-q2'],
        ]);
        await _close(tester);
      }
    });
  });

  group('how they get it', () {
    test('as they want it, or the only way that every shop has', () {
      RestaurantCard shop(String name, {bool brings = true, bool hands = true}) =>
          RestaurantCard(id: name, name: name, supportsDelivery: brings, supportsPickup: hands);
      expect(possibleWay('pickup', [shop('A'), null]).way, 'pickup');
      expect(possibleWay('pickup', [shop('A'), null]).missing, isEmpty, reason: 'one not read yet may do both');
      final brings = possibleWay('pickup', [shop('A'), shop('B', hands: false)]);
      expect(brings.way, 'delivery');
      expect(brings.missing, {'pickup': 'B does not offer pickup'});
      final hands = possibleWay('delivery', [shop('B', brings: false)]);
      expect(hands.way, 'pickup');
      expect(hands.missing, {'delivery': 'B does not offer delivery'});
      final neither = possibleWay('delivery', [shop('A', brings: false), shop('B', hands: false)]);
      expect(neither.way, 'delivery');
      expect(neither.missing, hasLength(2));
    });

    testWidgets('a shop that only delivers: Pickup can’t be chosen, and it says why', (tester) async {
      final semantics = tester.ensureSemantics();
      final api = _Api()..noPickup = {'r-suya'};
      await _open(tester, api, cart: _twoShops);
      await _tap(tester, find.text('Go to checkout'));
      expect(find.text('Suya Lane does not offer pickup'), findsOneWidget);
      expect(tester.getSemantics(find.text('Pickup')), matchesSemantics(label: 'Pickup', isButton: true, hasEnabledState: true, hasSelectedState: true));
      await _tap(tester, find.text('Pickup'));
      expect(api.asked.map((q) => q.way), ['delivery', 'delivery'], reason: 'nothing was asked again');
      expect(find.text('Delivery address'), findsOneWidget);
      semantics.dispose();
      await _close(tester);
    });

    testWidgets('a shop where it is only collected: that is how it starts, without an address', (tester) async {
      final api = _Api()
        ..noDelivery = {'r-jollof'}
        ..saved = const [];
      await _open(tester, api);
      await _tap(tester, find.text('Go to checkout'));
      expect(find.text('Jollof Junction does not offer delivery'), findsOneWidget);
      expect(find.text('Delivery address'), findsNothing);
      expect(api.asked.single.way, 'pickup');
      expect(_canPay(tester), isTrue);
      await _close(tester);
    });

    testWidgets('who collects it can give the shop a number, which most vouchers need', (tester) async {
      final refused = ApiException(422, 'voucher_invalid', 'Add your phone number to use this voucher');
      final api = _Api();
      await _open(tester, api, at: '/checkout', number: null);
      expect(find.byKey(const ValueKey('checkout-phone-error')), findsOneWidget, reason: 'a rider has to call them');
      await _tap(tester, find.text('Pickup'));
      expect(find.byKey(const ValueKey('checkout-phone-error')), findsNothing);
      await _applyCode(tester, 'hello');
      api.noOrder = refused;
      await _tap(tester, _pay);
      expect(find.text(refused.message), findsOneWidget);

      api.noOrder = null;
      await _tap(tester, find.byKey(const ValueKey('checkout-phone')));
      expect(find.text(collectorsPhoneNote), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '0806 000 0000');
      await _tap(tester, find.text('Save'));
      await _tap(tester, _pay);
      expect(api.numbers, ['+2348060000000']);
      expect(api.asked.last.voucher, 'HELLO');
      await _close(tester);
    });

    testWidgets('the menu says so only after the checkout has opened', (tester) async {
      final menu = Completer<void>();
      final api = _Api()
        ..noDelivery = {'r-jollof'}
        ..menuComes = menu.future;
      await _open(tester, api);
      await _tap(tester, find.text('Go to checkout'));
      expect(api.asked.last.way, 'delivery');
      menu.complete();
      await tester.pumpAndSettle();
      expect(find.text('Jollof Junction does not offer delivery'), findsOneWidget);
      expect(api.asked.last.way, 'pickup');
      expect(_canPay(tester), isTrue);
      await _close(tester);
    });

    testWidgets('who collects it sees where, before they pay', (tester) async {
      final api = _Api()
        ..shopAddress = '14 Test Street, Lekki Phase 1'
        ..plusMember = false;
      await _open(tester, api, cart: _twoShops);
      await _tap(tester, find.text('Go to checkout'));
      const plus = 'Free delivery with Yummy Chops Plus';
      expect(find.text('Collect it at'), findsNothing);
      expect(find.text(plus), findsOneWidget);
      await _tap(tester, find.text('Pickup'));
      expect(find.text('Collect it at'), findsOneWidget);
      expect(find.text('Jollof Junction'), findsNWidgets(2), reason: 'the place, and the price');
      expect(find.text(api.shopAddress), findsNWidgets(2), reason: 'each shop has its own');
      expect(find.text(plus), findsNothing, reason: 'nothing is delivered');
      await _close(tester);

      // One that has not said where it is: at least the area.
      await _open(tester, _Api());
      await _tap(tester, find.text('Go to checkout'));
      await _tap(tester, find.text('Pickup'));
      expect(find.text('Lekki Phase 1'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('how long it takes is the number of the server, without a made-up end', (tester) async {
      await _open(tester, _Api(), at: '/checkout');
      expect(find.text('About 40 min'), findsOneWidget);
      await _tap(tester, find.text('Pickup'));
      expect(find.text('Ready in about 40 min'), findsOneWidget);
      await _close(tester);
    });
  });

  group('a promo code', () {
    testWidgets('is applied when the price says so, not before', (tester) async {
      final refused = ApiException(422, 'voucher_invalid', 'This code has expired');
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      api.noPrice = refused;
      await _applyCode(tester, 'old50');
      expect(find.text(refused.message), findsNWidgets(2), reason: 'where the price was, and above the grey button');
      expect(find.textContaining('applied'), findsNothing);
      expect(find.text('Try again'), findsNothing, reason: 'asking again gives the same answer');

      api.noPrice = null;
      await tester.enterText(find.widgetWithText(TextField, 'Promo or voucher code'), 'save500');
      await _tap(tester, find.text('Apply'));
      expect(find.text('SAVE500 applied'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('one that is refused only with the order can be taken off beside the Pay button', (tester) async {
      final refused = ApiException(422, 'voucher_invalid', 'This voucher was used with this phone number already.');
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      await _applyCode(tester, 'hello');
      expect(find.text('HELLO applied'), findsOneWidget);
      api.noOrder = refused;
      await _tap(tester, _pay);
      expect(find.text(refused.message), findsOneWidget);
      expect(find.text('HELLO applied'), findsNothing);
      expect(api.paid, isEmpty);

      api.noOrder = null;
      await _tap(tester, find.text('Continue without it'));
      expect(find.text(refused.message), findsNothing);
      expect(api.asked.last.voucher, isNull);
      await _tap(tester, _pay);
      expect(api.paid, hasLength(1));
      await _close(tester);
    });

    testWidgets('a voucher that comes while the app is away can be picked, too', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      expect(find.byType(VoucherLine), findsNothing);
      api.vouchers = const [RewardVoucher(code: 'YCF-7Q2M', valueKobo: 100000)]; // a friend had their first order
      await comeBack(tester);
      await _tap(tester, find.text('Use it'));
      expect(api.asked.last.voucher, 'YCF-7Q2M');
      await _close(tester);
    });
  });

  group('their own vouchers', () {
    testWidgets('are in sight: one press takes one, or says how much is missing', (tester) async {
      final api = _Api()
        ..vouchers = const [
          RewardVoucher(code: 'YCF-BIG', valueKobo: 200000, minSubtotalKobo: 900000),
          RewardVoucher(code: 'YCF-7Q2M', valueKobo: 100000, minSubtotalKobo: 300000),
          RewardVoucher(code: 'YCF-SMALL', valueKobo: 50000),
        ];
      await _open(tester, api, at: '/checkout');
      expect(find.byType(VoucherLine), findsNWidgets(CheckoutScreen.ownVouchers));
      expect(find.text('₦1,000 off · orders from ₦3,000'), findsOneWidget);
      expect(find.text('₦500 off'), findsOneWidget);
      expect(find.text('Use it'), findsNWidgets(2), reason: 'those that count come first');
      await _tap(tester, find.byKey(const ValueKey('checkout-promo')));
      expect(find.text('₦2,000 off · YCF-BIG'), findsOneWidget, reason: 'the others are behind the field');

      await _tap(tester, find.text('Use it').first);
      expect(api.asked.last.voucher, 'YCF-7Q2M');
      expect(find.text('₦1,000 off this order'), findsOneWidget);
      await _tap(tester, find.text('Take it off'));
      expect(api.asked.last.voucher, isNull);
      expect(find.text('₦1,000 off · orders from ₦3,000'), findsOneWidget);
      await _close(tester);

      api.vouchers = [api.vouchers.first];
      await _open(tester, api, at: '/checkout');
      expect(find.text('Add ₦1,500 more to use your ₦2,000 off.'), findsOneWidget);
      expect(find.text('Use it'), findsNothing);
      await _close(tester);
    });

    testWidgets('with several shops it says whose order it goes with', (tester) async {
      final api = _Api()..vouchers = const [RewardVoucher(code: 'YCF-7Q2M', valueKobo: 100000, minSubtotalKobo: 900000)];
      await _open(tester, api, at: '/checkout', cart: _twoShops);
      expect(find.text('Add ₦1,500 more from Suya Lane to use your ₦1,000 off.'), findsOneWidget);
      await _close(tester);
    });
  });

  group("a friend's invitation typed as a promo code", () {
    testWidgets('is sent on, once, and what it brings is applied', (tester) async {
      final api = _Api()
        ..invitation = 'ADA7Q2M'
        ..gift = const RewardVoucher(code: 'YCF-NEW1', valueKobo: 100000, minSubtotalKobo: 300000);
      await _open(tester, api, at: '/checkout');
      await _applyCode(tester, 'ada7q2m');
      expect(api.invitedBy, ['ADA7Q2M']);
      expect(api.asked.last.voucher, 'YCF-NEW1');
      expect(find.text("₦1,000 off from your friend's invitation"), findsOneWidget);
      expect(find.text('YCF-NEW1 applied'), findsOneWidget);
      expect(_canPay(tester), isTrue);

      await _changePhone(tester);
      expect((api.asked.last.voucher, api.invitedBy.length), ('YCF-NEW1', 1));
      await _close(tester);
    });

    testWidgets('brings a voucher for a larger order: it says how much is missing', (tester) async {
      final api = _Api()
        ..invitation = 'ADA7Q2M'
        ..gift = const RewardVoucher(code: 'YCF-NEW1', valueKobo: 100000, minSubtotalKobo: 1050000);
      await _open(tester, api, at: '/checkout');
      await _applyCode(tester, 'ada7q2m');
      expect(find.text("₦1,000 off from your friend's invitation. Add ₦3,000 more to use it."), findsOneWidget);
      expect(api.asked.last.voucher, isNull);
      expect(_canPay(tester), isTrue);
      await _close(tester);
    });

    testWidgets('brings nothing: it says so, and the order goes on', (tester) async {
      final api = _Api()..invitation = 'ADA7Q2M';
      await _open(tester, api, at: '/checkout');
      await _applyCode(tester, 'ada7q2m');
      expect(find.text("Your friend's invitation is noted. There is no discount for it now."), findsOneWidget);
      expect(api.asked.last.voucher, isNull);
      expect(_canPay(tester), isTrue);
      await _close(tester);
    });

    testWidgets('does not count: the words of the server, and the way on without it', (tester) async {
      final no = ApiException(409, 'referral_used', 'Invitation codes are for your first order');
      final api = _Api()
        ..invitation = 'ADA7Q2M'
        ..notInvited = no;
      await _open(tester, api, at: '/checkout');
      await _applyCode(tester, 'ada7q2m');
      expect(find.text(no.message), findsNWidgets(2));
      expect(_canPay(tester), isFalse);
      await _tap(tester, find.text('Continue without it'));
      expect(find.text(no.message), findsNothing);
      expect((api.asked.last.voucher, api.invitedBy.length), (null, 1));
      expect(_canPay(tester), isTrue);
      await _close(tester);
    });

    testWidgets('gets no answer: "Try again" sends it again', (tester) async {
      final api = _Api()
        ..invitation = 'ADA7Q2M'
        ..gift = const RewardVoucher(code: 'YCF-NEW1', valueKobo: 100000)
        ..notInvited = _offline;
      await _open(tester, api, at: '/checkout');
      await _applyCode(tester, 'ada7q2m');
      expect(find.text(_noConnection), findsNWidgets(2));
      api.notInvited = null;
      await _tap(tester, find.text('Try again'));
      expect(api.invitedBy, hasLength(2));
      expect(api.asked.last.voucher, 'YCF-NEW1');
      await _close(tester);
    });
  });

  group('what they typed at checkout', () {
    const street = '5 Test Close';
    final streetField = find.widgetWithText(TextField, 'Street address');
    String? typed(WidgetTester tester) => streetField.evaluate().isEmpty ? null : tester.widget<TextField>(streetField).controller!.text;

    /// Everything that can be typed, without a saved address.
    Future<void> type(WidgetTester tester) async {
      await tester.enterText(streetField, street);
      await tester.pump(CheckoutScreen.quoteDelay);
      await _tap(tester, find.text('Estate, house and gate'));
      await tester.enterText(find.widgetWithText(TextField, 'House, block, floor or flat (optional)'), 'Block D');
      await _tap(tester, find.text('Save'));
      await _tap(tester, find.text('Instructions for the rider'));
      await tester.enterText(find.widgetWithText(TextField, 'Gate code or landmark'), 'Code 1234');
      await _tap(tester, find.text('Save'));
      await _changePhone(tester);
    }

    testWidgets('is there again after the cart, and no saved address takes its place', (tester) async {
      final api = _Api()..saved = const [];
      final app = await _open(tester, api, at: '/checkout');
      await type(tester);
      await _tap(tester, find.text('Any allergies?'));
      await tester.enterText(find.widgetWithText(TextField, 'Allergies or food needs'), 'Peanuts');
      await _tap(tester, find.text('Save'));

      await _tap(tester, find.byTooltip('Back'));
      expect(find.byType(CheckoutScreen), findsNothing);
      api.saved = const [_home]; // by now there is one, from another phone
      app.invalidate(addressesProvider);
      await _tap(tester, find.text('Go to checkout'));
      expect(typed(tester), street);
      expect(find.text('Peanuts'), findsOneWidget);
      final sent = api.asked.last.address!;
      expect((sent.line1, sent.building, sent.instructions, sent.contactPhone), (street, 'Block D', 'Code 1234', '+2348060000000'));
      expect(find.text('Home'), findsNothing);
      await _close(tester);
    });

    testWidgets('a place they chose instead of the saved one, and how they get it, are there again, too', (tester) async {
      final api = _Api();
      await _open(tester, api, at: '/checkout');
      expect(find.text('Home'), findsOneWidget);
      await _tap(tester, find.text('Use my current location'));
      await _tap(tester, find.text('Pickup'));
      await _tap(tester, find.byTooltip('Back'));
      await _tap(tester, find.text('Go to checkout'));
      expect(api.asked.last.way, 'pickup');
      await _tap(tester, find.text('Delivery'));
      expect(api.asked.last.address!.line1, '3 Commercial Avenue, Yaba, Lagos');
      expect(find.text('Home'), findsNothing);
      await _close(tester);
    });

    testWidgets('a saved address that they chose and that is gone by now is not used', (tester) async {
      final api = _Api();
      final app = await _open(tester, api, at: '/checkout');
      await _tap(tester, find.byTooltip('Change address'));
      await _tap(tester, find.text('Work'));
      await _tap(tester, find.byTooltip('Back'));
      api.saved = const [_home];
      app.invalidate(addressesProvider);
      await _tap(tester, find.text('Go to checkout'));
      expect(api.asked.last.address!.line1, _home.line1);
      expect(find.text('Work'), findsNothing);
      await _close(tester);
    });

    for (final paid in [false, true]) {
      testWidgets('the payment page closed, and the order is ${paid ? 'paid: the next one starts anew' : 'not paid: it stays'}', (
        tester,
      ) async {
        final api = _Api()..saved = const [];
        final app = await _open(tester, api, at: '/checkout');
        await type(tester);
        await _tap(tester, _pay);
        final order = 'o-${api.ordered.single}';
        expect(find.text('PAGE /orders/$order'), findsOneWidget);
        if (paid) api.became[order] = 'paid';
        _fill(app);
        final router = GoRouter.of(tester.element(find.text('PAGE /orders/$order')));
        unawaited(router.push('/cart'));
        await tester.pumpAndSettle();
        await _tap(tester, find.text('Go to checkout'));
        expect(typed(tester), paid ? '' : street);
        expect(find.text('They help the rider find your door'), paid ? findsOneWidget : findsNothing);
        await _close(tester);
      });
    }

    test('is nobody else’s', () async {
      final auth = FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'));
      final app = ProviderContainer(overrides: [authRepositoryProvider.overrideWithValue(auth)]);
      addTearDown(app.dispose);
      app.listen(checkoutDraftProvider, (_, _) {});
      await pumpEventQueue();
      const typed = (wanted: 'delivery', scheduledFor: null, allergies: null, ifSoldOut: null, phone: '08031234567', address: null);
      app.read(checkoutDraftProvider.notifier)
        ..keep(typed)
        ..ordered('o1');
      expect((app.read(checkoutDraftProvider), app.read(checkoutDraftProvider.notifier).order), (typed, 'o1'));
      await auth.signInWithEmail('obi@example.com', 'a-password');
      await pumpEventQueue();
      expect((app.read(checkoutDraftProvider), app.read(checkoutDraftProvider.notifier).order), (null, null));
    });
  });

  group('the saved address that an order starts with', () {
    Area area(String name) => lagosAreas.firstWhere((area) => area.name == name);
    const elsewhere = 'This address is not in Surulere, the area you chose. Price and time are for this address.';
    Future<void> gateCode(WidgetTester tester) async {
      await _tap(tester, find.text('Instructions for the rider'));
      await tester.enterText(find.widgetWithText(TextField, 'Gate code or landmark'), 'Code 1234');
      await _tap(tester, find.text('Save'));
    }

    testWidgets('is the one in the area they chose, before the first one', (tester) async {
      final api = _Api();
      await _open(
        tester,
        api,
        at: '/checkout',
        cart: (app) {
          _fill(app);
          app.read(areaProvider.notifier).select(area('Yaba'));
        },
      );
      expect(api.asked.last.address!.line1, _work.line1);
      expect(find.textContaining('the area you chose'), findsNothing);
      await _close(tester);
    });

    testWidgets('is the first one when none is in that area, and it says so until they choose one', (tester) async {
      final api = _Api();
      final app = await _open(
        tester,
        api,
        at: '/checkout',
        cart: (app) {
          _fill(app);
          app.read(areaProvider.notifier).select(area('Surulere'));
        },
      );
      expect(api.asked.last.address!.line1, _home.line1);
      expect(find.text(elsewhere), findsOneWidget);
      expect(_canPay(tester), isTrue, reason: 'it is only said');

      await gateCode(tester);
      expect(find.text(elsewhere), findsOneWidget, reason: 'nobody chose it by saying how to get in there');
      await _tap(tester, find.byTooltip('Back'));
      await _tap(tester, find.text('Go to checkout'));
      expect((api.asked.last.address!.line1, api.asked.last.address!.instructions), (_home.line1, 'Code 1234'));
      expect(find.text(elsewhere), findsOneWidget);

      await _tap(tester, find.byTooltip('Change address'));
      await _tap(tester, find.text('Work'));
      expect(api.asked.last.address!.line1, _work.line1);
      expect(find.text(elsewhere), findsNothing, reason: 'they chose it just now');

      // Then they look at the shops of another area: what they chose stays, and it is said.
      await _tap(tester, find.byTooltip('Back'));
      app.read(areaProvider.notifier).select(area('Ikoyi'));
      await _tap(tester, find.text('Go to checkout'));
      expect(api.asked.last.address!.line1, _work.line1);
      expect(find.textContaining('This address is not in Ikoyi, the area you chose.'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('is the one in use, also when another one is in the same area', (tester) async {
      final mum = _work.copyWith(id: 'a3', label: 'Mum', line1: '1 Test Street');
      final api = _Api()..saved = [_home, _work, mum];
      await _open(
        tester,
        api,
        at: '/checkout',
        cart: (app) {
          _fill(app);
          app.read(usedAddressProvider.notifier).use(mum);
        },
      );
      expect(api.asked.last.address!.line1, mum.line1);
      await _close(tester);
    });

    testWidgets('is the one they put in use since, also when they typed a gate code for the one of before', (tester) async {
      final api = _Api();
      final app = await _open(tester, api, at: '/checkout');
      await gateCode(tester);
      expect(api.asked.last.address!.line1, _home.line1);
      await _tap(tester, find.byTooltip('Back'));
      app.read(usedAddressProvider.notifier).use(_work);
      await _tap(tester, find.text('Go to checkout'));
      expect((api.asked.last.address!.line1, api.asked.last.address!.instructions), (_work.line1, null), reason: 'it is the code of another gate');
      expect(find.text('Code 1234'), findsNothing);
      await _close(tester);
    });

    testWidgets('is the one they said "Deliver here" for, also when they had chosen another place here before', (tester) async {
      final api = _Api();
      final app = await _open(tester, api, at: '/checkout');
      await _tap(tester, find.text('Use my current location'));
      await _tap(tester, find.text('Any allergies?'));
      await tester.enterText(find.widgetWithText(TextField, 'Allergies or food needs'), 'Peanuts');
      await _tap(tester, find.text('Save'));
      expect(api.asked.last.address!.line1, '3 Commercial Avenue, Yaba, Lagos');
      await _tap(tester, find.byTooltip('Back'));
      app.read(usedAddressProvider.notifier).use(_work); // as the button does (test/addresses_test.dart)
      app.read(checkoutDraftProvider.notifier).forgetAddress();
      await _tap(tester, find.text('Go to checkout'));
      expect(api.asked.last.address!.line1, _work.line1);
      expect(find.text('Peanuts'), findsOneWidget, reason: 'what else they typed stays');
      await _close(tester);
    });
  });

  group('why it can’t be paid stands above the button', () {
    Finder inTheBar(String words) => find.descendant(of: find.byType(StickyBottomBar), matching: find.text(words));

    testWidgets('no address, then half of one, then no number', (tester) async {
      final api = _Api()..saved = const [];
      await _open(tester, api, at: '/checkout', number: null);
      await _tap(tester, inTheBar('Choose a delivery address to go on.'));
      final search = find.widgetWithText(TextField, 'Search street, estate or landmark');
      expect(search, findsOneWidget, reason: 'a touch leads there');
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(search, findsNothing);

      await tester.enterText(find.widgetWithText(TextField, 'Street address'), '5');
      await tester.pumpAndSettle();
      expect(inTheBar('Add your street and house number so the rider can find you.'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Street address'), '5 Test Close');
      await tester.pump(CheckoutScreen.quoteDelay);
      await tester.pumpAndSettle();
      await _tap(tester, inTheBar(missingPhoneMessage));
      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '0806 000 0000');
      await _tap(tester, find.text('Save'));
      expect(inTheBar(missingPhoneMessage), findsNothing);
      expect(_canPay(tester), isTrue);
      await _close(tester);
    });

    testWidgets('the words of the server, with the shop when there are several', (tester) async {
      final closed = ApiException(409, 'restaurant_closed', 'This shop is closed at that time');
      final api = _Api()..noPrice = closed;
      await _open(tester, api, at: '/checkout', cart: _twoShops);
      expect(inTheBar('Suya Lane: ${closed.message}'), findsOneWidget);
      expect(_canPay(tester), isFalse);
      await _close(tester);
    });
  });

  testWidgets('more shops than one payment covers: it says so, and nothing is ordered', (tester) async {
    void cart(ProviderContainer app, int shops) {
      final it = app.read(cartProvider.notifier)..clear();
      for (var i = 0; i < shops; i++) {
        it.add('r$i', 'Shop $i', CartItem(itemId: 'i$i', name: 'Thing $i', unitPriceKobo: 100000, quantity: 1));
      }
    }

    final api = _Api();
    final app = await _open(tester, api, at: '/checkout', phone: const Size(420, 9000), cart: (app) => cart(app, 12));
    const words = 'One payment can cover up to 10 shops. Remove the items of';
    expect(find.text('$words 2 shops to continue.'), findsOneWidget);
    expect(_canPay(tester), isFalse);
    cart(app, 11);
    await tester.pump(CheckoutScreen.quoteDelay);
    await tester.pumpAndSettle();
    expect(find.text('$words 1 shop to continue.'), findsOneWidget);
    cart(app, 10);
    await tester.pump(CheckoutScreen.quoteDelay);
    await tester.pumpAndSettle();
    expect(find.textContaining('One payment can cover'), findsNothing);
    expect(_canPay(tester), isTrue);
    expect(api.ordered, isEmpty);
    await _close(tester);
  });

  testWidgets('a thing without a picture has a bag: it may be a medicine', (tester) async {
    await _open(tester, _Api());
    expect(find.byIcon(Icons.shopping_bag_rounded), findsWidgets);
    expect(find.byIcon(Icons.fastfood_rounded), findsNothing);
    await _close(tester);
  });

  group('on a small phone', () {
    /// Everything at once: notes, marks, a message, vouchers, an address in another area, and why it can't be paid.
    _Api api() => _Api()
      ..dishes = [_jollof, _moiMoi.copyWith(isAvailable: false), _platter]
      ..vouchers = const [
        RewardVoucher(code: 'YCF-7Q2M', valueKobo: 100000, minSubtotalKobo: 300000),
        RewardVoucher(code: 'YCF-BIG', valueKobo: 200000, minSubtotalKobo: 900000),
      ]
      ..smallOrderFeeKobo = 30000
      ..smallOrderBelow = 300000
      ..noPayment = ApiException(
        409,
        'no_longer_available',
        'Moi Moi and Party Jollof Rice are sold out. Please take them out of your cart, or choose something else.',
        {
          'items': ['Moi Moi', 'Party Jollof Rice'],
        },
      );
    void cart(ProviderContainer app) {
      _fill(app);
      final it = app.read(cartProvider.notifier);
      it.setNote(app.read(cartProvider).items.first.key, 'Less pepper, please, and pack the turkey on its own');
      app.read(areaProvider.notifier).select(lagosAreas.firstWhere((area) => area.name == 'Surulere'));
    }

    // An overflow anywhere on the page fails the test by itself.
    testWidgets('the cart, the checkout and their sheets fit with large letters', (tester) async {
      for (final letters in [1.6, 2.0]) {
        await _open(tester, api(), phone: const Size(360, 640), letters: letters, cart: cart);
        await tester.drag(find.byType(ListView).first, const Offset(0, -500));
        await tester.pumpAndSettle();
        // "You might also like", with a name of two lines.
        await tester.scrollUntilVisible(find.text(_platter.name), 300, scrollable: find.byType(Scrollable).first);
        await tester.pumpAndSettle();
        await _close(tester);

        // All of the checkout, and then with what its bar says while it can't be paid.
        await _open(tester, api(), at: '/checkout', phone: const Size(360, 6000), letters: letters, cart: cart);
        await _tap(tester, _pay);
        expect(find.text('Back to the cart'), findsOneWidget);
        await _tap(tester, find.text('Back to the cart'));
        await _close(tester);

        // The bar at the bottom has room for the message and what to do about it, and leaves some of the page.
        await _open(tester, api(), at: '/checkout', phone: const Size(360, 640), letters: letters, cart: cart);
        await _tap(tester, _pay);
        final message = tester.getRect(find.textContaining('Moi Moi and Party Jollof Rice are sold out.'));
        expect(message.top, greaterThan(100), reason: 'letters of $letters');
        expect(tester.getRect(find.text('Back to the cart')).bottom, lessThan(640), reason: 'letters of $letters');
        await _tap(tester, find.text('Back to the cart'));
        expect(find.byType(CartScreen), findsOneWidget);
        await _close(tester);

        // With the keyboard, there is little room left.
        await _open(tester, api(), phone: const Size(360, 640), letters: letters, cart: cart);
        await _tap(tester, find.text('Change'));
        tester.view.viewInsets = const FakeViewPadding(bottom: 300);
        await tester.pumpAndSettle();
        final field = find.widgetWithText(TextField, 'Your note');
        await tester.enterText(field, 'Less pepper, please, and pack the turkey on its own ' * 3);
        await tester.pumpAndSettle();
        await _tap(tester, find.text('Save'));
        expect(field, findsNothing);
        tester.view.viewInsets = FakeViewPadding.zero;
        await _close(tester);
      }
    });

    testWidgets('the question about the address and the times of a later order', (tester) async {
      final semantics = tester.ensureSemantics();
      for (final letters in [1.0, 1.6, 2.0]) {
        Future<void> check(String what) async {
          for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline]) {
            await expectLater(tester, meetsGuideline(rule), reason: '$what, letters of $letters');
          }
        }

        const phone = Size(360, 640);
        await _open(tester, _Api(), at: '/checkout', phone: phone, letters: letters, here: yaba);
        await _tap(tester, _pay);
        expect(find.text('Is this address correct?'), findsOneWidget);
        await check('the address');
        await _tap(tester, find.text('Edit address'));
        expect(find.widgetWithText(TextField, 'Search street, estate or landmark'), findsOneWidget);
        await _close(tester);

        await _open(tester, _Api(), at: '/checkout', phone: const Size(360, 6000), letters: letters);
        await _tap(tester, find.byKey(const ValueKey('delivery-options')));
        await _tap(tester, find.byKey(const ValueKey('schedule-option')));
        tester.view.physicalSize = phone;
        await tester.pumpAndSettle();
        await check('the days');
        await tester.drag(find.byType(CustomScrollView), const Offset(0, -300));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Tomorrow')); // the days stay where they are
        await tester.pumpAndSettle();
        // The first one that is not behind the days: how far down the list is depends on the hour.
        final time = find.descendant(of: find.byType(SliverGrid), matching: find.byType(ChoiceChip)).hitTestable().first;
        await _tap(tester, time);
        await check('the times');
        for (final chip in [find.widgetWithText(ChoiceChip, 'Tomorrow'), time]) {
          expect(tester.getSize(chip).height, greaterThanOrEqualTo(48), reason: 'letters of $letters');
        }
        await _tap(tester, find.textContaining('Schedule for Tomorrow, '));
        tester.view.physicalSize = const Size(360, 6000); // the whole page again
        await tester.pumpAndSettle();
        expect(find.text('Scheduled'), findsOneWidget);
        await _close(tester);
      }
      semantics.dispose();
    });

    testWidgets('they can be used with fingers and with a screen reader', (tester) async {
      final semantics = tester.ensureSemantics();
      for (final brightness in Brightness.values) {
        Future<void> check(String what) async {
          for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
            await expectLater(tester, meetsGuideline(rule), reason: '$what, $brightness');
          }
        }

        const phone = Size(360, 5000);
        await _open(tester, api(), at: '/checkout', phone: phone, brightness: brightness, cart: cart);
        expect(find.textContaining('the area you chose'), findsOneWidget);
        await check('checkout');
        await _tap(tester, find.text('Use it'));
        await _tap(tester, find.text('Pickup'));
        await check('checkout of what they collect');
        await _tap(tester, find.text('Delivery'));
        await _tap(tester, find.text('Estate, house and gate'));
        await check('the way to the door');
        await _tap(tester, find.text('Save'));
        await _tap(tester, _pay);
        await check('checkout that says no');
        await _tap(tester, find.text('Back to the cart'));
        await check('the cart');
        await _tap(tester, find.text('Change'));
        await check('a note');
        await _close(tester);
      }
      semantics.dispose();
    });
  });
}
