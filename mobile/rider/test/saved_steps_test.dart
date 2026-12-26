import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/saved_steps.dart';
import 'package:gud_meal_rider/step_store.dart';
import 'package:gud_meal_rider/step_store_io.dart' show FileStepStore;

final _offline = ApiException(
  0,
  'network_error',
  "We couldn't reach Yummy Chops. Check your connection and try again.",
);
final _notReady = ApiException(
  409,
  'not_ready',
  'The shop has not marked this order ready yet. Ask them to press Ready.',
);
final _wrongCode = ApiException(422, 'incorrect_code', 'Incorrect code');
final _notYours = ApiException(409, 'not_your_delivery', 'This delivery is with another rider now.');

/// The server: it writes down what it is asked, and says no when [refuse] does.
class _Server extends GudMealApi {
  _Server() : super(baseUrl: 'http://fake', token: () async => 't');
  final calls = <String>[];
  final times = <DateTime?>[];
  bool offline = false;
  ApiException? Function(String call)? refuse;
  Completer<void>? gate;
  List<Order> active = const [];
  List<Order> past = const [];

  Future<Order> _step(String call, String orderId, String status, [DateTime? at]) async {
    calls.add(call);
    if (offline) throw _offline;
    await gate?.future;
    if (refuse?.call(call) case final no?) throw no;
    times.add(at);
    return Order(id: orderId, shortCode: orderId.toUpperCase(), status: status, restaurantName: 'Shop');
  }

  @override
  Future<Order> pickup(String orderId, {String? code, DateTime? at}) =>
      _step('pickup $orderId${code == null ? '' : ' $code'}', orderId, 'picked_up', at);
  @override
  Future<Order> inTransit(String orderId) => _step('on the way $orderId', orderId, 'in_transit');
  @override
  Future<Order> arrived(String orderId, String where) =>
      _step('at the $where $orderId', orderId, where == 'shop' ? 'rider_assigned' : 'in_transit');
  @override
  Future<Order> deliver(String orderId, String code, {DateTime? at}) =>
      _step('deliver $orderId $code', orderId, 'delivered', at);
  @override
  Future<List<Order>> activeDeliveries() async => active;
  @override
  Future<List<Order>> pastDeliveries() async {
    calls.add('past');
    if (offline) throw _offline;
    return past;
  }
}

Order _order(String id, [String status = 'rider_assigned']) =>
    Order(id: id, shortCode: id.toUpperCase(), status: status, restaurantName: 'Shop');

/// The app on a rider's phone, as long as it is open.
class _App {
  _App(this.server, this.store, {String? uid = 'demo-rider-1', DateTime Function()? now}) {
    container = ProviderContainer(
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(uid == null ? null : GmUser(uid: uid))),
        apiProvider.overrideWithValue(server),
        stepStoreProvider.overrideWithValue(store),
        savedStepsProvider.overrideWith(() => RiderSteps(now: now ?? DateTime.now)),
      ],
    );
    container.listen(savedStepsProvider, (_, _) {});
  }
  final _Server server;
  final MemoryStepStore store;
  late final ProviderContainer container;

  SavedSteps get steps => container.read(savedStepsProvider);
  RiderSteps get service => container.read(savedStepsProvider.notifier);

  List<Tap> _taps(StepKind kind, List<String> orders) => [
    for (final id in orders) (kind: kind, orderId: id, orderCode: id.toUpperCase()),
  ];

  Future<bool> tap(StepKind kind, List<String> orders, {String trip = 'T'}) =>
      service.take(tripId: trip, taps: _taps(kind, orders));

  /// The customer's code, or the shop's.
  Future<String?> code(String code, List<String> orders, {StepKind kind = StepKind.deliver, String trip = 'T'}) =>
      service.giveCode(code, tripId: trip, taps: _taps(kind, orders));

  void close() => container.dispose();
}

const _again = Duration(seconds: 5);

