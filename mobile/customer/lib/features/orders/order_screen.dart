import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/gm_map.dart';
import '../../ui/payment_picker.dart';
import '../../widgets.dart';
import '../notices/notices.dart' show OrderNewsCard;
import '../support/support_screen.dart' show showTicketForm;
import 'payment_watch.dart';

const _live = {
  'pending_payment', 'paid', 'submitted_to_restaurant', 'restaurant_accepted', 'preparing', 'ready_for_pickup',
  'rider_assigned', 'picked_up', 'in_transit', 'delivered', 'refund_pending',
};
const _steps = ['Placed', 'Accepted', 'Preparing', 'On the way', 'Delivered'];

/// A paid shop order for later: it waits, and goes to the shop in time for the chosen time.
bool _isWaitingForItsTime(Order o) => o.status == 'paid' && o.scheduledFor != null && !const {'parcel', 'waybill'}.contains(o.vertical);

/// A rider is on this delivery: the only time the API shares their position.
const _onDelivery = {'rider_assigned', 'picked_up', 'in_transit'};

/// Live order tracking. Polls the API every 5 s while the order is active (Firestore listener in production).
class OrderScreen extends ConsumerStatefulWidget {
  const OrderScreen({super.key, required this.id, this.paymentReference, this.justPaid = false, this.paidTogether = false});
  final String id;

  /// Set when coming from checkout with the payment page open: the screen asks the server about this payment every
  /// 2 s and when the app comes back to the front, closes the page as soon as it is paid, and says so.
  final String? paymentReference;

  /// One payment covered several shops' orders (ADR-0030): once it is paid, Orders lists them all.
  final bool paidTogether;

  /// Opened straight after paying from the wallet: the receipt printer comes up once (ADR-0019).
  final bool justPaid;

  @override
  ConsumerState<OrderScreen> createState() => _OrderScreenState();
}

class _OrderScreenState extends ConsumerState<OrderScreen> with WidgetsBindingObserver {
  Timer? _timer;
  // A payment started from this screen (the payment page was closed before paying the first time).
  String? _payReference;
  bool _paying = false;
  String? _payError;
  // The receipt printer opens by itself once, right after this customer paid (not when an old order is opened).
  bool _receiptOffered = false;

  bool _paidHere = false;

  // One key per method until the server answers: a second tap after a lost connection is not a second payment.
  final _payKeys = <PayMethod, IdempotencyKey>{};
  bool _cancelling = false;
  String? _cancelError;

  /// Asks the server about the payment whose page is open (Paystack's webhook may not reach the server).
  PaymentWatcher? _watcher;

  /// The customer left the payment page before it was paid.
  String? _payNote;

  /// The payment being watched covers several shops' orders. Not once this order was paid again on its own from
  /// this screen (the shared payment did not go through): then only this order is paid.
  bool get _together => widget.paidTogether && _payReference == null && !_paidHere;

  bool get _cameFromPaying => widget.justPaid || _paidHere || widget.paymentReference != null || _payReference != null;

  void _offerReceipt(Order? o) {
    // Several shops paid at once: Orders lists them, each with its own receipt.
    if (o == null || _receiptOffered || !_cameFromPaying || _together || o.payment.status != 'paid' || !mounted) return;
    _receiptOffered = true;
    context.push('/orders/${o.id}/receipt');
  }

  Future<void> _pay(Order o, PayMethod method) async {
    setState(() {
      _paying = true;
      _payError = null;
    });
    try {
      // The server resumes the pending card payment (same page) or pays from the wallet straight away.
      final api = ref.read(apiProvider);
      final checkout = await _payKeys
          .putIfAbsent(method, () => IdempotencyKey('checkout'))
          .send(o.id, (key) => api.checkout(o.id, key, provider: method.provider));
      if (!mounted) return;
      ref.invalidate(walletProvider);
      final url = checkout.authorizationUrl;
      if (url != null) {
        _payReference = checkout.reference;
        _payNote = null;
        // Watched from now on (a page that fails to open is still watched: a payment may already be under way).
        _watchPayment(checkout.reference);
        try {
          await ref.read(paymentPageProvider).open(Uri.parse(url));
        } catch (_) {
          if (mounted) setState(() => _payError = "The payment page didn't open. Please try again.");
        }
      } else if (checkout.provider == 'wallet') {
        _paidHere = true; // paid on the spot: the receipt printer comes up
      }
      if (mounted) ref.invalidate(orderProvider(o.id));
    } on ApiException catch (e) {
      if (mounted) setState(() => _payError = e.message);
    } finally {
      if (mounted) setState(() => _paying = false);
    }
  }

