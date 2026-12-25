import 'dart:async';
import 'dart:convert';

import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'providers.dart';
import 'step_store.dart';

/// What a rider taps on the way to a finished delivery, in the order the server takes it.
enum StepKind { pickup, inTransit, deliver }

/// What a screen passes on when the rider taps. [code] is what the shop or the customer read out to them.
typedef Tap = ({StepKind kind, String orderId, String orderCode, String? code});

/// A tap that the server has not answered yet.
class RiderStep {
  const RiderStep({
    required this.kind,
    required this.orderId,
    required this.orderCode,
    required this.tripId,
    required this.at,
    this.code,
    this.saved = false,
  });

  final StepKind kind;
  final String orderId;

  /// The order's short code: it names the order also when the list of deliveries can't be had.
  final String orderCode;

  /// The orders of a trip go to one customer, who has one code for all of them. Without a trip: the order itself.
  final String tripId;

  /// When it was tapped, by the phone's clock.
  final DateTime at;
  final String? code;

  /// It could not be sent at once and waits for the next try.
  final bool saved;

  RiderStep get kept => saved
      ? this
      : RiderStep(kind: kind, orderId: orderId, orderCode: orderCode, tripId: tripId, at: at, code: code, saved: true);

  Map<String, dynamic> toJson() => {
    'kind': kind.name,
    'order_id': orderId,
    'order_code': orderCode,
    'trip_id': tripId,
    'at': at.toUtc().toIso8601String(),
    'code': ?code,
  };

  factory RiderStep.fromJson(Map<String, dynamic> json) => RiderStep(
    kind: StepKind.values.byName(json['kind'] as String),
    orderId: json['order_id'] as String,
    orderCode: json['order_code'] as String,
    tripId: json['trip_id'] as String,
    at: DateTime.parse(json['at'] as String),
    code: json['code'] as String?,
    saved: true,
  );
}

/// Something the server said no to. Its words stay until the rider has read them, or taps again.
class Refusal {
  const Refusal({
    required this.orderId,
    required this.orderCode,
    required this.tripId,
    required this.text,
    required this.at,
    this.reason = '',
    this.kind,
    this.read = false,
  });

  final String orderId;
  final String orderCode;
  final String tripId;
  final String text;
  final DateTime at;

  /// The server's code for it (`ApiException.code`).
  final String reason;

  /// The step it was about; null for anything else the rider did with the order.
  final StepKind? kind;

  /// The rider pressed "OK", but something behind it still waits ([RiderSteps.read]).
  final bool read;

  /// The shop has pressed Ready since.
  bool isOver({required bool ready}) => ready && reason == 'not_ready';

  Refusal get asRead => Refusal(
    orderId: orderId,
    orderCode: orderCode,
    tripId: tripId,
    text: text,
    at: at,
    reason: reason,
    kind: kind,
    read: true,
  );

  Map<String, dynamic> toJson() => {
    'order_id': orderId,
    'order_code': orderCode,
    'trip_id': tripId,
    'text': text,
    'at': at.toUtc().toIso8601String(),
    'reason': reason,
    'kind': ?kind?.name,
    'read': read,
  };

  factory Refusal.fromJson(Map<String, dynamic> json) => Refusal(
    orderId: json['order_id'] as String,
    orderCode: json['order_code'] as String,
    tripId: json['trip_id'] as String,
    text: json['text'] as String,
    at: DateTime.parse(json['at'] as String),
    reason: json['reason'] as String,
    kind: json['kind'] == null ? null : StepKind.values.byName(json['kind'] as String),
    read: json['read'] == true,
  );
}

/// What the screens show of it.
class SavedSteps {
  const SavedSteps({this.waiting = const [], this.refused = const {}, this.confirmed = const {}, this.hint});

  /// What the server has not answered yet. The steps of one order are in the order they happened.
  final List<RiderStep> waiting;

  /// What the server said no to, by order.
  final Map<String, Refusal> refused;

  /// How far each order is, by what the server answered since the app was opened. The lists of the screens are a few
  /// seconds behind that.
  final Map<String, StepKind> confirmed;

  /// Why the server could be reached but did not take a step just now, in its own words.
  final String? hint;

  RiderStep? step(String orderId, StepKind kind) =>
      waiting.where((s) => s.orderId == orderId && s.kind == kind).firstOrNull;

  /// The server said that the order is at least this far. It never goes back from there.
  bool reached(String orderId, StepKind kind) => (confirmed[orderId]?.index ?? -1) >= kind.index;

