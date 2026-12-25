import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../job_widgets.dart';
import '../providers.dart';
import '../safety.dart';
import '../saved_steps.dart';

/// Null when it has left the rider's list.
final _deliveryProvider = FutureProvider.family<Order?, String>(retry: failAtOnce, (ref, id) async {
  final list = await ref.watch(apiProvider).activeDeliveries();
  return list.where((o) => o.id == id).firstOrNull;
});

/// Opens turn-by-turn navigation in the Google Maps app (no API key involved).
Future<void> navigateTo(GeoPoint p) => launchUrl(navigationUri(p), mode: LaunchMode.externalApplication);

class DeliveryScreen extends ConsumerStatefulWidget {
  const DeliveryScreen({super.key, required this.orderId});
  final String orderId;

  @override
  ConsumerState<DeliveryScreen> createState() => _DeliveryScreenState();
}

class _DeliveryScreenState extends ConsumerState<DeliveryScreen> with LeavesForDashboard {
  final _code = TextEditingController();
  final _shopCode = TextEditingController();
  bool _busy = false;
  Timer? _refresh;

  @override
  void initState() {
    super.initState();
    // Keep the job current while the rider waits (the kitchen marks the food ready, the order is cancelled...).
    _refresh = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!_busy) askAgain(ref, _deliveryProvider(widget.orderId));
      leaveWhenDelivered([widget.orderId]);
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