void main() {
  testWidgets('taps without a connection are kept and sent in their order, with the time of each tap', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    var now = DateTime.utc(2026, 12, 25, 12);
    final app = _App(server, store, now: () => now);
    expect(await app.tap(StepKind.pickup, ['o1']), isTrue);
    now = now.add(const Duration(minutes: 1));
    await app.tap(StepKind.inTransit, ['o1']);
    now = now.add(const Duration(minutes: 9));
    await app.service.arrived(_order('o1'), door: true);
    await tester.pump();

    expect(app.steps.waiting.map((s) => s.kind), [StepKind.pickup, StepKind.inTransit, StepKind.atDoor]);
    expect(app.steps.waiting.every((s) => s.saved), isTrue);
    expect(app.steps.collected('o1'), isTrue); // the rider goes on with it
    expect(app.steps.line(app.steps.waiting.last), 'Not sent yet. We send it when you have a connection.');
    expect(server.calls.toSet(), {'pickup o1'}); // nothing goes out before the first of them

    server
      ..calls.clear()
      ..offline = false;
    await tester.pump(_again);
    await tester.pump();
    expect(server.calls, ['pickup o1', 'on the way o1', 'at the door o1']);
    expect(server.times.first, DateTime.utc(2026, 12, 25, 12));
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.told, {(StepKind.atDoor, 'o1')});
    expect(store.text, isNull);
    app.close();
  });

  testWidgets('the steps of an order go out in their order, whatever the order they were tapped in', (tester) async {
    final server = _Server()..offline = true;
    final app = _App(server, MemoryStepStore());
    await app.tap(StepKind.inTransit, ['o1']);
    await app.tap(StepKind.pickup, ['o2', 'o1']);
    server
      ..calls.clear()
      ..offline = false;
    await tester.pump(_again);
    await tester.pump();
    expect(server.calls, ['pickup o1', 'on the way o1', 'pickup o2']);
    app.close();
  });

  testWidgets('a code is never kept: without a connection the rider hears so, and presses again', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    var now = DateTime.utc(2026, 12, 25, 12);
    final app = _App(server, store, now: () => now);
    // On its own, and behind a tap that waits.
    expect(await app.code('4821', ['o1']), RiderSteps.noConnection);
    expect(store.text, isNull);
    await app.tap(StepKind.pickup, ['o1']);
    await app.tap(StepKind.inTransit, ['o1']);
    expect(await app.code('4821', ['o1']), RiderSteps.noConnection);
    expect(app.steps.waiting.map((s) => s.kind), [StepKind.pickup, StepKind.inTransit]);
    expect(app.steps.delivered('o1'), isFalse);
    expect(store.text, allOf(contains('o1'), isNot(contains('4821'))));

    // Back again: what waits goes out by itself, and nothing with a code.
    server
      ..calls.clear()
      ..offline = false;
    now = now.add(const Duration(minutes: 4));
    await tester.pump(_again);
    await tester.pump();
    expect(server.calls, ['pickup o1', 'on the way o1']);
    expect(app.steps.delivered('o1'), isFalse);
    expect(await app.code('4821', ['o1']), isNull);
    expect(server.calls.last, 'deliver o1 4821');
    expect(server.times.last, DateTime.utc(2026, 12, 25, 12)); // the customer had it when they first pressed
    expect(app.steps.delivered('o1'), isTrue);
    expect(store.text, isNull);
    app.close();
  });

  testWidgets('a code goes to the server behind what waits, at once', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final app = _App(server, store);
    await app.tap(StepKind.pickup, ['o1']);
    await app.tap(StepKind.inTransit, ['o1']);
    server
      ..calls.clear()
      ..offline = false;
    expect(await app.code('4821', ['o1']), isNull); // no need to wait for the next try
    expect(server.calls, ['pickup o1', 'on the way o1', 'deliver o1 4821']);
    expect(app.steps.delivered('o1'), isTrue);
    expect(store.text, isNull);
    app.close();
  });

  testWidgets('the app is closed and opened again: what was kept goes out', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final tapped = DateTime.now().toUtc();
    final before = _App(server, store, now: () => tapped);
    await before.tap(StepKind.pickup, ['o1']);
    await before.tap(StepKind.inTransit, ['o1']);
    before.close();

    server
      ..calls.clear()
      ..offline = false;
    final after = _App(server, store);
    await tester.pump();
    await tester.pump();
    expect(server.calls, ['pickup o1', 'on the way o1']);
    expect(server.times, [tapped, null]);
    expect(after.steps.collected('o1'), isTrue);
    expect(store.text, isNull);
    after.close();
  });

  testWidgets('a tap from yesterday is sent when the app opens; the order is somebody else\'s by now', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final yesterday = DateTime.now().toUtc().subtract(const Duration(days: 1));
    final before = _App(server, store, now: () => yesterday);
    await before.tap(StepKind.pickup, ['o1', 'o2']);
    await before.service.arrived(_order('o3'), door: false);
    before.close();

    server
      ..calls.clear()
      ..offline = false
      ..refuse = (call) => call.endsWith('o1') ? _notYours : null;
    final after = _App(server, store);
    await tester.pump();
    await tester.pump();
    // "I'm at the shop" of yesterday is no news any more. The pickups count, with the time they were tapped.
    expect(server.calls, ['pickup o1', 'pickup o2']);
    expect(server.times, [yesterday]);
    expect(after.steps.waiting, isEmpty);
    expect(after.steps.refused['o1']?.text, _notYours.message);
    expect(after.steps.collected('o2'), isTrue);
    after.close();
  });

  testWidgets('coming back to the app sends it at once', (tester) async {
    final server = _Server()..offline = true;
    final app = _App(server, MemoryStepStore());
    await app.tap(StepKind.pickup, ['o1']);
    server.offline = false;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.confirmed, {'o1': StepKind.pickup});
    app.close();
  });

  testWidgets('another rider on this phone sends nothing of it; the first one does, once they are back', (
    tester,
  ) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final first = _App(server, store);
    await first.tap(StepKind.pickup, ['o1']);
    first.close();

    server
      ..calls.clear()
      ..offline = false;
    for (final uid in [null, 'demo-rider-2']) {
      final other = _App(server, store, uid: uid);
      await tester.pump(_again);
      if (uid != null) await other.tap(StepKind.pickup, ['o9']);
      expect(server.calls, uid == null ? isEmpty : ['pickup o9']);
      expect(other.steps.waiting, isEmpty);
      other.close();
    }
    expect(store.text, contains('o1'));

    final back = _App(server, store);
    await tester.pump();
    expect(server.calls.last, 'pickup o1');
    expect(store.text, isNull);
    back.close();
  });

  testWidgets('a wrong code is tried once for the whole trip, asked again, and not kept', (tester) async {
    final server = _Server()..refuse = (call) => call.endsWith('1111') ? _wrongCode : null;
    final store = MemoryStepStore();
    final app = _App(server, store);
    expect(await app.code('1111', ['o1', 'o2']), isNull); // the server has answered: see what it refused
    expect(server.calls, ['deliver o1 1111']);
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.refused['o1']?.text, 'Incorrect code');
    expect(app.steps.delivered('o1'), isFalse);
    expect(store.text, isNot(contains('1111')));

    // Asked again.
    expect(await app.code('4821', ['o1', 'o2']), isNull);
    expect(server.calls.skip(1), ['deliver o1 4821', 'deliver o2 4821']);
    expect(app.steps.refused, isEmpty);
    expect(app.steps.delivered('o2'), isTrue);
    expect(store.text, isNull);
    app.close();
  });

  testWidgets('a pickup that is refused at the shop is not kept', (tester) async {
    final server = _Server()..refuse = (_) => _notReady;
    final app = _App(server, MemoryStepStore());
    expect(await app.tap(StepKind.pickup, ['o1']), isFalse);
    expect(app.steps.refused['o1']?.text, _notReady.message);
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.collected('o1'), isFalse);
    app.close();
  });

  testWidgets('a kept pickup the shop has not marked ready is tried until it is, and what follows waits', (
    tester,
  ) async {
    final server = _Server()..offline = true;
    final app = _App(server, MemoryStepStore());
    await app.tap(StepKind.pickup, ['o1']);
    await app.tap(StepKind.inTransit, ['o1']);
    await tester.pump();
    server
      ..calls.clear()
      ..offline = false
      ..refuse = (call) => call.startsWith('pickup') ? _notReady : null;
    await tester.pump(_again);
    expect(server.calls, ['pickup o1']);
    expect(app.steps.refused['o1']?.read, isFalse);
    final [pickup, leaving] = app.steps.waiting;
    expect(app.steps.line(pickup), 'Not confirmed yet. We keep trying until the shop has pressed Ready.');
    expect(app.steps.line(leaving), 'Not sent yet. We send it after the pickup.');
    // The customer's code has to wait too, and the rider hears why.
    expect(
      await app.code('4821', ['o1']),
      'Your pickup is not confirmed yet, so the code has to wait. ${_notReady.message}',
    );
    expect(server.calls, ['pickup o1', 'pickup o1']); // tried at once
    server.calls.removeLast();

    // Read once is enough: the same answer does not come back at every try.
    app.service.read('o1');
    await tester.pump(_again);
    expect(server.calls, ['pickup o1', 'pickup o1']);
    expect(app.steps.refused['o1']?.read, isTrue);

    server.refuse = null;
    await tester.pump(_again);
    expect(server.calls.skip(2), ['pickup o1', 'on the way o1']);
    expect(app.steps.refused, isEmpty);
    expect(app.steps.waiting, isEmpty);
    app.close();
  });

  testWidgets("a kept pickup that needs the shop's code: what follows waits until it is given", (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final app = _App(server, store);
    await app.tap(StepKind.pickup, ['o1']); // the app did not know yet that the shop has a code for it
    await app.tap(StepKind.inTransit, ['o1']);
    await tester.pump();
    server
      ..calls.clear()
      ..offline = false
      ..refuse = (call) => call == 'pickup o1' || call.endsWith('1111') ? _wrongCode : null;
    await tester.pump(_again);
    await tester.pump(_again);
    expect(server.calls, ['pickup o1']); // a second try without a code can't go better
    expect(app.steps.collected('o1'), isFalse); // asked for it
    app.service.read('o1');
    expect(app.steps.waiting.map((s) => s.kind), [StepKind.inTransit]);
    expect(await app.code('4821', ['o1']), startsWith('Your pickup is not confirmed yet, so the code has to wait.'));

    expect(await app.code('1111', ['o1'], kind: StepKind.pickup), isNull);
    expect(app.steps.refused['o1']?.read, isFalse);
    expect(await app.code('7788', ['o1'], kind: StepKind.pickup), isNull);
    await tester.pump();
    expect(server.calls.skip(1), ['pickup o1 1111', 'pickup o1 7788', 'on the way o1']);
    expect(await app.code('4821', ['o1']), isNull);
    expect(app.steps.delivered('o1'), isTrue);
    expect(store.text, isNull);
    app.close();
  });

  testWidgets("the connection goes while the shop's code is given: the order stays one that needs it", (tester) async {
    final server = _Server()..offline = true;
    final app = _App(server, MemoryStepStore());
    await app.tap(StepKind.pickup, ['o1']);
    await app.tap(StepKind.inTransit, ['o1']);
    await tester.pump();
    server
      ..offline = false
      ..refuse = (call) => call == 'pickup o1' ? _wrongCode : null;
    await tester.pump(_again);
    expect(app.steps.needsShopCode('o1'), isTrue); // the page asks for it
    server.offline = true;
    expect(await app.code('7788', ['o1'], kind: StepKind.pickup), RiderSteps.noConnection);
    expect(app.steps.needsShopCode('o1'), isTrue);
    expect(app.steps.collected('o1'), isFalse);
    server
      ..offline = false
      ..calls.clear();
    await tester.pump(_again);
    expect(server.calls, isEmpty); // "on the way" can't go before it
    expect(await app.code('7788', ['o1'], kind: StepKind.pickup), isNull);
    await tester.pump();
    expect(server.calls, ['pickup o1 7788', 'on the way o1']);
    expect(app.steps.needsShopCode('o1'), isFalse);
    expect(app.steps.waiting, isEmpty);
    app.close();
  });

  testWidgets('what waits for such a pickup is forgotten when the order has left the list', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final app = _App(server, store);
    app.container.listen(activeDeliveriesProvider, (_, _) {});
    await app.tap(StepKind.pickup, ['o1']);
    await app.tap(StepKind.inTransit, ['o1']);
    await tester.pump();
    server
      ..offline = false
      ..active = [_order('o1')]
      ..refuse = (_) => _wrongCode;
    await tester.pump(_again);
    await tester.pump(const Duration(milliseconds: 1));
    expect(app.steps.waiting, hasLength(1));
    server.active = const [];
    app.container.invalidate(activeDeliveriesProvider);
    await tester.pump(const Duration(milliseconds: 1));
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.refused['o1']?.text, 'Incorrect code'); // still there to read
    app.close();
  });

  testWidgets('an "on the way" that the server does not take never holds up the delivery', (tester) async {
    for (final no in [
      ApiException(409, 'invalid_transition', 'It is on the way'),
      ApiException(500, 'internal', 'Oops'),
    ]) {
      final server = _Server()..refuse = (call) => call.startsWith('on the way') ? no : null;
      final app = _App(server, MemoryStepStore());
      expect(await app.tap(StepKind.inTransit, ['o1']), isTrue);
      server.calls.clear();
      expect(await app.code('4821', ['o1']), isNull);
      expect(server.calls.last, 'deliver o1 4821');
      expect(app.steps.waiting, isEmpty);
      expect(app.steps.delivered('o1'), isTrue);
      expect(app.steps.refused, isEmpty);
      app.close();
    }
  });

  testWidgets('trouble on the server: kept with its words and tried again, and the other orders go through', (
    tester,
  ) async {
    final server = _Server()
      ..refuse = (call) => call.contains('o1') ? ApiException(503, 'unavailable', 'The server is busy.') : null;
    final app = _App(server, MemoryStepStore());
    expect(await app.tap(StepKind.pickup, ['o1', 'o2']), isTrue);
    final waiting = app.steps.waiting.single;
    expect((waiting.orderId, waiting.saved), ('o1', true));
    expect(app.steps.line(waiting), 'Not sent yet. We try again in a moment. The server is busy.');
    server.refuse = null;
    await tester.pump(_again);
    await tester.pump();
    expect(server.calls, ['pickup o1', 'pickup o2', 'pickup o1']);
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.hint, isNull);
    app.close();
  });

  testWidgets('trouble with a code: its words are the answer, and pressing again delivers only what is left', (
    tester,
  ) async {
    final server = _Server()
      ..refuse = (call) => call.contains('o2') ? ApiException(503, 'unavailable', 'The server is busy.') : null;
    final store = MemoryStepStore();
    final app = _App(server, store);
    expect(await app.code('4821', ['o1', 'o2']), '#O2 is not delivered yet. The server is busy.');
    expect(app.steps.delivered('o1'), isTrue);
    expect(app.steps.delivered('o2'), isFalse);
    expect(store.text, isNull);
    server.refuse = null;
    await tester.pump(_again);
    expect(server.calls, ['deliver o1 4821', 'deliver o2 4821']); // never by itself
    expect(await app.code('4821', ['o1', 'o2']), isNull);
    expect(server.calls.last, 'deliver o2 4821');
    expect(server.calls, hasLength(3));
    expect(app.steps.delivered('o2'), isTrue);
    app.close();
  });

  testWidgets('the answer to a right code is lost: the earlier jobs say that it is delivered', (tester) async {
    final server = _Server()
      ..active = [_order('o1', 'in_transit')]
      ..refuse = (call) => call.startsWith('deliver') ? _offline : null;
    final app = _App(server, MemoryStepStore());
    app.container.listen(activeDeliveriesProvider, (_, _) {});
    await tester.pump();
    expect(await app.code('4821', ['o1']), RiderSteps.noConnection);
    await tester.pump(const Duration(milliseconds: 1));
    expect(app.steps.unsure, {'o1'});
    expect(server.calls, ['deliver o1 4821']); // it is still in the list: nothing to look for

    // It has left the list. First without an answer, then with one.
    server
      ..active = const []
      ..offline = true;
    app.container.invalidate(activeDeliveriesProvider);
    await tester.pump(const Duration(milliseconds: 1));
    expect(app.steps.unsure, {'o1'});
    server
      ..offline = false
      ..past = [_order('o1', 'delivered')];
    app.container.invalidate(activeDeliveriesProvider);
    await tester.pump(const Duration(milliseconds: 1));
    expect(server.calls, ['deliver o1 4821', 'past', 'past']);
    expect(app.steps.unsure, isEmpty);
    expect(app.steps.delivered('o1'), isTrue);
    app.close();
  });

  testWidgets('it left the list without having been delivered: nobody is told that it was', (tester) async {
    final server = _Server()
      ..active = [_order('o1', 'in_transit')]
      ..refuse = (call) => call.startsWith('deliver') ? _offline : null;
    final app = _App(server, MemoryStepStore());
    app.container.listen(activeDeliveriesProvider, (_, _) {});
    await tester.pump();
    await app.code('4821', ['o1']);
    server
      ..active = const []
      ..past = [_order('o1', 'cancelled')];
    app.container.invalidate(activeDeliveriesProvider);
    await tester.pump(const Duration(milliseconds: 1));
    expect(app.steps.unsure, isEmpty);
    expect(app.steps.delivered('o1'), isFalse);
    app.close();
  });

  testWidgets('"I am at the shop" and "I am outside": told once, kept without a connection, and old after ten minutes', (
    tester,
  ) async {
    final server = _Server();
    var now = DateTime.now().toUtc();
    final app = _App(server, MemoryStepStore(), now: () => now);
    await app.service.arrived(_order('o1'), door: false);
    expect(server.calls, ['at the shop o1']);
    expect(app.steps.told, {(StepKind.atShop, 'o1')});

    server.offline = true;
    await app.service.arrived(_order('o2'), door: false);
    await app.service.arrived(_order('o2'), door: false); // pressed again
    expect(app.steps.waiting, hasLength(1));
    expect(app.steps.arrival((StepKind.atShop, 'o2')), isNotNull);
    now = now.add(const Duration(minutes: 11));
    server
      ..calls.clear()
      ..offline = false;
    await tester.pump(_again);
    await tester.pump();
    expect(server.calls, isEmpty); // they may be anywhere by now
    expect(app.steps.waiting, isEmpty);

    // Whoever has collected it was at the shop.
    server.offline = true;
    await app.service.arrived(_order('o3'), door: false);
    await app.tap(StepKind.pickup, ['o3']);
    expect(app.steps.waiting.map((s) => s.kind), [StepKind.pickup]);

    // What the server says against it is for the button.
    server
      ..offline = false
      ..refuse = (call) => call.startsWith('at the') ? _notYours : null;
    await tester.pump(_again);
    await tester.pump();
    await expectLater(app.service.arrived(_order('o4'), door: true), throwsA(_notYours));
    expect(app.steps.waiting, isEmpty);
    app.close();
  });

  testWidgets("a delivery that is another rider's now: everything of it goes, the text stays until it is read", (
    tester,
  ) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final before = _App(server, store);
    await before.tap(StepKind.pickup, ['o1']);
    await before.tap(StepKind.inTransit, ['o1']);
    server
      ..calls.clear()
      ..offline = false
      ..refuse = (_) => _notYours;
    await tester.pump(_again);
    expect(server.calls, ['pickup o1']);
    expect(before.steps.waiting, isEmpty);
    before.close();

    final after = _App(server, store);
    await tester.pump();
    expect(after.steps.refused['o1']?.text, _notYours.message);
    after.service.read('o1');
    expect(after.steps.refused, isEmpty);
    await tester.pump();
    expect(store.text, isNull);
    after.close();
  });

  testWidgets('a second tap while the first is on its way is not sent', (tester) async {
    final server = _Server()..gate = Completer<void>();
    final app = _App(server, MemoryStepStore());
    final first = app.tap(StepKind.pickup, ['o1']);
    final second = app.tap(StepKind.pickup, ['o1']);
    await tester.pump();
    expect(app.steps.waiting.single.saved, isFalse); // a first try is not "saved" yet
    expect(app.steps.collected('o1'), isFalse);
    server.gate!.complete();
    expect(await first, isTrue);
    await second;
    expect(server.calls, ['pickup o1']);

    // The same with a code.
    server.gate = Completer<void>();
    final presses = [app.code('4821', ['o1']), app.code('4821', ['o1'])];
    await tester.pump();
    server.gate!.complete();
    expect(await Future.wait(presses), [null, null]);
    expect(server.calls, ['pickup o1', 'deliver o1 4821']);
    app.close();
  });

  testWidgets('an answer that comes after the rider has signed out: the tap is kept until they are back', (
    tester,
  ) async {
    final server = _Server()..gate = Completer<void>();
    final store = MemoryStepStore();
    final app = _App(server, store);
    final service = app.service;
    final tapped = app.tap(StepKind.pickup, ['o1']);
    await tester.pump();
    final kept = store.text;
    expect(kept, contains('o1'));
    app.close();
    server.gate!.complete();
    expect(await tapped, isFalse);
    // What a button heard for them comes too late as well.
    service.lost(Order(id: 'o1', shortCode: 'O1', status: 'rider_assigned', restaurantName: 'Shop'), _notYours);
    await tester.pump();
    expect(store.text, kept);

    final back = _App(server, store);
    await tester.pump();
    await tester.pump();
    expect(server.calls, ['pickup o1', 'pickup o1']); // the server takes it twice without harm
    expect(store.text, isNull);
    back.close();
  });

  testWidgets('what is older than two days, was kept with a code, or can not be read, is dropped from the phone', (
    tester,
  ) async {
    final server = _Server();
    final now = DateTime.now().toUtc();
    Map<String, Object?> step(String id, Duration age, {String kind = 'pickup', String? code}) => {
      'kind': kind,
      'order_id': id,
      'order_code': id,
      'trip_id': id,
      'at': now.subtract(age).toIso8601String(),
      'code': ?code,
    };
    const recent = Duration(hours: 2);
    // An earlier version of the app kept the codes too: nothing of it goes out, and no other rider's stays here either.
    final gone = [step('old', const Duration(days: 3)), step('coded', recent, kind: 'deliver', code: '4821')];
    final store = MemoryStepStore(
      jsonEncode({
        'demo-rider-1': {
          'steps': [...gone, step('new', recent)],
          'refused': <Object>[],
        },
        'demo-rider-2': {
          'steps': [...gone, step('theirs', recent)],
          'refused': <Object>[],
        },
        'demo-rider-3': {'steps': gone, 'refused': <Object>[]},
      }),
    );
    final app = _App(server, store);
    await tester.pump();
    await tester.pump();
    expect(server.calls, ['pickup new']);
    expect(store.text, allOf(contains('theirs'), isNot(contains('4821')), isNot(contains('demo-rider-3'))));
    app.close();

    for (final text in [
      'not json',
      '[]',
      '{"demo-rider-1": {"steps": [{"at": "2999-01-01T00:00:00Z"}], "refused": []}}',
    ]) {
      final odd = MemoryStepStore(text);
      final app = _App(server, odd);
      await tester.pump();
      expect(app.steps.waiting, isEmpty);
      expect(odd.text, isNull);
      app.close();
    }
  });

  group('the file on the phone', () {
    late Directory folder;
    setUp(() => folder = Directory.systemTemp.createTempSync('rider_steps_test'));
    tearDown(() => folder.deleteSync(recursive: true));

    test('keeps the last text, and is gone when nothing is left', () async {
      final file = File('${folder.path}/steps');
      final store = FileStepStore(file);
      expect(await store.read(), isNull);
      unawaited(store.write('one'));
      unawaited(store.write('two'));
      expect(await store.read(), 'two');
      expect(await FileStepStore(file).read(), 'two'); // the app opened again
      await store.write(null);
      await store.write(null);
      expect(folder.listSync(), isEmpty);
    });

    test('a phone that can not write keeps nobody from working', () async {
      final store = FileStepStore(File('${folder.path}/missing/steps'));
      await store.write('one');
      expect(await store.read(), isNull);
    });
  });
}
