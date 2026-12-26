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

/// Null when it has left the rider's list.
final _deliveryProvider = FutureProvider.family<Order?, String>(retry: failAtOnce, (ref, id) async {
  final list = await ref.watch(apiProvider).activeDeliveries();
  return list.where((o) => o.id == id).firstOrNull;
});

class DeliveryScreen extends ConsumerStatefulWidget {
  const DeliveryScreen({super.key, required this.orderId});
  final String orderId;

  @override
  ConsumerState<DeliveryScreen> createState() => _DeliveryScreenState();
}

class _DeliveryScreenState extends ConsumerState<DeliveryScreen> with OneAtATime, TapsOfAJob, LeavesForDashboard {
  final _code = TextEditingController();
  final _shopCode = TextEditingController();
  Timer? _refresh;

  /// What is in the order, as the rider first saw it here.
  List<String>? _first;

  /// It goes to a hub, which ends the job itself.
  bool _toHub = false;

  @override
  void initState() {
    super.initState();
    // Keep the job current while the rider waits (the kitchen marks the food ready, the order is cancelled...).
    _refresh = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!busy) askAgain(ref, _deliveryProvider(widget.orderId));
      leaveWhenDelivered([widget.orderId]);
    });
    ref.listenManual(_deliveryProvider(widget.orderId), (_, next) {
      if (next case AsyncData(value: null, isLoading: false)) {
        unawaited(ref.read(savedStepsProvider.notifier).gone([widget.orderId]));
      }
    });
    ref.listenManual(savedStepsProvider, (before, after) {
      if (after.answersSince(before)) ref.invalidate(_deliveryProvider(widget.orderId));
      leaveWhenDelivered([widget.orderId]);
    });
  }

  @override
  void dispose() {
    _refresh?.cancel();
    _code.dispose();
    _shopCode.dispose();
    super.dispose();
  }

  static Tap _tap(Order o, StepKind kind) => (kind: kind, orderId: o.id, orderCode: o.shortCode);

  Future<void> _pickedUp(Order o, String? code, {required Object? stale}) => tapped((app) async {
    final problem = await confirmPickup(
      app,
      tripId: o.tripId ?? o.id,
      tap: _tap(o, StepKind.pickup),
      code: code,
      shown: whatToCollect(o),
      stale: stale,
      look: () async {
        final now = await app.refresh(_deliveryProvider(o.id).future);
        if (now == null) return (items: null, canCollect: null);
        return now.status == 'rider_assigned' ? (items: whatToCollect(now), canCollect: now.canCollect) : null;
      },
    );
    if (mounted && codeIsUsedUp(ref.read(savedStepsProvider), [o.id])) _shopCode.clear();
    return problem;
  });

  Future<void> _setsOff(Order o) => tapped((app) async {
    final steps = app.read(savedStepsProvider.notifier);
    await steps.take(tripId: o.tripId ?? o.id, taps: [_tap(o, StepKind.inTransit)]);
    return null;
  });

  Future<void> _delivered(Order o, String code) => tapped((app) async {
    final steps = app.read(savedStepsProvider.notifier);
    final problem = await steps.giveCode(code, tripId: o.tripId ?? o.id, taps: [_tap(o, StepKind.deliver)]);
    if (mounted && codeIsUsedUp(ref.read(savedStepsProvider), [o.id])) _code.clear();
    return problem;
  });

  /// Without an answer of its own: what the dashboard heard last.
  Order? _lastHeard() => ref.read(activeDeliveriesProvider.exists)
      ? ref.read(activeDeliveriesProvider).value?.where((o) => o.id == widget.orderId).firstOrNull
      : null;

  @override
  Widget build(BuildContext context) {
    final delivery = ref.watch(_deliveryProvider(widget.orderId));
    final steps = ref.watch(savedStepsProvider);
    final o = delivery.hasValue ? delivery.value : _lastHeard();
    return Scaffold(
      appBar: AppBar(title: const Text('Delivery'), actions: const [EmergencyButton()]),
      body: o != null
          ? _job(o, steps, delivery.error)
          : delivery.hasValue
              ? steps.unsure.contains(widget.orderId)
                    ? const CheckingDelivery()
                    : NoLongerActive(
                        _toHub
                            ? 'This job is closed. Do you still have the package? Then bring it to the hub.'
                            : 'This delivery is no longer active',
                        about: (no) => no.orderId == widget.orderId,
                      )
              : Center(
                  child: delivery.hasError
                      ? LoadError(delivery.error!, onRetry: () => ref.refresh(_deliveryProvider(widget.orderId).future))
                      : const CircularProgressIndicator(),
                ),
    );
  }

  /// [stale]: why this could not be loaded again just now.
  Widget _job(Order o, SavedSteps steps, Object? stale) {
    final parcel = o.vertical == 'parcel' ? o.parcel : null;
    final ready = o.ready ?? o.readyAt != null;
    final collected = o.status == 'picked_up' || o.status == 'in_transit' || steps.collected(o.id);
    final onTheWay = o.status == 'in_transit' ||
        steps.reached(o.id, StepKind.inTransit) ||
        (steps.step(o.id, StepKind.inTransit)?.saved ?? false);
    final saved = steps.waiting.where((s) => s.orderId == o.id && s.saved && !s.kind.isArrival).lastOrNull;
    final busy = this.busy || steps.waiting.any((s) => !s.saved);
    final refused = steps.unread.where((no) => no.orderId == o.id && !no.isOver(ready: o.canCollect ?? ready));
    final contents = whatToCollect(o);
    _first ??= contents;
    final booked = o.scheduledFor;
    final whenToCollect = parcel == null
        ? readyText(ready: ready, readyBy: o.readyBy, vertical: o.vertical, choosing: o.customerIsChoosing)
        : booked != null && booked.isAfter(DateTime.now())
        ? 'Collect it at ${formatLagosWhen(booked)}' // the time its sender chose, as the offer said it
        : null;
    _toHub = collected && (o.hubHandover || o.calledBack);
    // The two that take a code have a key: a line above them that comes or goes with the connection must not close the
    // keyboard.
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (stale != null) StaleNote(stale),
        if (o.calledBackText case final text? when text.isNotEmpty) CalledBackCard(text),
        Text(
          '#${o.shortCode} · ${statusLabel(o.status)}',
          style: Theme.of(context).textTheme.titleLarge,
        ),
        if (parcel != null)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Chip(
              avatar: const Icon(Icons.inventory_2_rounded, size: 18),
              label: Text(
                o.legKind == null
                    ? 'Package · ${parcel.size} · ${parcel.category}'
                    : 'Interstate · ${o.hubHandover ? 'to the hub' : 'from the hub'} · ${parcel.size}',
              ),
            ),
          ),
        const SizedBox(height: 8),
        // Of a delivery that was stopped only the way to the hub is left.
        if (!o.calledBack)
          Card(
            child: ListTile(
              leading: Icon(
                parcel == null
                    ? Icons.storefront_rounded
                    : Icons.trip_origin_rounded,
              ),
              title: Text(
                parcel == null
                    ? o.restaurantName
                    : 'Pickup: ${parcel.pickup.name}',
              ),
              subtitle: Text(
                [
                  o.restaurantAddress ?? '',
                  if (parcel?.pickup.instructions != null)
                    parcel!.pickup.instructions!,
                ].join(' · '),
              ),
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (parcel != null && parcel.pickup.phone.isNotEmpty)
                    _CallButton(
                      phone: parcel.pickup.phone,
                      who: parcel.pickup.name,
                    ),
                  if (o.restaurantLocation != null)
                    IconButton(
                      tooltip: 'Navigate',
                      icon: const Icon(Icons.navigation_rounded),
                      onPressed: () => _navigateTo(o.restaurantLocation!),
                    ),
                ],
              ),
            ),
          ),
        if (o.deliveryAddress != null && parcel == null) _CustomerCard(order: o),
        if (o.deliveryAddress != null && parcel != null)
          Card(
            child: ListTile(
              leading: const Icon(Icons.home_rounded),
              title: Text('Drop-off: ${parcel.dropoff.name}'),
              subtitle: Text(
                [
                  o.deliveryAddress!.line1,
                  o.deliveryAddress!.building,
                  o.deliveryAddress!.estate,
                  o.deliveryAddress!.area,
                  if ((o.deliveryAddress!.gate ?? '').isNotEmpty) 'Gate: ${o.deliveryAddress!.gate}',
                  o.deliveryAddress!.instructions,
                ].whereType<String>().where((part) => part.isNotEmpty).join(' · '),
              ),
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (parcel.dropoff.phone.isNotEmpty)
                    _CallButton(
                      phone: parcel.dropoff.phone,
                      who: parcel.dropoff.name,
                    ),
                  IconButton(
                    tooltip: 'Navigate',
                    icon: const Icon(Icons.navigation_rounded),
                    onPressed: () => _navigateTo(o.deliveryAddress!.location),
                  ),
                ],
              ),
            ),
          ),
        const SizedBox(height: 8),
        if (parcel == null)
          Text('Items: ${contents.join(', ')}')
        else if (parcel.description.isNotEmpty)
          Text('Contents: ${parcel.description}'),
        if (!collected && !listEquals(contents, _first)) const OrderChanged(),
        Text(
          'You earn ${formatNaira(o.riderPayKobo)}',
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
        if (!collected && whenToCollect != null)
          Padding(padding: const EdgeInsets.only(top: 8), child: Text(whenToCollect)),
        const SizedBox(height: 20),
        if (saved != null) SavedLine(steps.line(saved)),
        if (o.status == 'rider_assigned' && !collected) ...[
          if (o.ready != null && o.legKind == null) ...[
            ArrivedButton(order: o, door: false, there: o.arrivedAtShopAt != null, onTold: _changed),
            const SizedBox(height: 8),
          ],
          PickupButton(
            key: const ValueKey('pickup'),
            label: parcel == null ? 'Confirm pickup' : 'Package collected',
            code: _shopCode,
            needsCode: o.pickupCodeRequired || steps.needsShopCode(o.id),
            waits: o.ready == false &&
                o.canCollect != true &&
                !o.customerIsChoosing &&
                stale == null &&
                refused.isEmpty,
            // Without a connection nobody knows what the shop has done since: the rider goes on.
            enabled: !busy && (o.canCollect != false || stale != null),
            onPickedUp: (code) => _pickedUp(o, code, stale: stale),
          ),
        ],
        if (collected && !onTheWay)
          FilledButton(
            onPressed: busy ? null : () => _setsOff(o),
            child: Text(
              parcel == null
                  ? 'Start trip to customer'
                  : 'Start trip to ${o.hubHandover ? 'the hub' : 'recipient'}',
            ),
          ),
        if (_toHub)
          const Card(
            key: ValueKey('hub-handover'),
            margin: EdgeInsets.only(top: 16),
            child: ListTile(
              leading: Icon(Icons.warehouse_rounded),
              title: Text('Hand the package to the hub staff', style: TextStyle(fontWeight: FontWeight.w800)),
              subtitle: Text('They scan it in the hub console; this job then closes and you are paid.'),
            ),
          ),
        if (collected && !_toHub) ...[
          if (o.ready != null && o.legKind == null) ...[
            const SizedBox(height: 8),
            ArrivedButton(order: o, door: true, there: o.arrivedAtDoorAt != null, onTold: _changed),
          ],
          DeliveryCodeForm(
            key: const ValueKey('delivery-code'),
            controller: _code,
            codeLabel: parcel == null ? "Customer's delivery code" : "Recipient's delivery code",
            busy: busy,
            onSubmit: (code) => _delivered(o, code),
          ),
        ],
        if (problem case final text?) ProblemNote(text),
        for (final no in refused) ProblemNote(no.text),
        if (collected && !_toHub) HandoverPhoto(orders: [o]),
        const SizedBox(height: 8),
        if (o.ready != null) ReportButton(order: o, collected: collected),
        if (o.canHandBack && !collected) HandBackButton(order: o, onGone: leave),
      ],
    );
  }

  void _changed() => ref.invalidate(_deliveryProvider(widget.orderId));

  /// Turn by turn, in the Google Maps app (no API key involved).
  Future<void> _navigateTo(GeoPoint point) => openLink(context, ref, navigationUri(point));
}

