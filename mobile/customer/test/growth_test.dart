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

import 'pages.dart' show goAwayAndBack;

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

  /// The customer has paid on the page by the time the app asks. What is paid for can come a moment later ([slow]).
  String payment = 'succeeded';
  bool slow = false;

  @override
  Future<String> verifyPayment(String reference) async {
    verified.add(reference);
    if (payment == 'succeeded' && !slow) {
      if (reference == 'YC-PLUS-1') member = true;
      if (reference == 'YC-G1') groupState = _group(myStatus: 'paid');
    }
    return payment;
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

  /// The end of the membership.
  DateTime until = DateTime.utc(2026, 12, 15);

  /// How often joining Plus was asked for, and why it can't be, or can't be shown.
  int joining = 0;
  ApiException? noPlus;

  @override
  Future<PlusOverview> plus() async => noPlus == null ? _plus : throw noPlus!;
  PlusOverview get _plus => PlusOverview(
        plan: plan,
        member: member,
        membership: member
            ? PlusMembership(
                paidThrough: until, paidThroughText: until.month == 12 ? 'Tue 15 Dec 2026' : 'Thu 14 Jan 2027', daysLeft: 30, periods: 1, canRenew: canRenew)
            : null,
      );

  @override
  Future<({StartedPayment payment, PlusOverview plus})> subscribePlus(String idempotencyKey) async {
    joining++;
    await Future<void>.delayed(const Duration(milliseconds: 50)); // a second press comes before the answer
    if (noPlus != null) throw noPlus!;
    return (
      payment: const StartedPayment(reference: 'YC-PLUS-1', provider: 'paystack', authorizationUrl: 'https://pay.example.com/plus', amountKobo: 150000),
      plus: _plus,
    );
  }

  @override
  Future<RewardsOverview> rewards() async => overview;
  RewardsOverview overview = const RewardsOverview(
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
  Future<List<CustomerRefund>> refunds(String orderId) async => const [];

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
  Future<GroupOrder> createGroup({
    required String restaurantId,
    required String fulfillment,
    DeliveryAddress? address,
    String splitMode = 'each',
    String? name,
  }) async {
    created.add((fulfillment, splitMode, address?.line1));
    return _answer(() => groupState);
  }

  @override
  Future<GroupOrder> joinGroup(String code, {String? name}) {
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
    GoRoute(path: '/support', builder: (_, _) => const Scaffold(body: Text('SUPPORT'))),
  ]);
  await tester.pumpWidget(ProviderScope(
    overrides: [authRepositoryProvider.overrideWithValue(FakeAuthRepository(ada)), apiProvider.overrideWithValue(api)],
    child: MaterialApp.router(theme: buildGudMealTheme(Brightness.light), routerConfig: router),
  ));
  await tester.pumpAndSettle();
}

/// The pages opened in the browser over the app, without a browser. [broken]: this phone can't open them.
List<Object?> _openedPages(WidgetTester tester, {bool Function()? broken}) {
  const launcher = MethodChannel('plugins.flutter.io/url_launcher');
  final opened = <Object?>[];
  tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(launcher, (call) async {
    if (broken?.call() ?? false) throw PlatformException(code: 'ACTIVITY_NOT_FOUND');
    opened.add((call.arguments as Map)['url']);
    return true;
  });
  addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(launcher, null));
  return opened;
}

