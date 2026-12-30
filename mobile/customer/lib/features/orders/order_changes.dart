import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../cart/widgets/cart_widgets.dart' show warningColor;
import 'order_forms.dart';
import 'order_parts.dart';

/// What is sold out after the shop took the order (ADR-0046): the customer chooses what happens, and what was decided
/// stays readable.

/// Whether the shop waits for this customer to choose.
bool isWaitingForChoice(Order o) => o.changes.any((c) => c.isWaiting);

/// "Please choose", next to an order in a list.
class PleaseChooseMark extends StatelessWidget {
  const PleaseChooseMark({super.key});

  @override
  Widget build(BuildContext context) {
    final amber = warningColor(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: amber.withValues(alpha: .14),
        border: Border.all(color: amber),
        borderRadius: BorderRadius.circular(GmRadius.pill),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.help_outline_rounded, size: 16, color: amber),
          const SizedBox(width: 6),
          const Flexible(
            child: Text('Please choose', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 12)),
          ),
        ],
      ),
    );
  }
}

/// The questions that wait for the customer, above everything else on the page: one button for each answer that the
/// server takes. What became of one is said in the same place, also when it was decided somewhere else in the meantime.
class SoldOutQuestions extends ConsumerStatefulWidget {
  const SoldOutQuestions({super.key, required this.order});
  final Order order;

  @override
  ConsumerState<SoldOutQuestions> createState() => _SoldOutQuestionsState();
}

/// One answer at a time, also when there are two questions: each answer changes what the others pay back.
class _SoldOutQuestionsState extends ConsumerState<SoldOutQuestions> with OneAtATime {
  /// Every question that was open while the page was: its outcome is news.
  final _asked = <String>{};

  /// The order as the last answer left it, until the page has read it again.
  Order? _answered;

  /// The question that was answered last, and with what: once it is really on its way.
  String? _about, _sending;

  /// For the minutes that are left.
  Timer? _clock;

  Order get _order => _answered ?? widget.order;
  Iterable<OrderChange> _open(Order o) => o.changes.where((c) => c.isWaiting);

  @override
  void initState() {
    super.initState();
    _asked.addAll(_open(widget.order).map((c) => c.id));
    _clock = Timer.periodic(const Duration(seconds: 10), (_) {
      if (_open(_order).isNotEmpty) setState(() {});
    });
  }

  @override
  void didUpdateWidget(SoldOutQuestions old) {
    super.didUpdateWidget(old);
    if (old.order != widget.order) _answered = null;
    final fresh = [
      for (final c in _open(_order))
        if (_asked.add(c.id)) c,
    ];
    // They may be further down the page, where they would not see it, and it does not wait for ever.
    if (fresh.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(Scrollable.ensureVisible(context, duration: const Duration(milliseconds: 300)));
      });
    }
  }

  @override
  void dispose() {
    _clock?.cancel();
    super.dispose();
  }

  void _answer(OrderChange about, ChangeChoice choice) {
    if (busy) return;
    _about = about.id;
    _sending = null;
    change(widget.order.id, (api) async {
      if (choice.answer == 'cancel_order' && !await _isSure(choice.refundKobo)) return;
      setState(() => _sending = choice.answer);
      final after = await api.answerChange(widget.order.id, about.id, choice.answer);
      if (mounted) setState(() => _answered = after);
    });
  }

  /// The whole order goes, so they are asked once more.
  Future<bool> _isSure(int refundKobo) async {
    final scheme = Theme.of(context).colorScheme;
    final sure = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        scrollable: true,
        title: const Text('Cancel the whole order?'),
        content: Text(
          'Everything in order #${widget.order.shortCode} will be cancelled'
          '${refundKobo > 0 ? ', and ${formatNaira(refundKobo)} is paid back' : ''}. This cannot be undone.',
        ),
        actions: [
          TextButton(onPressed: () => closeSheet(context, false), child: const Text('Go back')),
          FilledButton(
            key: const ValueKey('confirm-cancel-all'),
            style: FilledButton.styleFrom(backgroundColor: scheme.error, foregroundColor: scheme.onError),
            onPressed: () => closeSheet(context),
            child: const Text('Yes, cancel the order'),
          ),
        ],
      ),
    );
    return (sure ?? false) && mounted;
  }

  @override
  Widget build(BuildContext context) {
    final o = _order;
    // An order that was called off says so itself.
    final news = o.cancellation != null
        ? const <OrderChange>[]
        : [
            for (final c in o.changes)
              if (!c.isWaiting && _asked.contains(c.id) && c.text.isNotEmpty) c,
          ];
    final open = _open(o).toList();
    if (news.isEmpty && open.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final c in news)
            Semantics(
              liveRegion: true,
              child: _ChangeLine(c, style: const TextStyle(fontWeight: FontWeight.w700)),
            ),
          for (final c in open)
            _Question(
              c,
              sending: busy && _about == c.id ? _sending : null,
              onAnswer: busy ? null : (choice) => _answer(c, choice),
              problem: _about == c.id ? problem : null,
            ),
        ],
      ),
    );
  }
}

