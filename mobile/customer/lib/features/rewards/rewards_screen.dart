import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart' show ErrorRetry, WholeText, areYouSure;
import '../orders/order_parts.dart' show ProblemText;

/// Yummy points, voucher redemption, personal vouchers and the referral code.
class RewardsScreen extends ConsumerStatefulWidget {
  const RewardsScreen({super.key});

  @override
  ConsumerState<RewardsScreen> createState() => _RewardsScreenState();
}

class _RewardsScreenState extends ConsumerState<RewardsScreen> {
  final _code = TextEditingController();
  final _redeemKey = IdempotencyKey('redeem');
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    againWhenOpened(ref, rewardsProvider);
  }

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _run(Future<String> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final message = await action();
      if (!mounted) return;
      ref.invalidate(rewardsProvider);
      ref.invalidate(myVouchersProvider);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Asked first: one touch would take the points, and a voucher does not become points again.
  Future<void> _turnIn(RewardsRedeem rules, int steps) async {
    final (points, days) = (steps * rules.stepPoints, rules.validDays);
    final from = rules.minSubtotalKobo > 0 ? ' from ${formatNaira(rules.minSubtotalKobo)}' : '';
    final sure = await areYouSure(
      context,
      'Turn $points points into ${formatNaira(steps * rules.stepValueKobo)} off?',
      body: "A voucher for one order$from, valid ${days == 1 ? '1 day' : '$days days'}. It can't be turned back into points.",
      yes: 'Yes, get the voucher',
      loses: false,
    );
    if (sure) await _run(() => _redeem(points));
  }

  Future<String> _redeem(int points) async {
    final v = await _redeemKey.send(points, (key) => ref.read(apiProvider).redeemPoints(points, key));
    return 'Your ${formatNaira(v.valueKobo)} voucher ${v.code} is ready. Pick it at checkout.';
  }

  Future<String> _apply() async {
    final v = await ref.read(apiProvider).applyReferral(_code.text.trim());
    _code.clear();
    return v == null ? 'Code applied.' : 'Welcome! ${formatNaira(v.valueKobo)} off your first order is waiting at checkout.';
  }

  @override
  Widget build(BuildContext context) {
    final rewards = ref.watch(rewardsProvider).only(ref.watch(signedInUidProvider));
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Rewards')),
      body: rewards.when(
        skipError: true,
        skipLoadingOnReload: true,
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(error: e, onRetry: () => ref.refresh(rewardsProvider.future).then((_) {}, onError: (_) {})),
        data: (r) {
          final steps = r.redeem.enabled ? (r.redeem.redeemablePoints ~/ r.redeem.stepPoints).clamp(0, 10) : 0;
          final invitation = r.referral;
          return ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 32), children: [
            Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                gradient: const LinearGradient(colors: [Color(0xFF6B2410), Color(0xFF3A0D05)]),
                borderRadius: BorderRadius.circular(20),
              ),
              child: DefaultTextStyle(
                style: const TextStyle(color: Colors.white),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Text('Yummy points', style: TextStyle(fontWeight: FontWeight.w700)),
                  Text('${r.points}', style: const TextStyle(fontSize: 40, fontWeight: FontWeight.w900)),
                  // While our team has switched the points off, nothing is promised that the server refuses.
                  Text(r.redeem.enabled
                      ? 'Worth ${formatNaira(r.pointsValueKobo)} · ${_earning(r.earn)}'
                      : 'Yummy points are not available right now.'),
                  if (steps == 0 && r.redeem.enabled)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text('${r.redeem.pointsToNext} more points to your next ${formatNaira(r.redeem.stepValueKobo)} voucher'),
                    ),
                ]),
              ),
            ),
            if (steps > 0) ...[
              const SizedBox(height: 16),
              Text('Turn points into a voucher', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              Wrap(spacing: 8, runSpacing: 4, children: [
                for (var i = 1; i <= steps; i++)
                  ActionChip(
                    key: ValueKey('redeem-${i * r.redeem.stepPoints}'),
                    label: Text('${i * r.redeem.stepPoints} points → ${formatNaira(i * r.redeem.stepValueKobo)}'),
                    onPressed: _busy ? null : () => _turnIn(r.redeem, i),
                  ),
              ]),
            ],
            if (r.vouchers.isNotEmpty) ...[
              const SizedBox(height: 16),
              Text('Your vouchers', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              for (final v in r.vouchers)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.local_offer_rounded),
                  title: Text('${formatNaira(v.valueKobo)} off · ${v.code}', style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('${v.description} · orders from ${formatNaira(v.minSubtotalKobo)}'),
                ),
            ],
            if (invitation.enabled) ...[
              const SizedBox(height: 16),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Invite friends', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                    if (invitation.terms.isNotEmpty)
                      Text(invitation.terms)
                    else if (invitation.friendGetsKobo > 0 && invitation.youGetKobo > 0) // a server from before the terms
                      Text('Friends get ${formatNaira(invitation.friendGetsKobo)} off their first order; you get '
                          '${formatNaira(invitation.youGetKobo)} when it\'s delivered.'),
                    const SizedBox(height: 8),
                    Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
                      SelectableText(invitation.code,
                          key: const ValueKey('referral-code'),
                          style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900, letterSpacing: 3)),
                      FilledButton.tonalIcon(
                        onPressed: () async {
                          await Clipboard.setData(ClipboardData(text: invitation.shareText));
                          if (context.mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Copied. Paste it in a chat with friends.')));
                          }
                        },
                        icon: const Icon(Icons.copy_rounded, size: 18),
                        label: const Text('Copy invite'),
                      ),
                    ]),
                    if (invitation.friendsRewarded case final n when n > 0)
                      Text('${n == 1 ? '1 friend has' : '$n friends have'} ordered with your code.'),
                  ]),
                ),
              ),
            ],
            if (invitation.canApply) ...[
              const SizedBox(height: 16),
              Text('Got a friend\'s code?', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              Row(children: [
                Expanded(
                  child: TextField(controller: _code, textCapitalization: TextCapitalization.characters, decoration: const InputDecoration(label: WholeText('Referral code'))),
                ),
                const SizedBox(width: 8),
                FilledButton(onPressed: _busy ? null : () => _run(_apply), child: const Text('Apply')),
              ]),
            ],
            ProblemText(_error),
            if (r.history.isNotEmpty) ...[
              const SizedBox(height: 16),
              Text('History', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              for (final e in r.history)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  dense: true,
                  title: Text(_what(e)),
                  subtitle: Text(formatLagosDateTime(e.at)),
                  onTap: e.orderId == null ? null : () => context.push('/orders/${e.orderId}'),
                  trailing: Text('${e.points > 0 ? '+' : ''}${e.points}', style: const TextStyle(fontWeight: FontWeight.w800)),
                ),
            ],
          ]);
        },
      ),
    );
  }
}

/// "Order completed · #AB12CD from Mama Put". An older server does not say which order it was, and a package has no shop.
String _what(PointsEntry e) {
  final order = [if (e.orderCode != null) ' · #${e.orderCode}', if (e.shop != null) ' from ${e.shop}'].join();
  return switch (e.kind) { 'earned' => 'Order completed$order', 'redeemed' => 'Voucher ${e.voucherCode ?? ''}', _ => 'Refund$order' };
}

/// "1 point per ₦100 on completed orders (2× with Yummy Chops Plus, that's you)", with the numbers of the settings.
String _earning(RewardsEarn earn) {
  final n = earn.pointsPer100Naira;
  final plus = earn.plusMultiplier > 1
      ? ' (${earn.plusMultiplier}× with Yummy Chops Plus${earn.member ? ', that\'s you' : ''})'
      : '';
  return '$n ${n == 1 ? 'point' : 'points'} per ₦100 on completed orders$plus';
}
