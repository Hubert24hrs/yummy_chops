import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/group/group_screens.dart';
import 'package:gud_meal_customer/features/plus/plus_screen.dart';
import 'package:gud_meal_customer/features/profile/whatsapp_sheet.dart';
import 'package:gud_meal_customer/features/rewards/rewards_screen.dart';
import 'package:gud_meal_customer/providers.dart';

const ada = GmUser(uid: 'cust-1', name: 'Ada Obi', email: 'ada@example.com');

const plan = PlusPlan(
  priceKobo: 150000,
  vatKobo: 10465,
  periodDays: 30,
  freeDeliveryMinSubtotalKobo: 300000,
  serviceFeeDiscountBps: 5000,
  pointsMultiplier: 2,
  benefits: ['Free delivery on Food and Beauty orders of ₦3,000 or more', '50% off the service fee on Food and Beauty orders'],
);

GroupOrder _group({String myStatus = 'unpaid'}) => GroupOrder(
      id: 'g1',
      code: 'AB3K7P',
      status: 'ordered',
      hostName: 'Ada',
      restaurant: const GroupRestaurant(id: 'r-jollof', name: 'Jollof Junction'),
      members: const [
        GroupMemberView(uid: 'cust-1', name: 'Ada', isHost: true, ready: true, items: 1, itemsKobo: 550000),
        GroupMemberView(uid: 'cust-2', name: 'Bayo', me: true, ready: true, items: 2, itemsKobo: 300000),
      ],
      lines: const [
        GroupLineView(id: 'l1', memberUid: 'cust-2', member: 'Bayo', itemId: 'drink', name: 'Chapman', quantity: 2, lineTotalKobo: 300000),
      ],
      order: const GroupOrderRef(id: 'o1', shortCode: 'GM12AB', status: 'pending_payment', totalKobo: 1046154),
      totalKobo: 1046154,
      shares: [
        const GroupShareView(uid: 'cust-1', name: 'Ada', itemsKobo: 550000, amountKobo: 676923),
        GroupShareView(uid: 'cust-2', name: 'Bayo', me: true, itemsKobo: 300000, amountKobo: 369231, status: myStatus),
      ],
      myShare: GroupMyShare(amountKobo: 369231, itemsKobo: 300000, status: myStatus),
      paidKobo: myStatus == 'paid' ? 369231 : 0,
      remainingKobo: myStatus == 'paid' ? 676923 : 1046154,
      canPay: myStatus == 'unpaid',
    );

/// Everybody has paid, and the order is this far.
GroupOrder _further(String status, int step, String label) => _group(myStatus: 'paid').copyWith(
      order: GroupOrderRef(id: 'o1', shortCode: 'GM12AB', status: status, progress: OrderProgress(step: step, totalSteps: 5, label: label)),
    );

/// Fake API for the growth screens; never touches the network.
class GrowthApi extends GudMealApi {
  GrowthApi() : super(baseUrl: 'http://fake', token: () async => 'tok');
  bool member = false;

  /// In the last days of the period.
  bool canRenew = false;
  final redeemed = <int>[];

  /// Shares asked for: true for "Pay the rest".
  final shares = <bool>[];
  final created = <(String, String, String?)>[];
  final joined = <String>[];
  GroupOrder groupState = _group();

  /// How often the list of group orders was asked for.
  int listed = 0;

  /// What the server says to everything about group orders, when it can't be done.
  ApiException? refusal;

  /// A second press comes before the answer.
  Future<T> _answer<T>(T Function() value) async {
    await Future<void>.delayed(const Duration(milliseconds: 50));
    return refusal == null ? value() : throw refusal!;
  }
  bool waLinked = false;
  final verified = <String>[];

  /// The customer has paid on the page by the time the app asks.
  @override
  Future<String> verifyPayment(String reference) async {
    verified.add(reference);
    if (reference == 'YC-PLUS-1') member = true;
    if (reference == 'YC-G1') groupState = _group(myStatus: 'paid');
    return 'succeeded';
  }

