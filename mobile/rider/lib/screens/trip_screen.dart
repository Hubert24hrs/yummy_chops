import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../handover_photo.dart';
import '../job_widgets.dart';
import '../pages.dart' show openLink;
import '../providers.dart';
import '../safety.dart';
import '../saved_steps.dart';
import 'delivery_screen.dart';

/// Which trip a screen shows: by its id (from the dashboard) or by one of its orders (after accepting an offer, or
/// an old `/deliveries/{order_id}` link).
typedef TripKey = ({String? tripId, String? orderId});

/// What the trip screen needs: the planned trip and the rider's active orders (address details, status).
class TripView {
  const TripView(this.trip, this.orders, [this.trips = const []]);
  final RiderTrip? trip;
  final Map<String, Order> orders;

  /// Every active trip of the rider (to find this one again when the order it was opened by leaves it).
  final List<RiderTrip> trips;
}

/// Packages and interstate legs keep their own screen (sender, recipient, hub handover).
bool isParcelJob(Order o) =>
    o.vertical == 'parcel' || o.vertical == 'waybill' || o.parcel != null || o.waybill != null || o.legKind != null;

bool _isPackage(RiderTrip trip, Map<String, Order> orders) =>
    trip.orderIds.any((id) => orders[id] != null && isParcelJob(orders[id]!));

RiderTrip? findTrip(List<RiderTrip> trips, TripKey key) {
  for (final t in trips) {
    if (key.tripId != null && t.tripId == key.tripId) return t;
    if (key.orderId != null && (t.tripId == key.orderId || t.orderIds.contains(key.orderId))) return t;
  }
  return null;
}

final tripViewProvider = FutureProvider.family<TripView, TripKey>(retry: failAtOnce, (ref, key) async {
  final api = ref.watch(apiProvider);
  // Both at once, and both awaited: a failing trips call must not leave the deliveries call's error unhandled.
  final results = await Future.wait<Object>([tripsOrNone(api), api.activeDeliveries()]);
  final trips = results[0] as List<RiderTrip>;
  final orders = {for (final o in results[1] as List<Order>) o.id: o};
  return TripView(findTrip(trips, key), orders, trips);
});

/// What kind of place a pickup is, from the order's vertical.
String placeKind(String? vertical) => switch (vertical) {
      'food' => 'Restaurant',
      'pharmacy' => 'Pharmacy',
      'grocery' || 'store' => 'Store',
      'market' => 'Market',
      'beauty' => 'Beauty',
      _ => 'Shop',
    };

/// The server's whole-route link, or null when it is missing, empty or not a web link.
Uri? routeUri(String? url) {
  final uri = Uri.tryParse((url ?? '').trim());
  if (uri == null || !(uri.isScheme('https') || uri.isScheme('http')) || uri.host.isEmpty) return null;
  return uri;
}

/// Whether the rider still has to go there. Not to a shop where they have collected, also when the plan does not know it
/// yet.
bool isOpen(TripStop stop, SavedSteps steps) => !stop.done && !(stop.isPickup && steps.collected(stop.orderId ?? ''));

/// Where the rider goes now.
TripStop? nextStopOf(RiderTrip trip, SavedSteps steps) {
  final planned = trip.stops.elementAtOrNull(trip.nextStop);
  return planned != null && isOpen(planned, steps) ? planned : trip.stops.where((s) => isOpen(s, steps)).firstOrNull;
}

/// Collected, and the customer does not know yet that it is on the way.
bool _setsOff(SavedSteps steps, String orderId, String? status) =>
    status != 'in_transit' &&
    (status == 'picked_up' || steps.collected(orderId)) &&
    !steps.reached(orderId, StepKind.inTransit);

String _legText(double? km, int? minutes) => [
      if (km != null) '${km.toStringAsFixed(1)} km',
      if (minutes != null) '$minutes min',
    ].join(' · ');

