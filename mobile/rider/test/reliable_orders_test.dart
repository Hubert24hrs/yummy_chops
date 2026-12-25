import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/app.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/saved_steps.dart';
import 'package:gud_meal_rider/screens/delivery_screen.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/trip_screen.dart';
import 'package:gud_meal_rider/step_store.dart';

import 'rider_test.dart' show FakeLocation;

const _unreachable = "We couldn't reach Yummy Chops. Check your connection and try again.";
const _saved = 'Saved. We send it when you have a connection.';
const _askReady = 'Is it ready? Ask the shop to press Ready first, then tap the button.';
const _notReady = 'The shop has not marked this order ready yet. Ask them to press Ready.';
const _notYours =
    'This delivery is no longer yours. If you have the order with you, stay where you are: our team will call you.';

/// An order in the rider's list, as the server sends it (shortened).
Map<String, dynamic> _job(
  String id,
  String code, {
  String shop = 'Jollof Junction',
  bool ready = true,
  DateTime? readyBy,
  bool pickupCode = false,
}) => {
  'id': id,
  'short_code': code,
  'vertical': 'food',
  'status': 'rider_assigned',
  'restaurant_name': shop,
  'restaurant_address': '12 Admiralty Way, Lekki Phase 1, Lagos',
  'restaurant_location': {'lat': 6.4478, 'lng': 3.4723},
  'restaurant_phone': '+2348000000101',
  'trip_id': 'T',
  'customer_name': 'Ada Obi',
  'delivery_address': {
    'label': 'Home',
    'line1': '5 Bisola Durosinmi-Etti Drive',
    'area': 'Lekki Phase 1',
    'location': {'lat': 6.441, 'lng': 3.46},
    'contact_phone': '+2348011111111',
  },
  'items': [
    {'name': 'Party Jollof Rice', 'quantity': 1},
  ],
  'rider_pay_kobo': 60990,
  'ready': ready,
  'ready_by': readyBy?.toUtc().toIso8601String(),
  'arrived_at_shop_at': null,
  'arrived_at_door_at': null,
  'can_hand_back': true,
  'pickup_code_required': pickupCode,
};

Map<String, dynamic> _package() => {
  ..._job('p1', 'PK12GE', shop: 'Package from Ada'),
  'vertical': 'parcel',
  'trip_id': null,
  'parcel': {
    'pickup': {
      'name': 'Ada',
      'phone': '+2348011111111',
      'line1': '5 Bisola',
      'location': {'lat': 6.44, 'lng': 3.46},
    },
    'dropoff': {
      'name': 'Ngozi',
      'phone': '+2348055555555',
      'line1': '4 Herbert Macaulay Way',
      'location': {'lat': 6.51, 'lng': 3.37},
    },
    'size': 'medium',
    'category': 'clothing',
  },
};

/// As a server without reliable orders sends it.
Map<String, dynamic> _old(Map<String, dynamic> job) => {...job}
  ..removeWhere(
    (key, _) => const {
      'ready',
      'ready_by',
      'arrived_at_shop_at',
      'arrived_at_door_at',
      'can_hand_back',
      'pickup_code_required',
    }.contains(key),
  );

/// The server: what a step changes is in the lists from then on.
class _Server extends GudMealApi {
  _Server(List<Map<String, dynamic>> jobs) : super(baseUrl: 'http://fake', token: () async => 't') {
    for (final job in jobs) {
      this.jobs[job['id'] as String] = {...job};
    }
  }

  final jobs = <String, Map<String, dynamic>>{};
  List<DeliveryOffer> open = const [];

  /// Without it nothing gets through, and nothing comes back.
  bool connection = true;

  /// What it says no to, by call.
  final refuses = <String, ApiException>{};

  /// A slow connection: the answers wait for it.
  Completer<void>? slow;

  /// How long the answer about new offers is on its way.
  Duration? offersTake;

  /// Not every server knows trips: without them an order has a page of its own.
  bool plansTrips = true;

  /// What the rider did, in the order it came in. The lists are asked for all the time and are not in it.
  final calls = <String>[];
  final times = <String, DateTime?>{};

  Future<void> _call(String call, [DateTime? at]) async {
    if (!connection) throw ApiException(0, 'network_error', _unreachable);
    calls.add(call);
    times[call] = at;
    await slow?.future;
    if (refuses[call] case final no?) throw no;
  }

  Future<T> _list<T>(T value) async => connection ? value : throw ApiException(0, 'network_error', _unreachable);

  Order _now(String id, Map<String, dynamic> change) {
    final order = Order.fromJson(jobs[id] = {...jobs[id]!, ...change});
    if (order.status == 'delivered') jobs.remove(id);
    return order;
  }

  static final _then = DateTime.utc(2026, 12, 25, 13).toIso8601String();

  @override
  Future<List<Order>> activeDeliveries() => _list(jobs.values.map(Order.fromJson).toList());

  @override
  Future<List<RiderTrip>> riderTrips() {
    if (!plansTrips) throw ApiException(404, 'not_found', 'Not Found');
    final shops = jobs.values.where((job) => job['parcel'] == null).toList();
    bool collected(Map<String, dynamic> job) => job['status'] != 'rider_assigned';
    Map<String, dynamic> stop(Map<String, dynamic> job) => {
      'kind': 'pickup',
      'order_id': job['id'],
      'short_code': job['short_code'],
      'name': job['restaurant_name'],
      'vertical': job['vertical'],
      'address': job['restaurant_address'],
      'location': job['restaurant_location'],
      'phone': job['restaurant_phone'],
      'items': job['items'],
      'status': job['status'],
      'ready': job['ready'] ?? false,
      'ready_by': job['ready_by'],
      'arrived': job['arrived_at_shop_at'] != null,
      'done': collected(job),
    };
    return _list([
      if (shops.isNotEmpty)
        RiderTrip.fromJson({
          'trip_id': 'T',
          'order_ids': [for (final job in shops) job['id']],
          'next_stop': shops.where(collected).length,
          'total_km': 2.6,
          'total_minutes': 9,
          'navigation_url': 'https://www.google.com/maps/dir/?api=1&destination=6.441,3.46',
          'payout_kobo': 60990,
          'stops': [
            ...shops.where(collected).map(stop),
            for (final job in shops)
              if (!collected(job)) stop(job),
            {
              'kind': 'dropoff',
              'order_ids': [for (final job in shops) job['id']],
              'name': 'Ada Obi',
              'address': '5 Bisola Durosinmi-Etti Drive, Lekki Phase 1',
              'location': {'lat': 6.441, 'lng': 3.46},
              'phone': '+2348011111111',
              'arrived': shops.any((job) => job['arrived_at_door_at'] != null),
            },
          ],
        }),
    ]);
  }

