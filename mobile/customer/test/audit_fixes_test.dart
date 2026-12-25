import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/cart/cart_controller.dart' show withAllergies;
import 'package:gud_meal_customer/features/cart/contact_phone.dart';
import 'package:gud_meal_customer/features/group/group_screens.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/plus/plus_screen.dart';
import 'package:gud_meal_customer/features/profile/profile_screen.dart';
import 'package:gud_meal_customer/features/restaurant/restaurant_screen.dart' show ItemSheet;
import 'package:gud_meal_customer/features/rewards/rewards_screen.dart';
import 'package:gud_meal_customer/features/wallet/wallet_screen.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Bugs found in the audit of 24 December 2026, each with the test that showed it.

const _yaba = Area('Yaba', GeoPoint(lat: 6.5095, lng: 3.3711));

class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 'tok');

  /// What the payments below were asked for, and with which key.
  final asked = <(Object, String)>[];
  ApiException? refuses;
  final updated = <(String, DeliveryAddress)>[];
  List<DeliveryAddress> saved = const [];

  @override
  Future<List<DeliveryAddress>> addresses() async => saved;
  @override
  Future<void> updateAddress(String id, DeliveryAddress a) async => updated.add((id, a));
  @override
  Future<WalletOverview> wallet() async => const WalletOverview(balanceKobo: 1000000);

  TopUpResult _pay(Object what, String key) {
    asked.add((what, key));
    if (refuses != null) throw refuses!;
    return const TopUpResult(reference: 'YC-1', provider: 'wallet', amountKobo: 0);
  }

  @override
  Future<TopUpResult> topUpWallet(int amountKobo, String idempotencyKey) async => _pay(amountKobo, idempotencyKey);

  @override
  Future<PlusOverview> plus() async => const PlusOverview(plan: PlusPlan(priceKobo: 150000));
  @override
  Future<({TopUpResult payment, PlusOverview plus})> subscribePlus(String idempotencyKey, {String? provider, bool autoRenew = true}) async =>
      (payment: _pay(provider ?? 'card', idempotencyKey), plus: await plus());

  @override
  Future<RewardsOverview> rewards() async => const RewardsOverview(
        points: 1240,
        redeem: RewardsRedeem(stepPoints: 500, stepValueKobo: 50000, redeemablePoints: 1000, minSubtotalKobo: 200000),
        referral: RewardsReferral(code: 'ADAO7K2P', friendGetsKobo: 100000, youGetKobo: 100000),
      );
  @override
  Future<RewardVoucher> redeemPoints(int points, String idempotencyKey) async {
    _pay(points, idempotencyKey);
    return RewardVoucher(code: 'YCP-7Q2K9X', valueKobo: points * 100);
  }

  @override
  Future<List<RewardVoucher>> myVouchers() async => const [];

  String split = 'each';
  @override
  Future<GroupOrder> group(String id) async => GroupOrder(
        id: id,
        code: 'AB3K7P',
        status: 'ordered',
        splitMode: split,
        isHost: true,
        hostName: 'Ada',
        restaurant: const GroupRestaurant(id: 'r-jollof', name: 'Jollof Junction'),
        order: const GroupOrderRef(id: 'o1', shortCode: 'GM12AB', status: 'pending_payment', totalKobo: 1046154),
        totalKobo: 1046154,
        remainingKobo: 1046154,
        myShare: const GroupMyShare(amountKobo: 369231, itemsKobo: 300000, status: 'unpaid'),
        canPay: true,
      );
  @override
  Future<({TopUpResult payment, GroupOrder group})> payGroupShare(String id, String idempotencyKey, {String? provider, bool coverRest = false}) async =>
      (payment: _pay(coverRest, idempotencyKey), group: await group(id));

  FoodPreferences preferences = const FoodPreferences(allergens: ['peanuts', 'shellfish'], dietary: ['halal']);
  var preferencesDown = false;
  final savedPreferences = <FoodPreferences>[];
  @override
  Future<FoodPreferences> foodPreferences() async => preferencesDown ? throw ApiException(0, 'network_error', "We couldn't reach Yummy Chops.") : preferences;
  @override
  Future<FoodPreferences> saveFoodPreferences(FoodPreferences p) async {
    savedPreferences.add(p);
    return p;
  }

  String orderStatus = 'in_transit';
  String? groupId;
  var codesDown = false;
  @override
  Future<Order> order(String id) async => Order(
        id: id,
        shortCode: 'GM12AB',
        vertical: 'food',
        status: orderStatus,
        restaurantName: 'Jollof Junction',
        groupOrderId: groupId,
        reviewed: reviewed,
        progress: orderStatus == 'in_transit' ? const OrderProgress(step: 4, label: 'On the way') : null,
        breakdown: const PriceBreakdown(subtotalKobo: 900000, deliveryFeeKobo: 100000, serviceFeeKobo: 46154, vatKobo: 0, totalKobo: 1046154),
        payment: OrderPayment(provider: 'paystack', status: orderStatus == 'in_transit' ? 'paid' : 'pending'),
      );
  final tickets = <({String category, String description, String? orderId})>[];
  List<MyTicket> answered = const [];
  @override
  Future<void> openSupportTicket({required String category, required String description, String? orderId}) async =>
      tickets.add((category: category, description: description, orderId: orderId));
  @override
  Future<List<MyTicket>> myTickets() async => answered;
  @override
  Future<List<Order>> myOrders() async => const [];
  final reviews = <(String, int, int?, String?)>[];
  @override
  Future<void> reviewOrder(String id, {required int foodRating, int? deliveryRating, String? comment}) async {
    if (refuses != null) throw refuses!;
    reviews.add((id, foodRating, deliveryRating, comment));
    reviewed = true;
  }

  var reviewed = false;
  @override
  Future<String?> deliveryCode(String id) async => codesDown ? throw ApiException(0, 'network_error', 'offline') : '4821';
  @override
  Future<LiveTracking> liveTracking(String orderId) async => throw ApiException(0, 'network_error', 'offline');
}