class _Question extends StatelessWidget {
  const _Question(this.change, {required this.onAnswer, required this.sending, required this.problem});
  final OrderChange change;

  /// Null while an answer is on its way.
  final void Function(ChangeChoice choice)? onAnswer;

  /// The answer that is on its way.
  final String? sending;
  final String? problem;

  /// Null for an answer that this app does not know.
  String? _words(String answer) => switch (answer) {
    'accept' when change.replacement != null => 'Take the ${change.replacement!.name}',
    'remove' => 'Leave it out',
    'cancel_order' => 'Cancel the order',
    _ => null,
  };

  /// By the clock of this phone, which may be wrong: minutes that can't be true are left out. When the time is really
  /// over, only the server knows.
  String? _minutesLeft() {
    final until = change.answerBy, from = change.askedAt;
    if (until == null || from == null) return null;
    int minutes(DateTime since) => (until.difference(since).inSeconds / 60).ceil();
    final left = minutes(DateTime.now());
    if (left < 1 || left > minutes(from)) return null;
    return left == 1 ? '1 minute left' : '$left minutes left';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final c = change;
    final amber = warningColor(context);
    final offer = c.replacement;
    final left = _minutesLeft();
    return Card(
      margin: const EdgeInsets.only(top: 8),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(GmRadius.lg),
        side: BorderSide(color: amber, width: 2),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Semantics(
              liveRegion: true, // a screen reader says it by itself: it does not wait for ever
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Icon(Icons.help_outline_rounded, color: amber),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Semantics(
                          header: true,
                          child: Text(
                            'Please choose',
                            style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800),
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(c.text, style: const TextStyle(fontWeight: FontWeight.w700)),
                  if (offer != null && offer.selectionLabels.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text('${offer.name}: ${offer.selectionLabels.join(' · ')}'),
                    ),
                  if ((c.note ?? '').isNotEmpty)
                    Padding(padding: const EdgeInsets.only(top: 6), child: Text('The shop says: ${c.note}')),
                  if (c.allergies.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Icon(Icons.warning_amber_rounded, color: theme.colorScheme.error),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              'Contains or may contain: ${c.allergies.join(', ')}',
                              style: TextStyle(color: theme.colorScheme.error, fontWeight: FontWeight.w800),
                            ),
                          ),
                        ],
                      ),
                    ),
                  // Why it can't be left out.
                  if (c.choices.isNotEmpty && !c.choices.any((x) => x.answer == 'remove'))
                    const Padding(
                      padding: EdgeInsets.only(top: 6),
                      child: Text('It is the only thing left in your order.'),
                    ),
                ],
              ),
            ),
            if (c.answerBy != null)
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Icon(Icons.schedule_rounded, size: 20),
                    const SizedBox(width: 8),
                    Expanded(child: Text(['Please choose until ${formatLocalWhen(c.answerBy)}', ?left].join(' · '))),
                  ],
                ),
              ),
            for (final choice in c.choices)
              if (_words(choice.answer) case final words?)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: _AnswerButton(
                    words: sending == choice.answer ? 'Sending…' : words,
                    refundKobo: choice.refundKobo,
                    filled: choice.answer == 'accept',
                    onPressed: onAnswer == null ? null : () => onAnswer!(choice),
                  ),
                ),
            ProblemText(problem),
          ],
        ),
      ),
    );
  }
}

/// What it does, and under it what comes back.
class _AnswerButton extends StatelessWidget {
  const _AnswerButton({required this.words, required this.refundKobo, required this.filled, required this.onPressed});
  final String words;
  final int refundKobo;
  final bool filled;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final child = Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        children: [
          Text(
            words,
            textAlign: TextAlign.center,
            style: const TextStyle(fontWeight: FontWeight.w800),
          ),
          if (refundKobo > 0)
            Text(
              '${formatNaira(refundKobo)} back',
              textAlign: TextAlign.center,
              style: const TextStyle(fontWeight: FontWeight.w400),
            ),
        ],
      ),
    );
    return filled
        ? FilledButton(onPressed: onPressed, child: child)
        : OutlinedButton(onPressed: onPressed, child: child);
  }
}

/// What became of the things that were sold out, under the things of the order. It stays there.
class DecidedChanges extends StatelessWidget {
  const DecidedChanges({super.key, required this.order});
  final Order order;

  @override
  Widget build(BuildContext context) {
    final muted = TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final c in order.changes)
          if (!c.isWaiting && c.text.isNotEmpty) _ChangeLine(c, style: muted),
      ],
    );
  }
}

class _ChangeLine extends StatelessWidget {
  const _ChangeLine(this.change, {this.style});
  final OrderChange change;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final icon = switch (change.state) {
      'accepted' => Icons.swap_horiz_rounded,
      'removed' => Icons.remove_circle_outline_rounded,
      'order_cancelled' => Icons.cancel_outlined,
      _ => Icons.check_circle_outline_rounded,
    };
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 20, color: Theme.of(context).colorScheme.onSurfaceVariant),
          const SizedBox(width: 8),
          Expanded(child: Text(change.text, style: style)),
        ],
      ),
    );
  }
}
