import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/gm_map.dart';
import '../../widgets.dart';
import '../cart/widgets/cart_widgets.dart' show SoftBanner, warningColor;
import '../notices/notices.dart' show OrderNewsCard;
import '../support/support_screen.dart' show showTicketForm;
import 'order_forms.dart';
import 'order_parts.dart';
import 'payment_watch.dart';

/// A paid shop order for later: it waits, and goes to the shop in time for the chosen time.
bool _isWaitingForItsTime(Order o) => o.status == 'paid' && o.scheduledFor != null && !const {'parcel', 'waybill'}.contains(o.vertical);

/// A rider is on this delivery: the only time the API shares their position and their number.
const _onDelivery = {'rider_assigned', 'picked_up', 'in_transit'};

/// Packages are booked, not ordered.
String _thing(Order o) => isPackage(o) ? 'booking' : 'order';

/// Opens the dialer or the map app, or says that this phone can't.
Future<void> _openOutside(BuildContext context, WidgetRef ref, Uri uri) async {
  final messenger = ScaffoldMessenger.of(context);
  final opened = await ref.read(urlOpenerProvider)(uri).catchError((Object _) => false);
  if (!opened) messenger.showSnackBar(const SnackBar(content: Text('Could not open that on this phone')));
}

/// Live order tracking. Polls the API every 5 s while the order is active (Firestore listener in production), and
/// after a failed read until the connection is back: the page keeps what it knew and says so. What the customer can do
/// is decided by the server (`order.actions`, ADR-0040).
class OrderScreen extends ConsumerStatefulWidget {
  const OrderScreen({super.key, required this.id, this.paymentReference, this.paidTogether = false});
  final String id;

  /// Set when coming from checkout with the payment page open: the screen asks the server about this payment every
  /// 2 s and when the app comes back to the front, closes the page as soon as it is paid, and says so.
  final String? paymentReference;

  /// One payment covered several shops' orders (ADR-0030): once it is paid, Orders lists them all.
  final bool paidTogether;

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

  // One key until the server answers: a second tap after a lost connection is not a second payment.
  final _payKey = IdempotencyKey('checkout');
  bool _cancelling = false;
  String? _cancelError;

  /// Cancelling was pressed next to "Keep waiting": a refusal is shown there, also when that card has gone since.
  bool _cancelledWaiting = false;

  /// The wait for a rider (its start) that the customer has chosen to go on with.
  String? _keepsWaiting;

  /// Asks the server about the payment whose page is open (Paystack's webhook may not reach the server).
  PaymentWatcher? _watcher;

  /// The customer left the payment page before it was paid.
  String? _payNote;

  /// The payment being watched covers several shops' orders. Not once this order was paid again on its own from
  /// this screen (the shared payment did not go through): then only this order is paid.
  bool get _together => widget.paidTogether && _payReference == null;

  bool get _cameFromPaying => widget.paymentReference != null || _payReference != null;

  void _offerReceipt(Order? o) {
    // Several shops paid at once: Orders lists them, each with its own receipt.
    if (o == null || _receiptOffered || !_cameFromPaying || _together || o.payment.status != 'paid' || !mounted) return;
    _receiptOffered = true;
    context.push('/orders/${o.id}/receipt');
  }

  /// Reads the order again and waits for the answer. The page itself shows what went wrong.
  Future<void> _reload() => ref.refresh(orderProvider(widget.id).future).then((_) {}, onError: (_) {});

  Future<void> _pay(Order o) async {
    if (_paying) return; // pressed twice before the button is drawn as busy
    setState(() {
      _paying = true;
      _payError = null;
    });
    try {
      // The server resumes a payment that is still open (same page).
      final api = ref.read(apiProvider);
      final checkout = await _payKey.send(o.id, (key) => api.checkout(o.id, key));
      if (!mounted) return;
      _payReference = checkout.reference;
      _payNote = null;
      // Watched from now on (a page that fails to open is still watched: a payment may already be under way).
      _watchPayment(checkout.reference);
      try {
        await ref.read(paymentPageProvider).open(Uri.parse(checkout.authorizationUrl));
      } catch (_) {
        if (mounted) setState(() => _payError = "The payment page didn't open. Please try again.");
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _payError = e.message);
    } finally {
      if (mounted) {
        setState(() => _paying = false);
        ref.invalidate(orderProvider(o.id)); // also after a refusal: then it has moved on
      }
    }
  }

