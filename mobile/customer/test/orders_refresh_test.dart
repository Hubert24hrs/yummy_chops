import 'dart:async';

import 'package:fake_async/fake_async.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/orders/orders_screen.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart' show TestApi, appWith, offline, pumpPage, settle;

/// Returns the next status each time the orders list is read.
class _MovingOrderApi extends GudMealApi {
  _MovingOrderApi(this.statuses) : super(baseUrl: 'http://fake', token: () async => 'tok');
  final List<String> statuses;
  int reads = 0;

  @override
  Future<OrderSummary> orderSummary() async => const OrderSummary();

  @override
  Future<List<Order>> myOrders() async {
    final status = statuses[reads < statuses.length ? reads : statuses.length - 1];
    reads++;
    return [Order(id: 'o1', shortCode: 'YWGAZW', status: status, restaurantName: 'Jollof Junction')];
  }
}

/// The first read of the orders list waits until the test answers it; later reads answer at once.
class _SlowFirstReadApi extends GudMealApi {
  _SlowFirstReadApi() : super(baseUrl: 'http://fake', token: () async => 'tok');
  final firstRead = Completer<List<Order>>();
  int reads = 0;

  @override
  Future<List<Order>> myOrders() {
    reads++;
    if (reads == 1) return firstRead.future;
    return Future.value([const Order(id: 'o1', shortCode: 'YWGAZW', status: 'completed', restaurantName: 'Jollof Junction')]);
  }
}

/// 23 orders, the last one first.
class _ManyOrdersApi extends TestApi {
  static final all = [
    for (var i = 23; i > 0; i--) Order(id: 'o$i', shortCode: 'YC$i', status: 'completed', restaurantName: 'Order $i'),
  ];
  final asked = <int>[];

  @override
  Future<OrderSummary> orderSummary() async => const OrderSummary();
  @override
  Future<List<Order>> myOrders() => answer(() => all.take(20).toList());
  @override
  Future<List<Order>> lastOrders(int count) {
    asked.add(count);
    return answer(() => all);
  }
}

