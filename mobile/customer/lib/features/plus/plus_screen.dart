import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/payment_picker.dart';
import '../../widgets.dart' show ErrorRetry;
import '../orders/payment_watch.dart' show PaymentCheck;

/// Yummy Chops Plus: price and benefits, the customer's membership, joining and renewing.
class PlusScreen extends ConsumerStatefulWidget {
  const PlusScreen({super.key});

  @override
  ConsumerState<PlusScreen> createState() => _PlusScreenState();
}

class _PlusScreenState extends ConsumerState<PlusScreen> with WidgetsBindingObserver, PaymentReturn<PlusScreen> {
  bool _busy = false;
  ApiException? _problem;
  final _key = IdempotencyKey('plus');

  /// The end of the membership before they paid here. Paid for, it moves on: until then nobody pays twice.
  DateTime? _until;
  Timer? _again;

  PlusOverview? get _known => ref.read(plusProvider).only(ref.read(signedInUidProvider)).value;
  bool _isStarting(PlusOverview? p) => payment == PaymentCheck.succeeded && p?.membership?.paidThrough == _until;

  @override
  void initState() {
    super.initState();
    againWhenOpened(ref, plusProvider);
  }

  @override
  void dispose() {
    _again?.cancel();
    super.dispose();
  }

  /// Paid: the server makes the membership a moment later, so it is looked for some times.
  @override
  void paymentChecked() {
    ref.invalidate(plusProvider);
    var looks = 0;
    _again?.cancel();
    _again = Timer.periodic(const Duration(seconds: 2), (timer) {
      if (!_isStarting(_known) || ++looks > 15) {
        timer.cancel();
      } else if (!ref.read(plusProvider).isLoading) {
        ref.invalidate(plusProvider);
      }
    });
  }

  Future<void> _join() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _problem = null;
    });
    try {
      final res = await _key.send('plus', (key) => ref.read(apiProvider).subscribePlus(key));
      if (!mounted) return;
      _until = _known?.membership?.paidThrough;
      await openPaymentPage(res.payment);
    } on ApiException catch (e) {
      if (mounted) setState(() => _problem = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final plus = ref.watch(plusProvider).only(ref.watch(signedInUidProvider));
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Yummy Chops Plus')),
      body: plus.when(
        skipError: true,
        skipLoadingOnReload: true,
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(error: e, onRetry: () => ref.refresh(plusProvider.future).then((_) {}, onError: (_) {})),
        data: (p) {
          final m = p.membership;
          final canJoin = p.plan.enabled && (!p.member || (m?.canRenew ?? false));
          return ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 32), children: [
            Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                gradient: const LinearGradient(colors: [Color(0xFF3A1A0C), Color(0xFF7A2E12), Color(0xFFE0040B)]),
                borderRadius: BorderRadius.circular(20),
              ),
              child: DefaultTextStyle(
                style: const TextStyle(color: Colors.white),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Row(children: [
                    Icon(Icons.workspace_premium_rounded, color: Colors.white, size: 18),
                    SizedBox(width: 6),
                    Flexible(child: Text('Yummy Chops Plus', style: TextStyle(fontWeight: FontWeight.w700))),
                  ]),
                  const SizedBox(height: 4),
                  Text.rich(TextSpan(children: [
                    TextSpan(text: formatNaira(p.plan.priceKobo), style: const TextStyle(fontSize: 36, fontWeight: FontWeight.w900)),
                    TextSpan(text: ' / ${p.plan.periodDays} days', style: const TextStyle(fontWeight: FontWeight.w700)),
                  ])),
                  const Text('VAT included · renews only when you pay again', style: TextStyle(color: Colors.white70, fontSize: 12)),
                  const SizedBox(height: 12),
                  for (final b in p.plan.benefits)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 4),
                      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        const Icon(Icons.check_circle_rounded, color: Colors.white, size: 18),
                        const SizedBox(width: 8),
                        Expanded(child: Text(b)),
                      ]),
                    ),
                ]),
              ),
            ),
            if (p.member && m != null) ...[
              const SizedBox(height: 16),
              Card(
                key: const ValueKey('plus-member'),
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Member until ${m.paidThroughText}', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                    Text('${m.daysLeft == 1 ? '1 day' : '${m.daysLeft} days'} left · you\'ve saved ${formatNaira(m.savingsKobo)} so far'),
                    if (!m.canRenew) const Text('We remind you before it ends.'),
                  ]),
                ),
              ),
            ],
            if (!p.member && m?.status == 'expired')
              const Padding(padding: EdgeInsets.only(top: 12), child: Text('Your membership ended. Join again to get your benefits back.')),
            if (_isStarting(p))
              Padding(
                padding: const EdgeInsets.only(top: 20),
                child: Semantics(
                  liveRegion: true,
                  child: Text(
                    'Payment received. Your ${p.member ? 'new days are added' : 'membership starts'} in a moment.',
                    style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
                  ),
                ),
              )
            else if (canJoin) ...[
              const SizedBox(height: 20),
              Text(p.member ? 'Renew early' : 'Join Yummy Chops Plus', style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
              const SizedBox(height: 8),
              const HowToPay(),
              const SizedBox(height: 8),
              FilledButton(
                key: const ValueKey('plus-join'),
                onPressed: _busy ? null : _join,
                child: Text(_busy ? 'Please wait…' : '${p.member ? 'Renew' : 'Join'} for ${formatNaira(p.plan.priceKobo)}'),
              ),
              PaymentNote(payment),
              const SizedBox(height: 8),
              Text(
                '${p.member ? 'Your next ${p.plan.periodDays} days start when the current ones end.' : 'Benefits start once the payment is confirmed and last ${p.plan.periodDays} days.'} '
                'We remind you once before they end, and you renew by paying again. Days already paid are not refunded.',
                style: theme.textTheme.bodySmall,
              ),
            ],
            PayProblem(_problem, busy: _busy),
          ]);
        },
      ),
    );
  }
}