  @override
  Future<Order> arrived(String orderId, String where) async {
    await _call('arrived $orderId $where');
    return _now(orderId, {'arrived_at_${where}_at': _then});
  }

  @override
  Future<Order> pickup(String orderId, {String? code, DateTime? at}) async {
    await _call('pickup $orderId${code == null ? '' : ' $code'}', at);
    return _now(orderId, {'status': 'picked_up', 'can_hand_back': false});
  }

  @override
  Future<Order> inTransit(String orderId) async {
    await _call('on the way $orderId');
    return _now(orderId, {'status': 'in_transit'});
  }

  @override
  Future<Order> deliver(String orderId, String code, {DateTime? at}) async {
    await _call('deliver $orderId $code', at);
    return _now(orderId, {'status': 'delivered'});
  }

  @override
  Future<void> handBack(String orderId, {String? code, String? reason}) async {
    await _call('hand back $orderId $code');
    jobs.removeWhere((id, job) => id == orderId || (code != 'shop_closed' && job['status'] == 'rider_assigned'));
  }

  @override
  Future<String> reportProblem(String orderId, String kind, {String? note}) async {
    await _call('report $orderId $kind${note == null ? '' : ': $note'}');
    return 'Call them again and wait at least 10 minutes. Our team can see it too.';
  }

  @override
  Future<List<DeliveryOffer>> offers() async {
    if (offersTake case final time?) await Future<void>.delayed(time);
    return _list(open);
  }

  @override
  Future<void> declineOffer(String id, String? reason, {String? code}) async {
    await _call('decline $id $code');
    open = const [];
  }

  @override
  Future<RiderProfile> riderProfile() =>
      _list(const RiderProfile(uid: 'demo-rider-1', name: 'Chidi Okafor', status: 'active', isOnline: true));

  @override
  Future<RiderProfile> setOnline(bool online) async => riderProfile();

  @override
  Future<Map<String, dynamic>> riderKyc() => _list({'status': 'verified'});

  @override
  Future<Earnings> earnings() => _list(
    const Earnings(
      balanceKobo: 0,
      pendingPayoutsKobo: 0,
      availableKobo: 0,
      deliveriesCompleted: 0,
      earnedLast7DaysKobo: 0,
    ),
  );

  @override
  Future<void> sendLocation(GeoPoint p, {double? accuracyM}) async {}
}

final _offer = DeliveryOffer(
  id: 'a1',
  orderId: 'o1',
  restaurantName: 'Jollof Junction',
  distanceToRestaurantKm: 1.2,
  payoutKobo: 60990,
  expiresAt: DateTime.utc(2030),
  expiresInSeconds: 40,
  pickup: const GeoPoint(lat: 6.43, lng: 3.42),
);

/// The app is opened, or opened again.
Future<void> _open(
  WidgetTester tester,
  _Server server, {
  StepStore? store,
  Size screen = const Size(800, 3000),
  double letters = 1,
}) async {
  tester.view
    ..physicalSize = screen
    ..devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = letters;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'demo-rider-1'))),
        apiProvider.overrideWithValue(server),
        locationSourceProvider.overrideWithValue(FakeLocation()),
        urlOpenerProvider.overrideWithValue((_) async => true),
        stepStoreProvider.overrideWithValue(store ?? MemoryStepStore()),
      ],
      child: const RiderApp(),
    ),
  );
  await tester.pumpAndSettle();
}

/// The app is closed: nothing of it goes on.
Future<void> _close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

Future<void> _tap(WidgetTester tester, Finder button) async {
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  await tester.tap(button);
  await tester.pumpAndSettle();
}

/// Two quick presses: the second one comes before anything on the screen has changed.
Future<void> _twice(WidgetTester tester, Finder button) async {
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  await tester.tap(button);
  await tester.tap(button, warnIfMissed: false);
  await tester.pumpAndSettle();
}

/// The app looks again, and sends again, every five seconds.
Future<void> _later(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 5));
  await tester.pumpAndSettle();
}

final _trip = find.byKey(const ValueKey('trip-T'));
Finder _at(int stop, Finder what) => find.descendant(of: find.byKey(ValueKey('stop-$stop')), matching: what);
Finder _button(String label) =>
    find.ancestor(of: find.text(label), matching: find.byWidgetPredicate((widget) => widget is ButtonStyleButton));
bool _on(WidgetTester tester, Finder button) => tester.widget<ButtonStyleButton>(button).onPressed != null;

Future<void> _giveCode(WidgetTester tester, String code, {String button = 'Delivered'}) async {
  await tester.enterText(find.byType(TextField), code);
  await tester.pump();
  await _tap(tester, _button(button));
}