  /// Cancelling cannot be undone, so the customer is asked first; when the order can no longer be cancelled, the
  /// reason is shown.
  Future<void> _cancel(Order o) async {
    final sure = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Cancel this order?'),
        content: Text('Order #${o.shortCode} will be cancelled. This cannot be undone.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Keep my order')),
          FilledButton(
            key: const ValueKey('confirm-cancel-order'),
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('Cancel order'),
          ),
        ],
      ),
    );
    if (sure != true || !mounted) return;
    setState(() {
      _cancelling = true;
      _cancelError = null;
    });
    try {
      await ref.read(apiProvider).cancel(o.id);
    } on ApiException catch (e) {
      if (mounted) setState(() => _cancelError = e.message);
    } finally {
      if (mounted) {
        setState(() => _cancelling = false);
        ref.invalidate(orderProvider(o.id));
      }
    }
  }

  /// While the payment page is open: ask the server every 2 s (for up to 10 minutes) whether it is paid. The server
  /// asks the provider; the redirect back is never trusted.
  void _watchPayment(String reference) {
    _watcher?.stop();
    final api = ref.read(apiProvider);
    late final PaymentWatcher watcher;
    watcher = PaymentWatcher(
      verify: () => api.verifyPayment(reference),
      // A replaced watcher may still get an answer for its own (older) payment: that must not close the page of the
      // payment now open, nor say it failed.
      onSettled: (result) {
        if (identical(_watcher, watcher)) _paymentSettled(result);
      },
      timing: ref.read(paymentWatchTimingProvider),
    );
    _watcher = watcher..start();
  }

  void _paymentSettled(PaymentCheck result) {
    if (!mounted) return;
    // The page is closed for the customer: paid, or nothing more to do on it.
    unawaited(ref.read(paymentPageProvider).close().catchError((Object _) {}));
    ref.invalidate(orderProvider(widget.id));
    ref.invalidate(myOrdersProvider);
    ref.invalidate(walletProvider);
    if (result == PaymentCheck.succeeded) {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(
        SnackBar(content: Text(_together ? 'Payment received. Your orders are on their way to the shops.' : 'Payment received')),
      );
      setState(() => _payNote = null);
      if (_together) GoRouter.maybeOf(context)?.go('/orders');
    } else {
      setState(() {
        _payNote = null;
        _payError = 'The payment did not go through. Choose a way to pay to try again.';
      });
    }
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _timer = Timer.periodic(const Duration(seconds: 5), (_) {
      final status = ref.read(orderProvider(widget.id)).value?.status;
      if (status == null || _live.contains(status)) ref.invalidate(orderProvider(widget.id));
    });
    final reference = widget.paymentReference;
    if (reference != null) _watchPayment(reference);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Back in the app (the payment page was closed, or the phone was put down): ask straight away.
    final watcher = _watcher;
    if (state != AppLifecycleState.resumed || watcher == null || watcher.settled) return;
    watcher.check().then((result) {
      if (!mounted) return;
      ref.invalidate(orderProvider(widget.id));
      // Left before paying. A bank transfer can still arrive, so the screen keeps asking for a while.
      if (result == PaymentCheck.notFinished) {
        setState(() => _payNote = 'The payment is not finished yet. If you paid, this page updates by itself.');
      }
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    _watcher?.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final order = ref.watch(orderProvider(widget.id));
    ref.listen(orderProvider(widget.id), (_, next) => _offerReceipt(next.value));
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Order')),
      body: order.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(error: e, onRetry: () => ref.invalidate(orderProvider(widget.id))),
        data: (o) {
          final step = o.progress?.step ?? 0;
          final parcel = o.vertical == 'parcel' ? o.parcel : null;
          final steps = switch (o.vertical) {
            'parcel' => const ['Booked', 'Rider found', 'Heading to pickup', 'On the way', 'Delivered'],
            'beauty' || 'grocery' || 'pharmacy' || 'market' => serviceCopy(o.vertical).steps,
            'waybill' => (o.progress?.steps.isNotEmpty ?? false)
                ? o.progress!.steps
                : const ['Booked', 'At the hub', 'On the way', 'Arrived', 'Delivered'],
            _ => _steps,
          };
          final unpaid = ['draft', 'pending_payment'].contains(o.status) && o.payment.status != 'paid';
          // A group order where everyone pays their own share is paid on the group's screen, not here.
          final groupId = o.groupOrderId;
          final eachPays = unpaid && groupId != null && ref.watch(groupProvider(groupId)).value?.splitMode == 'each';
          return ListView(padding: const EdgeInsets.all(16), children: [
            Row(children: [
              Expanded(child: Text(o.progress?.label ?? statusLabel(o.status), style: theme.textTheme.headlineSmall)),
              StatusChip(o.status, label: o.vertical == 'parcel' ? o.progress?.label : null),
            ]),
            Text('#${o.shortCode} · ${o.restaurantName}', style: theme.textTheme.bodySmall),
            const SizedBox(height: 16),
            if (step >= 0)
              Row(children: [
                for (var i = 0; i < steps.length; i++)
                  Expanded(
                    child: Column(children: [
                      Container(
                        height: 6,
                        margin: const EdgeInsets.symmetric(horizontal: 2),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(3),
                          color: i < step ? theme.colorScheme.secondary : i == step ? theme.colorScheme.primary : theme.colorScheme.outline,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(steps[i], style: theme.textTheme.labelSmall, textAlign: TextAlign.center),
                    ]),
                  ),
              ]),
            if (_onDelivery.contains(o.status)) ...[
              const SizedBox(height: 16),
              LiveDeliveryMap(orderId: o.id, kitchenName: o.restaurantName, parcel: o.vertical == 'parcel'),
            ],
            if (o.estimatedDeliveryAt != null && step < 5)
              Padding(padding: const EdgeInsets.only(top: 12), child: Text('Estimated ${o.fulfillment == 'pickup' ? 'ready time' : 'arrival'}: ${formatLagosWhen(o.estimatedDeliveryAt)}')),
            if (!unpaid && _live.contains(o.status)) const OrderNewsCard(),
            if (_isWaitingForItsTime(o))
              Card(
                margin: const EdgeInsets.only(top: 12),
                child: ListTile(
                  leading: Icon(Icons.event_available_rounded, color: theme.colorScheme.primary),
                  title: Text('Scheduled for ${formatLagosDateTime(o.scheduledFor)}', style: const TextStyle(fontWeight: FontWeight.w800)),
                  subtitle: Text('Paid. ${o.restaurantName} gets it in time for that. Until then you can cancel for a full refund.'),
                ),
              ),
            if (eachPays)
              Card(
                margin: const EdgeInsets.only(top: 12),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    const Text('Waiting for everyone to pay their share', style: TextStyle(fontWeight: FontWeight.w800)),
                    const Text('Your order goes ahead when every share is paid.'),
                    const SizedBox(height: 10),
                    FilledButton(
                      onPressed: () => context.push('/group/$groupId'),
                      child: const Text('Open the group order'),
                    ),
                  ]),
                ),
              )
            else if (unpaid)
              Card(
                margin: const EdgeInsets.only(top: 12),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    Text('Finish paying ${formatNaira(o.breakdown?.totalKobo)}', style: const TextStyle(fontWeight: FontWeight.w800)),
                    const Text('Your order goes ahead as soon as it is paid.'),
                    if (_payNote != null)
                      Padding(padding: const EdgeInsets.only(top: 6), child: Text(_payNote!, style: const TextStyle(fontWeight: FontWeight.w600))),
                    const SizedBox(height: 10),
                    FilledButton(
                      onPressed: _paying ? null : () => _pay(o, PayMethod.card),
                      child: const Text('Pay by card, transfer or USSD'),
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton(
                      onPressed: _paying ? null : () => _pay(o, PayMethod.wallet),
                      child: const Text('Pay from my Yummy Chops wallet'),
                    ),
                    if (_payError != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 8),
                        child: Text(_payError!, style: TextStyle(color: theme.colorScheme.error)),
                      ),
                  ]),
                ),
              ),
            if (o.payment.provider == 'cash' && o.payment.status != 'paid' && !['cancelled', 'draft', 'pending_payment'].contains(o.status))
              Card(
                color: theme.colorScheme.secondaryContainer,
                margin: const EdgeInsets.only(top: 12),
                child: ListTile(
                  leading: const Icon(Icons.payments_rounded),
                  title: Text('Pay ${formatNaira(o.breakdown?.totalKobo)} in cash when it arrives',
                      style: const TextStyle(fontWeight: FontWeight.w800)),
                  subtitle: const Text('Have the exact amount ready if you can. Share your delivery code after you pay.'),
                ),
              ),
            if (o.riderName != null)
              ListTile(contentPadding: EdgeInsets.zero, leading: const Icon(Icons.delivery_dining_rounded), title: Text(o.riderName!), subtitle: const Text('Your rider')),
            if (o.waybill != null && o.waybill!.trackingCode != null && !['draft', 'pending_payment'].contains(o.status))
              _WaybillHistory(details: o.waybill!),
            if (o.waybill != null ? ['paid', 'in_transit'].contains(o.status) : step >= 1 && step < 5)
              _DeliveryCode(
                orderId: o.id,
                recipient: parcel?.dropoff.name ?? o.waybill?.recipient.name,
                collectAt: o.waybill?.lastMile == 'collect' ? o.waybill!.destinationHubName : null,
              ),
            if (parcel != null) ...[
              const SizedBox(height: 8),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('${parcel.size[0].toUpperCase()}${parcel.size.substring(1)} package · ${parcel.category}',
                        style: const TextStyle(fontWeight: FontWeight.w800)),
                    if (parcel.description.isNotEmpty) Text(parcel.description),
                    const SizedBox(height: 10),
                    _Stop(icon: Icons.trip_origin_rounded, title: 'Pickup', stop: parcel.pickup),
                    const SizedBox(height: 8),
                    _Stop(icon: Icons.location_on_rounded, title: 'Drop-off', stop: parcel.dropoff),
                    if ((parcel.codAmountKobo ?? 0) > 0) ...[
                      const SizedBox(height: 10),
                      Text(
                        o.cashCollectedAt != null
                            ? 'Collected ${formatNaira(parcel.codAmountKobo)} from ${parcel.dropoff.name}: it is in your wallet as cash-on-delivery money.'
                            : 'The rider collects ${formatNaira(parcel.codAmountKobo)} from ${parcel.dropoff.name} for you.',
                        style: const TextStyle(fontWeight: FontWeight.w600),
                      ),
                    ],
                  ]),
                ),
              ),
            ],
            if (['completed', 'partially_refunded'].contains(o.status) && !o.reviewed) _RateOrder(order: o),
            const Divider(height: 32),
            for (final ln in o.lines)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: Row(children: [Expanded(child: Text('${ln.quantity} × ${ln.name}')), Text(formatNaira(ln.lineTotalKobo))]),
              ),
            const Divider(),
            Row(children: [
              const Expanded(child: Text('Total', style: TextStyle(fontWeight: FontWeight.w800))),
              Text(formatNaira(o.breakdown?.totalKobo), style: const TextStyle(fontWeight: FontWeight.w800)),
            ]),
            if (o.payment.provider == 'wallet' && o.payment.status != 'unpaid')
              const Padding(padding: EdgeInsets.only(top: 4), child: Text('Paid from your Yummy Chops wallet')),
            if (o.payment.provider == 'cash' && o.payment.status == 'paid')
              const Padding(padding: EdgeInsets.only(top: 4), child: Text('Paid in cash on delivery')),
            if (const ['paid', 'partially_refunded', 'refunded'].contains(o.payment.status))
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: OutlinedButton.icon(
                  onPressed: () => context.push('/orders/${o.id}/receipt'),
                  icon: const Icon(Icons.print_outlined),
                  label: const Text('Print my receipt'),
                ),
              ),
            if (!['draft', 'pending_payment'].contains(o.status))
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: TextButton.icon(
                  onPressed: () => showTicketForm(context, ref, about: o),
                  icon: const Icon(Icons.report_problem_outlined),
                  label: const Text('Report a problem'),
                ),
              ),
            if (o.refundTotalKobo > 0)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  'Refunded ${formatNaira(o.refundTotalKobo)}${['wallet', 'cash'].contains(o.payment.provider) ? ' to your wallet' : ''}',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
            if (['draft', 'pending_payment', 'submitted_to_restaurant'].contains(o.status) ||
                _isWaitingForItsTime(o) ||
                (parcel != null && ['paid', 'ready_for_pickup'].contains(o.status)) ||
                (o.waybill != null && o.status == 'paid' && [null, 'awaiting_dropoff', 'pickup_scheduled'].contains(o.waybill!.stage)))
              Padding(
                padding: const EdgeInsets.only(top: 16),
                child: OutlinedButton(
                  onPressed: _cancelling ? null : () => _cancel(o),
                  child: const Text('Cancel order'),
                ),
              ),
            if (_cancelError != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(_cancelError!, style: TextStyle(color: theme.colorScheme.error)),
              ),
          ]);
        },
      ),
    );
  }
}

