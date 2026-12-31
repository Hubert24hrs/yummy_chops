import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart';
import '../cart/widgets/cart_widgets.dart' show successColor, warningColor;
import 'order_forms.dart';
import 'order_parts.dart';

/// Whether an order says that money goes back to the customer.
bool expectsRefund(Order o) {
  const goingBack = {'refund_pending', 'partially_refunded', 'refunded'};
  return o.refundTotalKobo > 0 ||
      goingBack.contains(o.status) ||
      goingBack.contains(o.payment.status) ||
      o.changes.any((c) => c.refundKobo > 0);
}

/// What goes back to the customer for an order, one card per refund. When and where to is only said by the server's
/// text. They move on without the order, which is not read any more once it is over: they look again by themselves.
class RefundCards extends ConsumerStatefulWidget {
  const RefundCards({super.key, required this.orderId, this.expected = false, this.late = false, this.news});
  final String orderId;

  /// It is known that money goes back: a list that can't be read is missed then.
  final bool expected;

  /// They may have paid too late, or twice. That money goes back by itself, but the server only writes it down a moment
  /// after the payment: an empty list is asked for again some times after each of the [news].
  final bool late;

  /// What they belong to, as it was read last: when it changes, there may be another refund.
  final Object? news;

  @override
  ConsumerState<RefundCards> createState() => _RefundCardsState();
}

class _RefundCardsState extends ConsumerState<RefundCards> with WidgetsBindingObserver {
  /// What the server said when a bank account was sent, until the list is read again.
  final _sent = <String, CustomerRefund>{};
  Timer? _timer;

  /// How often an empty list was asked for again since the last news.
  int _looked = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _timer = Timer.periodic(const Duration(seconds: 30), (_) {
      final refunds = ref.read(refundsProvider(widget.orderId));
      if (refunds.isLoading) return; // a slow answer is waited for
      final list = refunds.value ?? const [];
      final movesOn = list.any((r) => r.status != 'paid_back' && r.status != 'declined');
      final missing = list.isEmpty && (widget.expected || widget.late && _looked++ < 4);
      if (refunds.hasError || movesOn || missing) _readAgain();
    });
  }

  @override
  void didUpdateWidget(RefundCards old) {
    super.didUpdateWidget(old);
    if (old.news != widget.news) {
      _looked = 0;
      // Not while the page is being built.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _readAgain();
      });
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _readAgain();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    super.dispose();
  }

  void _readAgain() => ref.invalidate(refundsProvider(widget.orderId));

  Future<void> _addBank(CustomerRefund refund) async {
    final messenger = ScaffoldMessenger.of(context);
    final sheet = _BankSheet(
      orderId: widget.orderId,
      refund: refund,
      onSent: (now) {
        if (mounted) setState(() => _sent[now.id] = now);
      },
    );
    if (await openSheet(context, sheet)) messenger.showSnackBar(const SnackBar(content: Text('Sent')));
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(refundsProvider(widget.orderId), (_, now) {
      if (!now.isLoading && !now.hasError) _sent.clear();
    });
    final refunds = ref.watch(refundsProvider(widget.orderId));
    final list = refunds.value;
    if (list == null) {
      if (!widget.expected) return const SizedBox.shrink();
      return OrderCard(
        children: refunds.hasError
            ? [
                const Text('Your refund', style: TextStyle(fontWeight: FontWeight.w800)),
                Text('${refunds.error}'),
                const SizedBox(height: 10),
                TryAgainButton(() => ref.refresh(refundsProvider(widget.orderId).future).then((_) {}, onError: (_) {})),
              ]
            : const [Center(child: CircularProgressIndicator())],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final refund in list.map((r) => _sent[r.id] ?? r))
          _RefundCard(refund, key: ValueKey(refund.id), onAddBank: () => _addBank(refund)),
      ],
    );
  }
}

