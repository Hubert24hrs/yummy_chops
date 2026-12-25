import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart';
import '../cart/widgets/cart_widgets.dart' show SoftBanner, warningColor;

/// The words and the parts that show an order: on its page, and on the list of orders.

/// A package or a waybill: it was booked, no shop makes it, and it goes to somebody else.
bool isPackage(Order o) => o.parcel != null || o.waybill != null;

/// What an order is called: its shop, or who the package goes to.
String orderTitle(Order o) {
  if (o.waybill case final waybill?) return 'Waybill to ${waybill.recipient.name}';
  if (o.parcel case final parcel?) return 'Package to ${parcel.dropoff.name}';
  return o.restaurantName;
}

/// The steps of its timeline, in the words of its service; `progress.step` says which one it is at.
List<String> orderSteps(Order o) {
  switch (o.vertical) {
    case 'waybill':
      final own = o.progress?.steps ?? const <String>[];
      return own.isNotEmpty ? own : const ['Booked', 'At the hub', 'On the way', 'Arrived', 'Delivered'];
    case 'parcel':
      return const ['Booked', 'Rider found', 'Heading to pickup', 'On the way', 'Delivered'];
    default:
      final steps = serviceCopy(o.vertical).steps;
      return o.fulfillment == 'pickup' ? [...steps.take(3), 'Ready', 'Collected'] : steps;
  }
}

/// When it should be there, which the server keeps up to date, and what was promised first when it comes later. Null
/// when there is nothing to say: before it is paid (that time is only from the price check), once it is ready to
/// collect, the rider is outside or it is over, and for waybills, which take days (their card has the dates).
({String words, String at, String? was})? arrival(Order o) {
  final collect = o.fulfillment == 'pickup';
  final step = o.progress?.step ?? 0;
  final at = o.estimatedDeliveryAt;
  if (o.waybill != null || at == null || o.arrivedAtDoorAt != null || step < 1 || step > (collect ? 2 : 4)) return null;
  final promised = o.promisedDeliveryAt;
  return (
    words: collect ? 'Ready about' : 'Arrives about',
    at: formatLocalWhen(at),
    was: o.isLate && promised != null ? formatLocalWhen(promised) : null,
  );
}

/// The rider's name, as far as we have it.
String riderName(Order o) => o.rider?.name ?? o.riderName ?? 'Your rider';

/// What the rider who has the order is doing: "Musa is on the way to Ofada Hub".
String riderNews(Order o) {
  final rider = riderName(o);
  final parcel = o.parcel;
  if (o.status == 'rider_assigned') {
    final place = parcel == null ? o.restaurantName : 'the pickup';
    return o.arrivedAtShopAt == null ? '$rider is on the way to $place' : '$rider is at $place';
  }
  if (o.arrivedAtDoorAt != null) return '$rider is ${parcel == null ? 'outside' : 'at the drop-off'}';
  return '$rider is on the way to ${parcel?.dropoff.name ?? 'you'}';
}

/// A card of the order page.
class OrderCard extends StatelessWidget {
  const OrderCard({super.key, required this.children});
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(top: 12),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
    ),
  );
}

/// Why something the customer pressed did not work: the server's words, under the button. Nothing without one.
class ProblemText extends StatelessWidget {
  const ProblemText(this.problem, {super.key});
  final String? problem;

  @override
  Widget build(BuildContext context) {
    if (problem == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Semantics(
        liveRegion: true,
        child: Text(problem!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
      ),
    );
  }
}

/// The last refresh failed: the page keeps what it knew, and says what is wrong and from when that is.
class StaleNote extends StatelessWidget {
  const StaleNote({super.key, required this.error, required this.readAt, required this.onRetry});
  final Object error;
  final DateTime? readAt;
  final Future<void> Function() onRetry;

  @override
  Widget build(BuildContext context) => SoftBanner(
    icon: Icons.cloud_off_rounded,
    color: warningColor(context),
    actions: [TryAgainButton(onRetry)],
    child: Semantics(
      liveRegion: true,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('$error', style: const TextStyle(fontWeight: FontWeight.w700)),
          if (readAt != null) Text('What you see here is from ${formatLocalWhen(readAt)}.'),
        ],
      ),
    ),
  );
}

/// "Arrives about 2:20 PM", and what was promised before when it comes later. Nothing when there is no time to tell.
class ArrivalTime extends StatelessWidget {
  const ArrivalTime(this.order, {super.key, this.style});
  final Order order;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final eta = arrival(order);
    if (eta == null) return const SizedBox.shrink();
    return Text.rich(
      TextSpan(
        text: '${eta.words} ',
        children: [
          TextSpan(
            text: eta.at,
            style: const TextStyle(fontWeight: FontWeight.w800),
          ),
          if (eta.was != null)
            TextSpan(
              text: ' (was ${eta.was})',
              style: TextStyle(fontWeight: FontWeight.w400, color: Theme.of(context).colorScheme.onSurfaceVariant),
            ),
        ],
      ),
      style: style,
    );
  }
}

/// What is happening, in the server's words, and when it arrives.
class OrderHead extends StatelessWidget {
  const OrderHead({super.key, required this.order});
  final Order order;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final o = order;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          liveRegion: true, // a screen reader says the new state by itself
          child: Text(o.progress?.label ?? statusLabel(o.status), style: text.headlineSmall),
        ),
        Text('#${o.shortCode} · ${o.restaurantName}', style: text.bodySmall),
        if (arrival(o) != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: ArrivalTime(o, style: text.titleMedium),
          ),
      ],
    );
  }
}

