import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../handover_photo.dart';
import '../job_widgets.dart' show howItEnded;
import '../pages.dart';
import '../providers.dart';

/// The rider's last deliveries: when each one was, from where to which area, and what it paid. The customer's address and
/// number are gone from them.
class PastDeliveriesScreen extends ConsumerStatefulWidget {
  const PastDeliveriesScreen({super.key});

  @override
  ConsumerState<PastDeliveriesScreen> createState() => _PastDeliveriesScreenState();
}

class _PastDeliveriesScreenState extends ConsumerState<PastDeliveriesScreen> with ReadsAgain {
  @override
  void readAgain() => askAgain(ref, lastJobsProvider);

  Future<void> _reload() => ref.refresh(lastJobsProvider.future).then((_) {}, onError: (_) {});

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Past deliveries')),
    body: RefreshIndicator(
      onRefresh: _reload,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        children: [
          Loaded(
            ref.watch(lastJobsProvider),
            onRetry: _reload,
            builder: (jobs) {
              final past = jobs.where((job) => !_underWay.contains(job.status));
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (past.isEmpty) const Text('Nothing yet. Your deliveries show up here once they are done.'),
                  for (final job in past) _PastDelivery(job, key: ValueKey(job.id)),
                ],
              );
            },
          ),
        ],
      ),
    ),
  );
}

/// These have their own page while they last. An older server has them in the list too.
const _underWay = {'rider_assigned', 'picked_up', 'in_transit'};

class _PastDelivery extends StatelessWidget {
  const _PastDelivery(this.job, {super.key});
  final Order job;

  /// "Delivered · 25 Dec, 2:20 PM", or "Cancelled · picked up 25 Dec, 2:20 PM".
  String get _outcome => [
    howItEnded(job),
    if (job.deliveredAt != null)
      formatLocalWhen(job.deliveredAt)
    else if (job.pickedUpAt != null)
      'picked up ${formatLocalWhen(job.pickedUpAt)}',
  ].join(' · ');

  /// "From Jollof Junction to Lekki Phase 1". A package is collected in an area, not from a shop.
  String get _way {
    final from = job.parcel == null ? job.restaurantName : job.restaurantAddress ?? '';
    final to = job.deliveryAddress?.line1 ?? '';
    return [if (from.isNotEmpty) 'From $from', if (to.isNotEmpty) '${from.isEmpty ? 'To' : 'to'} $to'].join(' ');
  }

  @override
  Widget build(BuildContext context) {
    final done = const {'delivered', 'completed'}.contains(job.status);
    // One that ended early can pay a part or nothing: what is on our books for it, which an older server does not say.
    final paid = (done ? job.riderPayKobo : job.earnedKobo) ?? 0;
    final at = job.deliveredAt;
    final justNow = at != null && DateTime.now().difference(at) < const Duration(hours: 1);
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '${job.restaurantName} · #${job.shortCode}',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16),
            ),
            const SizedBox(height: 4),
            Text(_outcome),
            if (_way.isNotEmpty) Text(_way),
            if (paid > 0)
              Text(
                done || at != null ? 'You earned ${formatNaira(paid)}' : 'You were paid ${formatNaira(paid)} for it',
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
            // As long as the server takes one. At a hub nobody asks for it.
            if (justNow && !job.hubHandover) HandoverPhoto(orders: [job], delivered: true),
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: TextButton.icon(
                onPressed: () => context.push('/help/new?job=${Uri.encodeQueryComponent(job.id)}'),
                icon: const Icon(Icons.support_agent_rounded),
                label: const Text('Get help with this delivery'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
