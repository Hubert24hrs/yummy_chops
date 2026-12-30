import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../job_widgets.dart' show OneAtATime, ProblemNote, teller;
import '../pages.dart';
import '../providers.dart';

const minimumWithdrawalKobo = 100000; // ₦1,000 — enforced by the API as well

class EarningsScreen extends ConsumerStatefulWidget {
  const EarningsScreen({super.key});

  @override
  ConsumerState<EarningsScreen> createState() => _EarningsScreenState();
}

class _EarningsScreenState extends ConsumerState<EarningsScreen> with ReadsAgain, OneAtATime {
  @override
  void readAgain() => askAgain(ref, earningsProvider);

  final _key = IdempotencyKey('payout');
  bool _asked = false; // for a withdrawal, on this page

  void _withdraw(Earnings e) {
    if (!takesPress) return;
    setState(() => _asked = false);
    once(null, tell: teller(context), (api) async {
      try {
        await _key.send(e.availableKobo, (key) => api.requestPayout(e.availableKobo, key));
      } on ApiException {
        if (mounted) unawaited(_reload());
        rethrow;
      }
      if (!mounted) return;
      setState(() => _asked = true);
      await _reload(); // until then the button still has the old amount
    });
  }

  Future<void> _editBank() async {
    final saved = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => const _BankSheet(),
    );
    if (saved != true || !mounted) return;
    setState(() {
      _asked = false;
      problem = null;
    });
  }

  /// The dashboard goes on trying by itself, so an answer can take long: nobody waits for it here.
  Future<void> _reload() => ref
      .refresh(earningsProvider.future)
      .timeout(const Duration(seconds: 10))
      .then((_) {}, onError: (_) {});

  @override
  Widget build(BuildContext context) {
    final earnings = ref.watch(earningsProvider);
    final theme = Theme.of(context);
    final payouts = earnings.value?.payouts ?? const <RiderPayout>[];
    return Scaffold(
      appBar: AppBar(title: const Text('Earnings')),
      body: RefreshIndicator(
        onRefresh: _reload,
        child: ListView(physics: const AlwaysScrollableScrollPhysics(), padding: const EdgeInsets.all(16), children: [
          Loaded(earnings, onRetry: _reload, builder: _toWithdraw),
          const SizedBox(height: 16),
          Card(
            margin: EdgeInsets.zero,
            clipBehavior: Clip.antiAlias,
            child: ListTile(
              leading: const Icon(Icons.history_rounded),
              title: const Text('Past deliveries'),
              subtitle: const Text('When they were, and what each one paid'),
              trailing: const Icon(Icons.chevron_right_rounded),
              onTap: () => context.push('/past-deliveries'),
            ),
          ),
          if (payouts.isNotEmpty) ...[
            const SizedBox(height: 24),
            Text('Withdrawals', style: theme.textTheme.titleMedium),
            for (final p in payouts) _PayoutTile(p),
          ],
        ]),
      ),
    );
  }

  Widget _toWithdraw(Earnings e) {
    final theme = Theme.of(context);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('Available to withdraw', style: theme.textTheme.bodyMedium),
      Text(formatNaira(e.availableKobo), style: theme.textTheme.headlineLarge),
      const SizedBox(height: 8),
      Text('Balance ${formatNaira(e.balanceKobo)} · pending withdrawals ${formatNaira(e.pendingPayoutsKobo)}'),
      Text('Last 7 days ${formatNaira(e.earnedLast7DaysKobo)} · '
          '${e.deliveriesCompleted} ${e.deliveriesCompleted == 1 ? 'delivery' : 'deliveries'} in all'),
      const SizedBox(height: 12),
      _BankCard(bank: e.bank, onChange: _editBank),
      const SizedBox(height: 12),
      FilledButton(
        onPressed: busy || e.availableKobo < minimumWithdrawalKobo
            ? null
            // Nowhere to pay it yet: once the account is added they see whose it is, and ask again.
            : () => e.bank == null ? _editBank() : _withdraw(e),
        child: Text('Withdraw ${formatNaira(e.availableKobo)}'),
      ),
      if (e.availableKobo < minimumWithdrawalKobo)
        Padding(padding: const EdgeInsets.only(top: 8), child: Text('Minimum withdrawal is ${formatNaira(minimumWithdrawalKobo)}', style: theme.textTheme.bodySmall)),
      if (_asked)
        Padding(
          padding: const EdgeInsets.only(top: 12),
          child: Semantics(
            liveRegion: true,
            child: const Text('Withdrawal requested. We pay it into your bank account once finance has checked it.'),
          ),
        ),
      if (problem case final text?) ProblemNote(text),
    ]);
  }
}

