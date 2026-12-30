import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/orders/payment_watch.dart';
import 'package:gud_meal_customer/providers.dart';

/// An order whose payment page was closed before paying (found on a phone test: the order sat at
/// "Awaiting payment" with only a Cancel button).
class _UnpaidOrderApi extends GudMealApi {
  _UnpaidOrderApi() : super(baseUrl: 'http://fake', token: () async => 't');
  final checkouts = <String>[];
  final keys = <String>[];
  final verified = <String>[];
  final cancelled = <String>[];
  var paid = false;
  var unpaid = 'pending_payment';
  ApiException? fails;

  @override
  Future<Order> order(String id) async => Order(
        id: id,
        shortCode: 'MZGBBZ',
        vertical: 'waybill',
        status: paid ? 'paid' : unpaid,
        restaurantName: 'Yummy Chops Waybill',
        payment: OrderPayment(provider: 'local_sandbox', status: paid ? 'paid' : 'pending'),
        actions: OrderActions(pay: !paid, cancel: !paid),
      );

  @override
  Future<List<OrderEvent>> orderEvents(String id) async => const [];

  @override
  Future<CheckoutResult> checkout(String orderId, String idempotencyKey) async {
    checkouts.add(orderId);
    keys.add(idempotencyKey);
    if (fails != null) throw fails!;
    return CheckoutResult(
      orderId: orderId, reference: 'YC-MZGBBZ-1', amountKobo: 1333000, provider: 'local_sandbox',
      authorizationUrl: 'https://pay.example.com/YC-MZGBBZ-1',
    );
  }

  /// The customer has paid on the page by the time the app asks.
  @override
  Future<String> verifyPayment(String reference) async {
    verified.add(reference);
    paid = true;
    return 'succeeded';
  }

  @override
  Future<Order> cancel(String id, {String? reason}) async {
    if (fails != null) throw fails!;
    cancelled.add(id);
    return order(id);
  }

  @override
  Future<List<PersonalNotice>> notices(String app) async => const [];
  @override
  Future<List<CustomerRefund>> refunds(String orderId) async => const [];
}

/// The payment page, without a browser.
class _Page extends PaymentPage {
  final opened = <Uri>[];
  int closed = 0;

  /// The phone has nothing to open it with.
  bool broken = false;

  @override
  Future<void> open(Uri url) async => broken ? throw Exception('no browser') : opened.add(url);
  @override
  Future<void> close() async => closed++;
}

Future<void> _open(WidgetTester tester, _UnpaidOrderApi api, [_Page? page]) async {
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository()),
      apiProvider.overrideWithValue(api),
      paymentPageProvider.overrideWithValue(page ?? _Page()),
    ],
    child: MaterialApp.router(
      theme: buildGudMealTheme(Brightness.light),
      routerConfig: GoRouter(routes: [
        GoRoute(path: '/', builder: (_, _) => const OrderScreen(id: 'o1')),
        GoRoute(path: '/orders/:id/receipt', builder: (_, s) => Scaffold(body: Text('RECEIPT ${s.pathParameters['id']}'))),
      ]),
    ),
  ));
  await tester.pumpAndSettle();
}

/// A paid order for tomorrow: it waits, and goes to the shop in time for that (audit of 24 December 2026).
class _ScheduledOrderApi extends _UnpaidOrderApi {
  @override
  Future<Order> order(String id) async => Order.fromJson({
        'id': id,
        'short_code': 'SCH123',
        'vertical': 'food',
        'status': 'paid',
        'restaurant_name': 'Ofada Hub',
        'progress': {'step': 1, 'total_steps': 5, 'label': 'Scheduled'},
        'scheduled_for': '2099-01-08T12:00:00Z', // never today
        'estimated_delivery_at': '2099-01-08T12:00:00Z',
        'payment': {'provider': 'local_sandbox', 'status': 'paid'},
        'actions': {'cancel': true},
        'cancel_note': 'Free until the restaurant accepts.',
      });
}

/// An order that was called off: the food is not coming any more.
class _RefundedOrderApi extends _UnpaidOrderApi {
  @override
  Future<Order> order(String id) async => Order.fromJson({
        'id': id,
        'short_code': 'REF123',
        'vertical': 'food',
        'status': 'refunded',
        'restaurant_name': 'Ofada Hub',
        'progress': {'step': -1, 'total_steps': 5, 'label': 'Refunded'},
        'estimated_delivery_at': '2099-01-08T12:00:00Z',
        'payment': {'provider': 'local_sandbox', 'status': 'refunded'},
      });
}

final _payButton = find.text('Pay by card, transfer or USSD');

