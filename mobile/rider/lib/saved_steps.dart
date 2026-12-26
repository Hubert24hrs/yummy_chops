import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'providers.dart';
import 'step_store.dart';

/// What a rider taps on the way to a finished delivery, in the order it happens.
enum StepKind {
  atShop,
  pickup,
  inTransit,
  atDoor,
  deliver;

  /// "I'm at the shop" and "I'm outside" are only news. Nothing waits for them, and they get old.
  bool get isArrival => this == atShop || this == atDoor;
}

/// What a screen passes on when the rider taps.
typedef Tap = ({StepKind kind, String orderId, String orderCode});

/// Where a rider says they are: at this order's shop, or at the one [door] of its trip.
typedef Place = (StepKind, String);

Place placeOf(Order order, {required bool door}) =>
    door ? (StepKind.atDoor, order.tripId ?? order.id) : (StepKind.atShop, order.id);

/// A tap that the server has not answered yet.
class RiderStep {
  const RiderStep({
    required this.kind,
    required this.orderId,
    required this.orderCode,
    required this.tripId,
    required this.at,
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

  /// It could not be sent at once and waits for the next try.
  final bool saved;

  RiderStep get kept => saved
      ? this
      : RiderStep(kind: kind, orderId: orderId, orderCode: orderCode, tripId: tripId, at: at, saved: true);

  /// For "I'm at the shop" and "I'm outside" ([placeOf]).
  Place get place => (kind, kind == StepKind.atDoor ? tripId : orderId);

  Map<String, dynamic> toJson() => {
    'kind': kind.name,
    'order_id': orderId,
    'order_code': orderCode,
    'trip_id': tripId,
    'at': at.toUtc().toIso8601String(),
  };

  factory RiderStep.fromJson(Map<String, dynamic> json) => RiderStep(
    kind: StepKind.values.byName(json['kind'] as String),
    orderId: json['order_id'] as String,
    orderCode: json['order_code'] as String,
    tripId: json['trip_id'] as String,
    at: DateTime.parse(json['at'] as String),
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

  /// The rider pressed "OK", or gives the code once more, but something behind it still waits ([RiderSteps.read]).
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
  const SavedSteps({
    this.waiting = const [],
    this.refused = const {},
    this.confirmed = const {},
    this.told = const {},
    this.unsure = const {},
    this.hint,
  });

  /// What the server has not answered yet. The steps of one order are in the order they happened.
  final List<RiderStep> waiting;

  /// What the server said no to, by order.
  final Map<String, Refusal> refused;

  /// How far each order is, by what the server answered since the app was opened. The lists of the screens are a few
  /// seconds behind that.
  final Map<String, StepKind> confirmed;

  /// Where the shop or the customer knows the rider is, since the app was opened.
  final Set<Place> told;

  /// Orders whose customer gave a code that the server has not answered: it may have been right all the same.
  final Set<String> unsure;

  /// Why the server could be reached but did not take a step just now, in its own words.
  final String? hint;

  RiderStep? step(String orderId, StepKind kind) =>
      waiting.where((s) => s.orderId == orderId && s.kind == kind).firstOrNull;

  /// "I'm at the shop" or "I'm outside" that could not be sent yet.
  RiderStep? arrival(Place place) => waiting.where((s) => s.place == place).firstOrNull;

  /// The server said that the order is at least this far. It never goes back from there.
  bool reached(String orderId, StepKind kind) => (confirmed[orderId]?.index ?? -1) >= kind.index;

  /// The rider has it and goes on, whether the server has heard of it or not.
  bool collected(String orderId) =>
      reached(orderId, StepKind.pickup) || (step(orderId, StepKind.pickup)?.saved ?? false);

  bool delivered(String orderId) => reached(orderId, StepKind.deliver);

  /// The server said no to the pickup because the shop has a code for it. Also once the rider has read that.
  bool needsShopCode(String orderId) =>
      refused[orderId]?.kind == StepKind.pickup && refused[orderId]?.reason == 'incorrect_code';

  /// Something the rider did on this trip could not be sent yet.
  bool waitsFor(String tripId) => waiting.any((s) => s.saved && !s.kind.isArrival && s.tripId == tripId);

  Iterable<Refusal> get unread => refused.values.where((no) => !no.read);

  /// Whether the server has said something new since [before]: then the lists have changed too.
  bool answersSince(SavedSteps? before) =>
      !identical(confirmed, before?.confirmed) ||
      !identical(told, before?.told) ||
      refused.length > (before?.refused.length ?? 0);

  /// A step that can't go out before the shop's code has been given.
  bool _stuck(RiderStep step) =>
      refused[step.orderId]?.kind == StepKind.pickup && this.step(step.orderId, StepKind.pickup) == null;

  /// What the rider reads in place of the button they tapped.
  String line(RiderStep step) {
    if (step.kind != StepKind.atShop && refused[step.orderId]?.kind == StepKind.pickup) {
      return step.kind == StepKind.pickup
          ? 'Not confirmed yet. We keep trying until the shop has pressed Ready.'
          : 'Not sent yet. We send it after the pickup.';
    }
    return hint == null
        ? 'Not sent yet. We send it when you have a connection.'
        : 'Not sent yet. We try again in a moment. $hint';
  }
}

/// Everything a rider taps on a delivery goes through here (docs/adr/0040-reliable-orders.md).
///
/// A tap is written to the phone first and then sent. When the server can't be reached it stays, with the time it was
/// tapped, and is sent when the connection is back or the app is opened again: the steps of an order always in their
/// order, and those of one order never behind the trouble of another. The server takes a step twice without harm, so
/// one whose answer was lost is simply sent again. Nothing counts as done before the server has said so.
///
/// A code is never kept, on the phone or in here: what needs one goes to the server at once or not at all ([giveCode]).
class RiderSteps extends Notifier<SavedSteps> {
  RiderSteps({this.now = DateTime.now, this.tryAgainAfter = const Duration(seconds: 5)});
  final DateTime Function() now;
  final Duration tryAgainAfter;

  /// Our team has called about a delivery long before this.
  static const keptFor = Duration(days: 2);

  /// "I'm outside" from longer ago may not be true any more, and the customer would come down for nothing. The server
  /// has no time for it: whatever it gets counts from then.
  static const arrivalFor = Duration(minutes: 10);

  late GudMealApi _api;
  late StepStore _store;
  String? _uid;
  Future<void> _opened = Future.value();
  Future<void>? _round;
  Future<void> _codes = Future.value();
  Timer? _next;
  bool _offline = false; // the server could not be reached at the last try

  /// When the rider first gave a code that has not been checked yet: the pickup or the delivery counts from then.
  final _given = <(StepKind, String), DateTime>{};
  bool _lookingBack = false;

  /// What other riders who used this phone still have to send: it waits until they sign in here again.
  Map<String, dynamic> _others = const {};

  @override
  SavedSteps build() {
    _api = ref.watch(apiProvider);
    _store = ref.watch(stepStoreProvider);
    _uid = ref.watch(signedInUidProvider);
    _others = const {};
    _round = null;
    _codes = Future.value();
    _offline = false;
    _given.clear();
    _lookingBack = false;
    final app = AppLifecycleListener(onResume: () => unawaited(send()));
    ref.onDispose(() {
      app.dispose();
      _next?.cancel();
    });
    // Called off, or finished by our team: what waits for its pickup has nowhere to go any more.
    ref.listen(activeDeliveriesProvider, weak: true, (_, next) {
      if (next case AsyncData(:final value, isLoading: false)) {
        // Stopped meanwhile: now the hub's scan ends it, not a code.
        _given.removeWhere((given, _) => value.any((o) => o.id == given.$2 && o.hubHandover));
        final active = {for (final order in value) order.id};
        _tidy(active);
        unawaited(gone(state.unsure.difference(active)));
      }
    });
    _opened = _open();
    return const SavedSteps();
  }

  /// The rider tapped: the server hears of it now, or as soon as it can. False when it said no (see
  /// [SavedSteps.refused]), or when this rider has signed out. A step that waits already, or that the server has taken, is
  /// not taken twice. [outOfReach]: the screen has just asked the server something, and got no answer.
  Future<bool> take({required String tripId, required List<Tap> taps, bool outOfReach = false}) async {
    final ref = this.ref; // no longer mounted once another rider signs in, or nobody
    final at = now();
    await _opened;
    if (!ref.mounted) return false;
    _offline |= outOfReach;
    final mine = [
      for (final tap in taps)
        if (state.step(tap.orderId, tap.kind) == null && !state.reached(tap.orderId, tap.kind))
          RiderStep(
            kind: tap.kind,
            orderId: tap.orderId,
            orderCode: tap.orderCode,
            tripId: tripId,
            at: at,
            // Out of reach a moment ago: the rider goes on at once instead of waiting for one more time-out.
            saved: _offline,
          ),
    ];
    final waiting = [
      // Somebody who has collected it was at the shop: that needs no message any more.
      for (final s in state.waiting)
        if (s.kind != StepKind.atShop || !mine.any((m) => m.orderId == s.orderId)) s,
    ];
    for (final step in mine) {
      // Before what waits behind it: a pickup that is tapped again after the rider went on.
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

  /// Whether the rider can go on from the shop with this order. No longer once they have signed out.
  bool hasCollected(String orderId) => ref.mounted && state.collected(orderId);

  /// Whether this order is delivered. No longer known once the rider has signed out.
  bool hasDelivered(String orderId) => ref.mounted && state.delivered(orderId);

  /// "I'm at the shop", or "I'm outside" ([door]). Kept only when it can't be sent now; what the server says against it is
  /// thrown, for the button.
  Future<void> arrived(Order order, {required bool door}) async {
    final ref = this.ref;
    final step = RiderStep(
      kind: door ? StepKind.atDoor : StepKind.atShop,
      orderId: order.id,
      orderCode: order.shortCode,
      tripId: order.tripId ?? order.id,
      at: now(),
      saved: true,
    );
    await _opened;
    if (!ref.mounted || state.arrival(step.place) != null) return;
    if (!_offline && !state.waitsFor(step.tripId)) {
      try {
        final answer = await _tell(step);
        if (ref.mounted) _confirmed(step, answer);
        return;
      } on ApiException catch (e) {
        if (!ref.mounted) return;
        if (e.isFinalAnswer) rethrow;
        _offline = e.status == 0;
      }
    }
    _show(waiting: [...state.waiting, step]);
    await _write();
    if (ref.mounted) unawaited(send());
  }

  /// What needs a code: the shop's for a pickup, the customer's for a delivery (one for all orders of a trip). It is
  /// checked now or not at all. What waits for this trip goes first. Null when the server has answered (see
  /// [SavedSteps.refused] for what it said no to), else why the code could not be checked: the rider has to try again.
  Future<String?> giveCode(String code, {required String tripId, required List<Tap> taps}) {
    final ref = this.ref;
    final turn = _codes.then((_) => _giveCode(ref, code, tripId, taps)); // two quick presses: one after the other
    _codes = turn.then((_) {}, onError: (_) {});
    return turn;
  }

  static const noConnection =
      "No connection, so we can't check the code now. It stays here: press the button again when you have a connection.";

  Future<String?> _giveCode(Ref ref, String code, String tripId, List<Tap> taps) async {
    if (!ref.mounted) return null; // signed out
    final pressed = now();
    await _opened;
    if (!ref.mounted) return null;
    final delivers = taps.any((tap) => tap.kind == StepKind.deliver);
    _show(
      // With the customer's code in hand they need not hear that the rider is outside.
      waiting: _without((s) => s.kind.isArrival && s.tripId == tripId && (delivers || s.kind == StepKind.atShop)),
      refused: {
        for (final MapEntry(key: id, value: no) in state.refused.entries)
          if (!taps.any((tap) => tap.orderId == id && (no.kind == null || no.kind == tap.kind)))
            id: no
          // Not forgotten yet: it holds back what the rider did after this pickup.
          else if (no.kind == StepKind.pickup)
            id: no.asRead,
      },
    );
    await _write();
    bool goesFirst(RiderStep s) => s.tripId == tripId && !state._stuck(s);
    if (ref.mounted && state.waiting.any(goesFirst)) {
      await send();
      if (ref.mounted && _offline && state.waiting.any(goesFirst)) return noConnection;
    }
    String? problem;
    var delivered = false;
    for (final tap in taps) {
      if (!ref.mounted) return null;
      if (state.reached(tap.orderId, tap.kind)) continue;
      if (tap.kind == StepKind.deliver && _pickupWaits(tap.orderId)) {
        final why = state.refused[tap.orderId]?.text ?? state.hint ?? '';
        problem = 'Your pickup is not confirmed yet, so the code has to wait. $why'.trim();
        break;
      }
      final step = RiderStep(
        kind: tap.kind,
        orderId: tap.orderId,
        orderCode: tap.orderCode,
        tripId: tripId,
        at: _given.putIfAbsent((tap.kind, tap.orderId), () => pressed),
      );
      _show(); // unsure from now on
      try {
        final order = await (tap.kind == StepKind.deliver
            ? _api.deliver(tap.orderId, code, at: step.at)
            : _api.pickup(tap.orderId, code: code, at: step.at));
        if (!ref.mounted) return null;
        _offline = false;
        _given.remove((tap.kind, tap.orderId));
        _confirmed(step, order);
        delivered |= state.delivered(tap.orderId);
      } on ApiException catch (e) {
        if (!ref.mounted) return null;
        _offline = e.status == 0;
        if (!e.isFinalAnswer && e.code != 'conflict') {
          problem = _offline ? noConnection : e.message;
          break;
        }
        _given.remove((tap.kind, tap.orderId));
        _refused(step, e, gone: _isGone(e));
        // For the rest of the trip the same code is as wrong, and each try would count.
        if (e.isWrongCode || e.status == 403) break;
      }
    }
    await _write();
    if (!ref.mounted) return null;
    _loadAgain();
    if (delivered) ref.invalidate(earningsProvider);
    if (taps.any((tap) => state.reached(tap.orderId, tap.kind))) unawaited(send()); // what waited for this pickup
    final left = [
      for (final tap in taps)
        if (!state.reached(tap.orderId, tap.kind)) '#${tap.orderCode}',
    ];
    if (problem == null || !delivered) return problem;
    return '${left.join(' and ')} ${left.length == 1 ? 'is' : 'are'} not delivered yet. $problem';
  }

  /// These orders are not in the rider's list any more. One of which nobody knows whether the code was right
  /// ([SavedSteps.unsure]) was delivered after all: the earlier jobs say so. Without an answer it is asked again with the
  /// next list.
  Future<void> gone(Iterable<String> orderIds) async {
    final ref = this.ref;
    final asked = state.unsure.intersection(orderIds.toSet());
    if (asked.isEmpty || _lookingBack) return;
    _lookingBack = true;
    try {
      final past = await _api.pastDeliveries();
      if (!ref.mounted) return;
      final delivered = {
        for (final order in past)
          if (asked.contains(order.id) && const {'delivered', 'completed'}.contains(order.status)) order.id,
      };
      _given.removeWhere((given, _) => asked.contains(given.$2));
      _show(
        waiting: _without((s) => delivered.contains(s.orderId)),
        refused: {...state.refused}..removeWhere((id, _) => delivered.contains(id)),
        confirmed: delivered.isEmpty ? null : {...state.confirmed, for (final id in delivered) id: StepKind.deliver},
      );
      await _write();
      if (ref.mounted && delivered.isNotEmpty) ref.invalidate(earningsProvider);
    } on ApiException catch (_) {
      // Asked again with the next list.
    } finally {
      if (ref.mounted) _lookingBack = false;
    }
  }

  bool _pickupWaits(String orderId) =>
      state.step(orderId, StepKind.pickup) != null || state.refused[orderId]?.kind == StepKind.pickup;

  static bool _isGone(ApiException e) => e.isNotYourDelivery || e.status == 404;

  Future<Order> _tell(RiderStep step) => switch (step.kind) {
    StepKind.atShop => _api.arrived(step.orderId, 'shop'),
    StepKind.pickup => _api.pickup(step.orderId, at: step.at),
    StepKind.inTransit => _api.inTransit(step.orderId),
    StepKind.atDoor => _api.arrived(step.orderId, 'door'),
    StepKind.deliver => throw UnsupportedError('A delivery needs the code of the customer'),
  };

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
    bool old(RiderStep s) => s.kind.isArrival && now().difference(s.at) > arrivalFor;
    if (state.waiting.any(old)) _show(waiting: _without(old));
    final later = <String>{}; // orders whose turn is in the next round
    var news = false, paid = false;
    String? trouble;
    while (_uid != null) {
      final step = _following(later);
      if (step == null) break;
      try {
        final order = await _tell(step);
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
        final gone = no && _isGone(e);
        if (step.kind != StepKind.pickup && no && !gone) {
          _show(waiting: _without((s) => identical(s, step))); // only news: the server takes a delivery without it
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
        told: state.told,
        unsure: state.unsure,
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
      .where((s) => s.kind.index <= StepKind.pickup.index || state.refused[s.orderId]?.kind != StepKind.pickup)
      .firstOrNull;

  void _confirmed(RiderStep step, Order order) {
    final reached = switch (order.status) {
      'picked_up' => StepKind.pickup,
      'in_transit' => StepKind.inTransit,
      'delivered' || 'completed' => StepKind.deliver,
      _ => null,
    };
    final upTo = max(step.kind.index, reached?.index ?? 0);
    _show(
      waiting: _without((s) => s.orderId == step.orderId && s.kind.index <= upTo),
      refused: step.kind.isArrival ? null : ({...state.refused}..remove(step.orderId)),
      confirmed: reached == null || state.reached(step.orderId, reached)
          ? null
          : {...state.confirmed, step.orderId: reached},
      told: step.kind.isArrival ? {...state.told, step.place} : null,
    );
  }

  /// False when a tap that is sent again and again hears the same "no" as before.
  bool _refused(RiderStep step, ApiException e, {required bool gone}) {
    final before = state.refused[step.orderId];
    if (step.saved && before != null && before.kind == step.kind && before.text == e.message) return false;
    _show(
      waiting: switch (step.kind) {
        _ when gone => _without((s) => s.orderId == step.orderId),
        // The rider went on with the order, and the shop only has to press Ready: this is tried again.
        StepKind.pickup when e.isNotReady && step.saved => state.waiting,
        // The shop's code is needed. What the rider did after the pickup stays until then.
        _ when e.isWrongCode => _without((s) => identical(s, step)),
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
        if ((s.kind.isArrival || state._stuck(s)) && !active.contains(s.orderId)) s.orderId,
    };
    if (gone.isEmpty) return;
    _show(
      waiting: _without((s) => gone.contains(s.orderId) && (s.kind.isArrival || state._stuck(s))),
      refused: {...state.refused}..removeWhere((id, no) => gone.contains(id) && no.read),
    );
    unawaited(_write());
  }

  void _show({
    List<RiderStep>? waiting,
    Map<String, Refusal>? refused,
    Map<String, StepKind>? confirmed,
    Set<Place>? told,
  }) => state = SavedSteps(
    waiting: waiting ?? state.waiting,
    refused: refused ?? state.refused,
    confirmed: confirmed ?? state.confirmed,
    told: told ?? state.told,
    unsure: {
      for (final (kind, orderId) in _given.keys)
        if (kind == StepKind.deliver) orderId,
    },
    hint: state.hint,
  );

  void _loadAgain() => ref
    ..invalidate(activeDeliveriesProvider)
    ..invalidate(riderTripsProvider);

  /// What was kept when the app was closed. What is too old goes, and every code that an earlier version of the app kept:
  /// also what another rider left here.
  Future<void> _open() async {
    final ref = this.ref, uid = _uid;
    final text = await _store.read();
    if (text == null || !ref.mounted) return;
    bool stays(Object? entry) =>
        now().difference(DateTime.parse((entry as Map)['at'] as String)) < keptFor &&
        entry['code'] == null;
    try {
      final all = <String, dynamic>{};
      (jsonDecode(text) as Map<String, dynamic>).forEach((owner, kept) {
        final lists = {
          for (final name in const ['steps', 'refused']) name: ((kept as Map)[name] as List).where(stays).toList(),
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
