/// The server and the app on a phone, for tests that open whole pages.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/app.dart';
import 'package:gud_meal_rider/photos.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/saved_steps.dart';
import 'package:gud_meal_rider/step_store.dart';

import 'rider_test.dart' show FakeLocation;

const unreachable = "We couldn't reach Yummy Chops. Check your connection and try again.";
final noNetwork = ApiException(0, 'network_error', unreachable);
final serverTrouble = ApiException(500, 'internal', 'Something went wrong.');

/// The smallest picture there is.
final aPhoto = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
);

/// An order in the rider's list, as the server sends it (shortened).
Map<String, dynamic> jobJson(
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

Map<String, dynamic> packageJson() => {
  ...jobJson('p1', 'PK12GE', shop: 'Package from Ada'),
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
Map<String, dynamic> oldAnswer(Map<String, dynamic> job) => {...job}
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

/// One of the rider's requests to our team, as the server sends it.
Map<String, dynamic> requestJson(String id, [Map<String, dynamic> change = const {}]) => {
  'id': id,
  'reference': 'HELP-3U6ZR4',
  'order_id': null,
  'order_code': null,
  'restaurant_name': null,
  'category': 'payment',
  'category_label': 'Pay and payouts',
  'description': 'My payout of Friday is missing',
  'lines': <Object>[],
  'photos': 0,
  'status': 'open',
  'status_label': 'Waiting for our team',
  'messages': <Object>[],
  'rating': null,
  'created_at': '2026-12-25T17:45:55.451297Z',
  'updated_at': '2026-12-25T17:45:55.451297Z',
  'refund': null,
  'answer_text': 'We aim to answer within 2 hours.',
  'can': {'reply': true, 'photo': true, 'escalate': false, 'reopen': false, 'rate': false},
  ...change,
};

/// The server: what a step changes is in its answers from then on.
class FakeServer extends GudMealApi {
  FakeServer([List<Map<String, dynamic>> jobs = const []]) : super(baseUrl: 'http://fake', token: () async => 't') {
    for (final job in jobs) {
      this.jobs[job['id'] as String] = {...job};
    }
  }

  final jobs = <String, Map<String, dynamic>>{};
  List<DeliveryOffer> open = const [];

  /// What is over, the latest first. A server before 26 December 2026 has the [jobs] in it too.
  final past = <Map<String, dynamic>>[];
  RiderProfile profile = const RiderProfile(
    uid: 'demo-rider-1',
    name: 'Chidi Okafor',
    status: 'active',
    isOnline: true,
  );
  Map<String, dynamic> kyc = {'status': 'verified'};
  Earnings money = const Earnings(
    balanceKobo: 0,
    pendingPayoutsKobo: 0,
    availableKobo: 0,
    deliveriesCompleted: 0,
    earnedLast7DaysKobo: 0,
  );

  /// The rider's requests to our team and their notices, the latest first.
  final requests = <Map<String, dynamic>>[];
  final notes = <Map<String, dynamic>>[];

  /// Unread notices that are too old for the list.
  int olderNews = 0;
  SupportContacts contacts = const SupportContacts(
    whatsapp: '+2348000000001',
    phone: '+2348000000002',
    email: 'help@example.com',
    hours: 'Every day, 8am to 10pm',
    placeholders: false,
  );
  Map<String, dynamic> record = const {};

  /// The photos of what was handed over, by order.
  final photos = <String, Uint8List>{};

  /// Without it nothing gets through, and nothing comes back.
  bool connection = true;

  /// What it says no to, by call; for what is only read, by the name of what is read.
  final refuses = <String, ApiException>{};

  /// Calls that get there, while the answer is lost on the way back.
  final loses = <String>{};

  /// A slow connection: the answers wait for it.
  Completer<void>? slow;

  /// How long the answer about new offers is on its way.
  Duration? offersTake;

  /// Not every server knows trips: without them an order has a page of its own.
  bool plansTrips = true;

  /// What the rider did, in the order it came in. What is only read is not in it.
  final calls = <String>[];
  final times = <String, DateTime?>{};

  Future<void> _call(String call, [DateTime? at]) async {
    if (!connection) throw noNetwork;
    calls.add(call);
    times[call] = at;
    await slow?.future;
    if (refuses[call] case final no?) throw no;
  }

  Future<T> _read<T>(T Function() value, [String? name]) async {
    if (!connection) throw noNetwork;
    if (refuses[name] case final no?) throw no;
    return value();
  }

  Order _now(String id, Map<String, dynamic> change) {
    final order = Order.fromJson(jobs[id] = {...jobs[id]!, ...change});
    if (order.status == 'delivered') past.insert(0, jobs.remove(id)!);
    return order;
  }

  static final then = DateTime.utc(2026, 12, 25, 13).toIso8601String();

  @override
  Future<List<Order>> activeDeliveries() => _read(() => jobs.values.map(Order.fromJson).toList());

  @override
  Future<List<Order>> pastDeliveries() => _read(() => past.map(Order.fromJson).toList(), 'past deliveries');

  /// One trip for the orders that go to a customer together; any other job, also a package, is a trip by itself.
  @override
  Future<List<RiderTrip>> riderTrips() {
    if (!plansTrips) throw ApiException(404, 'not_found', 'Not Found');
    return _read(() {
      final trips = <String, List<Map<String, dynamic>>>{};
      for (final job in jobs.values) {
        trips.putIfAbsent((job['trip_id'] ?? job['id']) as String, () => []).add(job);
      }
      return [for (final MapEntry(:key, :value) in trips.entries) _trip(key, value)];
    });
  }

  RiderTrip _trip(String id, List<Map<String, dynamic>> orders) {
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
      'can_collect': ?job['can_collect'],
      'arrived': job['arrived_at_shop_at'] != null,
      'done': collected(job),
    };
    return RiderTrip.fromJson({
      'trip_id': id,
      'order_ids': [for (final job in orders) job['id']],
      'next_stop': orders.where(collected).length,
      'total_km': 2.6,
      'total_minutes': 9,
      'navigation_url': 'https://www.google.com/maps/dir/?api=1&destination=6.441,3.46',
      'payout_kobo': 60990,
      'stops': [
        ...orders.where(collected).map(stop),
        for (final job in orders)
          if (!collected(job)) stop(job),
        {
          'kind': 'dropoff',
          'order_ids': [for (final job in orders) job['id']],
          'name': 'Ada Obi',
          'address': '5 Bisola Durosinmi-Etti Drive, Lekki Phase 1',
          'location': {'lat': 6.441, 'lng': 3.46},
          'phone': '+2348011111111',
          'arrived': orders.any((job) => job['arrived_at_door_at'] != null),
        },
      ],
    });
  }

  @override
  Future<Order> arrived(String orderId, String where) async {
    await _call('arrived $orderId $where');
    return _now(orderId, {'arrived_at_${where}_at': then});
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
    final call = 'deliver $orderId $code';
    await _call(call, at);
    final order = _now(orderId, {'status': 'delivered', 'delivered_at': DateTime.now().toUtc().toIso8601String()});
    if (loses.contains(call)) throw noNetwork;
    return order;
  }

  @override
  Future<void> addDeliveryPhoto(String orderId, Uint8List photo) async {
    await _call('photo $orderId');
    photos[orderId] = photo;
    jobs[orderId]?['photo_at'] = then;
    for (final (i, job) in past.indexed) {
      if (job['id'] == orderId) past[i] = {...job, 'photo_at': then};
    }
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
    return _read(() => open);
  }

  @override
  Future<Order> acceptOffer(String id) async {
    await _call('accept $id');
    return Order.fromJson(jobs[open.firstWhere((offer) => offer.id == id).orderId]!);
  }

  @override
  Future<void> declineOffer(String id, String? reason, {String? code}) async {
    await _call('decline $id $code');
    open = const [];
  }

  @override
  Future<RiderProfile> riderProfile() => _read(() => profile, 'profile');

  @override
  Future<RiderProfile> setOnline(bool online) async {
    await _call('online $online');
    return profile = profile.copyWith(isOnline: online);
  }

  @override
  Future<void> applyAsRider(Map<String, dynamic> application) => _call('sign up');

  @override
  Future<Map<String, dynamic>> riderKyc() => _read(() => kyc, 'kyc');

  @override
  Future<Earnings> earnings() => _read(() => money, 'earnings');

  @override
  Future<RiderRecord> riderRecord({int days = 30}) =>
      _read(() => RiderRecord.fromJson({...record, 'days': days}), 'record of $days days');

  @override
  Future<void> sendLocation(GeoPoint p, {double? accuracyM}) async {
    if (!profile.isOnline && jobs.isEmpty) {
      throw ApiException(409, 'invalid_transition', 'Go online to share your location');
    }
  }

  // ---------------------------------------------------------------- requests to our team
  @override
  Future<SupportContacts> supportContacts() => _read(() => contacts, 'contacts');

  @override
  Future<List<MyTicket>> myTickets({String? role}) =>
      _read(() => requests.map(MyTicket.fromJson).toList(), 'requests as $role');

  MyTicket _request(String id, [Map<String, dynamic> Function(Map<String, dynamic> now)? change]) {
    final at = requests.indexWhere((request) => request['id'] == id);
    if (at < 0) throw ApiException(404, 'not_found', 'Ticket not found');
    return MyTicket.fromJson(requests[at] = {...requests[at], ...?change?.call(requests[at])});
  }

  Map<String, dynamic> _written(Map<String, dynamic> now, String text) => {
    'messages': [
      ...now['messages'] as List,
      {'at': then, 'from': 'rider', 'text': text},
    ],
  };

  @override
  Future<MyTicket> ticket(String id) => _read(() => _request(id), 'request $id');

  @override
  Future<MyTicket> openSupportTicket({
    required String category,
    required String description,
    String? orderId,
    Map<int, int> lines = const {},
    String? paymentReference,
    String? role,
  }) async {
    final call = 'ask as $role $category${orderId == null ? '' : ' $orderId'}: $description';
    await _call(call);
    final again = requests.where((request) => request['description'] == description).firstOrNull;
    if (again == null) {
      requests.insert(
        0,
        requestJson('t${requests.length + 1}', {
          'category': category,
          'category_label': 'About $category',
          'description': description,
          'order_id': orderId,
        }),
      );
    }
    if (loses.remove(call)) throw noNetwork;
    return _request('${(again ?? requests.first)['id']}');
  }

  @override
  Future<MyTicket> replyToTicket(String id, String text) async {
    await _call('reply $id: $text');
    final answer = _request(id, (now) => _written(now, text));
    if (loses.contains('reply $id: $text')) throw noNetwork;
    return answer;
  }

  @override
  Future<MyTicket> addTicketPhoto(String id, Uint8List photo) async {
    await _call('photo for $id');
    return _request(id, (now) => {'photos': (now['photos'] as int) + 1});
  }

  @override
  Future<Uint8List> ticketPhoto(String id, int number) => _read(() => aPhoto, 'photo $number of $id');

  @override
  Future<MyTicket> escalateTicket(String id, String reason) async {
    await _call('manager $id: $reason');
    return _request(
      id,
      (now) => {
        'status': 'escalated',
        'status_label': 'Passed on to a senior member of our team',
        'can': {...now['can'] as Map, 'escalate': false},
      },
    );
  }

  @override
  Future<MyTicket> reopenTicket(String id, String text) async {
    await _call('reopen $id: $text');
    return _request(
      id,
      (now) => {
        ..._written(now, text),
        'status': 'open',
        'status_label': 'Waiting for our team',
        'can': {'reply': true, 'photo': true},
      },
    );
  }

  @override
  Future<MyTicket> rateTicket(String id, int stars, {String? comment}) async {
    await _call('rate $id $stars${comment == null ? '' : ': $comment'}');
    return _request(
      id,
      (now) => {
        'rating': stars,
        'can': {...now['can'] as Map, 'rate': false},
      },
    );
  }

  // ---------------------------------------------------------------- notices
  @override
  Future<List<PersonalNotice>> notices(String app) =>
      _read(() => notes.map(PersonalNotice.fromJson).toList(), 'notices of $app');

  @override
  Future<int> unreadNotices(String app) =>
      _read(() => olderNews + notes.where((note) => note['read_at'] == null).length, 'unread of $app');

  @override
  Future<int> readNotices(String app, {List<String>? ids}) async {
    await _call('read ${ids?.join(',') ?? 'all'} of $app');
    for (final (i, note) in notes.indexed) {
      if (note['read_at'] == null && (ids == null || ids.contains(note['id']))) notes[i] = {...note, 'read_at': then};
    }
    if (ids == null) olderNews = 0;
    return olderNews + notes.where((note) => note['read_at'] == null).length;
  }
}

final anOffer = DeliveryOffer(
  id: 'a1',
  orderId: 'o1',
  restaurantName: 'Jollof Junction',
  distanceToRestaurantKm: 1.2,
  payoutKobo: 60990,
  expiresAt: DateTime.utc(2030),
  expiresInSeconds: 40,
  pickup: const GeoPoint(lat: 6.43, lng: 3.42),
);

/// The rider's camera and gallery: [next] is what comes out, or what goes wrong.
class FakePhotos implements PhotoSource {
  Object? next = aPhoto;
  final asked = <PhotoFrom>[];

  @override
  Future<Uint8List?> pick(PhotoFrom from) async {
    asked.add(from);
    if (next is Uint8List?) return next as Uint8List?;
    throw next!;
  }
}

/// The app is opened, or opened again.
Future<void> openApp(
  WidgetTester tester,
  FakeServer server, {
  AuthRepository? auth,
  StepStore? store,
  PhotoSource? photos,
  LocationSource? location,
  PhoneNotices? notices,
  UrlOpener? opener,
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
        authRepositoryProvider.overrideWithValue(auth ?? FakeAuthRepository(const GmUser(uid: 'demo-rider-1'))),
        apiProvider.overrideWithValue(server),
        locationSourceProvider.overrideWithValue(location ?? FakeLocation()),
        urlOpenerProvider.overrideWithValue(opener ?? (_) async => true),
        stepStoreProvider.overrideWithValue(store ?? MemoryStepStore()),
        photoSourceProvider.overrideWithValue(photos ?? FakePhotos()),
        if (notices != null) phoneNoticesProvider.overrideWithValue(notices),
      ],
      child: const RiderApp(),
    ),
  );
  await tester.pumpAndSettle();
}