  Future<void> _tapped(Order o, StepKind kind, [String? code]) async {
    if (_busy) return; // two quick presses: the second can come before the button is drawn as busy
    setState(() => _busy = true);
    try {
      await ref.read(savedStepsProvider.notifier).take(
        tripId: o.tripId ?? o.id,
        taps: [(kind: kind, orderId: o.id, orderCode: o.shortCode, code: code)],
      );
    } finally {
      if (mounted) { // else the rider left the screen while the request ran
        if (kind != StepKind.pickup) {
          _code.clear();
        } else if (ref.read(savedStepsProvider).refused[o.id]?.reason != 'not_ready') {
          _shopCode.clear(); // else the shop only has to press Ready, and the same code is sent again
        }
        setState(() => _busy = false);
      }
    }
  }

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
              ? NoLongerActive('This delivery is no longer active', about: (no) => no.orderId == widget.orderId)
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
    final saved = steps.waiting.where((s) => s.orderId == o.id && s.saved).lastOrNull;
    final unsent = steps.waitsFor(o.tripId ?? o.id);
    final busy = _busy || steps.waiting.any((s) => !s.saved);
    final refused = steps.unread.where((no) => no.orderId == o.id && !no.isOver(ready: ready));
    // The two that take a code have a key: a line above them that comes or goes with the connection must not close the
    // keyboard.
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (stale != null) StaleNote(stale),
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
                if (parcel != null)
                  _CallButton(
                    phone: parcel.pickup.phone,
                    who: parcel.pickup.name,
                  ),
                if (o.restaurantLocation != null)
                  IconButton(
                    tooltip: 'Navigate',
                    icon: const Icon(Icons.navigation_rounded),
                    onPressed: () => navigateTo(o.restaurantLocation!),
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
                  o.deliveryAddress!.area,
                  o.deliveryAddress!.instructions,
                ].whereType<String>().join(' · '),
              ),
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  _CallButton(
                    phone: parcel.dropoff.phone,
                    who: parcel.dropoff.name,
                  ),
                  IconButton(
                    tooltip: 'Navigate',
                    icon: const Icon(Icons.navigation_rounded),
                    onPressed: () =>
                        navigateTo(o.deliveryAddress!.location),
                  ),
                ],
              ),
            ),
          ),
        const SizedBox(height: 8),
        if (parcel == null)
          Text(
            'Items: ${o.items.isNotEmpty ? o.items.map((i) => '${i.quantity}× ${i.name}').join(', ') : o.lines.map((l) => '${l.quantity}× ${l.name}').join(', ')}',
          )
        else if (parcel.description.isNotEmpty)
          Text('Contents: ${parcel.description}'),
        Text(
          'You earn ${formatNaira(o.riderPayKobo)}',
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
        if (!collected && parcel == null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(readyText(ready: ready, readyBy: o.readyBy, vertical: o.vertical)),
          ),
        const SizedBox(height: 20),
        if (saved != null)
          saved.kind == StepKind.deliver ? SavedDelivery(steps.line(saved)) : SavedLine(steps.line(saved)),
        if (o.status == 'rider_assigned' && !collected) ...[
          if (o.ready != null && o.legKind == null) ...[
            ArrivedButton(order: o, door: false, there: o.arrivedAtShopAt != null, onTold: _changed),
            const SizedBox(height: 8),
          ],
          PickupButton(
            key: const ValueKey('pickup'),
            label: parcel == null ? 'Confirm pickup' : 'Package collected',
            code: _shopCode,
            needsCode: o.pickupCodeRequired || refused.any((no) => no.reason == 'incorrect_code'),
            waits: o.ready == false && stale == null && refused.isEmpty,
            enabled: !busy,
            onPickedUp: (code) => _tapped(o, StepKind.pickup, code),
          ),
        ],
        if (collected && !onTheWay)
          FilledButton(
            onPressed: busy ? null : () => _tapped(o, StepKind.inTransit),
            child: Text(
              parcel == null
                  ? 'Start trip to customer'
                  : 'Start trip to ${o.hubHandover ? 'the hub' : 'recipient'}',
            ),
          ),
        if (o.hubHandover && collected)
          const Card(
            key: ValueKey('hub-handover'),
            margin: EdgeInsets.only(top: 16),
            child: ListTile(
              leading: Icon(Icons.warehouse_rounded),
              title: Text('Hand the package to the hub staff', style: TextStyle(fontWeight: FontWeight.w800)),
              subtitle: Text('They scan it in the hub console; this job then closes and you are paid.'),
            ),
          ),
        if (!o.hubHandover && collected && saved?.kind != StepKind.deliver) ...[
          if (o.ready != null && o.legKind == null && !unsent) ...[
            const SizedBox(height: 8),
            ArrivedButton(order: o, door: true, there: o.arrivedAtDoorAt != null, onTold: _changed),
          ],
          DeliveryCodeForm(
            key: const ValueKey('delivery-code'),
            controller: _code,
            codeLabel: parcel == null ? "Customer's delivery code" : "Recipient's delivery code",
            busy: busy,
            onSubmit: (code) => _tapped(o, StepKind.deliver, code),
          ),
        ],
        for (final no in refused) ProblemNote(refusalText(no)),
        const SizedBox(height: 8),
        if (o.ready != null) ReportButton(order: o, collected: collected),
        if (o.canHandBack && !unsent && !collected) HandBackButton(order: o, onGone: leave),
      ],
    );
  }

  void _changed() => ref.invalidate(_deliveryProvider(widget.orderId));
}

/// A WhatsApp chat with this number, written as +234…, 234… or a local 0… number.
Uri whatsAppUri(String phone) {
  var digits = phone.replaceAll(RegExp(r'\D'), '');
  if (digits.startsWith('0')) digits = '234${digits.substring(1)}';
  return Uri.parse('https://wa.me/$digits');
}

/// Who the order is for and how to reach them, shown once the rider has accepted the job. The API sends the
/// customer's number only while the delivery is in progress.
class _CustomerCard extends StatelessWidget {
  const _CustomerCard({required this.order});
  final Order order;

  @override
  Widget build(BuildContext context) {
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
                    onPressed: () => launchUrl(whatsAppUri(phone), mode: LaunchMode.externalApplication),
                  ),
                ],
                IconButton(
                  tooltip: 'Navigate',
                  icon: const Icon(Icons.navigation_rounded),
                  onPressed: () => navigateTo(address.location),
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
class _CallButton extends StatelessWidget {
  const _CallButton({required this.phone, required this.who});
  final String phone;
  final String who;

  @override
  Widget build(BuildContext context) => IconButton(
    tooltip: 'Call $who',
    icon: const Icon(Icons.call_rounded),
    onPressed: () => launchUrl(dialUri(phone)),
  );
}
