import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/orders/payment_watch.dart';
import 'package:gud_meal_customer/providers.dart';

const _failed = 'The payment did not go through. You have not been charged. Please try again.';

/// Paystack's webhook does not reach the server, so only `POST /v1/payments/verify` tells it the order is paid.
class _PayingApi extends GudMealApi {
  _PayingApi(this.answers) : super(baseUrl: 'http://fake', token: () async => 't');

  /// What verify says each time it is asked (the last one repeats).
  final List<String> answers;
  final verified = <String>[];
  int orderListReads = 0;
  bool get paid => verified.isNotEmpty && _answer(verified.length - 1) == 'succeeded';

  String _answer(int i) => answers[i < answers.length ? i : answers.length - 1];

  @override
  Future<String> verifyPayment(String reference) async {
    verified.add(reference);
    return _answer(verified.length - 1);
  }

  @override
  Future<Order> order(String id) async => Order(
        id: id,
        shortCode: 'MZGBBZ',
        status: paid ? 'paid' : 'pending_payment',
        restaurantName: 'Suya Lane',
        payment: OrderPayment(provider: 'paystack', status: paid ? 'paid' : 'pending'),
        actions: OrderActions(pay: !paid),
      );

  @override
  Future<List<OrderEvent>> orderEvents(String id) async => const [];
  @override
  Future<List<PersonalNotice>> notices(String app) async => const [];
  @override
  Future<List<CustomerRefund>> refunds(String orderId) async => const [];
  @override
  Future<List<MyTicket>> myTickets({String? role}) async => const [];

  @override
  Future<List<Order>> myOrders() async {
    orderListReads++;
    return const [];
  }
}

class _Page extends PaymentPage {
  int closed = 0;
  @override
  Future<void> open(Uri url) async {}
  @override
  Future<void> close() async => closed++;
}

/// The first payment's answers can be held back; paying again from the order screen starts payment YC-2.
class _RepayApi extends _PayingApi {
  _RepayApi(super.answers);

  /// Answers for YC-1 wait for this when set.
  Completer<String>? slowFirst;

  /// What verify says about YC-2.
  String second = 'pending';
  final checkouts = <String>[];

  @override
  Future<String> verifyPayment(String reference) async {
    if (reference == 'YC-2') {
      verified.add(reference);
      return second;
    }
    final slow = slowFirst;
    if (slow != null) {
      verified.add(reference);
      return slow.future;
    }
    return super.verifyPayment(reference);
  }

  @override
  bool get paid => second == 'succeeded';

  @override
  Future<CheckoutResult> checkout(String orderId, String idempotencyKey) async {
    checkouts.add(orderId);
    return CheckoutResult(
      orderId: orderId, reference: 'YC-2', amountKobo: 500000, provider: 'paystack', authorizationUrl: 'https://checkout.paystack.com/two',
    );
  }
}

/// The payment is through before the order says so.
class _SlowOrderApi extends _PayingApi {
  _SlowOrderApi() : super(['succeeded']);

  /// The order as it is now, and what goes back.
  Order now = _order('pending_payment', 0, 'Awaiting payment', pay: true);
  List<CustomerRefund> money = const [];

  static Order _order(String status, int step, String label, {bool pay = false, String paid = 'pending'}) => Order(
        id: 'o1',
        shortCode: 'MZGBBZ',
        status: status,
        restaurantName: 'Suya Lane',
        progress: OrderProgress(step: step, label: label),
        payment: OrderPayment(provider: 'paystack', status: paid),
        actions: OrderActions(pay: pay),
      );

  @override
  Future<Order> order(String id) async => now;
  @override
  Future<List<CustomerRefund>> refunds(String orderId) async => money;
}

Future<void> _open(WidgetTester tester, _PayingApi api, _Page page, {bool paidTogether = false, PaymentWatchTiming? timing}) async {
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1'))),
      apiProvider.overrideWithValue(api),
      paymentPageProvider.overrideWithValue(page),
      if (timing != null) paymentWatchTimingProvider.overrideWithValue(timing),
    ],
    child: MaterialApp.router(
      theme: buildGudMealTheme(Brightness.light),
      routerConfig: GoRouter(routes: [
        GoRoute(path: '/', builder: (_, _) => OrderScreen(id: 'o1', paymentReference: 'YC-1', paidTogether: paidTogether)),
        GoRoute(path: '/orders', builder: (_, _) => const Scaffold(body: Text('ORDERS'))),
        GoRoute(path: '/orders/:id/receipt', builder: (_, s) => Scaffold(body: Text('RECEIPT ${s.pathParameters['id']}'))),
      ]),
    ),
  ));
  await tester.pump();
}