/// "How was it?" on a finished order, as on the website: real shops show "New" until customers rate them.
class _RateOrder extends ConsumerStatefulWidget {
  const _RateOrder({required this.order});
  final Order order;

  @override
  ConsumerState<_RateOrder> createState() => _RateOrderState();
}

class _RateOrderState extends ConsumerState<_RateOrder> {
  final _comment = TextEditingController();
  int _stars = 0;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _comment.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    final comment = _comment.text.trim();
    try {
      await ref.read(apiProvider).reviewOrder(
            widget.order.id,
            foodRating: _stars,
            deliveryRating: widget.order.fulfillment == 'pickup' ? null : _stars,
            comment: comment.isEmpty ? null : comment,
          );
      if (mounted) ref.invalidate(orderProvider(widget.order.id));
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: const EdgeInsets.only(top: 12),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const Text('How was it?', style: TextStyle(fontWeight: FontWeight.w800)),
          Row(children: [
            for (var n = 1; n <= 5; n++)
              IconButton(
                tooltip: n == 1 ? '1 star' : '$n stars',
                onPressed: _busy ? null : () => setState(() => _stars = n),
                icon: Icon(n <= _stars ? Icons.star_rounded : Icons.star_outline_rounded, color: theme.colorScheme.primary, size: 30),
              ),
          ]),
          if (_stars > 0) ...[
            TextField(
              controller: _comment,
              maxLength: 1000,
              minLines: 1,
              maxLines: 4,
              decoration: const InputDecoration(labelText: 'Tell others what you loved (optional)'),
            ),
            FilledButton(onPressed: _busy ? null : _send, child: Text(_busy ? 'Sending…' : 'Send rating')),
          ],
          if (_error != null)
            Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
        ]),
      ),
    );
  }
}