/// How much goes back, and how far it is.
class RefundHead extends StatelessWidget {
  const RefundHead({super.key, required this.amountKobo, required this.status});
  final int amountKobo;
  final String status;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final mark = switch (status) {
      'reviewing' => (Icons.manage_search_rounded, 'Being checked', scheme.onSurfaceVariant),
      'on_the_way' => (Icons.schedule_rounded, 'On its way', scheme.onSurfaceVariant),
      'needs_details' => (Icons.error_outline_rounded, 'Waiting for you', warningColor(context)),
      'paid_back' => (Icons.check_circle_outline_rounded, 'Paid back', successColor(context)),
      'declined' => (Icons.cancel_outlined, 'Not approved', scheme.onSurfaceVariant),
      _ => null, // something newer than this app: the text says it
    };
    // The mark goes under the amount when there is no room next to it.
    return Wrap(
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 8,
      runSpacing: 4,
      children: [
        Semantics(
          header: true,
          child: Text('Refund of ${formatNaira(amountKobo)}', style: const TextStyle(fontWeight: FontWeight.w800)),
        ),
        if (mark case (final icon, final words, final color)?)
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 18, color: color),
              const SizedBox(width: 6),
              Flexible(
                child: Text(words, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13)),
              ),
            ],
          ),
      ],
    );
  }
}

class _RefundCard extends StatelessWidget {
  const _RefundCard(this.refund, {super.key, required this.onAddBank});
  final CustomerRefund refund;
  final VoidCallback onAddBank;

  @override
  Widget build(BuildContext context) {
    return OrderCard(
      children: [
        RefundHead(amountKobo: refund.amountKobo, status: refund.status),
        if (refund.text.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 6), child: Text(refund.text)),
        if (refund.needsDetails)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: FilledButton(onPressed: onAddBank, child: const Text('Add bank details')),
          ),
      ],
    );
  }
}

/// The account for a refund. First the bank says whose it is, and only after a clear yes to that name it is sent there.
class _BankSheet extends ConsumerStatefulWidget {
  const _BankSheet({required this.orderId, required this.refund, required this.onSent});
  final String orderId;
  final CustomerRefund refund;

  /// The refund as it is since.
  final void Function(CustomerRefund now) onSent;

  @override
  ConsumerState<_BankSheet> createState() => _BankSheetState();
}

class _BankSheetState extends ConsumerState<_BankSheet> with OneAtATime, FormInSheet {
  final _number = TextEditingController();
  BankOption? _bank;
  String? _noBank, _wrongNumber;

  /// Whose account it is: the question that waits for a yes.
  RefundAccount? _found;

  /// The answer to a yes got lost, this one or one before it.
  bool _maybeSent = false;

  @override
  bool get filledIn => _bank != null || _number.text.isNotEmpty;

  @override
  void dispose() {
    _number.dispose();
    super.dispose();
  }

  Future<RefundAccount> _ask({required bool confirm}) => ref
      .read(apiProvider)
      .refundBankDetails(
        widget.orderId,
        widget.refund.id,
        bankCode: _bank!.code,
        accountNumber: _number.text,
        confirm: confirm,
      );

  void _check() {
    setState(() {
      _noBank = _bank == null ? 'Choose your bank' : null;
      _wrongNumber = _number.text.length == 10 ? null : 'Enter the 10 digits of your account number';
    });
    if (_noBank != null || _wrongNumber != null) return;
    once(() async {
      final found = await _ask(confirm: false);
      if (mounted) setState(() => _found = found);
    });
  }

  Future<void> _send() async {
    await once(() async {
      final container = ProviderScope.containerOf(context, listen: false); // the sheet can be gone by then
      try {
        final now = (await _ask(confirm: true)).refund;
        if (now != null) widget.onSent(now);
        if (mounted) closeSheet(context);
      } finally {
        container.invalidate(refundsProvider(widget.orderId));
      }
    });
    _maybeSent |= unanswered;
  }

