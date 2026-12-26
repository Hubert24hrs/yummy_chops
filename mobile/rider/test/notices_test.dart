import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/app.dart';
import 'package:gud_meal_rider/notices.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/screens/earnings_screen.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/kyc_screen.dart';
import 'package:gud_meal_rider/screens/trip_screen.dart';

DeliveryOffer _offer(String id, {String shop = 'Suya Lane', String job = '', int left = 40, List<OfferPickup> pickups = const []}) => DeliveryOffer(
      id: id,
      orderId: 'o-$id',
      restaurantName: shop,
      job: job,
      distanceToRestaurantKm: 1.2,
      payoutKobo: 121960,
      expiresAt: DateTime.utc(2030),
      expiresInSeconds: left,
      pickup: const GeoPoint(lat: 6.43, lng: 3.42),
      pickups: pickups,
    );

/// What Google shows for an offer while the app is in the background.
const _google = Notice(kind: NoticeKind.jobOffer, title: "Google's", data: {'assignment_id': 'a1'}, channel: 'jobs_v1', tag: offerTag);

class _NoLocation extends LocationSource {
  @override
  Future<bool> hasPermission() async => true;
  @override
  Future<bool> ensurePermission() async => true;
  @override
  Stream<(GeoPoint, double)> positions() => const Stream.empty();
  @override
  Future<(GeoPoint, double)?> current() async => null;
}

class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 't');
  List<DeliveryOffer> open = const [];
  List<Order> active = const [];
  bool offline = false;
  final asked = <String>[];
  final accepted = <String>[];

  Future<T> _answer<T>(String what, T value) async {
    asked.add(what);
    if (offline) throw ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    return value;
  }

  @override
  Future<List<DeliveryOffer>> offers() => _answer('offers', open);
  @override
  Future<List<Order>> activeDeliveries() => _answer('deliveries', active);
  @override
  Future<List<RiderTrip>> riderTrips() => _answer('trips', const []);
  @override
  Future<RiderProfile> riderProfile() =>
      _answer('profile', const RiderProfile(uid: 'ada', name: 'Ada', status: 'active', isOnline: true));
  @override
  Future<Map<String, dynamic>> riderKyc() => _answer('kyc', {'status': 'verified'});
  @override
  Future<Earnings> earnings() => _answer('earnings',
      const Earnings(balanceKobo: 0, pendingPayoutsKobo: 0, availableKobo: 0, deliveriesCompleted: 0, earnedLast7DaysKobo: 0));
  @override
  Future<void> sendLocation(GeoPoint p, {double? accuracyM}) async {}
  @override
  Future<Order> acceptOffer(String assignmentId) async {
    accepted.add(assignmentId);
    open = const [];
    active = [_order('o-$assignmentId')];
    return active.first;
  }
}

Order _order(String id) => Order(id: id, shortCode: 'YC-1', restaurantName: 'Suya Lane', status: 'ready', riderPayKobo: 50000);

/// However slow the computer is that runs this, the ring was quick.
class _NoTime extends Stopwatch {
  @override
  Duration get elapsed => Duration.zero;
}