/// The rider's trip: every shop to collect from in the planned (fastest) order, then the customer. A trip of one
/// order is a normal delivery. Package and interstate jobs open the delivery screen instead.
class TripScreen extends ConsumerStatefulWidget {
  const TripScreen({super.key, this.tripId, this.orderId}) : assert(tripId != null || orderId != null);
  final String? tripId;
  final String? orderId;

  @override
  ConsumerState<TripScreen> createState() => _TripScreenState();
}

class _TripScreenState extends ConsumerState<TripScreen> with OneAtATime, TapsOfAJob, LeavesForDashboard {
  final _code = TextEditingController();
  final _shopCodes = <String, TextEditingController>{}; // what each shop reads out, by order
  Timer? _refresh;

  /// The stop that [problem] is about: a shop by its order, or the customer's [_door].
  String? _at;
  static const _door = '';

  /// What is in each order, as the rider first saw it here.
  final _first = <String, List<String>>{};

  /// The orders whose customer was told that they are on the way: once for each.
  final _left = <String>{};

  /// The trip this screen shows, once found: it stays on screen when the order it was opened by leaves the trip
  /// (cancelled, or delivered while another order failed).
  String? _tripId;

  /// What it had to deliver when the server last listed it.
  List<String> _orderIds = const [];

  TripKey get _key => (tripId: widget.tripId, orderId: widget.orderId);