  /// Cancelling cannot be undone, so the customer is asked first; when the order can no longer be cancelled, the
  /// reason is shown. [waiting]: pressed next to "Keep waiting".
  Future<void> _cancel(Order o, {bool waiting = false}) async {
    if (_cancelling) return;
    setState(() {
      _cancelling = true;
      _cancelError = null;
      _cancelledWaiting = waiting;
    });
    final thing = _thing(o);
    try {
      final sure = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: Text('Cancel this $thing?'),
          content: Text('${isPackage(o) ? 'Booking' : 'Order'} #${o.shortCode} will be cancelled. This cannot be undone.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: Text('Keep my $thing')),
            FilledButton(
              key: const ValueKey('confirm-cancel-order'),
              onPressed: () => Navigator.pop(dialogContext, true),
              child: Text('Cancel $thing'),
            ),
          ],
        ),
      );
      if (sure != true || !mounted) return;
      await ref.read(apiProvider).cancel(o.id);
      if (mounted) await _reload(); // the button is not back before the page shows that it is cancelled
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _cancelError = e.message);
      ref.invalidate(orderProvider(o.id)); // it has moved on
    } finally {
      if (mounted) setState(() => _cancelling = false);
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
    if (result == PaymentCheck.succeeded) {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(
        SnackBar(content: Text(_together ? 'Payment received. Your orders are on their way to the shops.' : 'Payment received')),
      );
      setState(() => _payNote = null);
      if (_together) GoRouter.maybeOf(context)?.go('/orders');
    } else {
      setState(() {
        _payNote = null;
        _payError = 'The payment did not go through. Please try again.';
      });
    }
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    // Opened before: the page shows what it knew at once, and reads it again.
    if (!ref.read(orderProvider(widget.id)).isLoading) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) ref.invalidate(orderProvider(widget.id));
      });
    }
    _timer = Timer.periodic(const Duration(seconds: 5), (_) {
      final order = ref.read(orderProvider(widget.id));
      if (order.isLoading) return; // a slow answer is waited for: asking again would throw it away
      if (order.hasError || activeOrderStatuses.contains(order.value?.status)) ref.invalidate(orderProvider(widget.id));
    });
    final reference = widget.paymentReference;
    if (reference != null) _watchPayment(reference);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) return;
    // Back in the app (the payment page was closed, or the phone was put down): ask straight away.
    ref.invalidate(orderProvider(widget.id));
    final watcher = _watcher;
    if (watcher == null || watcher.settled) return;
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
    ref.listen(orderProvider(widget.id), (before, now) {
      _offerReceipt(now.value);
      // A waybill that has moved on has a new scan to show.
      final code = now.value?.waybill?.trackingCode;
      if (code != null && before?.value != null && before!.value != now.value) ref.invalidate(waybillTrackingProvider(code));
    });
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Order')),
      body: order.when(
        skipError: true, // what the page knew stays, with a note about it
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(error: e, onRetry: _reload),
        data: (o) {
          final can = o.actions ?? const OrderActions(); // what the server lets the customer do now
          final step = o.progress?.step ?? 0;
          final parcel = o.vertical == 'parcel' ? o.parcel : null;
          final unpaid = const ['draft', 'pending_payment'].contains(o.status);
          final waiting = o.waiting != null && '${o.waiting!.since}' != _keepsWaiting ? o.waiting : null;
          // A cancelling that got no answer may have worked: once it is called off, there is nothing to say about it.
          final cancelProblem = step < 0 ? null : _cancelError;
          // Not a list: what is scrolled away keeps what it knows (the code, a half-written review). The keys are for
          // the same: cards come and go around these.
          return SingleChildScrollView(
            padding: EdgeInsets.fromLTRB(16, 16, 16, 16 + MediaQuery.paddingOf(context).bottom),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              if (order.hasError)
                Padding(
                  padding: const EdgeInsets.only(bottom: 16),
                  child: StaleNote(error: order.error!, readAt: readAt(o), onRetry: _reload),
                ),
              OrderHead(order: o),
              if (o.cancellation != null && o.cancellation!.text.isNotEmpty)
                OrderCard(children: [
                  Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Icon(Icons.cancel_outlined, color: theme.colorScheme.error),
                    const SizedBox(width: 10),
                    Expanded(child: Text(o.cancellation!.text, style: const TextStyle(fontWeight: FontWeight.w700))),
                  ]),
                ]),
              if (waiting != null)
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: SoftBanner(
                    icon: Icons.hourglass_bottom_rounded,
                    color: warningColor(context),
                    actions: [
                      if (can.cancel) ...[
                        FilledButton(
                          onPressed: () => setState(() => _keepsWaiting = '${waiting.since}'),
                          child: const Text('Keep waiting'),
                        ),
                        OutlinedButton(
                          onPressed: _cancelling ? null : () => _cancel(o, waiting: true),
                          child: const Text('Cancel and refund'),
                        ),
                      ],
                    ],
                    child: Semantics(
                      liveRegion: true,
                      child: Text(waiting.text, style: const TextStyle(fontWeight: FontWeight.w700)),
                    ),
                  ),
                ),
              if (_cancelledWaiting) ProblemText(cancelProblem),
              if (can.pay)
                OrderCard(children: [
                  Text('Finish paying ${formatNaira(o.breakdown?.totalKobo)}', style: const TextStyle(fontWeight: FontWeight.w800)),
                  Text('Your ${_thing(o)} goes ahead as soon as it is paid.'),
                  if (_payNote != null)
                    Padding(padding: const EdgeInsets.only(top: 6), child: Text(_payNote!, style: const TextStyle(fontWeight: FontWeight.w600))),
                  const SizedBox(height: 10),
                  FilledButton(
                    onPressed: _paying ? null : () => _pay(o),
                    child: const Text('Pay by card, transfer or USSD'),
                  ),
                ])
              // Paid on the group's screen, not here: everyone pays their own share. (An older server doesn't say it.)
              else if (o.actions?.pay == false && unpaid && o.groupOrderId != null)
                OrderCard(children: [
                  const Text('Waiting for everyone to pay their share', style: TextStyle(fontWeight: FontWeight.w800)),
                  const Text('Your order goes ahead when every share is paid.'),
                  const SizedBox(height: 10),
                  FilledButton(
                    onPressed: () => context.push('/group/${o.groupOrderId}'),
                    child: const Text('Open the group order'),
                  ),
                ]),
              if (o.payment.status != 'paid') ProblemText(_payError),
              if (step >= 0) Padding(padding: const EdgeInsets.only(top: 16), child: OrderSteps(order: o)),
              if (_isWaitingForItsTime(o))
                Card(
                  margin: const EdgeInsets.only(top: 12),
                  child: ListTile(
                    leading: Icon(Icons.event_available_rounded, color: theme.colorScheme.primary),
                    title: Text('Scheduled for ${formatLocalWhen(o.scheduledFor)}', style: const TextStyle(fontWeight: FontWeight.w800)),
                    subtitle: Text('Paid. ${o.restaurantName} gets it in time for that.'),
                  ),
                ),
              if (!unpaid && activeOrderStatuses.contains(o.status)) const OrderNewsCard(),
              if (_onDelivery.contains(o.status) && o.waybill == null) LiveDeliveryMap(key: const ValueKey('rider'), order: o),
              if (o.waybill != null && o.waybill!.trackingCode != null && !unpaid) _WaybillHistory(details: o.waybill!),
              if (o.waybill != null ? ['paid', 'in_transit'].contains(o.status) : step >= 1 && step < 5) ...[
                _OrderCode(key: const ValueKey('code'), order: o),
                // Not a waybill: its address is where it was handed in, and its own card says where to collect it.
                if (o.fulfillment == 'pickup' && o.waybill == null && o.restaurantAddress != null) _CollectHere(order: o),
              ],
              if (parcel != null)
                OrderCard(children: [
                  Text('${parcel.size[0].toUpperCase()}${parcel.size.substring(1)} package · ${parcel.category}',
                      style: const TextStyle(fontWeight: FontWeight.w800)),
                  if (parcel.description.isNotEmpty) Text(parcel.description),
                  const SizedBox(height: 10),
                  _Stop(icon: Icons.trip_origin_rounded, title: 'Pickup', stop: parcel.pickup),
                  const SizedBox(height: 8),
                  _Stop(icon: Icons.location_on_rounded, title: 'Drop-off', stop: parcel.dropoff),
                ]),
              DeliveryInstructions(order: o),
              RateOrder(key: const ValueKey('rate'), order: o),
              const Divider(height: 32),
              for (final ln in o.lines)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 2),
                  child: Row(children: [Expanded(child: Text('${ln.quantity} × ${ln.name}')), Text(formatNaira(ln.lineTotalKobo))]),
                ),
              if (o.lines.isNotEmpty) const Divider(),
              Row(children: [
                const Expanded(child: Text('Total', style: TextStyle(fontWeight: FontWeight.w800))),
                Text(formatNaira(o.breakdown?.totalKobo), style: const TextStyle(fontWeight: FontWeight.w800)),
              ]),
              if (o.refundTotalKobo > 0)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text('Refunded ${formatNaira(o.refundTotalKobo)}', style: const TextStyle(fontWeight: FontWeight.w700)),
                ),
              if (step >= 0 && step < 5 && parcel == null && o.deliveryAddress != null)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    'Delivering to ${[o.deliveryAddress!.line1, ?o.deliveryAddress!.area].join(', ')}',
                    style: theme.textTheme.bodySmall,
                  ),
                ),
              if (can.reorder)
                Padding(
                  key: const ValueKey('again'),
                  padding: const EdgeInsets.only(top: 12),
                  child: OrderAgainButton(orderId: o.id),
                ),
              if (const ['paid', 'partially_refunded', 'refunded'].contains(o.payment.status))
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: OutlinedButton.icon(
                    onPressed: () => context.push('/orders/${o.id}/receipt'),
                    icon: const Icon(Icons.print_outlined),
                    label: const Text('Print my receipt'),
                  ),
                ),
              if (can.reportProblem)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: TextButton.icon(
                    onPressed: () => showTicketForm(context, ref, about: o),
                    icon: const Icon(Icons.report_problem_outlined),
                    label: const Text('Report a problem'),
                  ),
                ),
              NotReceived(order: o),
              // Not twice: while they are asked whether they keep waiting, it is up there.
              if (can.cancel && waiting == null)
                Padding(
                  padding: const EdgeInsets.only(top: 16),
                  child: OutlinedButton(
                    onPressed: _cancelling ? null : () => _cancel(o),
                    child: Text('Cancel ${_thing(o)}'),
                  ),
                ),
              if (o.cancelNote != null && !(can.cancel && waiting != null))
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(o.cancelNote!, textAlign: TextAlign.center, style: theme.textTheme.bodySmall),
                ),
              if (!_cancelledWaiting) ProblemText(cancelProblem),
              if (o.waybill == null) ...[const SizedBox(height: 8), OrderHistory(key: const ValueKey('history'), order: o)],
            ]),
          );
        },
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