  Future<void> _chooseBank() async {
    final bank = await showModalBottomSheet<BankOption>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (_) => const _BankList(),
    );
    if (bank == null || !mounted) return;
    setState(() {
      _bank = bank;
      _noBank = null;
    });
  }

  @override
  Widget build(BuildContext context) {
    // Without an answer the list says whether they have it: a second yes would only be told so.
    ref.listen(refundsProvider(widget.orderId), (_, now) {
      final refund = now.value?.where((r) => r.id == widget.refund.id).firstOrNull;
      if (_maybeSent && refund != null && !refund.needsDetails) closeSheet(context);
    });
    return _found == null ? _form(context) : _question(context, _found!);
  }

  Widget _form(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text('Where should we send it?', style: Theme.of(context).textTheme.titleLarge),
      const SizedBox(height: 14),
      Semantics(
        button: true,
        child: InkWell(
          onTap: busy ? null : _chooseBank,
          borderRadius: BorderRadius.circular(GmRadius.md),
          child: InputDecorator(
            isEmpty: _bank == null,
            decoration: InputDecoration(
              labelText: 'Bank',
              errorText: _noBank,
              suffixIcon: const Icon(Icons.expand_more_rounded),
            ),
            child: _bank == null ? null : Text(_bank!.name),
          ),
        ),
      ),
      const SizedBox(height: 14),
      TextField(
        controller: _number,
        enabled: !busy,
        keyboardType: TextInputType.number,
        inputFormatters: [FilteringTextInputFormatter.digitsOnly],
        maxLength: 10,
        onChanged: (_) {
          if (_wrongNumber != null) setState(() => _wrongNumber = null);
        },
        decoration: InputDecoration(
          labelText: 'Account number',
          helperText: 'We show you the name on the account before anything is sent.',
          helperMaxLines: 4,
          errorText: _wrongNumber,
          errorMaxLines: 3,
        ),
      ),
      ProblemText(problem),
      const SizedBox(height: 12),
      FilledButton(onPressed: busy ? null : _check, child: Text(busy ? 'Checking…' : 'Check the account')),
    ],
  );

  Widget _question(BuildContext context, RefundAccount found) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Semantics(
          liveRegion: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text('Is this your account?', style: theme.textTheme.titleLarge),
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: theme.colorScheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(GmRadius.md),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(found.accountName, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                    Text(found.bankName),
                    Text(_number.text, semanticsLabel: _number.text.split('').join(' ')),
                  ],
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        Text('We send ${formatNaira(widget.refund.amountKobo)} to this account.'),
        ProblemText(problem),
        const SizedBox(height: 12),
        FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : 'Yes, send it there')),
        const SizedBox(height: 4),
        TextButton(
          onPressed: busy
              ? null
              : () => setState(() {
                  _found = null; // another account needs another check
                  problem = null;
                }),
          child: const Text('No, change it'),
        ),
      ],
    );
  }
}

/// The banks, with a search: there are far more of them than fit on a screen.
class _BankList extends ConsumerStatefulWidget {
  const _BankList();

  @override
  ConsumerState<_BankList> createState() => _BankListState();
}

class _BankListState extends ConsumerState<_BankList> {
  String _search = '';

  @override
  Widget build(BuildContext context) {
    final words = _search.trim().toLowerCase().split(RegExp(r'\s+'));
    return FractionallySizedBox(
      heightFactor: .9,
      child: Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
              child: TextField(
                textInputAction: TextInputAction.search,
                autocorrect: false,
                onChanged: (text) => setState(() => _search = text),
                decoration: const InputDecoration(
                  label: WholeText('Search for your bank'),
                  prefixIcon: Icon(Icons.search_rounded),
                ),
              ),
            ),
            Expanded(
              child: ref
                  .watch(banksProvider)
                  .when(
                    loading: () => const Center(child: CircularProgressIndicator()),
                    error: (e, _) => SingleChildScrollView(
                      child: ErrorRetry(
                        error: e,
                        onRetry: () => ref.refresh(banksProvider.future).then((_) {}, onError: (_) {}),
                      ),
                    ),
                    data: (banks) {
                      final found = [
                        for (final bank in banks)
                          if (words.every([bank.name, ...bank.also].join(' ').toLowerCase().contains)) bank,
                      ];
                      if (found.isEmpty) {
                        return const Padding(
                          padding: EdgeInsets.all(24),
                          child: Text(
                            'No bank with this name. Try its full name.',
                            textAlign: TextAlign.center,
                          ),
                        );
                      }
                      return ListView.builder(
                        itemCount: found.length,
                        itemBuilder: (context, i) =>
                            ListTile(title: Text(found[i].name), onTap: () => closeSheet(context, found[i])),
                      );
                    },
                  ),
            ),
          ],
        ),
      ),
    );
  }
}