void main() {
  group('without a connection', () {
    testWidgets('collected, on the way and delivered are kept, never shown as done, and sent in their order', (
      tester,
    ) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      server.connection = false;
      await _tap(tester, _at(0, _button('Picked up')));
      expect(_at(0, find.text(_saved)), findsOneWidget);
      expect(_at(0, _button('Picked up')), findsNothing);
      expect(find.textContaining('1 pickup, then the customer'), findsOneWidget);
      expect(find.text("I can't do this delivery"), findsNothing); // not while something waits
      await _later(tester);
      expect(find.textContaining('No connection. You can still collect and deliver'), findsOneWidget);

      await _tap(tester, _at(1, _button('Picked up')));
      expect(find.textContaining('Everything is collected: now to the customer'), findsOneWidget);
      expect(_at(2, find.text("I'm outside")), findsNothing); // the server would not know what this is about
      await _giveCode(tester, '4118');
      expect(_at(2, find.text(_saved)), findsOneWidget);
      expect(find.text('Not delivered yet: we check the code when it is sent.'), findsOneWidget);
      expect(find.byType(TextField), findsNothing);
      expect(find.textContaining('Well done'), findsNothing);
      expect(server.calls, isEmpty);

      server.connection = true;
      await _later(tester);
      expect(server.calls, [
        'pickup o1',
        'pickup o2',
        'on the way o1',
        'on the way o2',
        'deliver o1 4118',
        'deliver o2 4118',
      ]);
      // With the time of the tap, not of the sending.
      expect(server.times['pickup o1']!.isAfter(server.times['pickup o2']!), isFalse);
      expect(server.times['deliver o1 4118'], isNotNull);
      expect(find.byType(TripScreen), findsNothing);
      expect(find.text('Delivered. Well done!'), findsOneWidget);
      expect(find.text('No active deliveries'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('the app is opened again: the dashboard says what waits, and tells when the code was right', (
      tester,
    ) async {
      final server = _Server([_job('o1', 'AB12CD')]);
      final phone = MemoryStepStore();
      await _open(tester, server, store: phone);
      await _tap(tester, _trip);
      server.connection = false;
      await _tap(tester, _button('Picked up'));
      await _giveCode(tester, '4118');
      await _close(tester);

      await _open(tester, server, store: phone);
      expect(find.text('Waiting to be sent'), findsOneWidget);
      expect(find.text('#AB12CD · Picked up, On the way, Delivery code'), findsOneWidget);
      expect(find.text(_saved), findsOneWidget);
      expect(find.textContaining('elivered'), findsNothing);
      expect(find.text('No active deliveries'), findsNothing); // that is not known now
      server.connection = true;
      await _later(tester);
      expect(server.calls, ['pickup o1', 'on the way o1', 'deliver o1 4118']);
      expect(find.text('Waiting to be sent'), findsNothing);
      expect(find.text('#AB12CD is delivered. Well done!'), findsOneWidget);
      expect(phone.text, isNull); // the customer's code is not on the phone any more
      await _close(tester);
    });

    testWidgets('a code that turns out wrong is shown and asked again', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')..['status'] = 'in_transit']);
      server.refuses['deliver o1 4118'] = ApiException(422, 'incorrect_code', 'Incorrect code');
      await _open(tester, server);
      await _tap(tester, _trip);
      server.connection = false;
      await _giveCode(tester, '4118');
      expect(find.text('Not delivered yet: we check the code when it is sent.'), findsOneWidget);
      server.connection = true;
      await _later(tester);
      const wrong = 'Incorrect code. Ask the person at the door to read it out again.';
      expect(_at(1, find.text(wrong)), findsOneWidget);
      expect(find.byType(TripScreen), findsOneWidget);
      // The dashboard says so too, for a rider who has gone on.
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('#AB12CD'), findsOneWidget);
      expect(find.text(wrong), findsOneWidget);
      await _tap(tester, _trip);
      await _giveCode(tester, '5229');
      expect(server.calls, ['deliver o1 4118', 'deliver o1 5229']);
      expect(find.text(wrong), findsNothing);
      expect(find.text('Delivered. Well done!'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('the trip opens with what the dashboard heard last; without that it says why and tries again', (
      tester,
    ) async {
      final server = _Server([_job('o1', 'AB12CD')]);
      await _open(tester, server);
      server.connection = false;
      await _tap(tester, _trip);
      expect(_at(0, find.text('Jollof Junction')), findsOneWidget);
      expect(find.textContaining('No connection. You can still collect and deliver'), findsOneWidget);
      await _close(tester);

      await _open(tester, server);
      expect(find.text(_unreachable), findsOneWidget); // once, not for every part of the page
      expect(_trip, findsNothing);
      final app = ProviderScope.containerOf(tester.element(find.byType(RiderHomeScreen)));
      unawaited(app.read(routerProvider).push('/trips/T'));
      await tester.pumpAndSettle();
      expect(find.byType(TripScreen), findsOneWidget);
      expect(find.text(_unreachable), findsOneWidget);
      server.connection = true;
      await _tap(tester, _button('Try again'));
      expect(_at(0, find.text('Jollof Junction')), findsOneWidget);
      await _close(tester);
    });

    testWidgets('an emergency call is never closed by a delivery that gets through', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')..['status'] = 'in_transit']);
      await _open(tester, server);
      await _tap(tester, _trip);
      server.connection = false;
      await _giveCode(tester, '4118');
      await tester.tap(find.byTooltip('Emergency'));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsOneWidget);
      server.connection = true;
      await _later(tester);
      expect(server.calls, contains('deliver o1 4118'));
      expect(find.byType(AlertDialog), findsOneWidget);
      Navigator.of(tester.element(find.byType(AlertDialog))).pop();
      await tester.pumpAndSettle();
      await _later(tester);
      expect(find.byType(TripScreen), findsNothing);
      await _close(tester);
    });

    testWidgets('signing out says that something has not been sent', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')]);
      final phone = MemoryStepStore();
      await _open(tester, server, store: phone);
      await _tap(tester, _trip);
      server.connection = false;
      await _tap(tester, _button('Picked up'));
      await _close(tester);
      await _open(tester, server, store: phone); // without its list of deliveries
      await tester.tap(find.byTooltip('Your account'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Sign out'));
      await tester.pumpAndSettle();
      expect(
        find.text('Something you tapped has not been sent yet. We send it when you sign in again on this phone.'),
        findsOneWidget,
      );
      await tester.tap(find.text('Stay signed in'));
      await tester.pumpAndSettle();
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(phone.text, isNotNull);
      await _close(tester);
    });
  });

  group('at the shop', () {
    testWidgets('not ready yet: when, what to do, and what the server says to a rider who is too early', (
      tester,
    ) async {
      final soon = DateTime.now().add(const Duration(minutes: 25));
      final server = _Server([_job('o1', 'AB12CD', ready: false, readyBy: soon)]);
      server.refuses['pickup o1'] = ApiException(409, 'not_ready', _notReady);
      await _open(tester, server);
      await _tap(tester, _trip);
      expect(find.text('Ready at about ${formatLocalWhen(soon)}'), findsOneWidget);
      expect(find.text(_askReady), findsOneWidget);
      await _tap(tester, _button('Picked up'));
      expect(find.text(_notReady), findsOneWidget);
      expect(find.text(_askReady), findsNothing); // not the same thing twice
      expect(find.textContaining('Saved.'), findsNothing); // it is with the shop

      final past = DateTime.now().subtract(const Duration(minutes: 5));
      server.jobs['o1']!['ready_by'] = past.toUtc().toIso8601String();
      await _later(tester);
      expect(find.text('Not ready yet. The shop said about ${formatLocalWhen(past)}.'), findsOneWidget);

      server
        ..refuses.clear()
        ..jobs['o1']!['ready'] = true;
      await _later(tester);
      expect(find.text('Ready to collect'), findsOneWidget);
      expect(find.text(_askReady), findsNothing);
      expect(find.text(_notReady), findsNothing);
      await _tap(tester, _button('Picked up'));
      expect(server.calls, ['pickup o1', 'pickup o1', 'on the way o1']);
      await _close(tester);
    });

    testWidgets('our team has switched that rule off: the rider can collect, although the shop never pressed Ready', (
      tester,
    ) async {
      final server = _Server([_job('o1', 'AB12CD', ready: false)]);
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _button('Picked up'));
      expect(server.calls, ['pickup o1', 'on the way o1']);
      expect(find.text('Picked up'), findsOneWidget);
      await _close(tester);
    });

    for (final (where, job, button) in [
      ('on a trip', _trip, 'Picked up'),
      ('without one', find.text('Jollof Junction · #AB12CD'), 'Confirm pickup'),
    ]) {
      testWidgets("not ready yet, $where: the shop's code that was typed is not lost", (tester) async {
        final server = _Server([_job('o1', 'AB12CD', ready: false, pickupCode: true)])
          ..plansTrips = button == 'Picked up'
          ..refuses['pickup o1 2222'] = ApiException(409, 'not_ready', _notReady);
        await _open(tester, server);
        await _tap(tester, job);
        expect(find.text(_askReady), findsOneWidget);
        await _giveCode(tester, '2222', button: button);
        expect(find.text(_notReady), findsOneWidget);
        expect(find.text(_askReady), findsNothing);
        expect(find.text('2222'), findsOneWidget);
        server
          ..refuses.clear()
          ..jobs['o1']!['ready'] = true;
        await _later(tester);
        expect(find.text(_notReady), findsNothing);
        await _tap(tester, _button(button));
        expect(server.calls.take(2), ['pickup o1 2222', 'pickup o1 2222']);
        expect(server.jobs['o1']!['status'], isNot('rider_assigned'));
        await _close(tester);
      });
    }

    testWidgets('without a connection it may have changed: the rider can go on, and the server has the last word', (
      tester,
    ) async {
      final server = _Server([_job('o1', 'AB12CD', ready: false)]);
      server.refuses['pickup o1'] = ApiException(409, 'not_ready', _notReady);
      await _open(tester, server);
      await _tap(tester, _trip);
      server.connection = false;
      await _later(tester);
      await _tap(tester, _button('Picked up'));
      expect(find.text(_saved), findsOneWidget);
      server.connection = true;
      await _later(tester);
      expect(find.text(_notReady), findsOneWidget);
      expect(find.text('Saved. We keep trying until the shop has pressed Ready.'), findsOneWidget);
      server
        ..refuses.clear()
        ..jobs['o1']!['ready'] = true;
      await _later(tester);
      expect(find.text(_notReady), findsNothing);
      expect(server.jobs['o1']!['status'], 'in_transit');
      await _close(tester);
    });

    testWidgets("the shop's code: asked for when it is needed, and again when it is wrong", (tester) async {
      final server = _Server([_job('o1', 'AB12CD', pickupCode: true)]);
      server.refuses['pickup o1 1111'] = ApiException(422, 'incorrect_code', 'Incorrect code');
      await _open(tester, server);
      await _tap(tester, _trip);
      expect(find.text('Pickup code from the shop'), findsOneWidget);
      expect(_on(tester, _button('Picked up')), isFalse);
      await _giveCode(tester, '1111', button: 'Picked up');
      expect(find.text('Incorrect code. Ask the shop to read it out again.'), findsOneWidget);
      await _giveCode(tester, '2222', button: 'Picked up');
      expect(server.calls, ['pickup o1 1111', 'pickup o1 2222', 'on the way o1']);
      await _close(tester);
    });

    testWidgets('a code that is asked for only now: the field appears, with what the server says', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')]);
      const ask = 'Ask the shop for the pickup code of this order.';
      server.refuses['pickup o1'] = ApiException(422, 'incorrect_code', ask);
      await _open(tester, server);
      await _tap(tester, _trip);
      expect(find.byType(TextField), findsNothing);
      await _tap(tester, _button('Picked up'));
      expect(find.text(ask), findsOneWidget);
      await _giveCode(tester, '2222', button: 'Picked up');
      expect(server.calls, ['pickup o1', 'pickup o1 2222', 'on the way o1']);
      await _close(tester);
    });

    testWidgets('"I\'m at the shop" and "I\'m outside" are told once', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      server.refuses['arrived o1 shop'] = ApiException(500, 'internal', 'Something went wrong.');
      await _tap(tester, _button("I'm at the shop"));
      expect(find.text('Something went wrong.'), findsOneWidget);
      server
        ..refuses.clear()
        ..calls.clear()
        ..slow = Completer<void>();
      await tester.tap(_button("I'm at the shop"));
      await tester.tap(_button("I'm at the shop"));
      await tester.pump();
      expect(_on(tester, _button("I'm at the shop")), isFalse);
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(find.text('The shop knows you are here.'), findsOneWidget);
      expect(find.text("I'm at the shop"), findsNothing);
      await _later(tester);
      expect(find.text('The shop knows you are here.'), findsOneWidget);

      await _tap(tester, _button('Picked up'));
      await _tap(tester, _button("I'm outside"));
      expect(find.text('The customer knows you are outside.'), findsOneWidget);
      expect(server.calls, ['arrived o1 shop', 'pickup o1', 'on the way o1', 'arrived o1 door']);
      await _close(tester);
    });

    testWidgets('an order is called off: the next shop does not count as told', (tester) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _at(0, _button("I'm at the shop")));
      expect(_at(0, find.text('The shop knows you are here.')), findsOneWidget);
      server.jobs.remove('o1');
      await _later(tester);
      expect(_at(0, find.text('Jollof Junction')), findsOneWidget);
      expect(find.text('The shop knows you are here.'), findsNothing);
      await _tap(tester, _at(0, _button("I'm at the shop")));
      expect(server.calls, ['arrived o1 shop', 'arrived o2 shop']);
      await _close(tester);
    });

    testWidgets('the server has noticed by itself that the rider is there', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')..['arrived_at_shop_at'] = _Server._then]);
      await _open(tester, server);
      await _tap(tester, _trip);
      expect(find.text('The shop knows you are here.'), findsOneWidget);
      expect(find.text("I'm at the shop"), findsNothing);
      await _close(tester);
    });
  });

  group('giving a delivery back', () {
    testWidgets('everything that is not collected goes, says why, and the rider is on the dashboard again', (
      tester,
    ) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _at(0, _button("I can't do this delivery")));
      expect(
        find.text(
          'Both orders that you have not collected yet go to another rider. If this shop is closed, only this order '
          'goes and you keep the other one.',
        ),
        findsOneWidget,
      );
      expect(_on(tester, _button('Give back 2 orders')), isFalse); // the reason first
      await tester.tap(find.text('A problem with the bike'));
      await tester.pumpAndSettle();
      await tester.tap(_button('Give back 2 orders'));
      await tester.pumpAndSettle();
      expect(server.calls, ['hand back o1 bike_problem']);
      expect(find.text('Given back. We are looking for another rider.'), findsOneWidget);
      expect(find.byType(TripScreen), findsNothing);
      expect(find.text('No active deliveries'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a closed shop gives back only its own order: the rest of the trip stays', (tester) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _at(0, _button("I can't do this delivery")));
      await tester.tap(find.text('The shop is closed'));
      await tester.pumpAndSettle();
      await tester.tap(_button('Give back this order'));
      await tester.pumpAndSettle();
      expect(server.calls, ['hand back o1 shop_closed']);
      expect(find.byType(TripScreen), findsOneWidget);
      expect(find.text('CareFirst Pharmacy'), findsNothing);
      expect(_at(0, find.text('Jollof Junction')), findsOneWidget);
      await _close(tester);
    });

    testWidgets('kept after all; and what the server says when it refuses', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')]);
      server.refuses['hand back o1 personal'] = ApiException(
        409,
        'invalid_transition',
        'You have collected this order.',
      );
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _button("I can't do this delivery"));
      expect(find.text('Another rider gets it. Tell us why:'), findsOneWidget);
      await tester.tap(_button('Keep it'));
      await tester.pumpAndSettle();
      expect(server.calls, isEmpty);

      await _tap(tester, _button("I can't do this delivery"));
      await tester.tap(find.text('A personal reason'));
      await tester.pumpAndSettle();
      await tester.tap(_button('Give back this order'));
      await tester.pumpAndSettle();
      expect(find.text('You have collected this order.'), findsOneWidget);
      await tester.tap(_button('Keep it'));
      await tester.pumpAndSettle();
      expect(find.text('You have collected this order.'), findsNothing);
      expect(find.byType(TripScreen), findsOneWidget);
      await _close(tester);
    });

    testWidgets('the trip changes while the rider chooses why: it is given back all the same', (tester) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _at(1, _button("I can't do this delivery")));
      server.jobs.remove('o1'); // called off: the other order moves up
      await _later(tester);
      expect(_at(0, find.text('Jollof Junction')), findsOneWidget);
      await tester.tap(find.text('An accident'));
      await tester.pumpAndSettle();
      await tester.tap(_button('Give back 2 orders'));
      await tester.pumpAndSettle();
      expect(server.calls, ['hand back o2 accident']);
      expect(find.text('Given back. We are looking for another rider.'), findsOneWidget);
      expect(find.byType(TripScreen), findsNothing);
      expect(find.text('No active deliveries'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a package: its own words, no reasons about a shop, and back to the dashboard', (tester) async {
      final server = _Server([_package()]);
      await _open(tester, server);
      await _tap(tester, find.text('Package from Ada · #PK12GE'));
      expect(find.byType(DeliveryScreen), findsOneWidget);
      await _tap(tester, _button("I'm at the pickup point"));
      expect(find.text('The sender knows you are here.'), findsOneWidget);
      await _tap(tester, _button("I can't do this delivery"));
      expect(find.text('The shop is closed'), findsNothing);
      expect(find.text('The shop takes too long'), findsNothing);
      await tester.tap(find.text('Too far away'));
      await tester.pumpAndSettle();
      await tester.tap(_button('Give back this order'));
      await tester.pumpAndSettle();
      expect(server.calls, ['arrived p1 shop', 'hand back p1 too_far']);
      expect(find.byType(DeliveryScreen), findsNothing);
      expect(find.text('No active deliveries'), findsOneWidget);
      await _close(tester);
    });
  });

  testWidgets("a package: it is the recipient's code, also when it is wrong", (tester) async {
    final server = _Server([_package()..['status'] = 'in_transit']);
    server.refuses['deliver p1 5229'] = ApiException(422, 'incorrect_code', 'Incorrect code');
    await _open(tester, server);
    await _tap(tester, find.text('Package from Ada · #PK12GE'));
    expect(find.text("Recipient's delivery code"), findsOneWidget);
    await _giveCode(tester, '5229', button: 'Complete delivery');
    expect(find.text('Incorrect code. Ask the person at the door to read it out again.'), findsOneWidget);
    expect(find.textContaining('ustomer'), findsNothing);
    await _close(tester);
  });

  group('a delivery that is not theirs any more', () {
    testWidgets('leaves the list, and what the server said stays until it is read', (tester) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      final gone = ApiException(409, 'not_your_delivery', _notYours);
      await _open(tester, server);
      await _tap(tester, _trip);
      server
        ..refuses['pickup o1'] = gone
        ..jobs.remove('o1');
      await _tap(tester, _button('Picked up').first);
      expect(find.text('CareFirst Pharmacy'), findsNothing);
      expect(find.text(_notYours), findsOneWidget);
      expect(find.text('#AB12CD'), findsOneWidget);
      expect(_at(0, find.text('Jollof Junction')), findsOneWidget); // the rest of the trip goes on

      server
        ..refuses['arrived o2 shop'] = gone
        ..jobs.remove('o2');
      await _tap(tester, _button("I'm at the shop"));
      expect(find.text(_notYours), findsNWidgets(2)); // the trip is over: one for each order
      await _tap(tester, _button('OK').first);
      expect(find.text(_notYours), findsOneWidget);
      await _tap(tester, _button('Back to your deliveries'));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(find.text(_notYours), findsOneWidget);
      expect(find.text('No active deliveries'), findsOneWidget);
      await _tap(tester, _button('OK'));
      expect(find.text(_notYours), findsNothing);
      await _close(tester);
    });

    testWidgets('a package too', (tester) async {
      final server = _Server([_package()]);
      await _open(tester, server);
      await _tap(tester, find.text('Package from Ada · #PK12GE'));
      server
        ..refuses['report p1 other'] = ApiException(409, 'not_your_delivery', _notYours)
        ..jobs.clear();
      await _tap(tester, _button('Report a problem'));
      await tester.tap(find.text('Something else'));
      await tester.pumpAndSettle();
      await tester.tap(_button('Send'));
      await tester.pumpAndSettle();
      await tester.tap(_button('Cancel'));
      await tester.pumpAndSettle();
      expect(find.text(_notYours), findsOneWidget);
      expect(_button('Back to your deliveries'), findsOneWidget);
      await _close(tester);
    });
  });

  group('"Report a problem"', () {
    testWidgets('what can be wrong at the shop, what they write is not lost, and what to do next', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _button('Report a problem'));
      expect(find.text('The order is not ready yet'), findsOneWidget);
      expect(find.text('The shop is closed'), findsOneWidget);
      expect(find.text("I can't reach the customer"), findsNothing);
      expect(_on(tester, _button('Send')), isFalse);
      await tester.tap(find.text('The shop is closed'));
      await tester.enterText(find.byType(TextField), ' The gate is locked ');
      await tester.pumpAndSettle();
      server.connection = false;
      await tester.tap(_button('Send'));
      await tester.pumpAndSettle();
      expect(find.text(_unreachable), findsOneWidget);
      expect(find.text(' The gate is locked '), findsOneWidget);

      server
        ..connection = true
        ..slow = Completer<void>();
      await tester.tap(_button('Send'));
      await tester.tap(_button('Send'));
      await tester.pump();
      expect(_on(tester, _button('Sending…')), isFalse);
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(server.calls, ['report o1 shop_closed: The gate is locked']);
      expect(find.text('Call them again and wait at least 10 minutes. Our team can see it too.'), findsOneWidget);
      await tester.tap(_button('OK'));
      await tester.pumpAndSettle();
      expect(find.text('Sent to our team'), findsNothing);
      await _close(tester);
    });

    testWidgets('and with the customer, without a note', (tester) async {
      final server = _Server([_job('o1', 'AB12CD')..['status'] = 'in_transit']);
      await _open(tester, server);
      await _tap(tester, _trip);
      await _tap(tester, _button('Report a problem'));
      expect(find.text('The shop is closed'), findsNothing);
      expect(find.text("I can't find the address"), findsOneWidget);
      expect(find.text("The customer won't take it"), findsOneWidget);
      await tester.tap(find.text("I can't reach the customer"));
      await tester.pumpAndSettle();
      await tester.tap(_button('Send'));
      await tester.pumpAndSettle();
      expect(server.calls, ['report o1 customer_unreachable']);
      await _close(tester);
    });
  });

  for (final (state, closed) in [('is closed', true), ('is just closing', false)]) {
    testWidgets('a list that $state when the answer comes: the rider hears it all the same, and the page stays', (
      tester,
    ) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      Future<void> closedTooSoon(String open, String send, String hears) async {
        await _tap(tester, _at(0, _button(open)));
        await tester.tap(find.text('The shop is closed'));
        await tester.pumpAndSettle();
        server.slow = Completer<void>();
        await tester.tap(_button(send));
        await tester.pump();
        await tester.tapAt(const Offset(400, 20));
        await tester.pump();
        if (closed) await tester.pumpAndSettle();
        expect(find.text('The shop is closed'), closed ? findsNothing : findsOneWidget);
        server.slow!.complete();
        await tester.pumpAndSettle();
        expect(find.text('The shop is closed'), findsNothing);
        expect(find.text(hears), findsOneWidget);
        expect(find.byType(TripScreen), findsOneWidget);
        await _later(tester); // it goes by itself
      }

      const report = 'Report a problem', back = "I can't do this delivery";
      final broken = ApiException(500, 'internal', 'Something went wrong.');
      server
        ..refuses['report o1 shop_closed'] = broken
        ..refuses['hand back o1 shop_closed'] = broken;
      await closedTooSoon(report, 'Send', 'Something went wrong.');
      await closedTooSoon(back, 'Give back this order', 'Something went wrong.');
      server.refuses.clear();
      await closedTooSoon(report, 'Send', 'Call them again and wait at least 10 minutes. Our team can see it too.');
      await closedTooSoon(back, 'Give back this order', 'Given back. We are looking for another rider.');
      expect(_at(0, find.text('Jollof Junction')), findsOneWidget);
      await _close(tester);
    });
  }

  testWidgets('typing the code goes on while the connection comes and goes', (tester) async {
    final server = _Server([_job('o1', 'AB12CD')..['status'] = 'in_transit', _package()..['status'] = 'in_transit']);
    await _open(tester, server);
    bool typing() => tester.widget<EditableText>(find.byType(EditableText)).focusNode.hasFocus;
    for (final (job, done) in [(_trip, 'Delivered'), (find.text('Package from Ada · #PK12GE'), 'Complete delivery')]) {
      await _tap(tester, job);
      await tester.enterText(find.byType(TextField), '41');
      for (final connection in [false, true]) {
        server.connection = connection;
        await _later(tester);
        expect(find.textContaining('No connection. You can still'), connection ? findsNothing : findsOneWidget);
        expect(typing(), isTrue, reason: 'the keyboard stays open ($done)');
        expect(find.text('41'), findsOneWidget);
      }
      await _giveCode(tester, '4118', button: done);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
    }
    await _close(tester);
  });

  group('two quick presses count once', () {
    testWidgets('on an offer, and the dashboard stays', (tester) async {
      final server = _Server(const [])..open = [_offer];
      await _open(tester, server);
      for (final keep in ['Keep this offer', 'Too far away']) {
        await _twice(tester, _button('Decline'));
        expect(find.text('Why not this one?'), findsOneWidget);
        await _twice(tester, find.text(keep));
        expect(find.text('Why not this one?'), findsNothing);
        expect(find.byType(RiderHomeScreen), findsOneWidget);
      }
      expect(server.calls, ['decline a1 too_far']);
      await _close(tester);
    });

    testWidgets('on a trip, and it stays on the screen', (tester) async {
      final server = _Server([_job('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), _job('o2', 'EF34GH')]);
      await _open(tester, server);
      await _tap(tester, _trip);
      for (final (open, close) in [("I can't do this delivery", 'Keep it'), ('Report a problem', 'Cancel')]) {
        await _twice(tester, _at(0, _button(open)));
        expect(_button(close), findsOneWidget);
        await _twice(tester, _button(close));
        expect(_button(close), findsNothing);
        expect(find.byType(TripScreen), findsOneWidget);
      }
      await _tap(tester, _at(0, _button("I can't do this delivery")));
      await tester.tap(find.text('The shop is closed'));
      await tester.pumpAndSettle();
      await _twice(tester, _button('Give back this order'));
      expect(find.byType(TripScreen), findsOneWidget);
      await _twice(tester, _button('Picked up'));
      await tester.enterText(find.byType(TextField), '4118');
      await tester.pump();
      await _twice(tester, _button('Delivered'));
      expect(server.calls, ['hand back o1 shop_closed', 'pickup o2', 'on the way o2', 'deliver o2 4118']);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      await _close(tester);
    });

    testWidgets('on a package', (tester) async {
      final server = _Server([_package()]);
      await _open(tester, server);
      await _tap(tester, find.text('Package from Ada · #PK12GE'));
      await _twice(tester, _button('Package collected'));
      await _twice(tester, _button('Start trip to recipient'));
      await tester.enterText(find.byType(TextField), '5229');
      await tester.pump();
      await _twice(tester, _button('Complete delivery'));
      expect(server.calls, ['pickup p1', 'on the way p1', 'deliver p1 5229']);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      await _close(tester);
    });
  });

  testWidgets('an interstate package that is stopped on the way goes to the hub', (tester) async {
    const stopped = 'This delivery was stopped. Please bring the package to the hub';
    final parcel = _package()['parcel'] as Map<String, dynamic>;
    final job = {
      ..._package(),
      'restaurant_name': 'Waybill YCW7K3P9Q2X (from the hub)',
      'status': 'picked_up',
      'leg_kind': 'last_mile',
      'hub_handover': false,
    };
    final server = _Server([job]);
    server.refuses['deliver p1 5229'] = ApiException(409, 'invalid_transition', stopped);
    await _open(tester, server);
    await _tap(tester, find.text('Waybill YCW7K3P9Q2X (from the hub) · #PK12GE'));
    expect(find.text('Interstate · from the hub · medium'), findsOneWidget);
    expect(_button('Start trip to recipient'), findsOneWidget);

    // The sender called it off, and the rider is at the recipient's door already.
    server.jobs['p1'] = {
      ...job,
      'hub_handover': true,
      'called_back': true,
      'parcel': {
        ...parcel,
        'dropoff': {...parcel['dropoff'] as Map<String, dynamic>, 'name': 'Yummy Chops Hub, Enugu'},
      },
    };
    await tester.enterText(find.byType(TextField), '5229');
    await tester.pump();
    await _tap(tester, _button('Complete delivery'));
    expect(find.text(stopped), findsOneWidget);
    expect(find.text('Interstate · to the hub · medium'), findsOneWidget);
    expect(find.text('Drop-off: Yummy Chops Hub, Enugu'), findsOneWidget);
    expect(find.text('Hand the package to the hub staff'), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
    await _tap(tester, _button('Start trip to the hub'));
    expect(server.calls, ['deliver p1 5229', 'on the way p1']);
    await _close(tester);
  });

  group('an offer the rider does not want', () {
    Future<_Server> offered(WidgetTester tester) async {
      final server = _Server(const [])..open = [_offer];
      await _open(tester, server);
      await _tap(tester, _button('Decline'));
      expect(find.text('Why not this one?'), findsOneWidget);
      return server;
    }

    testWidgets('the reason is one tap', (tester) async {
      final server = await offered(tester);
      await tester.tap(find.text('The pay is too low'));
      await tester.pumpAndSettle();
      expect(server.calls, ['decline a1 low_pay']);
      expect(find.text('Decline'), findsNothing);
      await _close(tester);
    });

    testWidgets('and may be skipped', (tester) async {
      final server = await offered(tester);
      await tester.tap(_button('Decline without a reason'));
      await tester.pumpAndSettle();
      expect(server.calls, ['decline a1 null']);
      await _close(tester);
    });

    testWidgets('kept after all, by the button or by closing the list', (tester) async {
      final server = await offered(tester);
      await tester.tapAt(const Offset(400, 20));
      await tester.pumpAndSettle();
      expect(find.text('Why not this one?'), findsNothing);
      await _tap(tester, _button('Decline'));
      await tester.tap(_button('Keep this offer'));
      await tester.pumpAndSettle();
      expect(find.text('Why not this one?'), findsNothing);
      expect(server.calls, isEmpty);
      expect(_on(tester, _button('Accept')), isTrue);
      await _close(tester);
    });

    testWidgets('gone while the rider was choosing: the server says so', (tester) async {
      final server = await offered(tester);
      server
        ..open = const []
        ..refuses['decline a1 too_far'] = ApiException(409, 'offer_expired', 'This offer is no longer available.');
      await _later(tester);
      await tester.tap(find.text('Too far away'));
      await tester.pumpAndSettle();
      expect(find.text('This offer is no longer available.'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await _close(tester);
    });
  });

  testWidgets('a slow connection: an offer still comes, although the app looks again before the answer is there', (
    tester,
  ) async {
    final server = _Server(const []);
    await _open(tester, server);
    server
      ..offersTake = const Duration(seconds: 7)
      ..open = [_offer];
    for (var second = 0; second < 13; second++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(_button('Accept'), findsOneWidget);
    await _close(tester);
    await tester.pump(server.offersTake);
  });

  testWidgets('a server without reliable orders: nothing new is offered, and a delivery works as before', (
    tester,
  ) async {
    final server = _Server([_old(_job('o1', 'AB12CD')), _old(_package())]);
    void nothingNew() {
      for (final label in ["I'm at the shop", "I'm at the pickup point", "I'm outside", 'Report a problem']) {
        expect(find.text(label), findsNothing);
      }
      expect(find.text("I can't do this delivery"), findsNothing);
    }

    await _open(tester, server);
    await _tap(tester, _trip);
    nothingNew();
    await _tap(tester, _button('Picked up')); // the next shop, ready or not
    nothingNew();
    await _giveCode(tester, '4118');
    expect(find.text('Delivered. Well done!'), findsOneWidget);
    await _tap(tester, find.text('Package from Ada · #PK12GE'));
    nothingNew();
    await _tap(tester, _button('Package collected'));
    await _tap(tester, _button('Start trip to recipient'));
    nothingNew();
    await _giveCode(tester, '5229', button: 'Complete delivery');
    expect(server.calls, [
      'pickup o1',
      'on the way o1',
      'deliver o1 4118',
      'pickup p1',
      'on the way p1',
      'deliver p1 5229',
    ]);
    await _close(tester);
  });

  testWidgets('the dashboard: what is wrong and "Try again", one press at a time', (tester) async {
    final server = _Server([_job('o1', 'AB12CD')])..connection = false;
    await _open(tester, server);
    expect(find.text(_unreachable), findsOneWidget);
    // Nothing is known: not that there is no work, nor that the rider is offline.
    expect(find.text('No active deliveries'), findsNothing);
    expect(find.text('Go online to start'), findsNothing);
    expect(find.text('0'), findsNothing);
    await tester.tap(_button('Try again'));
    await tester.pump();
    expect(_on(tester, _button('Trying…')), isFalse);
    server.connection = true;
    await _later(tester);
    expect(find.text(_unreachable), findsNothing);
    expect(find.text('Finish your delivery'), findsOneWidget); // now it is known what the rider can do
    expect(find.text('0'), findsOneWidget);
    expect(_trip, findsOneWidget);

    // Later on, with something to show, it is a line and nothing goes away.
    server.connection = false;
    await _later(tester);
    expect(find.text(_unreachable), findsOneWidget);
    expect(_trip, findsOneWidget);
    expect(find.text("You're online"), findsOneWidget);
    await _close(tester);
  });

  for (final brightness in Brightness.values) {
    testWidgets('can be used with fingers and with a screen reader, ${brightness.name}', (tester) async {
      final semantics = tester.ensureSemantics();
      tester.platformDispatcher.platformBrightnessTestValue = brightness;
      addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
      Future<void> check(String page) async {
        for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
          await expectLater(tester, meetsGuideline(rule), reason: page);
        }
      }

      final server = _Server([_job('o1', 'AB12CD', ready: false, pickupCode: true), _job('o2', 'EF34GH'), _package()])
        ..open = [_offer];
      server.refuses['pickup o1 2222'] = ApiException(409, 'not_ready', _notReady);
      await _open(tester, server, screen: const Size(360, 3000));
      await check('the dashboard');
      await _tap(tester, _button('Decline'));
      await check('why not');
      await _tap(tester, _button('Keep this offer'));
      await _tap(tester, _trip);
      await check('a trip');
      await tester.enterText(find.byType(TextField), '2222');
      await tester.pump();
      await _tap(tester, _at(0, _button('Picked up')));
      expect(find.text(_notReady), findsOneWidget);
      await check('a pickup that is refused');
      await _tap(tester, _at(0, _button('Report a problem')));
      await check('a report');
      await _tap(tester, _button('Cancel'));
      await _tap(tester, _at(0, _button("I can't do this delivery")));
      await check('giving it back');
      await _tap(tester, _button('Keep it'));
      server.connection = false;
      await _later(tester);
      await check('a trip without a connection');
      await tester.pageBack();
      await tester.pumpAndSettle();
      await _tap(tester, find.text('Package from Ada · #PK12GE'));
      await _tap(tester, _button('Package collected'));
      await check('a package without a connection');
      server.connection = true;
      await _later(tester);
      await check('a package on its way');
      await _close(tester);
      semantics.dispose();
    });
  }

  for (final letters in [1.0, 2.0]) {
    testWidgets('fits on a narrow phone with letters x$letters', (tester) async {
      final server = _Server([
        _job('o1', 'AB12CD', shop: 'CareFirst Pharmacy and Stores', ready: false, pickupCode: true),
        _job('o2', 'EF34GH', ready: false, readyBy: DateTime.now().add(const Duration(minutes: 25))),
        _package(),
      ])..open = [_offer];
      Future<void> scrollTo(Type page, Finder what, [double step = 150]) {
        final list = find.descendant(of: find.byType(page), matching: find.byType(Scrollable)).first;
        return tester.scrollUntilVisible(what, step, scrollable: list);
      }

      Future<void> tapIn(Type page, Finder what) async {
        await scrollTo(page, what);
        await _tap(tester, what);
      }

      // A page that does not fit fails the test by itself.
      await _open(tester, server, screen: const Size(360, 640), letters: letters);
      await tapIn(RiderHomeScreen, _button('Decline'));
      await _tap(tester, _button('Keep this offer'));
      await tapIn(RiderHomeScreen, _trip);
      await tapIn(TripScreen, _at(0, _button("I'm at the shop")));
      await tapIn(TripScreen, _at(0, _button('Report a problem')));
      await tester.tap(find.text('The shop is closed'));
      await tester.pumpAndSettle();
      await _tap(tester, _button('Send'));
      await _tap(tester, _button('OK'));
      await tapIn(TripScreen, _at(0, _button("I can't do this delivery")));
      await _tap(tester, _button('Keep it'));
      server.connection = false;
      await _later(tester);
      await scrollTo(TripScreen, find.byType(TextField), -150);
      await tester.enterText(find.byType(TextField), '2222');
      await tapIn(TripScreen, _at(0, _button('Picked up')));
      await scrollTo(TripScreen, _at(0, find.text(_saved)), -150);
      await tapIn(TripScreen, _at(1, _button('Report a problem')));
      await _tap(tester, find.text('Something else'));
      await _tap(tester, _button('Send'));
      expect(find.text(_unreachable), findsOneWidget);
      await _tap(tester, _button('Cancel'));
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tapIn(RiderHomeScreen, find.text('Package from Ada · #PK12GE'));
      await tapIn(DeliveryScreen, _button('Package collected'));
      expect(find.text(_saved), findsOneWidget);
      await _close(tester);
    });
  }
}