/// The code that hands the order over: the rider asks for the delivery code at the door; the shop (or the hub) asks for
/// the pickup code. The server has two codes for every order, and the wrong one is refused.
class _OrderCode extends ConsumerStatefulWidget {
  const _OrderCode({super.key, required this.order});
  final Order order;

  @override
  ConsumerState<_OrderCode> createState() => _OrderCodeState();
}

class _OrderCodeState extends ConsumerState<_OrderCode> {
  /// The last code the server gave. It stays on the screen when a later request fails: the rider may be at the door
  /// asking for it, in a place with no signal.
  String? _code;
  ApiException? _error;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  /// The order was refreshed: when it has changed, or there is no code yet, ask again.
  @override
  void didUpdateWidget(_OrderCode old) {
    super.didUpdateWidget(old);
    if (old.order != widget.order || (_code == null && !_loading)) _load();
  }

  Future<void> _load() async {
    final api = ref.read(apiProvider);
    final o = widget.order;
    final collect = o.fulfillment == 'pickup' || o.waybill?.lastMile == 'collect';
    _loading = true;
    try {
      final code = await (collect ? api.pickupCode(o.id) : api.deliveryCode(o.id));
      if (!mounted) return;
      setState(() {
        _code = code ?? _code;
        _error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      _loading = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final code = _code;
    final o = widget.order;
    final waybill = o.waybill;
    final name = waybill?.lastMile == 'collect' ? 'Collection' : o.fulfillment == 'pickup' ? 'Pickup' : 'Delivery';
    if (code == null) {
      if (_error == null) return const SizedBox.shrink();
      return OrderCard(children: [
        Text('$name code', style: const TextStyle(fontWeight: FontWeight.w800)),
        Text('$_error'),
        const SizedBox(height: 10),
        TryAgainButton(_load),
      ]);
    }
    final hint = waybill != null
        ? waybill.lastMile == 'collect'
            ? 'Send it to ${waybill.recipient.name}: they show it at ${waybill.destinationHubName} to collect the package.'
            : 'Send it to ${waybill.recipient.name}: they give it to the rider when the package arrives.'
        : o.parcel != null
            ? 'Send it to ${o.parcel!.dropoff.name}: the rider needs it to complete the delivery. '
                'Yummy Chops will never ask for it by phone.'
            : 'Share it only when you have your order. Yummy Chops will never ask for it by phone.';
    return Card(
      margin: const EdgeInsets.only(top: 12),
      child: ListTile(
        leading: const Icon(Icons.key_rounded),
        title: Text('$name code: $code',
            semanticsLabel: '$name code: ${code.split('').join(' ')}', // digit by digit, not "four thousand…"
            style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 2)),
        subtitle: Text(hint),
      ),
    );
  }
}

/// Where an order that the customer collects is waiting, and the way there.
class _CollectHere extends ConsumerWidget {
  const _CollectHere({required this.order});
  final Order order;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final location = order.restaurantLocation;
    return OrderCard(children: [
      const Text('Collect it here', style: TextStyle(fontWeight: FontWeight.w800)),
      Text('${order.restaurantName}, ${order.restaurantAddress}'),
      if (location != null)
        Padding(
          padding: const EdgeInsets.only(top: 10),
          child: OutlinedButton.icon(
            onPressed: () => _openOutside(context, ref, navigationUri(location)),
            icon: const Icon(Icons.directions_rounded),
            label: const Text('Directions'),
          ),
        ),
    ]);
  }
}

/// The rider who has the order and the customer's live delivery map: kitchen (or pickup), their address and the rider,
/// refreshed every 10 s. Who the rider is, what they are doing and their number come with the order: that stays when
/// the map can't be loaded.
class LiveDeliveryMap extends ConsumerStatefulWidget {
  const LiveDeliveryMap({super.key, required this.order, this.interval = const Duration(seconds: 10)});
  final Order order;
  final Duration interval;