  @override
  void initState() {
    super.initState();
    // Keep the trip current while the rider rides (a shop marks an order ready, another order joins the trip...).
    _refresh = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!busy) askAgain(ref, tripViewProvider(_key));
      leaveWhenDelivered(_orderIds);
    });
    ref.listenManual(tripViewProvider(_key), (_, next) {
      if (next case AsyncData(:final value, isLoading: false)) _heard(value);
    });
    ref.listenManual(savedStepsProvider, (before, after) {
      if (after.answersSince(before)) ref.invalidate(tripViewProvider(_key));
      leaveWhenDelivered(_orderIds);
    });
  }

  @override
  void dispose() {
    _refresh?.cancel();
    _code.dispose();
    for (final code in _shopCodes.values) {
      code.dispose();
    }
    super.dispose();
  }

  /// Without an answer of its own: what the dashboard heard last. A rider can open their job without a connection.
  TripView? _lastHeard({required bool failed}) {
    if (!ref.read(riderTripsProvider.exists) || !ref.read(activeDeliveriesProvider.exists)) return null;
    final trips = ref.read(riderTripsProvider).value ?? const <RiderTrip>[];
    final orders = {for (final o in ref.read(activeDeliveriesProvider).value ?? const <Order>[]) o.id: o};
    final trip = findTrip(trips, _key);
    final order = orders[widget.orderId];
    // A package has no trip. Any other order may be in one that the dashboard has not heard of yet.
    if (trip == null && (order == null || !(failed || isParcelJob(order)))) return null;
    return TripView(trip, orders, trips);
  }

  /// The trip this screen shows, also when the order it was opened by has left it (cancelled...).
  RiderTrip? _tripOf(TripView view) =>
      view.trip ?? (_tripId == null ? null : findTrip(view.trips, (tripId: _tripId, orderId: null)));

  void _heard(TripView view) {
    unawaited(ref.read(savedStepsProvider.notifier).gone(_orderIds.where((id) => !view.orders.containsKey(id))));
    final trip = _tripOf(view);
    if (trip == null || _isPackage(trip, view.orders)) return;
    unawaited(_setOff(ProviderScope.containerOf(context, listen: false), trip, view.orders));
  }

  /// Once the last shop is done the rider is on the way to the customer. The plan can be the first to know that it is: when
  /// the answer to a pickup was lost.
  Future<void> _setOff(ProviderContainer app, RiderTrip trip, Map<String, Order> orders) async {
    final steps = app.read(savedStepsProvider);
    final pickups = trip.stops.where((s) => s.isPickup && s.orderId != null);
    if (pickups.any((s) => isOpen(s, steps))) return;
    final taps = <Tap>[
      for (final s in pickups)
        if (_setsOff(steps, s.orderId!, orders[s.orderId]?.status ?? s.status) && _left.add(s.orderId!))
          (kind: StepKind.inTransit, orderId: s.orderId!, orderCode: s.shortCode ?? ''),
    ];
    if (taps.isNotEmpty) await app.read(savedStepsProvider.notifier).take(tripId: trip.tripId, taps: taps);
  }

  /// At a shop: this order is collected.
  Future<void> _pickedUp(
    RiderTrip trip,
    TripStop stop,
    Map<String, Order> orders,
    String? code, {
    required Object? stale,
  }) {
    final id = stop.orderId!, key = _key;
    return tapped((app) async {
      _at = id;
      final service = app.read(savedStepsProvider.notifier);
      final problem = await confirmPickup(
        app,
        tripId: trip.tripId,
        tap: (kind: StepKind.pickup, orderId: id, orderCode: stop.shortCode ?? ''),
        code: code,
        shown: whatToCollect(orders[id], stop),
        stale: stale,
        look: () async {
          final view = await app.refresh(tripViewProvider(key).future);
          final plan = findTrip(view.trips, (tripId: trip.tripId, orderId: null));
          final now = plan?.stops.where((s) => s.isPickup && s.orderId == id).firstOrNull;
          final order = view.orders[id];
          if (now == null && order == null) return (items: null, canCollect: null);
          if (now?.done ?? order!.status != 'rider_assigned') return null;
          return (items: whatToCollect(order, now), canCollect: now?.canCollect ?? order?.canCollect);
        },
      );
      if (mounted && codeIsUsedUp(ref.read(savedStepsProvider), [id])) _shopCodes[id]?.clear();
      if (service.hasCollected(id)) await _setOff(app, trip, orders);
      return problem;
    });
  }

  /// At the customer: one code delivers every order of the trip.
  Future<void> _delivered(RiderTrip trip, TripStop dropoff, Map<String, Order> orders, String code) => tapped((app) async {
        _at = _door;
        final steps = app.read(savedStepsProvider);
        final ids = dropoff.orderIds.isNotEmpty ? dropoff.orderIds : trip.orderIds;
        final taps = <Tap>[];
        for (final id in ids) {
          final stop = trip.stops.where((s) => s.isPickup && s.orderId == id).firstOrNull;
          // Delivered on an earlier try (the trip may not have refreshed yet).
          if (steps.delivered(id) ||
              const {'delivered', 'completed', 'cancelled'}.contains(orders[id]?.status ?? stop?.status)) {
            continue;
          }
          taps.add((kind: StepKind.deliver, orderId: id, orderCode: orders[id]?.shortCode ?? stop?.shortCode ?? ''));
        }
        final problem = await app.read(savedStepsProvider.notifier).giveCode(code, tripId: trip.tripId, taps: taps);
        if (mounted && codeIsUsedUp(ref.read(savedStepsProvider), ids)) _code.clear();
        return problem;
      });

  /// An order, or everything that was not collected yet, went back: to the dashboard when nothing of the trip is left.
  Future<void> _gaveBack() async {
    if (!mounted) return;
    try {
      final view = await ref.refresh(tripViewProvider(_key).future);
      if (mounted && findTrip(view.trips, (tripId: _tripId, orderId: null)) == null) leave();
    } on ApiException {
      // It is asked again in a moment.
    }
  }

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(tripViewProvider(_key));
    final steps = ref.watch(savedStepsProvider);
    final view = async.value ?? _lastHeard(failed: async.hasError);
    if (view == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Trip'), actions: const [EmergencyButton()]),
        body: Center(
          child: async.hasError
              ? LoadError(async.error!, onRetry: () => ref.refresh(tripViewProvider(_key).future))
              : const CircularProgressIndicator(),
        ),
      );
    }
    final trip = _tripOf(view);
    if (trip == null || _isPackage(trip, view.orders)) {
      final orderId = widget.orderId ?? trip?.orderIds.firstOrNull;
      if (orderId != null && (_tripId == null || view.orders.containsKey(orderId))) {
        _orderIds = const []; // that screen leaves by itself
        return DeliveryScreen(orderId: orderId);
      }
      return Scaffold(
        appBar: AppBar(title: const Text('Trip'), actions: const [EmergencyButton()]),
        body: _orderIds.any(steps.unsure.contains)
            ? const CheckingDelivery()
            : NoLongerActive(
                _orderIds.length == 1 ? 'This delivery is no longer active' : 'This trip is no longer active',
                about: (no) => no.tripId == (_tripId ?? widget.tripId),
              ),
      );
    }
    _tripId = trip.tripId;
    _orderIds = trip.orderIds;
    final next = nextStopOf(trip, steps);
    final stale = async.error;
    for (final stop in trip.stops) {
      if (stop.isPickup) _first.putIfAbsent(stop.orderId ?? '', () => whatToCollect(view.orders[stop.orderId], stop));
    }
    return Scaffold(
      appBar: AppBar(
        title: Text(trip.orderIds.length > 1 ? 'Trip · ${trip.orderIds.length} orders' : 'Delivery'),
        actions: const [EmergencyButton()],
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        children: [
          if (stale != null) StaleNote(stale),
          for (final no in steps.unread)
            if (no.tripId == trip.tripId && !trip.orderIds.contains(no.orderId)) RefusalCard(no),
          _TripHeader(trip: trip, steps: steps, next: next, onNavigate: (uri) => openLink(context, ref, uri)),
          const SizedBox(height: 12),
          for (final (i, stop) in trip.stops.indexed)
            _StopCard(
              key: ValueKey('stop-$i'),
              index: i,
              last: i == trip.stops.length - 1,
              isNext: stop == next,
              trip: trip,
              stop: stop,
              orders: view.orders,
              steps: steps,
              stale: stale != null,
              busy: busy || steps.waiting.any((s) => !s.saved),
              problem: _at == (stop.isPickup ? stop.orderId : _door) ? problem : null,
              changed: stop.isPickup &&
                  !listEquals(_first[stop.orderId ?? ''], whatToCollect(view.orders[stop.orderId], stop)),
              code: stop.isPickup ? _shopCodes.putIfAbsent(stop.orderId ?? '', TextEditingController.new) : _code,
              open: (uri) => openLink(context, ref, uri),
              onPickedUp: (code) => _pickedUp(trip, stop, view.orders, code, stale: stale),
              onDelivered: (code) => _delivered(trip, stop, view.orders, code),
              onChanged: () => ref.invalidate(tripViewProvider(_key)),
              onGaveBack: _gaveBack,
            ),
        ],
      ),
    );
  }
}