class _Stop extends StatelessWidget {
  const _Stop({required this.icon, required this.title, required this.stop});
  final IconData icon;
  final String title;
  final ParcelStop stop;

  @override
  Widget build(BuildContext context) => Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 20, color: Theme.of(context).colorScheme.primary),
        const SizedBox(width: 8),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: Theme.of(context).textTheme.labelMedium),
            Text('${stop.name} · ${stop.phone}', style: const TextStyle(fontWeight: FontWeight.w700)),
            Text([stop.line1, stop.area, stop.city].whereType<String>().join(', ')),
          ]),
        ),
      ]);
}

class _DeliveryCode extends ConsumerStatefulWidget {
  const _DeliveryCode({required this.orderId, this.recipient, this.collectAt});
  final String orderId;

  /// For packages: who receives it (they must give the rider this code).
  final String? recipient;

  /// Waybills collected at a hub: the recipient shows the collection code there.
  final String? collectAt;

  @override
  ConsumerState<_DeliveryCode> createState() => _DeliveryCodeState();
}

class _DeliveryCodeState extends ConsumerState<_DeliveryCode> {
  /// The last code the server gave. It stays on the screen when a later request fails: the rider may be at the door
  /// asking for it, in a place with no signal.
  String? _code;

  @override
  void initState() {
    super.initState();
    _load();
  }

