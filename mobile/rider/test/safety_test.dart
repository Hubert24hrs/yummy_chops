import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/screens/delivery_screen.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';

/// Where a rider in trouble is, and where a customer's order is (audit of 24 December 2026).
const _junction = GeoPoint(lat: 6.4478, lng: 3.4723);
const _bridge = GeoPoint(lat: 6.4600, lng: 3.4100);

class _Phone implements LocationSource {
  final moves = StreamController<(GeoPoint, double)>.broadcast();
  (GeoPoint, double)? fix;
  Completer<void>? searching; // the phone takes a while to find itself
  int started = 0;

  @override
  Future<bool> hasPermission() async => true;
  @override
  Future<bool> ensurePermission() async => true;
  @override
  Stream<(GeoPoint, double)> positions() {
    started++;
    return moves.stream;
  }

  @override
  Future<(GeoPoint, double)?> current() async {
    await searching?.future;
    return fix;
  }
}

const _job = Order(
  id: 'f1', shortCode: 'FOOD12', status: 'in_transit', restaurantName: 'Jollof Junction', restaurantLocation: _junction,
  riderPayKobo: 90000, customerName: 'Ada Obi', deliveryAddress: DeliveryAddress(line1: '5 Admiralty Way', location: _bridge),
);

class _Server extends GudMealApi {
  _Server({this.online = true, this.jobs = const []}) : super(baseUrl: 'http://fake', token: () async => 't');
  bool online;
  List<Order> jobs;
  final pings = <GeoPoint>[];
  final alerts = <(String, GeoPoint?, int?)>[];
  final followUps = <(String, GeoPoint)>[];

  @override
  Future<RiderProfile> riderProfile() async => RiderProfile(uid: 'r1', name: 'Chidi Okafor', status: 'active', isOnline: online);
  @override
  Future<RiderProfile> setOnline(bool value) async {
    online = value;
    return riderProfile();
  }

  @override
  Future<List<DeliveryOffer>> offers() async => const [];
  @override
  Future<List<Order>> activeDeliveries() async => jobs;
  @override
  Future<List<RiderTrip>> riderTrips() async => const [];
  @override
  Future<Map<String, dynamic>> riderKyc() async => {'status': 'verified'};
  @override
  Future<Earnings> earnings() async => const Earnings(balanceKobo: 0, pendingPayoutsKobo: 0, availableKobo: 0, deliveriesCompleted: 0, earnedLast7DaysKobo: 0);

  /// As the real server: positions from a rider who is offline and has no delivery are refused.
  @override
  Future<void> sendLocation(GeoPoint p, {double? accuracyM}) async {
    if (!online && jobs.isEmpty) throw ApiException(409, 'invalid_transition', 'Go online to share your location');
    pings.add(p);
  }

  @override
  Future<String> emergency(String description, GeoPoint? at, {Duration? age}) async {
    alerts.add((description, at, age?.inSeconds));
    return 't1';
  }

  @override
  Future<void> emergencyLocation(String id, GeoPoint at) async => followUps.add((id, at));
}

Future<ProviderContainer> _open(WidgetTester tester, _Server api, _Phone phone, {List<Uri>? opened, Widget home = const RiderHomeScreen()}) async {
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'r1'))),
      apiProvider.overrideWithValue(api),
      locationSourceProvider.overrideWithValue(phone),
      urlOpenerProvider.overrideWithValue((uri) async {
        opened?.add(uri);
        return true;
      }),
    ],
    child: MaterialApp(theme: buildGudMealTheme(Brightness.light), home: home),
  ));
  await tester.pumpAndSettle();
  return ProviderScope.containerOf(tester.element(find.byWidget(home)));
}

Future<void> _raise(WidgetTester tester, [Finder? button]) async {
  await tester.tap(button ?? find.text('Emergency'));
  await tester.pumpAndSettle();
  await tester.tap(find.text('Send to Yummy Chops'));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}

/// Waits for it rather than for a fixed time: timers run late on a busy computer (tests in parallel).
Future<void> _until(bool Function() there) async {
  final deadline = DateTime.now().add(const Duration(seconds: 2));
  while (!there() && DateTime.now().isBefore(deadline)) {
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }
}