void main() {
  testWidgets('a scheduled order says when it is for and can be cancelled while it waits', (tester) async {
    final api = _ScheduledOrderApi();
    await _open(tester, api);
    final when = formatLocalWhen(DateTime.utc(2099, 1, 8, 12)); // by the clock of the phone
    expect(find.text('Scheduled for $when'), findsOneWidget);
    expect(find.textContaining('Ofada Hub gets it in time for that'), findsOneWidget);
    expect(find.text('Arrives about $when'), findsOneWidget);
    expect(find.text('Free until the restaurant accepts.'), findsOneWidget);
    await tester.scrollUntilVisible(find.text('Cancel order'), 200);
    await tester.tap(find.text('Cancel order'));
    await tester.pumpAndSettle();
    expect(api.cancelled, isEmpty, reason: 'asked once more first');
    await tester.tap(find.byKey(const ValueKey('confirm-cancel-order')));
    await tester.pumpAndSettle();
    expect(api.cancelled, ['o1']);
    await tester.pumpWidget(const SizedBox()); // dispose the screen and its refresh timer
  });

  testWidgets('an order that was called off promises no arrival', (tester) async {
    await _open(tester, _RefundedOrderApi());
    expect(find.textContaining('#REF123'), findsOneWidget);
    expect(find.textContaining('Estimated'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('an unpaid order can still be paid from the order screen', (tester) async {
    final api = _UnpaidOrderApi();
    final page = _Page();
    await _open(tester, api, page);
    expect(find.textContaining('Finish paying'), findsOneWidget);
    expect(find.textContaining(RegExp('wallet|pay on delivery|cash', caseSensitive: false)), findsNothing);

    await tester.tap(_payButton);
    await tester.pumpAndSettle();
    expect(api.checkouts, ['o1']);
    expect(page.opened, [Uri.parse('https://pay.example.com/YC-MZGBBZ-1')]);
    expect(find.textContaining('Finish paying'), findsOneWidget, reason: 'opening the page pays nothing yet');

    await tester.pump(const Duration(seconds: 2)); // the app asks the server about it
    await tester.pumpAndSettle();
    expect(api.verified, ['YC-MZGBBZ-1']);
    expect(page.closed, 1);
    expect(find.textContaining('Finish paying', skipOffstage: false), findsNothing); // paid: the order goes ahead
    expect(find.text('RECEIPT o1'), findsOneWidget); // and the receipt printer comes up (ADR-0019)

    await tester.pumpWidget(const SizedBox()); // dispose the screen and its refresh timer
  });

  testWidgets('also one for which no payment was started yet', (tester) async {
    final api = _UnpaidOrderApi()..unpaid = 'draft'; // the connection went between ordering and paying
    final page = _Page();
    await _open(tester, api, page);
    await tester.tap(_payButton);
    await tester.pumpAndSettle();
    expect(api.checkouts, ['o1']);
    expect(page.opened, hasLength(1));
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets("a payment page that didn't open: the customer is told, and the button opens it", (tester) async {
    final page = _Page()..broken = true;
    await _open(tester, _UnpaidOrderApi(), page);
    await tester.tap(_payButton);
    await tester.pumpAndSettle();
    expect(find.text("The payment page didn't open. Please try again."), findsOneWidget);

    page.broken = false;
    await tester.tap(_payButton);
    await tester.pumpAndSettle();
    expect(page.opened, hasLength(1));
    expect(find.text("The payment page didn't open. Please try again."), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('paying again after a lost connection is the same payment, not a second one', (tester) async {
    final api = _UnpaidOrderApi()..fails = ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    await _open(tester, api);
    await tester.tap(_payButton);
    await tester.pumpAndSettle();
    expect(find.text("We couldn't reach Yummy Chops."), findsOneWidget);

    api.fails = null;
    await tester.tap(_payButton);
    await tester.pumpAndSettle();
    expect(api.keys, hasLength(2));
    expect(api.keys[1], api.keys[0]); // the server carries out a key only once
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('Cancel order asks first, and says so when the order can no longer be cancelled', (tester) async {
    final api = _UnpaidOrderApi();
    await _open(tester, api);
    await tester.tap(find.text('Cancel order'));
    await tester.pumpAndSettle();
    expect(find.text('Cancel this order?'), findsOneWidget);
    await tester.tap(find.text('Keep my order'));
    await tester.pumpAndSettle();
    expect(api.cancelled, isEmpty);

    api.fails = ApiException(409, 'invalid_transition', 'This order can no longer be cancelled');
    await tester.tap(find.text('Cancel order'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('confirm-cancel-order')));
    await tester.pumpAndSettle();
    expect(find.text('This order can no longer be cancelled'), findsOneWidget);

    api.fails = null;
    await tester.tap(find.text('Cancel order'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('confirm-cancel-order')));
    await tester.pumpAndSettle();
    expect(api.cancelled, ['o1']);
    await tester.pumpWidget(const SizedBox());
  });
}