  @override
  Future<WhatsAppStatus> whatsAppStatus() async => WhatsAppStatus(
        enabled: true,
        linked: waLinked,
        number: waLinked ? '+234 801 ••• 1111' : null,
        businessNumber: '+234 800 000 0000',
        chatLink: waLinked ? 'https://wa.me/2348000000000' : null,
      );

  @override
  Future<WhatsAppLinkCode> whatsAppLinkCode() async => WhatsAppLinkCode(
        code: '123456',
        expiresAt: DateTime.utc(2026, 11, 16, 12, 10),
        businessNumber: '+234 800 000 0000',
        waLink: 'https://wa.me/2348000000000?text=LINK%20123456',
      );

  @override
  Future<WhatsAppStatus> disconnectWhatsApp() async {
    waLinked = false;
    return whatsAppStatus();
  }

  @override
  Future<PlusOverview> plus() async => PlusOverview(
        plan: plan,
        member: member,
        membership: member
            ? PlusMembership(paidThrough: DateTime.utc(2026, 12, 15), paidThroughText: 'Tue 15 Dec 2026', daysLeft: 30, periods: 1, canRenew: canRenew)
            : null,
      );

  @override
  Future<({StartedPayment payment, PlusOverview plus})> subscribePlus(String idempotencyKey) async => (
        payment: const StartedPayment(reference: 'YC-PLUS-1', provider: 'paystack', authorizationUrl: 'https://pay.example.com/plus', amountKobo: 150000),
        plus: await plus(),
      );

  @override
  Future<RewardsOverview> rewards() async => const RewardsOverview(
        points: 1240,
        pointsValueKobo: 124000,
        earn: RewardsEarn(pointsPer100Naira: 2, plusMultiplier: 3, member: true),
        redeem: RewardsRedeem(stepPoints: 500, stepValueKobo: 50000, redeemablePoints: 1000, minSubtotalKobo: 200000),
        referral: RewardsReferral(code: 'ADAO7K2P', friendGetsKobo: 100000, youGetKobo: 100000, shareText: 'Get ₦1,000 off with ADAO7K2P'),
        vouchers: [RewardVoucher(code: 'YCP-3K7P9Q', description: '500 Yummy points', valueKobo: 50000, minSubtotalKobo: 200000)],
      );

  @override
  Future<RewardVoucher> redeemPoints(int points, String idempotencyKey) async {
    redeemed.add(points);
    return RewardVoucher(code: 'YCP-7Q2K9X', valueKobo: points * 100);
  }

  @override
  Future<List<RewardVoucher>> myVouchers() async => const [];

  @override
  Future<GroupOrder> group(String id) async => groupState;

  @override
  Future<({StartedPayment payment, GroupOrder group})> payGroupShare(String id, String idempotencyKey, {bool coverRest = false}) async {
    shares.add(coverRest);
    await Future<void>.delayed(const Duration(milliseconds: 50)); // a second press comes before the answer
    return (
      payment: const StartedPayment(reference: 'YC-G1', provider: 'paystack', authorizationUrl: 'https://pay.example.com/share', amountKobo: 369231),
      group: groupState,
    );
  }

  @override
  Future<GroupOrder> createGroup({required String restaurantId, required String fulfillment, DeliveryAddress? address, String splitMode = 'each'}) async {
    created.add((fulfillment, splitMode, address?.line1));
    return _answer(() => groupState);
  }

  @override
  Future<GroupOrder> joinGroup(String code) {
    joined.add(code);
    return _answer(() => groupState);
  }

  @override
  Future<List<GroupOrder>> myGroups() {
    listed++;
    return _answer(() => [groupState]);
  }
}