  /// The rider has it and goes on, whether the server has heard of it or not.
  bool collected(String orderId) =>
      reached(orderId, StepKind.pickup) || (step(orderId, StepKind.pickup)?.saved ?? false);

  bool delivered(String orderId) => reached(orderId, StepKind.deliver);

  /// Something the rider did on this trip could not be sent yet.
  bool waitsFor(String tripId) => waiting.any((s) => s.saved && s.tripId == tripId);

  Iterable<Refusal> get unread => refused.values.where((no) => !no.read);

  /// Whether the server has said something new since [before]: then the lists have changed too.
  bool answersSince(SavedSteps? before) =>
      !identical(confirmed, before?.confirmed) || refused.length > (before?.refused.length ?? 0);

  /// A step that can't go out before the shop's code has been given again.
  bool _stuck(RiderStep step) =>
      refused[step.orderId]?.kind == StepKind.pickup && this.step(step.orderId, StepKind.pickup) == null;

  /// What the rider reads in place of the button they tapped.
  String line(RiderStep step) {
    if (refused[step.orderId]?.kind == StepKind.pickup) {
      return step.kind == StepKind.pickup
          ? 'Saved. We keep trying until the shop has pressed Ready.'
          : 'Saved. We send it after the pickup.';
    }
    return hint == null ? 'Saved. We send it when you have a connection.' : 'Saved. We try again in a moment. $hint';
  }
}

/// Every "collected", "on the way" and "delivered" of the rider goes through here (docs/adr/0040-reliable-orders.md).
///
/// A tap is written to the phone first and then sent. When the server can't be reached it stays, with the time it was
/// tapped, and is sent when the connection is back or the app is opened again: the steps of an order always in their
/// order, and those of one order never behind the trouble of another. The server takes a step twice without harm, so
/// one whose answer was lost is simply sent again. Nothing counts as done before the server has said so.
class RiderSteps extends Notifier<SavedSteps> {
  RiderSteps({this.now = DateTime.now, this.tryAgainAfter = const Duration(seconds: 5)});
  final DateTime Function() now;
  final Duration tryAgainAfter;

  /// Our team has called about a delivery long before this, and no customer's code stays on a phone for good.
  static const keptFor = Duration(days: 2);

  late GudMealApi _api;
  late StepStore _store;
  String? _uid;
  Future<void> _opened = Future.value();
  Future<void>? _round;
  Timer? _next;
  bool _offline = false; // the server could not be reached at the last try

  /// What other riders who used this phone still have to send: it waits until they sign in here again.
  Map<String, dynamic> _others = const {};

  @override
  SavedSteps build() {
    _api = ref.watch(apiProvider);
    _store = ref.watch(stepStoreProvider);
    _uid = ref.watch(signedInUidProvider);
    _others = const {};
    _round = null;
    _offline = false;
    final app = AppLifecycleListener(onResume: () => unawaited(send()));
    ref.onDispose(() {
      app.dispose();
      _next?.cancel();
    });
    // Called off, or finished by our team: what waits for its pickup has nowhere to go any more.
    ref.listen(activeDeliveriesProvider, weak: true, (_, next) {
      if (next case AsyncData(:final value, isLoading: false)) _tidy({for (final order in value) order.id});
    });
    _opened = _open();
    return const SavedSteps();
  }

  /// The rider tapped: the server hears of it now, or as soon as it can. False when it said no (see
  /// [SavedSteps.refused]), or when this rider has signed out. A step that waits already, or that the server has taken, is
  /// not taken twice.
  Future<bool> take({required String tripId, required List<Tap> taps}) async {
    final ref = this.ref; // no longer mounted once another rider signs in, or nobody
    final at = now();
    await _opened;
    if (!ref.mounted) return false;
    final mine = [
      for (final tap in taps)
        if (state.step(tap.orderId, tap.kind) == null && !state.reached(tap.orderId, tap.kind))
          RiderStep(
            kind: tap.kind,
            orderId: tap.orderId,
            orderCode: tap.orderCode,
            tripId: tripId,
            at: at,
            code: tap.code,
            // Out of reach a moment ago: the rider goes on at once instead of waiting for one more time-out.
            saved: _offline,
          ),
    ];
    final waiting = [...state.waiting];
    for (final step in mine) {
      // Before what waits behind it: a pickup that is tapped again, with the customer's code already here.
      final later = waiting.indexWhere((s) => s.orderId == step.orderId && s.kind.index > step.kind.index);
      waiting.insert(later < 0 ? waiting.length : later, step);
    }
    _show(waiting: waiting, refused: {...state.refused}..removeWhere((id, _) => mine.any((m) => m.orderId == id)));
    await _write();
    if (_offline) {
      unawaited(send());
    } else {
      // More than once when an earlier round was just ending as the rider tapped.
      while (ref.mounted && state.waiting.any(mine.contains)) {
        await send();
      }
    }
    return ref.mounted && !mine.any((m) => state.refused.containsKey(m.orderId));
  }