  /// The order was refreshed. The code can change (orders that join one trip share one), so ask again.
  @override
  void didUpdateWidget(_DeliveryCode old) {
    super.didUpdateWidget(old);
    if (old.orderId != widget.orderId || (old.collectAt == null) != (widget.collectAt == null)) _code = null;
    _load();
  }

  Future<void> _load() async {
    final api = ref.read(apiProvider);
    try {
      final code = await (widget.collectAt == null ? api.deliveryCode(widget.orderId) : api.pickupCode(widget.orderId));
      if (mounted && code != null && code != _code) setState(() => _code = code);
    } on ApiException {
      // Keep the last code; the next refresh asks again.
    }
  }

  @override
  Widget build(BuildContext context) {
    final code = _code;
    if (code == null) return const SizedBox.shrink();
    final recipient = widget.recipient;
    final collectAt = widget.collectAt;
    return Card(
      child: ListTile(
        leading: const Icon(Icons.key_rounded),
        title: Text('${collectAt == null ? 'Delivery' : 'Collection'} code: $code',
            style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 2)),
        subtitle: Text(recipient == null
            ? 'Share it only when you have your order.'
            : collectAt != null
                ? 'Send this code to $recipient. They show it at $collectAt to collect the package.'
                : 'Send this code to $recipient. The rider needs it to complete the delivery.'),
      ),
    );
  }
}