void main() {
  testWidgets('while the payment page is open the app asks every 2 s, and closes it as soon as it is paid', (tester) async {
    // Paystack calls a page that is still open "abandoned": that never closes it.
    final api = _PayingApi(['abandoned', 'pending', 'succeeded']);
    final page = _Page();
    await _open(tester, api, page);
    expect(api.verified, isEmpty);

    await tester.pump(const Duration(seconds: 2));
    await tester.pump(const Duration(seconds: 2));
    expect(api.verified, ['YC-1', 'YC-1']);
    expect(page.closed, 0);

    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(page.closed, 1);
    expect(find.text('Payment received'), findsOneWidget);
    await tester.pumpAndSettle();
    expect(find.text('RECEIPT o1'), findsOneWidget, reason: 'the order is paid: the receipt printer comes up (ADR-0019)');

    // Settled: nothing more is asked.
    await tester.pump(const Duration(seconds: 10));
    expect(api.verified, hasLength(3));
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('paid, and the order does not say it yet: nobody is asked to pay again', (tester) async {
    final api = _SlowOrderApi();
    await _open(tester, api, _Page());
    await tester.pump();
    expect(find.text('Pay by card, transfer or USSD'), findsOneWidget);
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    const wait = 'Payment received. Your order goes ahead in a moment.';
    expect(find.text(wait), findsOneWidget);
    expect(find.text('Pay by card, transfer or USSD'), findsNothing);

    api.now = _SlowOrderApi._order('paid', 1, 'Order received', paid: 'paid');
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(find.text('RECEIPT o1'), findsOneWidget);
    expect(find.text(wait, skipOffstage: false), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('paid after it was called off: what goes back is looked for until it is there', (tester) async {
    final api = _SlowOrderApi()..now = _SlowOrderApi._order('cancelled', -1, 'Cancelled');
    await _open(tester, api, _Page());
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(find.text('Payment received'), findsOneWidget);
    expect(find.textContaining('goes ahead'), findsNothing);
    api.money = const [CustomerRefund(id: 'r1', amountKobo: 500000, status: 'on_the_way', text: 'It goes back to your bank.')];
    await tester.pump(const Duration(seconds: 30));
    await tester.pump();
    expect(find.text('Refund of ₦5,000'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('one payment for several shops: once paid, Orders lists them all', (tester) async {
    final api = _PayingApi(['succeeded']);
    final page = _Page();
    await _open(tester, api, page, paidTogether: true);
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(page.closed, 1);
    expect(find.text('ORDERS'), findsOneWidget);
    expect(find.textContaining('Payment received'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a refused payment closes the page and says so', (tester) async {
    final api = _PayingApi(['failed']);
    final page = _Page();
    await _open(tester, api, page);
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(page.closed, 1);
    expect(find.text(_failed), findsOneWidget);
    expect(find.text('Payment received'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a payment that does not match the order: nobody says that it cost nothing, or asks for it again', (tester) async {
    final page = _Page();
    await _open(tester, _PayingApi(['flagged']), page);
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(page.closed, 1);
    expect(find.textContaining('our team is looking at it. Please do not pay again.'), findsOneWidget);
    expect(find.textContaining('not been charged'), findsNothing);
    expect(find.text('Pay by card, transfer or USSD'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('coming back to the app asks straight away; asking stops after the time limit', (tester) async {
    final api = _PayingApi(['abandoned']);
    final page = _Page();
    await _open(tester, api, page, timing: (every: const Duration(seconds: 2), giveUpAfter: const Duration(seconds: 6)));

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    await tester.pump();
    expect(api.verified, ['YC-1'], reason: 'asked at once, without waiting for the next 2 s');
    expect(
      find.text('You left the payment page before paying. If you did send the money, your order updates by itself when it arrives.'),
      findsOneWidget,
    );
    expect(find.textContaining('did not go through'), findsNothing, reason: 'nobody has said no to it');
    expect(page.closed, 0);

    await tester.pump(const Duration(seconds: 30));
    expect(api.verified, hasLength(4), reason: '3 more times in 6 s, then no more');
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets("a late answer about the first payment does not close the page of the payment started after it", (tester) async {
    final api = _RepayApi(['pending'])..slowFirst = Completer<String>();
    final page = _Page();
    await _open(tester, api, page);
    await tester.pump(const Duration(seconds: 2)); // asks about YC-1: the answer is slow
    expect(api.verified, ['YC-1']);

    // Meanwhile the customer pays again from the order screen: a new payment page (YC-2).
    await tester.tap(find.text('Pay by card, transfer or USSD'));
    await tester.pump();
    expect(api.checkouts, ['o1']);

    api.slowFirst!.complete('failed');
    await tester.pump();
    await tester.pump();
    expect(page.closed, 0, reason: 'the open page is the new payment');
    expect(find.text(_failed), findsNothing);

    api.second = 'succeeded';
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(page.closed, 1);
    expect(find.text('Payment received'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('several shops paid together, then this order paid on its own: only this order is said to be paid', (tester) async {
    final api = _RepayApi(['failed']);
    final page = _Page();
    await _open(tester, api, page, paidTogether: true);
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(find.text(_failed), findsOneWidget);

    await tester.tap(find.text('Pay by card, transfer or USSD'));
    await tester.pump();
    api.second = 'succeeded';
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(find.text('Payment received'), findsOneWidget);
    expect(find.textContaining('Your orders are on their way'), findsNothing);
    await tester.pumpAndSettle();
    expect(find.text('ORDERS'), findsNothing, reason: "the other shops' orders are not paid: stay on this one");
    expect(find.text('RECEIPT o1'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });
}
