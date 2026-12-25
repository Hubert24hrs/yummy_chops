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
  Future<Order> deliver(String orderId, String code, {DateTime? at}) =>
      _step('deliver $orderId $code', orderId, 'delivered', at);
  @override
  Future<List<Order>> activeDeliveries() async => active;
}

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

  Future<bool> tap(StepKind kind, List<String> orders, {String? code, String trip = 'T'}) => service.take(
    tripId: trip,
    taps: [for (final id in orders) (kind: kind, orderId: id, orderCode: id.toUpperCase(), code: code)],
  );

  void close() => container.dispose();
}

const _again = Duration(seconds: 5);

void main() {
  testWidgets('three taps without a connection are kept and sent in their order, with the time of each tap', (
    tester,
  ) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    var now = DateTime.utc(2026, 12, 25, 12);
    final app = _App(server, store, now: () => now);
    expect(await app.tap(StepKind.pickup, ['o1']), isTrue);
    now = now.add(const Duration(minutes: 1));
    await app.tap(StepKind.inTransit, ['o1']);
    now = now.add(const Duration(minutes: 9));
    await app.tap(StepKind.deliver, ['o1'], code: '4821');
    await tester.pump();

    expect(app.steps.waiting.map((s) => s.kind), StepKind.values);
    expect(app.steps.waiting.every((s) => s.saved), isTrue);
    expect(app.steps.collected('o1'), isTrue); // the rider goes on with it
    expect(app.steps.delivered('o1'), isFalse); // but nobody has checked the code
    expect(app.steps.line(app.steps.waiting.last), 'Saved. We send it when you have a connection.');
    expect(server.calls.toSet(), {'pickup o1'}); // nothing goes out before the first of them
    expect(store.text, contains('4821'));

    server
      ..calls.clear()
      ..offline = false;
    await tester.pump(_again);
    await tester.pump();
    expect(server.calls, ['pickup o1', 'on the way o1', 'deliver o1 4821']);
    expect(server.times, [DateTime.utc(2026, 12, 25, 12), null, DateTime.utc(2026, 12, 25, 12, 10)]);
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.delivered('o1'), isTrue);
    expect(store.text, isNull); // the customer's code is gone from the phone
    app.close();
  });

  testWidgets('the app is closed and opened again: what was kept goes out', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final tapped = DateTime.now().toUtc();
    final before = _App(server, store, now: () => tapped);
    await before.tap(StepKind.pickup, ['o1'], code: '7788');
    await before.tap(StepKind.deliver, ['o1'], code: '4821');
    before.close();

    server
      ..calls.clear()
      ..offline = false;
    final after = _App(server, store);
    await tester.pump();
    await tester.pump();
    expect(server.calls, ['pickup o1 7788', 'deliver o1 4821']);
    expect(server.times, [tapped, tapped]);
    expect(after.steps.delivered('o1'), isTrue);
    expect(store.text, isNull);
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
    await first.tap(StepKind.deliver, ['o1'], code: '4821');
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
    expect(store.text, contains('4821'));

    final back = _App(server, store);
    await tester.pump();
    expect(server.calls.last, 'deliver o1 4821');
    expect(store.text, isNull);
    back.close();
  });

  testWidgets('a wrong code is tried once for the whole trip, asked again, and not kept', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final app = _App(server, store);
    await app.tap(StepKind.deliver, ['o1', 'o2'], code: '1111');
    server
      ..calls.clear()
      ..offline = false
      ..refuse = (call) => call.endsWith('1111') ? _wrongCode : null;
    await tester.pump(_again);
    expect(server.calls, ['deliver o1 1111']);
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.refused['o1']?.text, 'Incorrect code');
    expect(app.steps.delivered('o1'), isFalse);
    expect(store.text, isNot(contains('1111')));

    // Asked again.
    expect(await app.tap(StepKind.deliver, ['o1', 'o2'], code: '4821'), isTrue);
    expect(server.calls.skip(1), ['deliver o1 4821', 'deliver o2 4821']);
    expect(app.steps.refused, isEmpty);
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
    expect(app.steps.line(pickup), 'Saved. We keep trying until the shop has pressed Ready.');
    expect(app.steps.line(leaving), 'Saved. We send it after the pickup.');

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

  testWidgets("a wrong pickup code: the customer's code waits until the shop's is given again", (tester) async {
    final server = _Server()..offline = true;
    final app = _App(server, MemoryStepStore());
    await app.tap(StepKind.pickup, ['o1'], code: '1111');
    await app.tap(StepKind.inTransit, ['o1']);
    await app.tap(StepKind.deliver, ['o1'], code: '4821');
    await tester.pump();
    server
      ..calls.clear()
      ..offline = false
      ..refuse = (call) => call.endsWith('1111') ? _wrongCode : null;
    await tester.pump(_again);
    await tester.pump(_again);
    expect(server.calls, ['pickup o1 1111']); // a second try would count as another wrong one
    expect(app.steps.collected('o1'), isFalse); // asked again
    app.service.read('o1');
    expect(app.steps.waiting.map((s) => s.kind), [StepKind.inTransit, StepKind.deliver]);

    expect(await app.tap(StepKind.pickup, ['o1'], code: '7788'), isTrue);
    expect(server.calls.skip(1), ['pickup o1 7788', 'on the way o1', 'deliver o1 4821']);
    expect(app.steps.delivered('o1'), isTrue);
    app.close();
  });

  testWidgets('what waits for such a pickup is forgotten when the order has left the list', (tester) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final app = _App(server, store);
    app.container.listen(activeDeliveriesProvider, (_, _) {});
    await app.tap(StepKind.pickup, ['o1'], code: '1111');
    await app.tap(StepKind.deliver, ['o1'], code: '4821');
    await tester.pump();
    server
      ..offline = false
      ..active = [const Order(id: 'o1', shortCode: 'O1', status: 'rider_assigned', restaurantName: 'Shop')]
      ..refuse = (_) => _wrongCode;
    await tester.pump(_again);
    await tester.pump(const Duration(milliseconds: 1));
    expect(app.steps.waiting, hasLength(1));
    server.active = const [];
    app.container.invalidate(activeDeliveriesProvider);
    await tester.pump(const Duration(milliseconds: 1));
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.refused['o1']?.text, 'Incorrect code'); // still there to read
    expect(store.text, isNot(contains('4821')));
    app.close();
  });

  testWidgets('an "on the way" that the server does not take never holds up the delivery', (tester) async {
    for (final no in [
      ApiException(409, 'invalid_transition', 'It is on the way'),
      ApiException(500, 'internal', 'Oops'),
    ]) {
      final server = _Server()..refuse = (call) => call.startsWith('on the way') ? no : null;
      final app = _App(server, MemoryStepStore());
      final taps = [StepKind.inTransit, StepKind.deliver];
      final ok = await app.service.take(
        tripId: 'T',
        taps: [for (final kind in taps) (kind: kind, orderId: 'o1', orderCode: 'O1', code: '4821')],
      );
      expect(ok, isTrue);
      expect(server.calls, ['on the way o1', 'deliver o1 4821']);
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
    expect(await app.tap(StepKind.deliver, ['o1', 'o2'], code: '4821'), isTrue);
    expect(app.steps.delivered('o1'), isFalse);
    expect(app.steps.delivered('o2'), isTrue);
    final waiting = app.steps.waiting.single;
    expect((waiting.orderId, waiting.saved), ('o1', true));
    expect(app.steps.line(waiting), 'Saved. We try again in a moment. The server is busy.');
    server.refuse = null;
    await tester.pump(_again);
    await tester.pump();
    expect(server.calls, ['deliver o1 4821', 'deliver o2 4821', 'deliver o1 4821']);
    expect(app.steps.waiting, isEmpty);
    expect(app.steps.hint, isNull);
    app.close();
  });

  testWidgets("a delivery that is another rider's now: everything of it goes, the text stays until it is read", (
    tester,
  ) async {
    final server = _Server()..offline = true;
    final store = MemoryStepStore();
    final before = _App(server, store);
    await before.tap(StepKind.pickup, ['o1']);
    await before.tap(StepKind.deliver, ['o1'], code: '4821');
    server
      ..calls.clear()
      ..offline = false
      ..refuse = (_) => _notYours;
    await tester.pump(_again);
    expect(server.calls, ['pickup o1']);
    expect(before.steps.waiting, isEmpty);
    expect(store.text, isNot(contains('4821')));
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

  testWidgets('what is older than two days, or can not be read, is dropped from the phone', (tester) async {
    final server = _Server();
    final now = DateTime.now().toUtc();
    Map<String, Object?> step(String id, Duration age) => {
      'kind': 'deliver',
      'order_id': id,
      'order_code': id,
      'trip_id': id,
      'at': now.subtract(age).toIso8601String(),
      'code': '4821',
    };
    final old = [step('old', const Duration(days: 3))];
    final store = MemoryStepStore(
      jsonEncode({
        'demo-rider-1': {
          'steps': [...old, step('new', const Duration(hours: 2))],
          'refused': <Object>[],
        },
        'demo-rider-2': {'steps': old, 'refused': <Object>[]},
      }),
    );
    final app = _App(server, store);
    await tester.pump();
    await tester.pump();
    expect(server.calls, ['deliver new 4821']);
    expect(store.text, isNull);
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