/// A WhatsApp chat with this number, written as +234…, 234… or a local 0… number.
Uri whatsAppUri(String phone) {
  var digits = phone.replaceAll(RegExp(r'\D'), '');
  if (digits.startsWith('0')) digits = '234${digits.substring(1)}';
  return Uri.parse('https://wa.me/$digits');
}

/// Who the order is for and how to reach them, shown once the rider has accepted the job. The API sends the
/// customer's number only while the delivery is in progress.
class _CustomerCard extends ConsumerWidget {
  const _CustomerCard({required this.order});
  final Order order;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final address = order.deliveryAddress!;
    final phone = (address.contactPhone ?? '').trim();
    final name = order.customerName ?? 'Customer';
    final where = [address.label, address.line1, address.area, address.city]
        .whereType<String>()
        .map((part) => part.trim())
        .where((part) => part.isNotEmpty)
        .toSet()
        .join(', ');
    final note = (address.instructions ?? '').trim();
    return Card(
      key: const ValueKey('customer-card'),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 8, 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.person_rounded),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    name,
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            JobLine(icon: Icons.home_rounded, text: where),
            ...doorLines(estate: address.estate, building: address.building, gate: address.gate),
            if (note.isNotEmpty) JobLine(icon: Icons.sticky_note_2_rounded, text: 'Note: $note'),
            if (phone.isNotEmpty) JobLine(icon: Icons.phone_rounded, text: phone),
            Row(
              mainAxisAlignment: MainAxisAlignment.end,
              children: [
                if (phone.isNotEmpty) ...[
                  _CallButton(phone: phone, who: name),
                  IconButton(
                    tooltip: 'WhatsApp $name',
                    icon: const Icon(Icons.chat_rounded),
                    onPressed: () => openLink(context, ref, whatsAppUri(phone)),
                  ),
                ],
                IconButton(
                  tooltip: 'Navigate',
                  icon: const Icon(Icons.navigation_rounded),
                  onPressed: () => openLink(context, ref, navigationUri(address.location)),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// The number to dial: its digits and one leading +, nothing else. A customer types this number, so codes that make
/// a phone do something (they use * and #) must never reach the rider's dialer.
Uri dialUri(String phone) {
  final digits = phone.replaceAll(RegExp(r'\D'), '');
  return Uri(scheme: 'tel', path: phone.trim().startsWith('+') ? '+$digits' : digits);
}

/// Riders call customers, senders and recipients of packages (numbers come from the order or the booking).
class _CallButton extends ConsumerWidget {
  const _CallButton({required this.phone, required this.who});
  final String phone;
  final String who;

  @override
  Widget build(BuildContext context, WidgetRef ref) => IconButton(
    tooltip: 'Call $who',
    icon: const Icon(Icons.call_rounded),
    onPressed: () => openLink(context, ref, dialUri(phone)),
  );
}