  /// Sends what waits, one after the other. A second call joins the first.
  Future<void> send() {
    final ref = this.ref;
    return _round ??= _send(ref).whenComplete(() {
      if (ref.mounted) _round = null;
    });
  }

  /// The delivery is somebody else's now, said the server when the rider did something with it: it leaves the list, and
  /// this stays readable.
  void lost(Order order, ApiException e) {
    if (!ref.mounted) return; // signed out while the answer was on its way
    final refusal = Refusal(
      orderId: order.id,
      orderCode: order.shortCode,
      tripId: order.tripId ?? order.id,
      text: e.message,
      at: now(),
      reason: e.code,
    );
    _show(
      waiting: [
        for (final s in state.waiting)
          if (s.orderId != order.id) s,
      ],
      refused: {...state.refused, order.id: refusal},
    );
    unawaited(_write());
    _loadAgain();
  }

  /// The rider has read what the server said about this order.
  void read(String orderId) {
    final refusal = state.refused[orderId];
    if (refusal == null) return;
    final refused = {...state.refused}..remove(orderId);
    // What waits behind it still needs the rider.
    if (state.waiting.any((s) => s.orderId == orderId)) refused[orderId] = refusal.asRead;
    _show(refused: refused);
    unawaited(_write());
  }

  Future<void> _send(Ref ref) async {
    await _opened;
    if (!ref.mounted) return;
    _next?.cancel();
    final later = <String>{}; // orders whose turn is in the next round
    var news = false, paid = false;
    String? trouble;
    while (_uid != null) {
      final step = _following(later);
      if (step == null) break;
      try {
        final order = await switch (step.kind) {
          StepKind.pickup => _api.pickup(step.orderId, code: step.code, at: step.at),
          StepKind.inTransit => _api.inTransit(step.orderId),
          StepKind.deliver => _api.deliver(step.orderId, step.code!, at: step.at),
        };
        if (!ref.mounted) return;
        _offline = false;
        _confirmed(step, order);
        news = true;
        paid |= state.delivered(step.orderId);
      } catch (error) {
        if (!ref.mounted) return;
        final e = error is ApiException ? error : null;
        _offline = e?.status == 0;
        if (_offline) break;
        final no = e != null && e.isFinalAnswer;
        final gone = no && (e.isNotYourDelivery || e.status == 404);
        if (step.kind == StepKind.inTransit && !gone && (no || state.step(step.orderId, StepKind.deliver) != null)) {
          _show(waiting: _without((s) => identical(s, step))); // the server takes a delivery without it
        } else {
          if (no) {
            news |= _refused(step, e, gone: gone);
          } else {
            trouble = e?.message;
          }
          later.add(step.orderId); // whatever is left of this order
        }
      }
      await _write();
      if (!ref.mounted) return;
    }
    if (_offline) trouble = null;
    if (state.hint != trouble || state.waiting.any((s) => !s.saved)) {
      state = SavedSteps(
        waiting: [for (final s in state.waiting) s.kept],
        refused: state.refused,
        confirmed: state.confirmed,
        hint: trouble,
      );
    }
    if (_uid != null && _following(const {}) != null) _next = Timer(tryAgainAfter, () => unawaited(send()));
    if (news) _loadAgain();
    if (paid) ref.invalidate(earningsProvider);
  }

  /// The next step to send: of each order only its first, and nothing behind a pickup the server said no to.
  RiderStep? _following(Set<String> later) => state.waiting
      .where((s) => !later.contains(s.orderId))
      .where((s) => s.kind == StepKind.pickup || state.refused[s.orderId]?.kind != StepKind.pickup)
      .firstOrNull;

  void _confirmed(RiderStep step, Order order) {
    final reached = switch (order.status) {
      'picked_up' => StepKind.pickup,
      'in_transit' => StepKind.inTransit,
      'delivered' || 'completed' => StepKind.deliver,
      _ => null,
    };
    _show(
      waiting: _without((s) => identical(s, step)),
      refused: {...state.refused}..remove(step.orderId),
      confirmed: {...state.confirmed, step.orderId: ?reached},
    );
  }