/// [settle]: false for a screen with a spinner that keeps turning (the live map while there is no connection).
Future<ProviderContainer> _open(WidgetTester tester, Widget screen, _Api api, {bool settle = true}) async {
  tester.view.physicalSize = const Size(1080, 5200);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  final container = ProviderContainer(overrides: [
    authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
    apiProvider.overrideWithValue(api),
  ]);
  addTearDown(container.dispose);
  await tester.pumpWidget(UncontrolledProviderScope(
    container: container,
    child: MaterialApp.router(
      theme: buildGudMealTheme(Brightness.light),
      routerConfig: GoRouter(routes: [
        GoRoute(path: '/', builder: (_, _) => screen),
        GoRoute(path: '/group/:id', builder: (_, s) => Scaffold(body: Text('GROUP ${s.pathParameters['id']}'))),
      ]),
    ),
  ));
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
  }
  return container;
}

/// Lets the screen's refresh timers go before the test ends.
Future<void> _close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

void main() {
  group('a payment the server refused can be put right and tried again', () {
    // The API answers a key once: asking for something else with the same key only got "already used".
    final refused = ApiException(422, 'validation_failed', 'Your wallet does not have enough');

    testWidgets('topping up the wallet', (tester) async {
      final api = _Api()..refuses = refused;
      await _open(tester, const WalletScreen(), api);
      await tester.enterText(find.byType(TextField).first, '5000');
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('top-up')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).first, '2000');
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('top-up')));
      await tester.pumpAndSettle();
      expect(api.asked.map((a) => a.$1), [500000, 200000]);
      expect(api.asked.map((a) => a.$2).toSet(), hasLength(2));
    });

    testWidgets('joining Plus', (tester) async {
      final api = _Api()..refuses = refused;
      await _open(tester, const PlusScreen(), api);
      final join = find.byKey(const ValueKey('plus-join'));
      await tester.tap(join);
      await tester.pumpAndSettle();
      await tester.tap(join);
      await tester.pumpAndSettle();
      expect(api.asked, hasLength(2));
      expect(api.asked.map((a) => a.$2).toSet(), hasLength(2));
    });

    testWidgets('changing points for a voucher', (tester) async {
      final api = _Api()..refuses = refused;
      await _open(tester, const RewardsScreen(), api);
      await tester.tap(find.byKey(const ValueKey('redeem-1000')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('redeem-500')));
      await tester.pumpAndSettle();
      expect(api.asked.map((a) => a.$1), [1000, 500]);
      expect(api.asked.map((a) => a.$2).toSet(), hasLength(2));
    });

    testWidgets('paying a share of a group order', (tester) async {
      final api = _Api()..refuses = refused;
      await _open(tester, const GroupScreen(id: 'g1'), api);
      final pay = find.byKey(const ValueKey('pay-share'));
      await tester.tap(pay);
      await tester.pumpAndSettle();
      await tester.tap(pay);
      await tester.pumpAndSettle();
      expect(api.asked.map((a) => a.$2).toSet(), hasLength(2));
      await _close(tester);
    });

    testWidgets('but no answer keeps the key, so nothing is paid twice', (tester) async {
      final api = _Api()..refuses = ApiException(0, 'network_error', 'offline');
      await _open(tester, const GroupScreen(id: 'g1'), api);
      final pay = find.byKey(const ValueKey('pay-share'));
      await tester.tap(pay);
      await tester.pumpAndSettle();
      await tester.tap(pay);
      await tester.pumpAndSettle();
      expect(api.asked.map((a) => a.$2).toSet(), hasLength(1));
      await _close(tester);
    });
  });

  group('food preferences', () {
    Future<void> open(WidgetTester tester, _Api api) async {
      await _open(tester, Scaffold(body: Builder(builder: (context) => TextButton(onPressed: () => showFoodPreferences(context), child: const Text('open')))), api);
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
    }

    testWidgets('that could not be read cannot be saved over', (tester) async {
      final api = _Api()..preferencesDown = true;
      await open(tester, api);
      expect(find.text("We couldn't reach Yummy Chops."), findsOneWidget);
      expect(find.text('Save preferences'), findsNothing, reason: 'saving the empty form would wipe the allergies');
      api.preferencesDown = false;
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.text('peanuts, shellfish'), findsOneWidget);
      await tester.tap(find.text('Save preferences'));
      await tester.pumpAndSettle();
      expect(api.savedPreferences.single.allergens, ['peanuts', 'shellfish']);
    });
  });

  group('the number the rider called', () {
    const home = DeliveryAddress(id: 'a-home', label: 'Home', line1: '5 Admiralty Way', location: GeoPoint(lat: 6.4478, lng: 3.4723), contactPhone: '08035550000');
    const work = DeliveryAddress(id: 'a-work', label: 'Work', line1: '12 Broad Street', location: GeoPoint(lat: 6.4541, lng: 3.3947));

    Future<List<(String, DeliveryAddress)>> remember(WidgetTester tester, DeliveryAddress? to) async {
      final api = _Api()..saved = const [home, work];
      late WidgetRef widgetRef;
      await _open(tester, Consumer(builder: (_, ref, _) {
        widgetRef = ref;
        return const SizedBox();
      }), api);
      await rememberContactPhone(widgetRef, '+2348031234567', deliveredTo: to);
      return api.updated;
    }

    testWidgets('never replaces the one saved with an address', (tester) async {
      expect(await remember(tester, home), isEmpty);
    });

    testWidgets('is kept with the saved address that had none', (tester) async {
      final updated = await remember(tester, work);
      expect(updated.single.$1, 'a-work');
      expect(updated.single.$2.contactPhone, '+2348031234567');
    });

    testWidgets("leaves Home alone when the order went to somebody else's place", (tester) async {
      expect(await remember(tester, const DeliveryAddress(line1: "Ngozi's flat", location: GeoPoint(lat: 6.6, lng: 3.35))), isEmpty);
    });
  });

  group('the delivery area', () {
    test('is remembered between launches', () async {
      SharedPreferences.setMockInitialValues({});
      final first = ProviderContainer(overrides: [areaStoreProvider.overrideWithValue(await SharedPrefsAreaStore.open())]);
      expect(first.read(areaProvider), lagosAreas.first);
      first.read(areaProvider.notifier).select(enuguAreas.first);
      await Future<void>.delayed(Duration.zero);
      first.dispose();

      final next = ProviderContainer(overrides: [areaStoreProvider.overrideWithValue(await SharedPrefsAreaStore.open())]);
      addTearDown(next.dispose);
      expect(next.read(areaProvider), enuguAreas.first);
      expect(next.read(areaProvider).location, enuguAreas.first.location);
    });

    test('starts in Lekki when nothing, or nothing readable, was kept', () async {
      SharedPreferences.setMockInitialValues({'delivery_area': '{"name": 7}'});
      final c = ProviderContainer(overrides: [areaStoreProvider.overrideWithValue(await SharedPrefsAreaStore.open())]);
      addTearDown(c.dispose);
      expect(c.read(areaProvider), lagosAreas.first);
      expect(_yaba == c.read(areaProvider), isFalse);
    });
  });

  test('the allergy note comes first and is never cut off by a long note about the food', () {
    const plain = CartLine(itemId: 'i1', quantity: 1);
    expect(withAllergies(const [plain, plain], 'peanuts').map((l) => l.notes), ['Allergies: peanuts', null]);
    final long = withAllergies([plain.copyWith(notes: 'less pepper, ' * 15)], 'peanuts, shellfish').single.notes!;
    expect(long, startsWith('Allergies: peanuts, shellfish · less pepper'));
    expect(long.length, 200);
    expect(withAllergies(const [plain], ' '), const [plain]);
  });

  testWidgets('an optional extra can be taken off again', (tester) async {
    const item = MenuItem(id: 'i1', restaurantId: 'r1', name: 'Party Jollof', priceKobo: 350000, optionGroupIds: ['size', 'drink']);
    const groups = {
      'size': OptionGroup(id: 'size', name: 'Size', minSelect: 1, maxSelect: 1, choices: [OptionChoice(id: 'small', name: 'Small')]),
      'drink': OptionGroup(id: 'drink', name: 'Drink', maxSelect: 1, choices: [OptionChoice(id: 'coke', name: 'Coke', priceDeltaKobo: 50000)]),
    };
    await _open(tester, const Scaffold(body: ItemSheet(item: item, groups: groups, restaurantId: 'r1', restaurantName: 'Jollof Junction')), _Api());
    await tester.tap(find.text('Small'));
    await tester.tap(find.textContaining('Coke'));
    await tester.pumpAndSettle();
    expect(find.text('Add to cart · ₦4,000'), findsOneWidget);
    await tester.tap(find.textContaining('Coke'));
    await tester.tap(find.text('Small')); // required: one stays chosen
    await tester.pumpAndSettle();
    expect(find.text('Add to cart · ₦3,500'), findsOneWidget);
  });

  group('the order screen', () {
    testWidgets('keeps showing the delivery code while the connection is bad', (tester) async {
      final api = _Api();
      final c = await _open(tester, const OrderScreen(id: 'o1'), api, settle: false);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Delivery code: 4821'), findsOneWidget);
      api.codesDown = true;
      c.invalidate(orderProvider('o1'));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Delivery code: 4821'), findsOneWidget, reason: 'the rider is at the door asking for it');
      await _close(tester);
    });

    testWidgets('sends the host of an each-pays group order to the group, where the shares are paid', (tester) async {
      final api = _Api()
        ..orderStatus = 'pending_payment'
        ..groupId = 'g1';
      await _open(tester, const OrderScreen(id: 'o1'), api);
      expect(find.text('Pay by card, transfer or USSD'), findsNothing, reason: 'the server refuses it: everyone pays their own share');
      await tester.tap(find.text('Open the group order'));
      await tester.pumpAndSettle();
      expect(find.text('GROUP g1'), findsOneWidget);
      await _close(tester);
    });

    // Help says "Open the order and report an issue"; there was no button for it, and nowhere to rate an order
    // either, so a real shop would have stayed "New" for everyone who orders in the app.
    testWidgets('lets the customer report a problem with the order in front of them', (tester) async {
      final api = _Api()..orderStatus = 'completed';
      await _open(tester, const OrderScreen(id: 'o1'), api);
      await tester.tap(find.text('Report a problem'));
      await tester.pumpAndSettle();
      expect(find.text('About order #GM12AB · Jollof Junction'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'The plantain was missing');
      await tester.tap(find.text('Send to support'));
      await tester.pumpAndSettle();
      expect(api.tickets.single.orderId, 'o1');
      expect(api.tickets.single.description, 'The plantain was missing');
      expect(find.textContaining('answer'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('lets the customer rate a finished order, once', (tester) async {
      final api = _Api()..orderStatus = 'completed';
      await _open(tester, const OrderScreen(id: 'o1'), api);
      await tester.tap(find.byTooltip('4 stars'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Tell others what you loved (optional)'), 'Smoky jollof');
      await tester.tap(find.text('Send rating'));
      await tester.pumpAndSettle();
      expect(api.reviews, [('o1', 4, 4, 'Smoky jollof')]);
      expect(find.text('Send rating'), findsNothing);
      await _close(tester);
    });

    testWidgets('offers neither before the order is paid for', (tester) async {
      final api = _Api()..orderStatus = 'pending_payment';
      await _open(tester, const OrderScreen(id: 'o1'), api);
      expect(find.text('Report a problem'), findsNothing);
      expect(find.text('Send rating'), findsNothing);
      await _close(tester);
    });

    testWidgets('still takes the payment when the host pays for everyone', (tester) async {
      final api = _Api()
        ..orderStatus = 'pending_payment'
        ..groupId = 'g1'
        ..split = 'host';
      await _open(tester, const OrderScreen(id: 'o1'), api);
      expect(find.text('Pay by card, transfer or USSD'), findsOneWidget);
      await _close(tester);
    });
  });
}
