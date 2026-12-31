import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/app.dart';
import 'package:gud_meal_customer/features/group/group_screens.dart';
import 'package:gud_meal_customer/features/home/home_screen.dart';
import 'package:gud_meal_customer/features/notices/notices.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/plus/plus_screen.dart';
import 'package:gud_meal_customer/features/rewards/rewards_screen.dart';
import 'package:gud_meal_customer/features/security/app_lock.dart';
import 'package:gud_meal_customer/features/support/request_screen.dart';
import 'package:gud_meal_customer/features/support/support_screen.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 't');
  String status = 'preparing';
  String paid = 'paid';
  int reads = 0;

  @override
  Future<Order> order(String id) async {
    reads++;
    return Order(id: id, shortCode: 'YC-1', status: status, restaurantName: 'Suya Lane', payment: OrderPayment(status: paid));
  }

  @override
  Future<List<OrderEvent>> orderEvents(String id) async => const [];
  @override
  Future<List<Order>> myOrders() async => const [];
  @override
  Future<OrderSummary> orderSummary() async => const OrderSummary();
  @override
  Future<List<DeliveryAddress>> addresses() async => const [
        DeliveryAddress(label: 'Home', line1: '1 Test Close', location: GeoPoint(lat: 6.45, lng: 3.47)),
      ];
  @override
  Future<List<MyTicket>> myTickets({String? role}) async => const [];
  @override
  Future<MyTicket> ticket(String id) async =>
      MyTicket(id: id, category: 'other', description: 'Hello', status: 'open', createdAt: DateTime.utc(2026, 12, 25));
  @override
  Future<List<PersonalNotice>> notices(String app) async => const [];
  @override
  Future<int> unreadNotices(String app) async => 0;
}

/// The server's side of the phone's address: takes everything.
class _Server extends GudMealApi {
  _Server() : super(baseUrl: 'http://fake', token: () async => 't');
  @override
  Future<void> registerPhone(String address, String app) async {}
  @override
  Future<void> forgetPhone(String address) async {}
}

class _Auth extends FakeAuthRepository {
  _Auth(super.user);
  int renewed = 0;
  @override
  Future<void> refreshToken() async => renewed++;
}

class _Finger implements BiometricAuth {
  bool right = false;
  @override
  Future<bool> isAvailable() async => true;
  @override
  Future<bool> authenticate(String reason) async => right;
}

const _ready = Notice(
  kind: NoticeKind.order,
  title: 'Ready',
  body: 'Your order from Suya Lane is ready',
  data: {'order_id': 'o1', 'status': 'ready_for_pickup'},
  channel: 'orders_v1',
  tag: 'order-o1',
);