/// Away on the payment page, and back.
Future<void> _payAndComeBack(WidgetTester tester) async {
  goAwayAndBack(tester);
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

  group('after paying for Plus', () {
    final join = find.byKey(const ValueKey('plus-join'));

    Future<void> pay(WidgetTester tester, GrowthApi api) async {
      _openedPages(tester);
      await pump(tester, const PlusScreen(), api);
      await tester.ensureVisible(join);
      await tester.tap(join);
      await tester.pumpAndSettle();
      await _payAndComeBack(tester);
    }

    testWidgets('the membership comes a moment later: nobody is asked to pay again', (tester) async {
      final api = GrowthApi()..slow = true;
      await pay(tester, api);
      const wait = 'Payment received. Your membership starts in a moment.';
      expect(find.text(wait), findsOneWidget);
      expect(join, findsNothing);
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(find.text(wait), findsOneWidget);
      api.member = true;
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(find.text('Member until Tue 15 Dec 2026'), findsOneWidget);
      expect(find.text(wait), findsNothing);
      expect(api.verified, ['YC-PLUS-1']);
    });

    testWidgets('a member who renews: until the new days are there', (tester) async {
      final api = GrowthApi()
        ..member = true
        ..canRenew = true
        ..slow = true;
      await pay(tester, api);
      expect(find.text('Payment received. Your new days are added in a moment.'), findsOneWidget);
      expect(join, findsNothing);
      api
        ..until = DateTime.utc(2027, 1, 14)
        ..canRenew = false;
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(find.text('Member until Thu 14 Jan 2027'), findsOneWidget);
      expect(find.textContaining('Payment received'), findsNothing);
    });

    testWidgets('a bank transfer that is on its way is waited for', (tester) async {
      final api = GrowthApi()..payment = 'pending';
      await pay(tester, api);
      const wait = 'The payment is not finished yet. If you paid, this page updates by itself.';
      expect(find.text(wait), findsOneWidget);
      expect(join, findsOneWidget);
      api.payment = 'succeeded';
      await tester.pump(const Duration(seconds: 2));
      await tester.pumpAndSettle();
      expect(find.text('Member until Tue 15 Dec 2026'), findsOneWidget);
      expect(find.text(wait), findsNothing);
    });

    testWidgets('it did not go through: it says so, and can be tried again', (tester) async {
      await pay(tester, GrowthApi()..payment = 'failed');
      expect(find.text('The payment did not go through. Please try again.'), findsOneWidget);
      await tester.ensureVisible(join);
      await tester.tap(join);
      await tester.pumpAndSettle();
      expect(find.textContaining('did not go through'), findsNothing, reason: 'this is a new payment');
    });
  });

  testWidgets('a payment page that can’t be opened: it says so, and the button stays', (tester) async {
    var broken = true;
    final opened = _openedPages(tester, broken: () => broken);
    const problem = "The payment page didn't open. Please try again.";
    for (final (page, key) in [(const PlusScreen(), 'plus-join'), (const GroupScreen(id: 'g1'), 'pay-share')]) {
      broken = true;
      await pump(tester, page, GrowthApi());
      final button = find.byKey(ValueKey(key));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text(problem), findsOneWidget, reason: key);
      broken = false;
      await tester.ensureVisible(button);
      await tester.pumpAndSettle();
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text(problem), findsNothing, reason: key);
      await tester.pumpWidget(const SizedBox());
    }
    expect(opened, ['https://pay.example.com/plus', 'https://pay.example.com/share']);
  });

  testWidgets('a blocked account can’t join Plus: the server’s words, and the way to Support', (tester) async {
    final opened = _openedPages(tester);
    final api = GrowthApi();
    await pump(tester, const PlusScreen(), api);
    const blocked = 'You can’t pay for anything at the moment. Please write to our support team.';
    api.noPlus = ApiException(403, 'account_blocked', blocked);
    final join = find.byKey(const ValueKey('plus-join'));
    await tester.ensureVisible(join);
    await tester.tap(join);
    await tester.tap(join);
    await tester.pumpAndSettle();
    expect(api.joining, 1);
    expect(find.text(blocked), findsOneWidget);
    expect(opened, isEmpty);
    await tester.tap(find.text('Write to Support'));
    await tester.pumpAndSettle();
    expect(find.text('SUPPORT'), findsOneWidget);
  });

  testWidgets('Plus can’t be read: it says why, and tries again', (tester) async {
    final api = GrowthApi()..noPlus = ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    await pump(tester, const PlusScreen(), api);
    expect(find.text("We couldn't reach Yummy Chops."), findsOneWidget);
    api.noPlus = null;
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(find.text('₦1,500 / 30 days', findRichText: true), findsOneWidget);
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
    for (final answer in ['Go back', 'Yes, get the voucher']) {
      expect(api.redeemed, isEmpty, reason: 'one touch does not take the points');
      await tester.tap(find.byKey(const ValueKey('redeem-1000')));
      await tester.pumpAndSettle();
      expect(find.text('Turn 1000 points into ₦1,000 off?'), findsOneWidget);
      expect(find.text("A voucher for one order from ₦2,000, valid 90 days. It can't be turned back into points."), findsOneWidget);
      await tester.tap(find.text(answer));
      await tester.pumpAndSettle();
    }
    expect(api.redeemed, [1000]);
    expect(find.text('Your ₦1,000 voucher YCP-7Q2K9X is ready. Pick it at checkout.'), findsOneWidget);
  });

  testWidgets('Rewards: the history says which order it was, and a touch opens it', (tester) async {
    final at = DateTime.utc(2026, 12, 20, 12);
    final api = GrowthApi();
    api.overview = api.overview.copyWith(
      redeem: api.overview.redeem.copyWith(minSubtotalKobo: 0, validDays: 1),
      history: [
        PointsEntry(id: 'e1', kind: 'earned', points: 55, orderId: 'o1', orderCode: 'AB12CD', shop: 'Mama Put', at: at),
        PointsEntry(id: 'e2', kind: 'earned', points: 20, orderId: 'o2', orderCode: 'EF34GH', at: at), // a package
        PointsEntry(id: 'e3', kind: 'reversed', points: -10, orderId: 'o3', at: at), // a server that does not say it yet
        PointsEntry(id: 'e4', kind: 'redeemed', points: -500, voucherCode: 'YCP-3K7P9Q', at: at),
      ],
    );
    await pump(tester, const RewardsScreen(), api);
    await tester.tap(find.byKey(const ValueKey('redeem-500')));
    await tester.pumpAndSettle();
    expect(find.text("A voucher for one order, valid 1 day. It can't be turned back into points."), findsOneWidget);
    await tester.tap(find.text('Go back'));
    await tester.pumpAndSettle();

    await tester.scrollUntilVisible(find.text('Voucher YCP-3K7P9Q'), 200, scrollable: find.byType(Scrollable).first);
    await tester.pumpAndSettle();
    expect(find.text('Order completed · #EF34GH'), findsOneWidget);
    expect(find.text('Refund'), findsOneWidget);
    await tester.tap(find.text('Voucher YCP-3K7P9Q')); // no order
    await tester.tap(find.text('Order completed · #AB12CD from Mama Put'));
    await tester.pumpAndSettle();
    expect(find.text('ORDER o1'), findsOneWidget);
  });

  testWidgets('Rewards: what an invitation brings is said by the server, with its limit', (tester) async {
    const terms = "Friends get ₦1,000 off their first order; you get ₦1,000 off when it's delivered, for up to 10 friends a month.";
    final ours = find.textContaining('Friends get ₦1,000 off their first order; you get ₦1,000 when');
    final api = GrowthApi();
    final overview = api.overview;
    Future<void> show(RewardsReferral referral) async {
      api.overview = overview.copyWith(referral: referral);
      await pump(tester, const RewardsScreen(), api);
    }

    await show(overview.referral.copyWith(terms: terms, friendsRewarded: 1));
    expect(find.text(terms), findsOneWidget);
    expect(ours, findsNothing);
    expect(find.text('1 friend has ordered with your code.'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());

    await show(overview.referral.copyWith(friendsRewarded: 3)); // a server that does not say it yet
    expect(ours, findsOneWidget);
    expect(find.text('3 friends have ordered with your code.'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());

    await show(overview.referral.copyWith(friendGetsKobo: 0, youGetKobo: 0)); // an invitation brings nothing now
    expect(find.text('ADAO7K2P'), findsOneWidget);
    expect(find.textContaining('Friends get'), findsNothing);
    expect(find.textContaining('with your code'), findsNothing);
  });

  testWidgets('Rewards: while points are switched off, nothing is promised for them', (tester) async {
    final api = GrowthApi();
    api.overview = api.overview.copyWith(redeem: api.overview.redeem.copyWith(enabled: false));
    await pump(tester, const RewardsScreen(), api);
    expect(find.text('1240'), findsOneWidget);
    expect(find.text('Yummy points are not available right now.'), findsOneWidget);
    expect(find.textContaining('per ₦100'), findsNothing);
    expect(find.text('Turn points into a voucher'), findsNothing);
    expect(find.byType(ActionChip), findsNothing);
    expect(find.text('₦500 off · YCP-3K7P9Q'), findsOneWidget, reason: 'theirs already');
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

  testWidgets('Group order: a share that is paid and not in the group yet is not paid again', (tester) async {
    _openedPages(tester);
    final api = GrowthApi()..slow = true;
    await pump(tester, const GroupScreen(id: 'g1'), api);
    final pay = find.byKey(const ValueKey('pay-share'));
    await tester.ensureVisible(pay);
    await tester.tap(pay);
    await tester.pumpAndSettle();
    await _payAndComeBack(tester);
    expect(find.text('Payment received. It shows here in a moment.'), findsOneWidget);
    expect(pay, findsNothing);
    api.groupState = _group(myStatus: 'paid');
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(find.text('Paid'), findsOneWidget);
    expect(find.textContaining('Payment received'), findsNothing);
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
          onPressed: () => showModalBottomSheet<void>(context: context, isScrollControlled: true, builder: (_) => const StartGroupSheet(shop: RestaurantCard(id: 'r-jollof', name: 'Jollof Junction'))),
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
    expect(find.textContaining('pharmacy'), findsNothing, reason: 'nobody can order from one yet');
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