/// The timeline: a bar for every step with its word under it, the step in progress marked. When the words don't fit
/// (large letters on a narrow phone), and for a screen reader, it is "Step 3 of 5": what is happening is said above, and
/// the word of a step in progress would sound as if it was done ("Accepted").
class OrderSteps extends StatelessWidget {
  const OrderSteps({super.key, required this.order});
  final Order order;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final small = Theme.of(context).textTheme.labelSmall;
    final steps = orderSteps(order);
    final step = order.progress?.step ?? 0;
    final at = math.min(step, steps.length - 1);
    final now = 'Step ${at + 1} of ${steps.length}';
    return Semantics(
      label: now,
      excludeSemantics: true,
      child: LayoutBuilder(
        builder: (context, box) {
          final room = box.maxWidth / steps.length - 4;
          final wordsFit = steps.every((word) => _widest(context, word, small) <= room);
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (var i = 0; i < steps.length; i++)
                    Expanded(
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 2),
                        child: Column(
                          children: [
                            SizedBox(
                              height: 14,
                              child: Row(
                                children: [
                                  Expanded(
                                    child: Container(
                                      height: 6,
                                      decoration: BoxDecoration(
                                        borderRadius: BorderRadius.circular(3),
                                        color: i < step
                                            ? scheme.secondary
                                            : i == step
                                            ? scheme.primary
                                            : scheme.outline,
                                      ),
                                    ),
                                  ),
                                  // Done: not only by its colour.
                                  if (i < step) Icon(Icons.check_rounded, size: 14, color: scheme.secondary),
                                ],
                              ),
                            ),
                            if (wordsFit)
                              Text(
                                steps[i],
                                textAlign: TextAlign.center,
                                style: i == at ? small?.copyWith(fontWeight: FontWeight.w800) : small,
                              ),
                          ],
                        ),
                      ),
                    ),
                ],
              ),
              if (!wordsFit) Text(now, style: const TextStyle(fontWeight: FontWeight.w700)),
            ],
          );
        },
      ),
    );
  }

  /// How wide the longest word of [text] is on this phone, with the size of letters that its owner has chosen.
  static double _widest(BuildContext context, String text, TextStyle? style) {
    final painter = TextPainter(
      text: TextSpan(
        text: text,
        style: style?.copyWith(fontWeight: FontWeight.w800),
      ),
      textDirection: TextDirection.ltr,
      textScaler: MediaQuery.textScalerOf(context),
    )..layout();
    final width = painter.minIntrinsicWidth;
    painter.dispose();
    return width;
  }
}

/// "What happened": everything about the order in the server's words, the newest first. Steps stand out; notes (a new
/// time, the rider at the shop) are quieter.
class OrderHistory extends ConsumerStatefulWidget {
  const OrderHistory({super.key, required this.order});
  final Order order;

  @override
  ConsumerState<OrderHistory> createState() => _OrderHistoryState();
}

class _OrderHistoryState extends ConsumerState<OrderHistory> {
  /// The last list the server gave. It stays when a later request fails: the page says that the connection is gone.
  List<OrderEvent>? _events;
  Object? _error;

  /// Which request the list is from: a slow answer must not replace a newer one.
  int _asked = 0, _shown = 0;
  bool _loading = false;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _load();
    // Not everything that happens changes the order, hence also the timer.
    _timer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (activeOrderStatuses.contains(widget.order.status)) _load();
    });
  }

  @override
  void didUpdateWidget(OrderHistory old) {
    super.didUpdateWidget(old);
    // It has changed, so something has happened. Without a list yet, every answer about the order is a reason to ask.
    if (old.order != widget.order || (_events == null && !_loading)) _load();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    final round = ++_asked;
    _loading = true;
    try {
      final events = await ref.read(apiProvider).orderEvents(widget.order.id);
      if (!mounted || round < _shown) return;
      _shown = round;
      setState(() {
        // Servers from before the words were added send lines without a text.
        _events = [
          for (final event in events.reversed)
            if (event.text.isNotEmpty) event,
        ];
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (round == _asked) _loading = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final events = _events;
    return OrderCard(
      children: [
        Semantics(
          header: true,
          child: const Text('What happened', style: TextStyle(fontWeight: FontWeight.w800)),
        ),
        const SizedBox(height: 6),
        if (events != null) ...[
          if (events.isEmpty) const Text('There is nothing to show yet.'),
          for (final event in events) _EventLine(event, newest: event == events.first),
        ] else if (_error != null) ...[
          Text('$_error'),
          const SizedBox(height: 8),
          TryAgainButton(_load),
        ] else
          const Center(
            child: Padding(padding: EdgeInsets.all(8), child: CircularProgressIndicator()),
          ),
      ],
    );
  }
}

class _EventLine extends StatelessWidget {
  const _EventLine(this.event, {required this.newest});
  final OrderEvent event;
  final bool newest;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final note = event.kind == 'note';
    return MergeSemantics(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SizedBox(
              width: 10,
              height: MediaQuery.textScalerOf(context).scale(20), // next to the first line, however large the letters
              child: Icon(Icons.circle, size: note ? 6 : 10, color: newest ? scheme.primary : scheme.outline),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    event.text,
                    style: note
                        ? TextStyle(color: scheme.onSurfaceVariant)
                        : const TextStyle(fontWeight: FontWeight.w700),
                  ),
                  Text(
                    formatLocalWhen(event.at),
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(color: scheme.onSurfaceVariant),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
