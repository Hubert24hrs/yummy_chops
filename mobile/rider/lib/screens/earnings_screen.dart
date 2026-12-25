import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../providers.dart';

const minimumWithdrawalKobo = 100000; // ₦1,000 — enforced by the API as well

class EarningsScreen extends ConsumerStatefulWidget {
  const EarningsScreen({super.key});

  @override
  ConsumerState<EarningsScreen> createState() => _EarningsScreenState();
}

class _EarningsScreenState extends ConsumerState<EarningsScreen> {
  final _key = IdempotencyKey('payout');
  bool _busy = false;
  String? _message;

  Future<void> _withdraw(Earnings e) async {
    if (e.bank == null && !await _editBank()) return; // nowhere to pay it yet
    if (e.bank == null) return; // the account was just added: they see whose it is, then ask again
    setState(() => _busy = true);
    String message;
    try {
      await _key.send(e.availableKobo, (key) => ref.read(apiProvider).requestPayout(e.availableKobo, key));
      message = 'Withdrawal requested. We pay it into your bank account once finance has checked it.';
    } on ApiException catch (err) {
      message = err.message;
    }
    if (!mounted) return;
    ref.invalidate(earningsProvider);
    setState(() {
      _busy = false;
      _message = message;
    });
  }

  /// Asks for the bank account; true once one is saved.
  Future<bool> _editBank() async {
    final saved = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => const _BankSheet(),
    );
    if (saved == true && mounted) {
      ref.invalidate(earningsProvider);
      setState(() => _message = null);
    }
    return saved == true;
  }

  @override
  Widget build(BuildContext context) {
    final earnings = ref.watch(earningsProvider);
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Earnings')),
      body: earnings.when(
        skipLoadingOnRefresh: true,
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(child: Text('$e')),
        data: (e) => ListView(padding: const EdgeInsets.all(16), children: [
          Text('Available to withdraw', style: theme.textTheme.bodyMedium),
          Text(formatNaira(e.availableKobo), style: theme.textTheme.headlineLarge),
          const SizedBox(height: 8),
          Text('Balance ${formatNaira(e.balanceKobo)} · pending withdrawals ${formatNaira(e.pendingPayoutsKobo)}'),
          Text('Last 7 days ${formatNaira(e.earnedLast7DaysKobo)} · ${e.deliveriesCompleted} deliveries in all'),
          if (e.cashHeldKobo > 0)
            Card(
              color: const Color(0xFFFFF4D6),
              margin: const EdgeInsets.only(top: 12),
              child: ListTile(
                leading: const Icon(Icons.payments_rounded),
                title: Text('Cash you are holding: ${formatNaira(e.cashHeldKobo)}', style: const TextStyle(fontWeight: FontWeight.w800)),
                subtitle: const Text(
                  'Collected at the door. Hand it in at the hub or by bank transfer; until then it is deducted before withdrawals.',
                ),
              ),
            ),
          const SizedBox(height: 12),
          _BankCard(bank: e.bank, onChange: _editBank),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: _busy || e.availableKobo < minimumWithdrawalKobo ? null : () => _withdraw(e),
            child: Text('Withdraw ${formatNaira(e.availableKobo)}'),
          ),
          if (e.availableKobo < minimumWithdrawalKobo)
            Padding(padding: const EdgeInsets.only(top: 8), child: Text('Minimum withdrawal is ${formatNaira(minimumWithdrawalKobo)}', style: theme.textTheme.bodySmall)),
          if (_message != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_message!)),
          if (e.payouts.isNotEmpty) ...[
            const SizedBox(height: 24),
            Text('Withdrawals', style: theme.textTheme.titleMedium),
            for (final p in e.payouts) _PayoutTile(p),
          ],
        ]),
      ),
    );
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

class _BankSheetState extends ConsumerState<_BankSheet> {
  final _number = TextEditingController();
  late Future<List<BankOption>> _banks = ref.read(apiProvider).riderBanks();
  BankOption? _bank;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _number.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final bank = _bank;
    if (bank == null || _number.text.length != 10) {
      setState(() => _error = bank == null ? 'Choose your bank' : 'The account number has 10 digits');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(apiProvider).saveRiderBank(bank.code, _number.text);
      if (mounted) Navigator.pop(context, true);
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.message;
        });
      }
    }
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
              enableFilter: true, // a long list: type a few letters to find yours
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
        if (_error != null)
          Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
        const SizedBox(height: 16),
        FilledButton(key: const ValueKey('save-bank'), onPressed: _busy ? null : _save, child: const Text('Save')),
      ]),
    );
  }
}