  @override
  ConsumerState<LiveDeliveryMap> createState() => _LiveDeliveryMapState();
}

class _LiveDeliveryMapState extends ConsumerState<LiveDeliveryMap> {
  LiveTracking? _t;

  /// The last request failed: the map stays, the minutes don't (they would be wrong soon).
  bool _failed = false;
  bool _loading = false;
  Timer? _timer;

  static const _vehicles = {'bicycle': 'Bicycle', 'motorcycle': 'Motorcycle', 'car': 'Car'};

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(widget.interval, (_) => _load());
  }

  @override
  void didUpdateWidget(LiveDeliveryMap old) {
    super.didUpdateWidget(old);
    // Another rider, or the same one on the way to the customer now: not only after some seconds.
    if (old.order.rider != widget.order.rider || old.order.status != widget.order.status) _load();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    if (_loading) return;
    _loading = true;
    try {
      final t = await ref.read(apiProvider).liveTracking(widget.order.id);
      if (!mounted) return;
      setState(() {
        _t = t;
        _failed = false;
      });
    } on ApiException {
      // Keep the last good map; the next refresh tries again.
      if (mounted) setState(() => _failed = true);
    } finally {
      _loading = false;
    }
  }

  /// How long until they are at the customer's door, while that is known.
  String? get _minutes {
    final t = _t;
    if (t == null || _failed || widget.order.arrivedAtDoorAt != null) return null;
    if (!t.isLive) return "Waiting for the rider's location…";
    final eta = t.etaMinutes ?? 0;
    // Older servers (no phase) count to the shop first.
    if (eta < 1 || (t.phase == null && t.toPickup)) return null;
    return 'Arrives in about $eta min (${isMeasured(t.etaSource) ? 'live traffic' : 'estimate'})';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final o = widget.order;
    final t = _t;
    final parcel = o.parcel != null;
    final minutes = _minutes;
    final phone = o.rider?.phone;
    final details = [
      ?_vehicles[o.rider?.vehicle],
      ?phone,
      if (t != null && t.isLive && t.updatedAt != null) 'updated ${formatLocalWhen(t.updatedAt)}',
    ];
    return OrderCard(children: [
      if (t != null)
        GmMap(
          pins: [
            if (t.pickupLocation != null) MapPin(t.pickupLocation!, PinKind.kitchen, label: parcel ? 'Pickup' : o.restaurantName),
            if (t.dropoffLocation != null) MapPin(t.dropoffLocation!, PinKind.home, label: parcel ? 'Drop-off' : 'You'),
            if (t.riderLocation != null) MapPin(t.riderLocation!, PinKind.rider, label: riderName(o)),
          ],
          route: t.route,
          height: 230,
        )
      else if (!_failed)
        Container(
          height: 230,
          decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerHighest, borderRadius: BorderRadius.circular(18)),
          alignment: Alignment.center,
          child: const CircularProgressIndicator(),
        ),
      if (t != null || !_failed) const SizedBox(height: 12),
      Row(children: [
        Icon(Icons.delivery_dining_rounded, color: theme.colorScheme.primary),
        const SizedBox(width: 10),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(riderNews(o), style: const TextStyle(fontWeight: FontWeight.w700)),
            if (minutes != null) Text(minutes),
            if (details.isNotEmpty) Text(details.join(' · '), style: theme.textTheme.bodySmall),
          ]),
        ),
      ]),
      if (phone != null)
        Padding(
          padding: const EdgeInsets.only(top: 10),
          child: FilledButton.icon(
            onPressed: () => _openOutside(context, ref, Uri(scheme: 'tel', path: phone)),
            icon: const Icon(Icons.phone_rounded),
            label: Text('Call ${riderName(o)}'),
          ),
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
              // The code goes under the cities when there is no room next to them.
              child: Wrap(alignment: WrapAlignment.spaceBetween, spacing: 8, children: [
                Text('${details.originCityName} → ${details.destinationCityName}', style: const TextStyle(fontWeight: FontWeight.w800)),
                SelectableText(details.trackingCode!, style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 1)),
              ]),
            ),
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
                    child: Text('${m.label} · ${formatLocalWhen(m.at)}${m.place == null ? '' : ' · ${m.place}'}'),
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