Future<void> pump(WidgetTester tester, Widget home, GrowthApi api) async {
  tester.view.physicalSize = const Size(1080, 2340);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  final router = GoRouter(routes: [
    GoRoute(path: '/', builder: (_, _) => home),
    GoRoute(path: '/group/:id', builder: (_, s) => Scaffold(body: Text('GROUP ${s.pathParameters['id']}'))),
    GoRoute(path: '/orders/:id', builder: (_, s) => Scaffold(body: Text('ORDER ${s.pathParameters['id']}'))),
  ]);
  await tester.pumpWidget(ProviderScope(
    overrides: [authRepositoryProvider.overrideWithValue(FakeAuthRepository(ada)), apiProvider.overrideWithValue(api)],
    child: MaterialApp.router(theme: buildGudMealTheme(Brightness.light), routerConfig: router),
  ));
  await tester.pumpAndSettle();
}

/// The pages opened in the browser over the app, without a browser.
List<Object?> _openedPages(WidgetTester tester) {
  const launcher = MethodChannel('plugins.flutter.io/url_launcher');
  final opened = <Object?>[];
  tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(launcher, (call) async {
    opened.add((call.arguments as Map)['url']);
    return true;
  });
  addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(launcher, null));
  return opened;
}

/// Away on the payment page, and back.
Future<void> _payAndComeBack(WidgetTester tester) async {
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
  await tester.pumpAndSettle();
}

final _howToPay = find.text('Card, bank transfer or USSD on a secure payment page');
final _notAWayToPay = find.textContaining(RegExp('wallet|pay on delivery|cash|automatic', caseSensitive: false));