  /// False when it is the same "no" as before.
  bool _refused(RiderStep step, ApiException e, {required bool gone}) {
    final before = state.refused[step.orderId];
    if (before != null && before.kind == step.kind && before.text == e.message) return false;
    _show(
      waiting: switch (step.kind) {
        _ when gone => _without((s) => s.orderId == step.orderId),
        // The rider went on with the order, and the shop only has to press Ready: this is tried again.
        StepKind.pickup when e.isNotReady && step.saved => state.waiting,
        // The shop's code has to be given again. What the customer said stays until then.
        StepKind.pickup when e.isWrongCode => _without((s) => identical(s, step)),
        // The same code for the rest of the trip is as wrong, and each try would count.
        StepKind.deliver when e.isWrongCode || e.status == 403 => _without(
          (s) => s.kind == StepKind.deliver && s.tripId == step.tripId && s.code == step.code,
        ),
        _ => _without((s) => s.orderId == step.orderId),
      },
      refused: {
        ...state.refused,
        step.orderId: Refusal(
          orderId: step.orderId,
          orderCode: step.orderCode,
          tripId: step.tripId,
          text: e.message,
          at: now(),
          reason: e.code,
          kind: step.kind,
        ),
      },
    );
    return true;
  }

  List<RiderStep> _without(bool Function(RiderStep) gone) => [
    for (final s in state.waiting)
      if (!gone(s)) s,
  ];

  void _tidy(Set<String> active) {
    final gone = {
      for (final s in state.waiting)
        if (state._stuck(s) && !active.contains(s.orderId)) s.orderId,
    };
    if (gone.isEmpty) return;
    _show(
      waiting: _without((s) => gone.contains(s.orderId)),
      refused: {...state.refused}..removeWhere((id, no) => gone.contains(id) && no.read),
    );
    unawaited(_write());
  }

  void _show({List<RiderStep>? waiting, Map<String, Refusal>? refused, Map<String, StepKind>? confirmed}) =>
      state = SavedSteps(
        waiting: waiting ?? state.waiting,
        refused: refused ?? state.refused,
        confirmed: confirmed ?? state.confirmed,
        hint: state.hint,
      );

  void _loadAgain() => ref
    ..invalidate(activeDeliveriesProvider)
    ..invalidate(riderTripsProvider);

  /// What was kept when the app was closed. What is too old goes, also what another rider left here.
  Future<void> _open() async {
    final ref = this.ref, uid = _uid;
    final text = await _store.read();
    if (text == null || !ref.mounted) return;
    bool young(Object? entry) => now().difference(DateTime.parse((entry as Map)['at'] as String)) < keptFor;
    try {
      final all = <String, dynamic>{};
      (jsonDecode(text) as Map<String, dynamic>).forEach((owner, kept) {
        final lists = {
          for (final name in const ['steps', 'refused']) name: ((kept as Map)[name] as List).where(young).toList(),
        };
        if (lists.values.any((list) => list.isNotEmpty)) all[owner] = lists;
      });
      final mine = all.remove(uid) as Map<String, List<dynamic>>?;
      if (mine != null) {
        final refused = mine['refused']!.map((no) => Refusal.fromJson(no as Map<String, dynamic>));
        state = SavedSteps(
          waiting: [for (final step in mine['steps']!) RiderStep.fromJson(step as Map<String, dynamic>)],
          refused: {for (final no in refused) no.orderId: no},
        );
      }
      _others = all;
    } catch (_) {
      // Not something this version of the app wrote: there is nothing in it to send.
    }
    await _write();
    unawaited(send());
  }

  Future<void> _write() {
    final all = {
      ..._others,
      if (_uid != null && (state.waiting.isNotEmpty || state.refused.isNotEmpty))
        _uid!: {'steps': state.waiting, 'refused': state.refused.values.toList()},
    };
    return _store.write(all.isEmpty ? null : jsonEncode(all));
  }
}

/// The phone's storage for [RiderSteps]; `main()` gives the real one ([phoneStepStore]). Tests that are about something
/// else keep nothing.
final stepStoreProvider = Provider<StepStore>((ref) => MemoryStepStore());

final savedStepsProvider = NotifierProvider<RiderSteps, SavedSteps>(RiderSteps.new);