/// What is left of the trip and the one button that opens the whole route in Google Maps.
class _TripHeader extends StatelessWidget {
  const _TripHeader({required this.trip, required this.steps, required this.next, required this.onNavigate});
  final RiderTrip trip;
  final SavedSteps steps;
  final TripStop? next;
  final Future<void> Function(Uri) onNavigate;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final left = _legText(trip.totalKm, trip.totalMinutes);
    // What is left, like the distance above it.
    final pickups = trip.stops.where((s) => s.isPickup && isOpen(s, steps)).length;
    // The whole route when the server gives a usable link, else straight to the next stop. Also when that route still
    // leads past a shop the rider has been to.
    final whole = trip.stops.any((s) => !s.done && !isOpen(s, steps)) ? null : routeUri(trip.navigationUrl);
    final Uri? route = whole ?? (next?.location != null ? navigationUri(next!.location!) : null);
    return Card(
      color: theme.colorScheme.secondaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(left.isEmpty ? 'Your trip' : '$left left',
              key: const ValueKey('trip-remaining'),
              style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800)),
          Text([
            if (pickups == 0) 'Everything is collected: now to the customer'
            else '$pickups ${pickups == 1 ? 'pickup' : 'pickups'}, then the customer',
            if (trip.routeSource == 'google') 'fastest route by Google Maps',
          ].join(' · ')),
          const SizedBox(height: 4),
          if (trip.payoutKobo case final pay?)
            Text('You earn ${formatNaira(pay)}', style: const TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 12),
          FilledButton.icon(
            key: const ValueKey('start-navigation'),
            onPressed: route == null ? null : () => onNavigate(route),
            icon: const Icon(Icons.navigation_rounded),
            label: const Text('Start navigation'),
          ),
        ]),
      ),
    );
  }
}