/// Where withdrawals are paid: the bank, the last digits, and the name the bank has on the account.
class _BankCard extends StatelessWidget {
  const _BankCard({required this.bank, required this.onChange});
  final RiderBank? bank;
  final VoidCallback onChange;

  @override
  Widget build(BuildContext context) => Card(
        margin: EdgeInsets.zero,
        child: ListTile(
          leading: const Icon(Icons.account_balance_rounded),
          title: Text(bank == null ? 'No bank account yet' : bank!.accountName),
          subtitle: Text(bank == null ? 'Add the account we should pay you into.' : '${bank!.bankName} · ending ${bank!.accountLast4}'),
          trailing: TextButton(
            key: const ValueKey('change-bank'),
            onPressed: onChange,
            child: Text(bank == null ? 'Add' : 'Change'),
          ),
        ),
      );
}

class _PayoutTile extends StatelessWidget {
  const _PayoutTile(this.payout);
  final RiderPayout payout;

  @override
  Widget build(BuildContext context) {
    final (icon, label) = switch (payout.status) {
      'paid' => (Icons.check_circle_rounded, 'Paid'),
      'rejected' || 'failed' => (Icons.cancel_rounded, 'Not paid: the money is back in your balance'),
      _ => (Icons.schedule_rounded, 'Being checked'),
    };
    final into = payout.accountLast4 == null || payout.bankName == null ? '' : ' · ${payout.bankName} ending ${payout.accountLast4}';
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: Icon(icon),
      title: Text(formatNaira(payout.amountKobo)),
      subtitle: Text('$label · ${formatLagosDateTime(payout.paidAt ?? payout.requestedAt)}$into'),
    );
  }
}

/// Asks for the rider's bank and account number, and checks them with the bank.
class _BankSheet extends ConsumerStatefulWidget {
  const _BankSheet();

  @override
  ConsumerState<_BankSheet> createState() => _BankSheetState();
}

class _BankSheetState extends ConsumerState<_BankSheet> with OneAtATime {
  final _number = TextEditingController();
  late Future<List<BankOption>> _banks = ref.read(apiProvider).riderBanks();
  BankOption? _bank;

  @override
  void dispose() {
    _number.dispose();
    super.dispose();
  }

  void _save() {
    final bank = _bank;
    if (bank == null || _number.text.length != 10) {
      setState(() => problem = bank == null ? 'Choose your bank' : 'The account number has 10 digits');
      return;
    }
    final app = ProviderScope.containerOf(context, listen: false);
    once(null, tell: teller(context), (api) async {
      await api.saveRiderBank(bank.code, _number.text);
      app.invalidate(earningsProvider);
      if (mounted && onTop) Navigator.pop(context, true); // else it would close the page below
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(20, 0, 20, 20 + MediaQuery.viewInsetsOf(context).bottom),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('Where should we pay you?', style: theme.textTheme.titleLarge),
        const SizedBox(height: 4),
        const Text('Use a bank account in your own name. We check it with the bank.'),
        const SizedBox(height: 16),
        FutureBuilder<List<BankOption>>(
          future: _banks,
          builder: (context, snapshot) {
            if (snapshot.hasError) {
              return TextButton(
                onPressed: () => setState(() => _banks = ref.read(apiProvider).riderBanks()),
                child: const Text("We couldn't load the banks. Try again"),
              );
            }
            if (!snapshot.hasData) return const LinearProgressIndicator();
            return DropdownMenu<BankOption>(
              key: const ValueKey('bank'),
              label: const Text('Bank'),
              expandedInsets: EdgeInsets.zero,
              enableFilter: true, // a long list: type a few letters to find yours, or its short name
              filterCallback: (all, typed) {
                final words = typed.trim().toLowerCase();
                return [
                  for (final entry in all)
                    if ([entry.label, ...entry.value.also].any((name) => name.toLowerCase().contains(words))) entry
                ];
              },
              requestFocusOnTap: true,
              menuHeight: 280,
              onSelected: (bank) => setState(() => _bank = bank),
              dropdownMenuEntries: [for (final b in snapshot.data!) DropdownMenuEntry(value: b, label: b.name)],
            );
          },
        ),
        const SizedBox(height: 12),
        TextField(
          key: const ValueKey('account-number'),
          controller: _number,
          keyboardType: TextInputType.number,
          maxLength: 10,
          inputFormatters: [FilteringTextInputFormatter.digitsOnly],
          decoration: const InputDecoration(labelText: 'Account number (10 digits)', counterText: ''),
        ),
        if (problem case final text?) ProblemNote(text),
        const SizedBox(height: 16),
        FilledButton(key: const ValueKey('save-bank'), onPressed: busy ? null : _save, child: const Text('Save')),
      ]),
    );
  }
}