/// The customer's live delivery map: kitchen (or pickup), their address and the rider, refreshed every 10 s.
class LiveDeliveryMap extends ConsumerStatefulWidget {
  const LiveDeliveryMap({super.key, required this.orderId, required this.kitchenName, this.parcel = false, this.interval = const Duration(seconds: 10)});
  final String orderId;
  final String kitchenName;
  final bool parcel;
  final Duration interval;

  @override
  ConsumerState<LiveDeliveryMap> createState() => _LiveDeliveryMapState();
}

class _LiveDeliveryMapState extends ConsumerState<LiveDeliveryMap> {
  LiveTracking? _t;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(widget.interval, (_) => _load());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final t = await ref.read(apiProvider).liveTracking(widget.orderId);
      if (!mounted) return;
      setState(() => _t = t);
      if (!_onDelivery.contains(t.status)) _timer?.cancel();
    } on ApiException {
      // Keep the last good map; the next refresh tries again.
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final t = _t;
    if (t == null) {
      return Container(
        height: 220,
        decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerHighest, borderRadius: BorderRadius.circular(18)),
        alignment: Alignment.center,
        child: const CircularProgressIndicator(),
      );
    }
    final pins = [
      if (t.pickupLocation != null) MapPin(t.pickupLocation!, PinKind.kitchen, label: widget.parcel ? 'Pickup' : widget.kitchenName),
      if (t.dropoffLocation != null) MapPin(t.dropoffLocation!, PinKind.home, label: widget.parcel ? 'Drop-off' : 'You'),
      if (t.riderLocation != null) MapPin(t.riderLocation!, PinKind.rider, label: t.riderName ?? 'Rider'),
    ];
    final eta = t.etaMinutes;
    final where = t.toPickup ? (widget.parcel ? 'heading to the pickup' : 'heading to ${widget.kitchenName}') : 'on the way to you';
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      GmMap(pins: pins, route: t.route, height: 230),
      const SizedBox(height: 8),
      Row(children: [
        Icon(Icons.delivery_dining_rounded, color: theme.colorScheme.primary),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            t.isLive
                ? '${t.riderName ?? 'Your rider'} is $where${eta == null ? '' : ' · about $eta min'}'
                : "Waiting for the rider's location…",
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
        ),
      ]),
      if (t.isLive && eta != null)
        Text(
          isMeasured(t.etaSource) ? 'Arrival time from live traffic.' : 'Arrival time is an estimate.',
          style: theme.textTheme.bodySmall,
        ),
    ]);
  }
}

final waybillTrackingProvider =
    FutureProvider.family<WaybillTracking, String>((ref, code) => ref.watch(apiProvider).trackWaybill(code));

/// Waybill tracking number, expected dates and scan history (labels come from the public tracking endpoint).
class _WaybillHistory extends ConsumerWidget {
  const _WaybillHistory({required this.details});
  final WaybillDetails details;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final tracking = ref.watch(waybillTrackingProvider(details.trackingCode!));
    return Card(
      margin: const EdgeInsets.only(top: 12),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            const Icon(Icons.local_shipping_rounded),
            const SizedBox(width: 8),
            Expanded(
              child: Text('${details.originCityName} → ${details.destinationCityName}',
                  style: const TextStyle(fontWeight: FontWeight.w800)),
            ),
            SelectableText(details.trackingCode!, style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 1)),
          ]),
          if (tracking.value case final t?) ...[
            if (!t.delivered) Padding(padding: const EdgeInsets.only(top: 6), child: Text('Expected ${t.etaText}')),
            const SizedBox(height: 8),
            for (final m in t.milestones.reversed)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 3),
                child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Icon(Icons.circle, size: 10, color: m == t.milestones.last ? theme.colorScheme.primary : theme.colorScheme.outline),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text('${m.label} · ${formatLagosDateTime(m.at)}${m.place == null ? '' : ' · ${m.place}'}'),
                  ),
                ]),
              ),
          ],
          if (details.lastMile == 'collect')
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text('Collection: ${details.destinationHubName}, ${details.destinationHubAddress}', style: theme.textTheme.bodySmall),
            ),
        ]),
      ),
    );
  }
}