/// One step of the trip: a shop (what to collect, its phone, picked up) or the customer (one code for all orders).
class _StopCard extends StatelessWidget {
  const _StopCard({
    super.key,
    required this.index,
    required this.last,
    required this.isNext,
    required this.trip,
    required this.stop,
    required this.orders,
    required this.steps,
    required this.stale,
    required this.busy,
    required this.problem,
    required this.changed,
    required this.code,
    required this.open,
    required this.onPickedUp,
    required this.onDelivered,
    required this.onChanged,
    required this.onGaveBack,
  });
  final int index;
  final bool last;
  final bool isNext;
  final RiderTrip trip;
  final TripStop stop;
  final Map<String, Order> orders;
  final SavedSteps steps;

  /// What is shown could not be loaded again: the shop may have pressed Ready since.
  final bool stale;
  final bool busy;

  /// What the rider has to do after their last tap here.
  final String? problem;

  /// What is to be collected here is not what the rider first saw.
  final bool changed;
  final TextEditingController code;
  final Future<void> Function(Uri) open;
  final ValueChanged<String?> onPickedUp;
  final ValueChanged<String> onDelivered;
  final VoidCallback onChanged;
  final VoidCallback onGaveBack;

  /// The server knows that it is collected, also when this list does not say so yet.
  bool get _done => stop.done || (stop.isPickup && steps.reached(stop.orderId ?? '', StepKind.pickup));