void main() {
  testWidgets('Plus: the price, the benefits, how to pay and that it does not renew by itself', (tester) async {
    await pump(tester, const PlusScreen(), GrowthApi());
    expect(find.text('Free delivery on Food and Beauty orders of ₦3,000 or more'), findsOneWidget);
    expect(find.text('VAT included · renews only when you pay again'), findsOneWidget);
    await tester.ensureVisible(find.byKey(const ValueKey('plus-join')));
    expect(find.text('Join for ₦1,500'), findsOneWidget);
    expect(_howToPay, findsOneWidget);
    expect(
      find.text('Benefits start once the payment is confirmed and last 30 days. We remind you once before they end, and you renew by '
          'paying again. Days already paid are not refunded.'),
      findsOneWidget,
    );
    expect(_notAWayToPay, findsNothing);
  });

  testWidgets('joining Plus: the payment is checked when the customer comes back from the payment page', (tester) async {
    final opened = _openedPages(tester);
    final api = GrowthApi();
    await pump(tester, const PlusScreen(), api);
    await tester.ensureVisible(find.byKey(const ValueKey('plus-join')));
    await tester.tap(find.byKey(const ValueKey('plus-join')));
    await tester.pumpAndSettle();
    expect(opened, ['https://pay.example.com/plus']);
    expect(api.verified, isEmpty, reason: 'nothing to check before the customer has paid');
    expect(find.byKey(const ValueKey('plus-join')), findsOneWidget);

    await _payAndComeBack(tester);
    expect(api.verified, ['YC-PLUS-1']);
    expect(find.text('Member until Tue 15 Dec 2026'), findsOneWidget);
    expect(find.text('We remind you before it ends.'), findsOneWidget);
    expect(find.byKey(const ValueKey('plus-join')), findsNothing);
  });

  testWidgets('a member renews in the last days of the period, by paying again', (tester) async {
    final opened = _openedPages(tester);
    await pump(tester, const PlusScreen(), GrowthApi()..member = true..canRenew = true);
    expect(find.text('Member until Tue 15 Dec 2026'), findsOneWidget);
    expect(find.text('Renew early'), findsOneWidget);
    await tester.ensureVisible(find.byKey(const ValueKey('plus-join')));
    expect(find.text('Renew for ₦1,500'), findsOneWidget);
    expect(find.textContaining('Your next 30 days start when the current ones end.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('plus-join')));
    await tester.pumpAndSettle();
    expect(opened, ['https://pay.example.com/plus']);
  });

  testWidgets('Rewards: points, voucher steps, vouchers and the referral code', (tester) async {
    final api = GrowthApi();
    await pump(tester, const RewardsScreen(), api);
    expect(find.text('1240'), findsOneWidget);
    expect(
      find.text("Worth ₦1,240 · 2 points per ₦100 on completed orders (3× with Yummy Chops Plus, that's you)"),
      findsOneWidget, // the rate the settings give, which the app had as a fixed "1 point per ₦100"
    );
    expect(find.byKey(const ValueKey('redeem-500')), findsOneWidget);
    expect(find.text('₦500 off · YCP-3K7P9Q'), findsOneWidget);
    expect(find.text('ADAO7K2P'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('redeem-1000')));
    await tester.pumpAndSettle();
    expect(api.redeemed, [1000]);
    expect(find.text('Your ₦1,000 voucher YCP-7Q2K9X is ready. Pick it at checkout.'), findsOneWidget);
  });

  testWidgets('Group order: the bill shows who has paid, and a member pays their share', (tester) async {
    final opened = _openedPages(tester);
    final api = GrowthApi();
    await pump(tester, const GroupScreen(id: 'g1'), api);
    expect(find.text('Waiting for everyone to pay'), findsOneWidget);
    expect(find.text('Who pays what'), findsOneWidget);
    expect(find.text('Not paid yet'), findsNWidgets(2));
    await tester.ensureVisible(find.byKey(const ValueKey('pay-share')));
    expect(find.text('Pay my share · ₦3,692.31'), findsOneWidget);
    expect(_howToPay, findsOneWidget);
    expect(_notAWayToPay, findsNothing);
    await tester.tap(find.byKey(const ValueKey('pay-share')));
    await tester.pumpAndSettle();
    expect(api.shares, [false]);
    expect(opened, ['https://pay.example.com/share']);
    expect(find.text('Not paid yet'), findsNWidgets(2), reason: 'opening the page pays nothing yet');

    await _payAndComeBack(tester);
    expect(api.verified, ['YC-G1']);
    expect(find.text('Paid'), findsOneWidget);
    expect(find.byKey(const ValueKey('pay-share')), findsNothing);
  });

  testWidgets('Group order: "Pay my share" pressed twice opens one payment', (tester) async {
    final opened = _openedPages(tester);
    final api = GrowthApi();
    await pump(tester, const GroupScreen(id: 'g1'), api);
    await tester.ensureVisible(find.byKey(const ValueKey('pay-share')));
    await tester.tap(find.byKey(const ValueKey('pay-share')));
    await tester.tap(find.byKey(const ValueKey('pay-share')));
    await tester.pumpAndSettle();
    expect(api.shares, [false]);
    expect(opened, ['https://pay.example.com/share']);
  });

  testWidgets('Order with friends: starting a group order opens it, and two quick presses start one', (tester) async {
    final api = GrowthApi();
    await pump(tester, Scaffold(body: Builder(builder: (context) {
      return Center(
        child: FilledButton(
          onPressed: () => showModalBottomSheet<void>(context: context, isScrollControlled: true, builder: (_) => const StartGroupSheet(restaurantId: 'r-jollof')),
          child: const Text('open'),
        ),
      );
    })), api);
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('start-group')));
    await tester.pumpAndSettle();
    expect(find.text('Enter the street address for the delivery'), findsOneWidget);
    await tester.enterText(find.widgetWithText(TextField, 'Street address'), '5 Bisola Durosinmi-Etti Drive');
    await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '0803 123 4567');
    await tester.tap(find.text('I pay for all'));
    await tester.tap(find.byKey(const ValueKey('start-group')));
    await tester.tap(find.byKey(const ValueKey('start-group')));
    await tester.pumpAndSettle();
    expect(api.created, [('delivery', 'host', '5 Bisola Durosinmi-Etti Drive')]);
    expect(find.text('GROUP g1'), findsOneWidget);
  });

  testWidgets('Group orders: "Join" pressed twice opens one page, and the list is up to date afterwards', (tester) async {
    final api = GrowthApi();
    await pump(tester, const GroupHubScreen(initialCode: 'AB3K7P'), api);
    expect(find.text('Waiting for everyone to pay · 2 people'), findsOneWidget);
    await tester.tap(find.text('Join'));
    await tester.tap(find.text('Join'));
    await tester.pumpAndSettle();
    expect(api.joined, ['AB3K7P']);

    api.groupState = _further('preparing', 2, 'Preparing your food');
    GoRouter.of(tester.element(find.text('GROUP g1'))).pop();
    await tester.pumpAndSettle();
    expect(find.text('Preparing your food · 2 people'), findsOneWidget);
    await tester.tap(find.text('Jollof Junction'));
    await tester.pumpAndSettle();
    api.groupState = _further('completed', 5, 'Completed');
    GoRouter.of(tester.element(find.text('GROUP g1'))).pop();
    await tester.pumpAndSettle();
    expect(find.text('Completed · 2 people'), findsOneWidget);
  });

  testWidgets('Group orders: nobody has joined yet', (tester) async {
    final g = _group();
    final api = GrowthApi()..groupState = g.copyWith(status: 'open', order: null, members: g.members.take(1).toList());
    await pump(tester, const GroupHubScreen(), api);
    expect(find.textContaining('Collecting orders · 1 person'), findsOneWidget);
  });

  testWidgets('Group orders: a code that is refused, and leaving the page before the answer', (tester) async {
    final api = GrowthApi();
    await pump(tester, const GroupHubScreen(initialCode: 'WRONG1'), api);
    api.refusal = ApiException(404, 'not_found', 'No open group order has this code');
    await tester.tap(find.text('Join'));
    await tester.pumpAndSettle();
    expect(find.text('No open group order has this code'), findsOneWidget);
    for (final answer in [api.refusal, null]) {
      api.refusal = answer;
      await tester.tap(find.text('Join'));
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 1));
      expect(tester.takeException(), isNull);
      await pump(tester, const GroupHubScreen(initialCode: 'WRONG1'), api);
    }
  });

  testWidgets('Group orders: a list that does not load says why and has "Try again"', (tester) async {
    final api = GrowthApi()..refusal = ApiException(0, 'network_error', 'No connection.');
    await pump(tester, const GroupHubScreen(), api);
    expect(find.text('No connection.'), findsOneWidget);
    await tester.tap(find.text('Try again'));
    await tester.pump();
    expect(find.text('Trying…'), findsOneWidget);
    await tester.pumpAndSettle();
    expect(find.text('No connection.'), findsOneWidget);
    expect(api.listed, 2);
    api.refusal = null;
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(find.text('No connection.'), findsNothing);
    expect(find.text('Jollof Junction'), findsOneWidget);

    // Lost again later: what it knew stays, with a note.
    api.refusal = ApiException(0, 'network_error', 'No connection.');
    await tester.tap(find.text('Jollof Junction'));
    await tester.pumpAndSettle();
    GoRouter.of(tester.element(find.text('GROUP g1'))).pop();
    await tester.pumpAndSettle();
    expect(find.text('Jollof Junction'), findsOneWidget);
    expect(find.textContaining('No connection.'), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
  });

  testWidgets('Connect WhatsApp: a code to send, then connected, then disconnect', (tester) async {
    final api = GrowthApi();
    await pump(tester, const Scaffold(body: WhatsAppSheet()), api);
    await tester.tap(find.byKey(const ValueKey('whatsapp-connect')));
    await tester.pumpAndSettle();
    expect(find.text('123456'), findsOneWidget);
    expect(find.text('Open WhatsApp'), findsOneWidget);
    api.waLinked = true; // the customer sent "LINK 123456" from WhatsApp
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(find.textContaining('+234 801 ••• 1111'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('whatsapp-disconnect')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('whatsapp-connect')), findsOneWidget);
  });
}