void main() {
  late FakeAuthRepository auth;
  late FakeNoticePhone phone;
  late PhoneNotices notices;
  late _Api api;

  void lifecycle(WidgetTester tester, List<AppLifecycleState> states) =>
      states.forEach(tester.binding.handleAppLifecycleStateChanged);
  void toBackground(WidgetTester tester) => lifecycle(
      tester, [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused]);
  void toFront(WidgetTester tester) => lifecycle(
      tester, [AppLifecycleState.hidden, AppLifecycleState.inactive, AppLifecycleState.resumed]);

  Future<void> start({GmUser? user = const GmUser(uid: 'ada'), bool on = true, Notice? opener}) async {
    auth = FakeAuthRepository(user);
    phone = FakeNoticePhone(on: on, opener: opener);
    api = _Api();
    notices = PhoneNotices(app: PhoneApp.rider, auth: auth, api: _Server(), phone: phone);
    addTearDown(notices.dispose);
    await notices.start();
  }

  group('the ring for a job', () {
    late OfferBell bell;
    setUp(() async {
      TestWidgetsFlutterBinding.ensureInitialized();
      await start();
      await Future<void>.delayed(Duration.zero); // it has seen that notices are on
      bell = OfferBell(notices, stopwatch: _NoTime.new);
    });

    testWidgets("rings once, in the server's words, and until the offer ends at most", (tester) async {
      await bell.look([_offer('a1')]);
      await bell.look([_offer('a1', left: 35)]);
      final shown = phone.shown.single;
      expect((shown.title, shown.body), ('New delivery offer', 'Pickup at Suya Lane · 1.2 km away · 40 seconds to answer'));
      expect((shown.kind, shown.channel, shown.tag, shown.assignmentId), (NoticeKind.jobOffer, 'jobs_v1', 'offer', 'a1'));
      await bell.look([_offer('a2')]);
      expect(phone.shown.last.assignmentId, 'a2');
      expect(phone.showing, hasLength(1), reason: 'the newer one takes its place');
    });

    testWidgets('names every pickup of a trip', (tester) async {
      const pickups = [OfferPickup(orderId: 'o1', name: 'Suya Lane'), OfferPickup(orderId: 'o2', name: 'Mama Put')];
      await bell.look([_offer('a1', pickups: pickups)]);
      expect(phone.shown.single.body, '2 pickups (Suya Lane, Mama Put) · one customer · 40 seconds to answer');
      await bell.look([_offer('a2', pickups: pickups, job: '2 pickups (Mama Put, Suya Lane) · one customer')]);
      expect(phone.shown.last.body, '2 pickups (Mama Put, Suya Lane) · one customer · 40 seconds to answer');
    });

    testWidgets("a package is no shop: the job is named as the server names it", (tester) async {
      await bell.look([_offer('a1', shop: 'Package pickup in Ikate', job: 'Package pickup in Ikate')]);
      expect(phone.shown.single.body, 'Package pickup in Ikate · 1.2 km away · 40 seconds to answer');
    });

    testWidgets('a notice left over from an earlier offer does not keep the next one silent', (tester) async {
      phone.showByItself(_google); // it rang with the app closed, and the offer ran out
      await bell.look(const []); // the app is opened from its icon
      await bell.look([_offer('b1')]);
      expect(phone.shown.single.assignmentId, 'b1');
      expect(phone.showing, hasLength(1));
    });

    testWidgets('nor when the new offer comes in the first moments after the app is opened', (tester) async {
      toBackground(tester);
      phone.showByItself(_google); // about a1, which ran out since
      await bell.look(const []);
      toFront(tester);
      bell.unshown('b1'); // Google handed it to the app: the phone showed nothing
      await bell.look([_offer('b1')]);
      expect(phone.shown.single.assignmentId, 'b1');
    });

    testWidgets('nor when a look finds the new offer before the message does', (tester) async {
      toBackground(tester);
      phone.showByItself(_google); // about a1, which ran out since
      await bell.look(const []);
      toFront(tester);
      await bell.look([_offer('b1')]);
      expect(phone.shown, isEmpty, reason: 'a notice is there, and it may be the one about b1');
      bell.unshown('b1');
      await bell.look([_offer('b1')]);
      expect(phone.shown.single.assignmentId, 'b1');
      bell.unshown('b1');
      await bell.look([_offer('b1')]);
      expect(phone.shown, hasLength(1), reason: 'it rings once');
    });

    testWidgets('stops when the offer is gone', (tester) async {
      await bell.look([_offer('a1')]);
      await bell.look(const []);
      expect(phone.showing, isEmpty);
    });

    testWidgets('in the background Google rings; the app only when nothing came', (tester) async {
      toBackground(tester);
      unawaited(bell.look([_offer('a1')]));
      phone.showByItself(_google);
      await tester.pump(const Duration(seconds: 4));
      expect(phone.shown, isEmpty);

      await bell.silence();
      unawaited(bell.look([_offer('a2')]));
      await tester.pump(const Duration(seconds: 2));
      expect(phone.shown, isEmpty);
      await tester.pump(const Duration(seconds: 2));
      expect(phone.shown.single.assignmentId, 'a2');

      unawaited(bell.look([_offer('a3')]));
      await bell.look(const []); // taken back meanwhile
      await tester.pump(const Duration(seconds: 4));
      expect(phone.shown, hasLength(1));
      toFront(tester);
    });

    testWidgets('an app opened while the notice is there does not ring again, nor for the one that was tapped', (tester) async {
      phone.showByItself(_google);
      await bell.look([_offer('a1')]);
      expect(phone.shown, isEmpty);
      await bell.silence();
      bell.opened('a2');
      await bell.look([_offer('a2')]);
      expect(phone.shown, isEmpty);
    });

    testWidgets('an answer that left just before the offer was made does not take its notice away', (tester) async {
      toBackground(tester);
      for (var i = 0; i < 5; i++) {
        await bell.look(const []); // a quiet hour
      }
      phone.showByItself(_google); // made after the answer that comes now had left the server
      await bell.look(const []);
      expect(phone.showing, isNotEmpty);
      unawaited(bell.look([_offer('a1')]));
      await tester.pump(const Duration(seconds: 4));
      expect(phone.showing, isNotEmpty);
      expect(phone.shown, isEmpty);
      await bell.look(const []);
      expect(phone.showing, isNotEmpty);
      await bell.look(const []); // twice in a row: the offer is gone
      expect(phone.showing, isEmpty);
      toFront(tester);
    });

    testWidgets('buzzes when the phone shows no notices', (tester) async {
      final buzzes = <Object?>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'HapticFeedback.vibrate') buzzes.add(call.arguments);
        return null;
      });
      await bell.look([_offer('a1')]);
      expect(buzzes, isEmpty);
      phone.on = false;
      await notices.refresh();
      await bell.look([_offer('a2')]);
      expect(buzzes, hasLength(1));
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null);
    });
  });

  group('the app', () {
    /// The rider app as main() builds it.
    Future<void> open(WidgetTester tester) async {
      await tester.pumpWidget(PerUserScope(
        auth: auth,
        child: ProviderScope(
          overrides: [
            authRepositoryProvider.overrideWithValue(auth),
            phoneNoticesProvider.overrideWithValue(notices),
            locationSourceProvider.overrideWithValue(_NoLocation()),
            apiProvider.overrideWithValue(api),
          ],
          child: const RiderApp(),
        ),
      ));
      await tester.pumpAndSettle();
    }

    Future<void> tap(WidgetTester tester, NoticeKind kind, {Map<String, String> data = const {}, String title = 'News', String body = ''}) async {
      phone.tap(Notice(kind: kind, title: title, body: body, data: data));
      await tester.pumpAndSettle();
    }

    Future<void> close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

    testWidgets('a push looks for the offer at once, rings once, and accepting stops it', (tester) async {
      await start();
      await open(tester);
      expect(find.byKey(const ValueKey('notices-off')), findsNothing);
      expect(find.textContaining('Your phone rings when a job comes in'), findsOneWidget);
      expect(find.textContaining("Don't swipe this app away"), findsOneWidget); // or some phones let nothing through
      expect(find.textContaining('45 seconds'), findsNothing); // the server says how long, with each offer
      api.open = [_offer('a1')];
      phone.arrive(_google);
      await tester.pumpAndSettle();
      expect(find.text('Suya Lane'), findsOneWidget);
      await tester.pump(const Duration(seconds: 5)); // and the app's own look
      await tester.pumpAndSettle();
      expect(phone.shown.map((n) => n.title), ['New delivery offer']);
      expect(phone.showing, isNotEmpty);
      await tester.tap(find.text('Accept'));
      await tester.pumpAndSettle();
      expect(api.accepted, ['a1']);
      expect(phone.showing, isEmpty);
      expect(find.byType(TripScreen), findsOneWidget);
      await close(tester);
    });

    testWidgets('rings with another page on top', (tester) async {
      await start();
      await open(tester);
      await tester.tap(find.byTooltip('Earnings'));
      await tester.pumpAndSettle();
      expect(find.byType(EarningsScreen), findsOneWidget);
      api.open = [_offer('a1')];
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(phone.shown, hasLength(1));
      phone.tap(phone.shown.single);
      await tester.pumpAndSettle();
      expect(find.byType(EarningsScreen), findsNothing);
      expect(find.text('Accept'), findsOneWidget);
      await close(tester);
    });

    testWidgets('opened by the notice of a job that is gone: the dashboard says so', (tester) async {
      await start(opener: _google);
      await open(tester);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(find.text('That job is no longer available.'), findsOneWidget);
      await close(tester);
    });

    testWidgets('opened by the notice of a job that is still there: no ring, no message', (tester) async {
      await start(opener: _google);
      api.open = [_offer('a1')];
      await open(tester);
      expect(find.text('Accept'), findsOneWidget);
      expect(find.text('That job is no longer available.'), findsNothing);
      expect(phone.shown, isEmpty);
      await close(tester);
    });

    testWidgets('a delivery opens on top of the dashboard; one that is over is told', (tester) async {
      await start();
      api.active = [_order('o1')];
      await open(tester);
      await tap(tester, NoticeKind.job, data: {'order_id': 'o1'}, title: 'Order ready');
      expect(find.byType(TripScreen), findsOneWidget);
      await tap(tester, NoticeKind.job, data: {'order_id': 'o1'}, title: 'Order ready'); // already there
      expect(find.byType(TripScreen), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.byType(RiderHomeScreen), findsOneWidget);

      api.active = const [];
      await tap(tester, NoticeKind.job, data: {'order_id': 'o1'}, title: 'Delivery cancelled', body: 'Order YC-1 was cancelled.');
      expect(find.byType(TripScreen), findsNothing);
      expect(find.widgetWithText(AlertDialog, 'Delivery cancelled'), findsOneWidget);
      expect(find.text('Order YC-1 was cancelled.'), findsOneWidget);
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      await close(tester);
    });

    testWidgets('payouts, KYC and customer care', (tester) async {
      await start();
      await open(tester);
      await tap(tester, NoticeKind.riderPayout, data: {'payout_id': 'p1'});
      expect(find.byType(EarningsScreen), findsOneWidget);
      await tap(tester, NoticeKind.riderKyc);
      expect(find.byType(KycScreen), findsOneWidget);
      expect(find.byType(EarningsScreen, skipOffstage: false), findsNothing, reason: 'pages do not pile up');
      await tap(tester, NoticeKind.support, title: 'Customer care', body: 'Your bag is on its way.');
      expect(find.text('Your bag is on its way.'), findsOneWidget);
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
      await tap(tester, NoticeKind.unknown, title: 'Something new', body: 'From a newer server.');
      expect(find.text('From a newer server.'), findsOneWidget);
      await close(tester);
    });

    testWidgets('without a connection a tapped job is still told', (tester) async {
      await start();
      await open(tester);
      api.offline = true;
      phone.tap(const Notice(kind: NoticeKind.job, title: 'Order ready', body: 'Collect YC-1', data: {'order_id': 'o1'}));
      for (var i = 0; i < 24; i++) {
        await tester.pump(const Duration(milliseconds: 500));
      }
      expect(find.text('Collect YC-1'), findsOneWidget);
      await close(tester);
      await tester.pump(const Duration(minutes: 1));
    });

    testWidgets('news that comes while the app is on the screen is shown, and the pages follow', (tester) async {
      await start();
      await open(tester);
      api
        ..active = [_order('o1')]
        ..asked.clear();
      phone.arrive(const Notice(kind: NoticeKind.job, title: 'Delivery assigned', data: {'order_id': 'o1'}, channel: 'deliveries_v1', tag: 'job-o1'));
      await tester.pumpAndSettle();
      expect(phone.showing.keys, ['job-o1']);
      expect(phone.goesAfter['job-o1'], const Duration(minutes: 10), reason: "Google's next one cannot replace it");
      expect(api.asked, contains('deliveries'));
      expect(find.textContaining('Suya Lane'), findsOneWidget);
      await close(tester);
    });

    testWidgets('a tap on a phone nobody is signed in on waits for the sign-in', (tester) async {
      await start(user: null, opener: const Notice(kind: NoticeKind.riderPayout));
      await open(tester);
      expect(find.byType(EarningsScreen), findsNothing);
      expect(api.asked, isEmpty, reason: 'nothing is asked for nobody');
      await auth.signInWithEmail('ada', 'long-enough');
      await tester.pumpAndSettle();
      expect(find.byType(EarningsScreen), findsOneWidget);
      await close(tester);
    });

    testWidgets('notifications off: the dashboard says so and turns them on', (tester) async {
      await start(on: false);
      phone.answer = false; // a first no, when the shift is shared
      await open(tester);
      expect(phone.asked.where((a) => a == 'ask'), hasLength(1));
      expect(find.byKey(const ValueKey('notices-off')), findsOneWidget);
      expect(find.textContaining('Keep this app open'), findsOneWidget);
      expect(find.textContaining("Don't swipe this app away"), findsNothing); // it has to stay open
      expect(find.textContaining('45 seconds'), findsNothing);
      phone.answer = true;
      await tester.tap(find.text('Turn on'));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('notices-off')), findsNothing);
      expect(find.textContaining('Your phone rings when a job comes in'), findsOneWidget);
      await close(tester);
    });
  });
}

/// The server's side of the phone's address: takes everything.
class _Server extends GudMealApi {
  _Server() : super(baseUrl: 'http://fake', token: () async => 't');
  @override
  Future<void> registerPhone(String address, String app) async {}
  @override
  Future<void> forgetPhone(String address) async {}
}