/// The app is closed: nothing of it goes on.
Future<void> closeApp(WidgetTester tester) => tester.pumpWidget(const SizedBox());

Future<void> press(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

/// Two quick presses: the second one comes before anything on the screen has changed.
Future<void> pressTwice(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.tap(what, warnIfMissed: false);
  await tester.pumpAndSettle();
}

/// The rider was in another app, and comes back to this one.
Future<void> comeBack(WidgetTester tester) async {
  const away = [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused];
  const back = [AppLifecycleState.hidden, AppLifecycleState.inactive, AppLifecycleState.resumed];
  [...away, ...back].forEach(tester.binding.handleAppLifecycleStateChanged);
  await tester.pumpAndSettle();
}

/// The app looks again, and sends again, every five seconds.
Future<void> later(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 5));
  await tester.pumpAndSettle();
}

final tripCard = find.byKey(const ValueKey('trip-T'));
Finder atStop(int stop, Finder what) => find.descendant(of: find.byKey(ValueKey('stop-$stop')), matching: what);
Finder buttonNamed(String label) =>
    find.ancestor(of: find.text(label), matching: find.byWidgetPredicate((widget) => widget is ButtonStyleButton));
bool isOn(WidgetTester tester, Finder button) => tester.widget<ButtonStyleButton>(button).onPressed != null;

Future<void> giveCode(WidgetTester tester, String code, {String button = 'Delivered'}) async {
  await tester.enterText(find.byType(TextField), code);
  await tester.pump();
  await press(tester, buttonNamed(button));
}

/// Opens a page that the test does not walk to.
Future<void> goTo(WidgetTester tester, String page) async {
  final app = ProviderScope.containerOf(tester.element(find.byType(RiderApp)));
  unawaited(app.read(routerProvider).push(page));
  await tester.pumpAndSettle();
}

/// Words of a field that end in "…" because there is no room for them.
Iterable<String> cutOff(WidgetTester tester, Finder field) => tester
    .renderObjectList<RenderParagraph>(find.descendant(of: field, matching: find.byType(RichText)))
    .where((words) => words.didExceedMaxLines)
    .map((words) => words.text.toPlainText());

/// Buttons that fingers can hit and a screen reader can name, and letters that stand out.
Future<void> usableByEverybody(WidgetTester tester, String page) async {
  for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
    await expectLater(tester, meetsGuideline(rule), reason: page);
  }
}