  /// Why the last tap here did not work.
  Iterable<Refusal> _refused(Iterable<String> orderIds, Set<StepKind> kinds) =>
      steps.unread.where((no) => orderIds.contains(no.orderId) && kinds.contains(no.kind));

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final done = _done;
    final body = stop.isPickup ? _pickup(context) : _dropoff(context);
    return IntrinsicHeight(
      child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        // The timeline: a numbered dot (ticked once done) and the line to the next stop.
        SizedBox(
          width: 36,
          child: Column(children: [
            const SizedBox(height: 14),
            CircleAvatar(
              radius: 14,
              backgroundColor: done ? scheme.outlineVariant : (isNext ? scheme.primary : scheme.surfaceContainerHighest),
              foregroundColor: done ? scheme.onSurfaceVariant : (isNext ? scheme.onPrimary : scheme.onSurface),
              child: done
                  ? const Icon(Icons.check_rounded, size: 18)
                  : Text('${index + 1}', style: const TextStyle(fontWeight: FontWeight.w800)),
            ),
            if (!last) Expanded(child: Container(width: 2, color: scheme.outlineVariant)),
          ]),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Opacity(
            opacity: done ? 0.55 : 1,
            child: Card(
              shape: isNext
                  ? RoundedRectangleBorder(borderRadius: BorderRadius.circular(12), side: BorderSide(color: scheme.primary, width: 2))
                  : null,
              child: Padding(
                padding: const EdgeInsets.fromLTRB(14, 12, 8, 10),
                child: body,
              ),
            ),
          ),
        ),
      ]),
    );
  }

  Widget _title(BuildContext context, IconData icon, String text, String? tag) {
    final theme = Theme.of(context);
    return Row(children: [
      Icon(icon),
      const SizedBox(width: 10),
      Expanded(
        child: Text(text, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
      ),
      if (tag != null) Padding(padding: const EdgeInsets.only(right: 6), child: Text(tag, style: theme.textTheme.bodySmall)),
    ]);
  }

  Widget _contactButtons(String? phone, String who) {
    final number = (phone ?? '').trim();
    return Align(
      alignment: Alignment.centerRight,
      child: Wrap(alignment: WrapAlignment.end, crossAxisAlignment: WrapCrossAlignment.center, children: [
        if (number.isNotEmpty) ...[
          IconButton(tooltip: 'Call $who', icon: const Icon(Icons.call_rounded), onPressed: () => open(dialUri(number))),
          IconButton(tooltip: 'WhatsApp $who', icon: const Icon(Icons.chat_rounded), onPressed: () => open(whatsAppUri(number))),
        ],
        if (stop.location != null)
          TextButton.icon(
            onPressed: () => open(navigationUri(stop.location!)),
            icon: const Icon(Icons.navigation_rounded),
            label: const Text('Navigate'),
          ),
      ]),
    );
  }

  Widget _pickup(BuildContext context) {
    final theme = Theme.of(context);
    final order = orders[stop.orderId];
    final phone = stop.phone ?? order?.restaurantPhone;
    final vertical = stop.vertical ?? order?.vertical;
    final items = whatToCollect(order, stop);
    final leg = _legText(stop.legKm, stop.legMinutes);
    final id = stop.orderId ?? '';
    final done = _done;
    final saved = steps.collected(id) ? steps.step(id, StepKind.pickup) : null;
    final ready = stop.ready || order?.ready == true;
    final choosing = order?.customerIsChoosing ?? false;
    final canCollect = stop.canCollect ?? order?.canCollect;
    final refused = _refused([id], const {StepKind.pickup}).where((no) => !no.isOver(ready: canCollect ?? ready));
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _title(context, Icons.storefront_rounded, stop.name.isNotEmpty ? stop.name : (order?.restaurantName ?? 'Shop'),
          stop.shortCode != null ? '#${stop.shortCode}' : null),
      const SizedBox(height: 2),
      Text(['Pick up · ${placeKind(vertical)}', if (leg.isNotEmpty) leg].join(' · '), style: theme.textTheme.bodySmall),
      const SizedBox(height: 8),
      if ((stop.address ?? order?.restaurantAddress) != null)
        JobLine(icon: Icons.place_rounded, text: stop.address ?? order!.restaurantAddress!),
      if ((phone ?? '').trim().isNotEmpty) JobLine(icon: Icons.phone_rounded, text: phone!.trim()),
      if (items.isNotEmpty) JobLine(icon: Icons.shopping_bag_rounded, text: 'Collect: ${items.join(', ')}'),
      if (changed && !done && saved == null) const OrderChanged(),
      if (done)
        const JobLine(icon: Icons.check_circle_rounded, text: 'Picked up')
      else if (saved == null)
        JobLine(
          icon: ready ? Icons.inventory_rounded : Icons.hourglass_top_rounded,
          text: readyText(
            ready: ready,
            readyBy: stop.readyBy ?? order?.readyBy,
            vertical: vertical,
            choosing: choosing,
          ),
        ),
      _contactButtons(phone, stop.name),
      if (!done)
        Padding(
          padding: const EdgeInsets.only(right: 6),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (saved != null)
              SavedLine(steps.line(saved))
            else ...[
              if (order?.ready != null) ...[
                ArrivedButton(
                  order: order!, door: false, there: stop.arrived || order.arrivedAtShopAt != null, onTold: onChanged,
                ),
                const SizedBox(height: 8),
              ],
              PickupButton(
                label: 'Picked up',
                code: code,
                needsCode: (order?.pickupCodeRequired ?? false) || steps.needsShopCode(id),
                waits: order?.ready == false && !ready && canCollect != true && !choosing && !stale && refused.isEmpty,
                // Without a connection nobody knows what the shop has done since: the rider goes on. A server that does not
                // say what is ready takes a pickup at the next shop or any whose order is ready.
                enabled: !busy &&
                    stop.orderId != null &&
                    (canCollect == null ? order?.ready != null || ready || isNext : canCollect || stale),
                onPickedUp: onPickedUp,
              ),
            ],
            if (problem case final text?) ProblemNote(text),
            for (final no in refused) ProblemNote(no.text),
            if (order?.ready != null) ReportButton(order: order!, collected: false),
            if (order != null && order.canHandBack && !steps.waitsFor(trip.tripId))
              HandBackButton(
                order: order,
                together: trip.stops.where((s) => s.isPickup && isOpen(s, steps)).length,
                onGone: onGaveBack,
              ),
          ]),
        ),
    ]);
  }

  Widget _dropoff(BuildContext context) {
    final theme = Theme.of(context);
    final ids = stop.orderIds.isNotEmpty ? stop.orderIds : trip.orderIds;
    final known = ids.map((id) => orders[id]).whereType<Order>().toList();
    final first = known.firstOrNull;
    final address = first?.deliveryAddress;
    final name = stop.name.isNotEmpty ? stop.name : (first?.customerName ?? 'Customer');
    final where = stop.address ??
        [address?.label, address?.line1, address?.area, address?.city]
            .whereType<String>()
            .map((part) => part.trim())
            .where((part) => part.isNotEmpty)
            .toSet()
            .join(', ');
    final note = (stop.instructions ?? address?.instructions ?? '').trim();
    final phone = stop.phone ?? address?.contactPhone;
    final leg = _legText(stop.legKm, stop.legMinutes);
    final collected = !trip.stops.any((s) => s.isPickup && isOpen(s, steps));
    // Whom the server is told about here: an order that is not delivered yet.
    final open = known.where((o) => o.ready != null && !steps.delivered(o.id)).firstOrNull;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _title(context, Icons.person_rounded, name, null),
      const SizedBox(height: 2),
      Text(['Deliver · ${ids.length} ${ids.length == 1 ? 'order' : 'orders'}', if (leg.isNotEmpty) leg].join(' · '),
          style: theme.textTheme.bodySmall),
      const SizedBox(height: 8),
      if (where.isNotEmpty) JobLine(icon: Icons.home_rounded, text: where),
      ...doorLines(
        estate: stop.estate ?? address?.estate,
        building: stop.building ?? address?.building,
        gate: stop.gate ?? address?.gate,
      ),
      if (note.isNotEmpty) JobLine(icon: Icons.sticky_note_2_rounded, text: 'Note: $note'),
      if ((phone ?? '').trim().isNotEmpty) JobLine(icon: Icons.phone_rounded, text: phone!.trim()),
      _contactButtons(phone, name),
      if (!stop.done)
        Padding(
          padding: const EdgeInsets.only(right: 6),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (collected) ...[
              if (open != null)
                ArrivedButton(
                  order: open, door: true, there: stop.arrived || open.arrivedAtDoorAt != null, onTold: onChanged,
                ),
              DeliveryCodeForm(
                controller: code,
                busy: busy,
                label: 'Delivered',
                onSubmit: onDelivered,
              ),
            ] else
              Text(
                ids.length > 1
                    ? 'Collect from every shop first. The customer then gives you one code for all the orders.'
                    : 'Collect the order first. The customer then gives you the delivery code.',
                style: theme.textTheme.bodySmall,
              ),
            if (problem case final text?) ProblemNote(text),
            for (final no in _refused(ids, const {StepKind.deliver})) ProblemNote(no.text),
            if (collected && known.isNotEmpty) HandoverPhoto(orders: known),
            if (open != null && collected) ReportButton(order: open, collected: true),
          ]),
        ),
    ]);
  }
}