void main() {
  test('a read that finishes after the list was read again leaves no timer behind', () {
    // Found in the browser build: the Orders tab, a checkout or pull-to-refresh read the list again while the
    // last read was still waiting. When that read came back with an order in progress, it started its refresh
    // timer on a provider that was already gone, and ten seconds later the timer threw "Cannot use the Ref of
    // myOrdersProvider after it has been disposed".
    fakeAsync((time) {
      final api = _SlowFirstReadApi();
      final container = ProviderContainer(overrides: [apiProvider.overrideWithValue(api)]);
      addTearDown(container.dispose);
      final sub = container.listen(myOrdersProvider, (_, _) {});
      addTearDown(sub.close);

      time.flushMicrotasks();
      expect(api.reads, 1);
      container.invalidate(myOrdersProvider);
      container.read(myOrdersProvider); // the list is read again now, as the Orders tab does when it shows
      time.flushMicrotasks();
      expect(api.reads, 2);
      expect(container.read(myOrdersProvider).value?.single.status, 'completed');

      api.firstRead.complete([const Order(id: 'o1', shortCode: 'YWGAZW', status: 'paid', restaurantName: 'Jollof Junction')]);
      time.flushMicrotasks();
      time.elapse(ordersRefreshInterval * 3);
      time.flushMicrotasks();
      // The late answer changes nothing: no error, no extra reads, and the newer list stays.
      expect(api.reads, 2);
      expect(container.read(myOrdersProvider).value?.single.status, 'completed');
    });
  });

  test('an order in progress keeps its status up to date in the list', () {
    fakeAsync((time) {
      final api = _MovingOrderApi(['pending_payment', 'paid', 'in_transit', 'completed']);
      final container = ProviderContainer(overrides: [apiProvider.overrideWithValue(api)]);
      addTearDown(container.dispose);
      final sub = container.listen(myOrdersProvider, (_, _) {});
      addTearDown(sub.close);
      String? status() => container.read(myOrdersProvider).value?.single.status;

      time.flushMicrotasks();
      expect(status(), 'pending_payment');
      time.elapse(ordersRefreshInterval);
      time.flushMicrotasks();
      expect(status(), 'paid');
      time.elapse(ordersRefreshInterval);
      time.flushMicrotasks();
      expect(status(), 'in_transit');
      time.elapse(ordersRefreshInterval);
      time.flushMicrotasks();
      expect(status(), 'completed');
      // Nothing is in progress any more: the list stops asking.
      final reads = api.reads;
      time.elapse(ordersRefreshInterval * 4);
      time.flushMicrotasks();
      expect(api.reads, reads);
    });
  });

  test('every status of an order still on its way is "In progress" (the OrderStatus of the API)', () {
    expect(activeOrderStatuses, containsAll(<String>[
      'draft', 'pending_payment', 'paid', 'submitted_to_restaurant', 'restaurant_accepted', 'preparing', 'ready_for_pickup',
      'rider_assigned', 'picked_up', 'in_transit',
    ]));
    for (final finished in ['completed', 'cancelled', 'refunded', 'partially_refunded']) {
      expect(activeOrderStatuses, isNot(contains(finished)));
    }
  });

  testWidgets('History goes further back for who wants it', (tester) async {
    final api = _ManyOrdersApi();
    final app = appWith(api);
    await pumpPage(tester, const OrdersScreen(), app, size: const Size(400, 4200));
    final button = find.text('Show older orders');
    expect(button, findsNothing, reason: 'nothing that is over is in progress');
    await tester.tap(find.text('History'));
    await settle(tester);
    expect(find.text('Order 23'), findsOneWidget);
    expect(find.text('Order 4'), findsOneWidget);
    expect(find.text('Order 3'), findsNothing);

    api.fails = offline;
    await tester.tap(button);
    await settle(tester);
    expect(find.text(offline.message), findsOneWidget);
    api.fails = null;
    await tester.tap(button);
    await tester.pump();
    expect(find.text('Looking for them…'), findsOneWidget);
    await settle(tester);
    expect(api.asked, [100, 100]);
    expect(button, findsNothing);
    for (final i in [23, 4, 3, 1]) {
      expect(find.text('Order $i'), findsOneWidget, reason: 'once');
    }
    expect(find.textContaining('your last'), findsNothing, reason: 'there are no more than these');

    // They stay, also after another tab.
    await tester.tap(find.text('In progress'));
    await settle(tester);
    await tester.tap(find.text('History'));
    await settle(tester);
    expect(find.text('Order 1'), findsOneWidget);
    expect(api.asked, hasLength(2));
  });

  testWidgets('who has few orders has seen them all', (tester) async {
    await pumpPage(tester, const OrdersScreen(), appWith(_MovingOrderApi(['completed'])));
    await tester.tap(find.text('History'));
    await settle(tester);
    expect(find.text('Jollof Junction'), findsOneWidget);
    expect(find.text('Show older orders'), findsNothing);
  });

  testWidgets('the Orders tab reads the list again when it shows again and when the app comes back', (tester) async {
    // Found on the online test: an empty list read before paying was shown for ever after.
    final api = _MovingOrderApi(['completed']);
    final shown = ValueNotifier(true);
    await tester.pumpWidget(ProviderScope(
      overrides: [authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1'))), apiProvider.overrideWithValue(api)],
      child: MaterialApp(
        home: ValueListenableBuilder<bool>(
          valueListenable: shown,
          builder: (_, on, _) => TickerMode(enabled: on, child: const OrdersScreen()),
        ),
      ),
    ));
    await tester.pumpAndSettle();
    expect(api.reads, 1);

    shown.value = false; // another tab
    await tester.pumpAndSettle();
    expect(api.reads, 1);
    shown.value = true; // back on Orders
    await tester.pumpAndSettle();
    expect(api.reads, 2);

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(api.reads, 3);

    // Pull to refresh.
    await tester.fling(find.byType(ListView).first, const Offset(0, 400), 1000);
    await tester.pumpAndSettle();
    expect(api.reads, 4);
  });
}