void main() {
  late _Auth auth;
  late FakeNoticePhone phone;
  late PhoneNotices notices;
  late _Api api;

  Future<void> open(WidgetTester tester, {GmUser? user = const GmUser(uid: 'ada', name: 'Ada'), bool on = true, Notice? opener, NoticesAskedStore? asked, _Finger? lock}) async {
    tester.view.physicalSize = const Size(1080, 2340);
    tester.view.devicePixelRatio = 2.6;
    addTearDown(tester.view.reset);
    tester.platformDispatcher.accessibilityFeaturesTestValue = const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
    auth = _Auth(user);
    phone = FakeNoticePhone(on: on, opener: opener);
    api = _Api();
    notices = PhoneNotices(app: PhoneApp.customer, auth: auth, api: _Server(), phone: phone);
    addTearDown(notices.dispose);
    await notices.start();
    await tester.pumpWidget(PerUserScope(
      auth: auth,
      child: ProviderScope(
        overrides: [
          authRepositoryProvider.overrideWithValue(auth),
          apiProvider.overrideWithValue(api),
          forYouProvider.overrideWith((ref) async => const <RestaurantCard>[]),
          phoneNoticesProvider.overrideWithValue(notices),
          noticesAskedStoreProvider.overrideWithValue(asked ?? NoticesAskedStore()),
          if (lock != null) ...[
            appLockStoreProvider.overrideWithValue(MemoryAppLockStore(enabled: true)),
            biometricAuthProvider.overrideWithValue(lock),
          ],
        ],
        child: const GudMealApp(),
      ),
    ));
    await tester.pumpAndSettle();
  }

  GoRouter router(WidgetTester tester) => GoRouter.of(tester.element(find.byType(Scaffold).first));

  Future<void> go(WidgetTester tester, String page) async {
    router(tester).push(page);
    await tester.pumpAndSettle();
  }

  Future<void> tap(WidgetTester tester, Notice notice) async {
    phone.tap(notice);
    // Not until everything stands still: a page without a server keeps loading.
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
  }

  Future<void> close(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 1));
  }

  testWidgets('a notice opens its order on top of the page the customer was on', (tester) async {
    await open(tester, opener: _ready);
    expect(find.byType(OrderScreen), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.byType(OrderScreen), findsNothing);
    expect(find.byType(HomeScreen), findsOneWidget);

    await go(tester, '/plus');
    await tap(tester, _ready);
    expect(find.byType(OrderScreen), findsOneWidget);
    await tap(tester, _ready); // already there
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.byType(PlusScreen), findsOneWidget);
    await close(tester);
  });

  testWidgets('a new guest: the tap waits until the app has signed them in', (tester) async {
    await open(tester, user: null, opener: _ready);
    expect(auth.currentUser?.isAnonymous, isTrue);
    expect(find.byType(OrderScreen), findsOneWidget);
    await close(tester);
  });

  testWidgets('with the fingerprint lock on, the page of a tapped notice stays behind it', (tester) async {
    final finger = _Finger();
    await open(tester, opener: _ready, lock: finger);
    expect(find.byKey(const ValueKey('app-lock')), findsOneWidget);
    expect(find.byType(OrderScreen), findsNothing);
    finger.right = true;
    await tester.tap(find.byKey(const ValueKey('app-unlock')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('app-lock')), findsNothing);
    expect(find.byType(OrderScreen), findsOneWidget);
    await close(tester);
  });

  testWidgets('news that comes with the app open: shown, except for the order on the screen, which is read again', (tester) async {
    await open(tester);
    phone.arrive(_ready);
    await tester.pumpAndSettle();
    expect(phone.showing.keys, ['order-o1']);
    await go(tester, '/orders/o1');
    expect(phone.showing, isEmpty, reason: 'they are looking at it');
    final reads = api.reads;
    api.status = 'ready_for_pickup';
    phone.arrive(_ready);
    await tester.pumpAndSettle();
    expect(phone.showing, isEmpty);
    expect(api.reads, greaterThan(reads));
    phone.arrive(const Notice(kind: NoticeKind.order, data: {'order_id': 'o2'}, channel: 'orders_v1', tag: 'order-o2'));
    await tester.pumpAndSettle();
    expect(phone.showing.keys, ['order-o2'], reason: 'about another order');
    await close(tester);
  });

  testWidgets('what came while the phone was away goes when they are back on that order', (tester) async {
    await open(tester);
    await go(tester, '/orders/o1');
    for (final state in [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    phone.showByItself(_ready);
    for (final state in [AppLifecycleState.hidden, AppLifecycleState.inactive, AppLifecycleState.resumed]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    expect(phone.showing, isEmpty);
    await close(tester);
  });

  testWidgets('every kind of news opens its page; what has none is told', (tester) async {
    await open(tester);
    for (final (kind, data, page) in [
      // "Chapman is sold out": the question waits on the page of the order.
      (NoticeKind.order, {'order_id': 'o1', 'status': 'restaurant_accepted', 'change_id': 'c1'}, OrderScreen),
      (NoticeKind.groupOrder, {'group_order_id': 'g1'}, GroupScreen),
      (NoticeKind.plus, <String, String>{}, PlusScreen),
      (NoticeKind.rewards, <String, String>{}, RewardsScreen),
      (NoticeKind.support, {'ticket_id': 't1', 'role': 'customer'}, RequestScreen),
      (NoticeKind.support, {'ticket_id': 't2'}, RequestScreen),
      (NoticeKind.support, <String, String>{}, SupportScreen),
    ]) {
      await tap(tester, Notice(kind: kind, data: data));
      expect(find.byType(page), findsOneWidget, reason: kind.wire);
    }
    // What they asked as a rider is in the rider app: here it is only told.
    await tap(tester, const Notice(kind: NoticeKind.support, body: 'We answered.', data: {'ticket_id': 't3', 'role': 'rider'}));
    expect(find.text('We answered.'), findsOneWidget);
    final ok = tester.widget<TextButton>(find.widgetWithText(TextButton, 'OK')).onPressed!;
    ok();
    ok(); // pressed twice: the page under it stays
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('We answered.'), findsNothing);
    expect(find.byType(SupportScreen), findsOneWidget);
    await tap(tester, const Notice(kind: NoticeKind.application, title: 'Application approved', body: 'Welcome aboard.'));
    expect(auth.renewed, 1, reason: 'the new role comes with a new token');
    expect(find.text('Welcome aboard.'), findsOneWidget);
    await tester.tap(find.text('OK'));
    await tester.pump(const Duration(seconds: 1));
    await tap(tester, const Notice(kind: NoticeKind.unknown, title: 'New', body: 'From a newer server.'));
    expect(find.text('From a newer server.'), findsOneWidget);
    await close(tester);
  });

  testWidgets('an order under way asks once whether to send news about it', (tester) async {
    SharedPreferences.setMockInitialValues({});
    await open(tester, on: false, asked: await NoticesAskedStore.open());
    expect(phone.asked, isNot(contains('ask')), reason: 'not before it is clear what for');
    await go(tester, '/orders/o1');
    phone.answer = true;
    await tester.tap(find.text('Turn on'));
    await tester.pumpAndSettle();
    expect(phone.asked, contains('ask'));
    expect(notices.allowed.value, isTrue);
    expect(find.byType(OrderNewsCard), findsOneWidget);
    expect(find.byKey(const ValueKey('order-news')), findsNothing);
    await close(tester);

    // Also when the app is opened again later.
    await open(tester, on: false, asked: await NoticesAskedStore.open());
    await go(tester, '/orders/o1');
    expect(find.byKey(const ValueKey('order-news')), findsNothing);
    await close(tester);
  });

  testWidgets('"Not now" is an answer too, and there is nothing to ask for other orders or with news on', (tester) async {
    final asked = NoticesAskedStore();
    await open(tester, on: false, asked: asked);
    api.status = 'completed';
    await go(tester, '/orders/o1');
    expect(find.byKey(const ValueKey('order-news')), findsNothing);
    api
      ..status = 'pending_payment'
      ..paid = 'unpaid';
    await go(tester, '/orders/o2');
    expect(find.byKey(const ValueKey('order-news')), findsNothing);
    api
      ..status = 'paid'
      ..paid = 'paid';
    await go(tester, '/orders/o3');
    await tester.tap(find.text('Not now'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('order-news')), findsNothing);
    expect(asked.asked, isTrue);
    expect(phone.asked, isNot(contains('ask')));
    await close(tester);

    await open(tester);
    await go(tester, '/orders/o1');
    expect(find.byKey(const ValueKey('order-news')), findsNothing);
    await close(tester);
  });

  testWidgets('Profile says whether they are on, and leads to where that is changed', (tester) async {
    await open(tester, on: false);
    router(tester).go('/profile');
    await tester.pumpAndSettle();
    final line = find.widgetWithText(ListTile, 'Notifications');
    await tester.ensureVisible(line);
    await tester.pumpAndSettle();
    expect(find.descendant(of: line, matching: find.text('Off')), findsOneWidget);
    phone.answer = true;
    await tester.tap(line);
    await tester.pumpAndSettle();
    expect(find.descendant(of: line, matching: find.text('On')), findsOneWidget);
    expect(phone.asked, isNot(contains('settings')));
    await tester.tap(line);
    await tester.pumpAndSettle();
    expect(phone.asked.last, 'settings');
    // Google's service on the phone stops answering: "On" would be a promise nothing keeps.
    notices.unreachable.value = true;
    await tester.pumpAndSettle();
    expect(find.descendant(of: line, matching: find.text('Not working')), findsOneWidget);
    await close(tester);
  });
}