void main() {
  group('an emergency', () {
    testWidgets('goes out at once, and where the rider is now follows as soon as the phone knows', (tester) async {
      final phone = _Phone()..searching = Completer<void>();
      final api = _Server();
      await _open(tester, api, phone);
      await _raise(tester);
      expect(api.alerts.single.$2, isNull); // no position yet: the alert did not wait for one
      expect(find.textContaining('Our operations team has been alerted'), findsOneWidget);
      phone.fix = (_bridge, 5);
      phone.searching!.complete();
      await tester.pump();
      await tester.pump();
      expect(api.followUps.single, ('t1', _bridge));
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('says how old the position is, and never uses one from before the rider went offline', (tester) async {
      final phone = _Phone()..fix = (_junction, 5);
      final api = _Server();
      final app = await _open(tester, api, phone);
      expect(api.pings, isNotEmpty);
      await _raise(tester);
      expect(api.alerts.single.$2, _junction);
      expect(api.alerts.single.$3, lessThan(60));

      // They went home hours ago; the phone cannot find itself now.
      phone.fix = null;
      await tester.runAsync(() => setRiderOnline(api, app.read(locationReporterProvider), false));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      await _raise(tester);
      expect(api.alerts.last.$2, isNull, reason: 'the last shift is not where they are');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('puts 112 first', (tester) async {
      final opened = <Uri>[];
      await _open(tester, _Server(), _Phone(), opened: opened);
      await tester.tap(find.text('Emergency'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Call 112'));
      await tester.pumpAndSettle();
      expect(opened.single.toString(), 'tel:112');
      expect(find.text('Send to Yummy Chops'), findsOneWidget); // still there to tell the team too
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('can be raised during a delivery, not only from the dashboard', (tester) async {
      final api = _Server(jobs: const [_job]);
      await _open(tester, api, _Phone()..fix = (_bridge, 5), home: const DeliveryScreen(orderId: 'f1'));
      await _raise(tester, find.byTooltip('Emergency'));
      expect(api.alerts, hasLength(1));
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('sharing the position', () {
    testWidgets('goes on until the delivery in hand is done when the rider goes offline', (tester) async {
      final phone = _Phone()..fix = (_junction, 5);
      final api = _Server(jobs: const [_job]);
      final app = await _open(tester, api, phone);
      final reporter = app.read(locationReporterProvider);
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      expect(api.online, isFalse);
      expect(reporter.active, isTrue, reason: 'Ada is still waiting for her food');
      expect(find.textContaining('until your delivery ends'), findsOneWidget);
      final before = api.pings.length;
      phone.moves.add((_bridge, 5));
      await tester.pump();
      expect(api.pings.length, before + 1);

      api.jobs = const []; // delivered: the server refuses the next position and the phone stops
      phone.moves.add((_junction, 5));
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
      expect(reporter.active, isFalse);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('starts again when the app is reopened with a delivery in hand, offline or not', (tester) async {
      final phone = _Phone()..fix = (_junction, 5);
      final api = _Server(online: false, jobs: const [_job]);
      final app = await _open(tester, api, phone);
      expect(app.read(locationReporterProvider).active, isTrue);
      expect(api.pings, isNotEmpty);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('signing out with a delivery in hand asks first', (tester) async {
      final api = _Server(jobs: const [_job]);
      await _open(tester, api, _Phone()..fix = (_junction, 5));
      await tester.tap(find.byTooltip('Your account'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Sign out'));
      await tester.pumpAndSettle();
      expect(find.textContaining('still have a delivery'), findsOneWidget);
      await tester.tap(find.text('Stay signed in'));
      await tester.pumpAndSettle();
      expect(api.online, isTrue);
      await tester.pumpWidget(const SizedBox());
    });

    test('a position is sent again only while it is recent', () async {
      var later = Duration.zero;
      final phone = _Phone();
      final api = _Server();
      final reporter = LocationReporter(api, phone, heartbeat: const Duration(milliseconds: 20), now: () => DateTime.now().add(later));
      await reporter.start();
      phone.moves.add((_junction, 8));
      await _until(() => api.pings.length > 1);
      expect(api.pings.length, greaterThan(1)); // waiting in one place: still there
      expect(reporter.lost, isFalse);

      later = const Duration(minutes: 20); // no position for 20 minutes: they could be anywhere
      await _until(() => reporter.lost);
      expect(reporter.lost, isTrue);
      final sent = api.pings.length;
      await Future<void>.delayed(const Duration(milliseconds: 70));
      expect(api.pings.length, sent);
      await reporter.stop();
      expect(reporter.last, isNull);
    });

    test('location switched off on the phone: nothing old is sent, and it recovers', () async {
      final phone = _Phone();
      final api = _Server();
      final reporter = LocationReporter(api, phone, heartbeat: const Duration(milliseconds: 20));
      await reporter.start();
      phone.moves.add((_junction, 8));
      await Future<void>.delayed(const Duration(milliseconds: 10));
      phone.moves.addError(Exception('location service disabled'));
      await Future<void>.delayed(const Duration(milliseconds: 5));
      final sent = api.pings.length;
      await Future<void>.delayed(const Duration(milliseconds: 70));
      expect(api.pings.length, sent);
      expect(reporter.lost, isTrue);
      phone.moves.add((_bridge, 8));
      await Future<void>.delayed(Duration.zero);
      expect(api.pings.last, _bridge);
      expect(reporter.lost, isFalse);
      await reporter.stop();
    });

    test('two starts at once follow the phone once', () async {
      final phone = _Phone();
      final reporter = LocationReporter(_Server(), phone);
      await Future.wait([reporter.start(), reporter.start()]);
      expect(phone.started, 1);
      await reporter.stop();
    });
  });
}
