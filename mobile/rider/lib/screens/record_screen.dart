import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../job_widgets.dart' show Heading;
import '../pages.dart';
import '../providers.dart';

/// How the rider did lately, in the figures our team sees too (docs/adr/0043-shop-and-rider-records.md), each with one
/// sentence that explains it.
class RecordScreen extends ConsumerStatefulWidget {
  const RecordScreen({super.key});

  @override
  ConsumerState<RecordScreen> createState() => _RecordScreenState();
}

class _RecordScreenState extends ConsumerState<RecordScreen> {
  int _days = 30;

  Future<void> _reload() => ref.refresh(recordProvider(_days).future).then((_) {}, onError: (_) {});

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('My record')),
    body: RefreshIndicator(
      onRefresh: _reload,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        children: [
          const Text('How your deliveries went. Our team sees the same figures.'),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            children: [
              for (final days in const [7, 30, 90])
                ChoiceChip(
                  label: Text('$days days'),
                  selected: days == _days,
                  onSelected: (_) => setState(() => _days = days),
                ),
            ],
          ),
          const SizedBox(height: 8),
          Loaded(ref.watch(recordProvider(_days)), onRetry: _reload, builder: _Figures.new),
        ],
      ),
    ),
  );
}

class _Figures extends StatelessWidget {
  const _Figures(this.record);
  final RiderRecord record;

  static String? _percent(double? rate) => rate == null ? null : '${(rate * 100).round()}%';

  static String? _minutes(double? minutes) => minutes == null
      ? null
      : minutes < 1
      ? 'Under 1 min'
      : '${minutes.round()} min';

  @override
  Widget build(BuildContext context) {
    final r = record;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Heading('Your deliveries'),
        _Figure('Delivered', '${r.delivered}', 'Orders and packages that you delivered in these days.'),
        _Figure(
          'On time',
          _percent(r.onTimeRate),
          'How often you were at the door in time; a shop that was slow does not count against you.',
        ),
        _Figure(
          'To the shop',
          _minutes(r.toShopMinutes),
          'How long you usually take to the shop after you accept a job.',
        ),
        _Figure(
          'Waiting at the shop',
          _minutes(r.waitAtShopMinutes),
          'How long you usually wait at the shop until you have the order.',
        ),
        const SizedBox(height: 16),
        const Heading('Your jobs'),
        _Figure('Jobs you took', _percent(r.acceptanceRate), switch (r.offers) {
          0 => 'How many of the jobs that we offer you, you take.',
          1 => 'We offered you one job in these days.',
          _ => 'You took ${r.accepted} of the ${r.offers} jobs that we offered you.',
        }),
        _Figure('Jobs you declined', '${r.declined}', 'Offers that you said no to.'),
        _Figure('Offers you missed', '${r.missed}', 'They ran out before you answered, while your app was open.'),
        _Figure('Jobs you gave back', '${r.handedBack}', 'You took them, and then you could not do them.'),
        _Figure(
          'Jobs that went to another rider',
          '${r.takenAway}',
          'You took them but did not get to the shop, so we called another rider.',
        ),
        if (r.reasons.isNotEmpty) ...[
          const SizedBox(height: 8),
          const Text('Your reasons for saying no or giving a job back', style: TextStyle(fontWeight: FontWeight.w800)),
          for (final reason in r.reasons)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text('${reason.text} · ${reason.count == 1 ? 'once' : '${reason.count} times'}'),
            ),
        ],
        const SizedBox(height: 16),
        const Heading('What people say'),
        _Figure('Your rating', r.ratingCount == 0 ? null : '★ ${r.rating.toStringAsFixed(1)}', switch (r.ratingCount) {
          0 => 'The stars that customers give you.',
          1 => 'From the one rating that a customer gave you so far, not only from these days.',
          _ => 'From all ${r.ratingCount} ratings that customers gave you so far, not only from these days.',
        }),
        _Figure(
          'Complaints',
          r.complaints == 0 ? 'None' : '${r.complaints}',
          r.complaints == 0 && r.delivered > 0
              ? 'No customer had a problem with how you brought their order. Well done!'
              : 'Times a customer told us that something was not right with how you brought their order.',
        ),
      ],
    );
  }
}

class _Figure extends StatelessWidget {
  const _Figure(this.title, this.value, this.sentence);
  final String title;

  /// Null while there is nothing to work it out from.
  final String? value;
  final String sentence;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return MergeSemantics(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              flex: 5,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: const TextStyle(fontWeight: FontWeight.w800)),
                  Text(sentence),
                ],
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              flex: 3,
              child: Text(
                value ?? 'No data yet',
                textAlign: TextAlign.end,
                style: value == null ? text.bodyMedium : text.titleLarge?.copyWith(fontWeight: FontWeight.w800),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
