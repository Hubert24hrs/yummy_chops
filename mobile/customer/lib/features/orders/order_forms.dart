import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../cart/cart_controller.dart';
import '../cart/contact_phone.dart';
import 'order_parts.dart';

/// What the customer can do with an order besides paying and cancelling. Whether they may comes from the server
/// (`order.actions`), and so do the words when it says no.

/// For a button that matters. Two quick presses can both come before the button is drawn as busy: only the first one
/// counts. What the server says when it refuses is kept in [problem].
mixin OneAtATime<T extends ConsumerStatefulWidget> on ConsumerState<T> {
  bool busy = false;
  String? problem;

  /// No answer came. The server may have done it all the same: the order shows whether it has.
  bool unanswered = false;

  Future<void> once(Future<void> Function() action) async {
    if (busy) return;
    setState(() {
      busy = true;
      problem = null;
      unanswered = false;
    });
    try {
      await action();
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          problem = e.message;
          unanswered = !e.isFinalAnswer;
        });
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  /// Something about an order: its page reads it again, also after a refusal, because then it has moved on (and other
  /// buttons may be there now).
  Future<void> change(String orderId, Future<void> Function(GudMealApi api) action) => once(() async {
    // Read now: a sheet can be gone by the time the server has answered, and its `ref` with it.
    final container = ProviderScope.containerOf(context, listen: false);
    try {
      await action(container.read(apiProvider));
    } finally {
      container.invalidate(orderProvider(orderId));
    }
  });
}

/// A sheet of the order page: it scrolls, so it also fits with large letters and with the keyboard open. True when what
/// it is for was done.
Future<bool> _openSheet(BuildContext context, Widget sheet) async =>
    await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (context) => SafeArea(
        child: SingleChildScrollView(
          padding: EdgeInsets.fromLTRB(16, 0, 16, MediaQuery.viewInsetsOf(context).bottom + 16),
          child: sheet,
        ),
      ),
    ) ??
    false;

/// Closes the sheet when it is done. Not one that the customer has closed meanwhile: that would close the page under it.
void _closeDone(BuildContext context) {
  if (ModalRoute.of(context)?.isCurrent ?? false) Navigator.pop(context, true);
}

/// How the rider finds the door. The customer can change it while the server allows it, and the rider hears of it.
class DeliveryInstructions extends StatelessWidget {
  const DeliveryInstructions({super.key, required this.order});
  final Order order;

  Future<void> _change(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    if (await _openSheet(context, _InstructionsSheet(order: order))) {
      messenger.showSnackBar(const SnackBar(content: Text('Saved')));
    }
  }

  @override
  Widget build(BuildContext context) {
    final address = order.deliveryAddress;
    if (address == null || !(order.actions?.editInstructions ?? false)) return const SizedBox.shrink();
    final muted = TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant);
    final instructions = address.instructions?.trim() ?? '';
    return OrderCard(
      children: [
        Row(
          children: [
            Expanded(
              child: Semantics(
                header: true,
                child: const Text('Delivery instructions', style: TextStyle(fontWeight: FontWeight.w800)),
              ),
            ),
            TextButton(
              onPressed: () => _change(context),
              child: const Text('Change', semanticsLabel: 'Change the delivery instructions'),
            ),
          ],
        ),
        Text(
          instructions.isEmpty ? 'None yet. A gate code, a landmark or the floor helps the rider.' : instructions,
          style: instructions.isEmpty ? muted : null,
        ),
        if (address.contactPhone != null) Text('The rider calls ${address.contactPhone}', style: muted),
      ],
    );
  }
}

class _InstructionsSheet extends ConsumerStatefulWidget {
  const _InstructionsSheet({required this.order});

  /// As it was when the sheet opened: the page keeps reading the order, and that must not change what is being typed.
  final Order order;

  @override
  ConsumerState<_InstructionsSheet> createState() => _InstructionsSheetState();
}

class _InstructionsSheetState extends ConsumerState<_InstructionsSheet> with OneAtATime {
  late final _before = widget.order.deliveryAddress!;
  late final _instructions = TextEditingController(text: _before.instructions);
  late final _phone = TextEditingController(text: _before.contactPhone);
  String? _wrongPhone;

  @override
  void dispose() {
    _instructions.dispose();
    _phone.dispose();
    super.dispose();
  }

  /// Only what is new is sent: a number that was fine for the server must not stop them from changing the gate code.
  void _save() {
    final text = _instructions.text.trim();
    final typed = _phone.text.trim();
    final phone = riderContactPhone(typed);
    if (typed != (_before.contactPhone ?? '') && phone == null) {
      setState(() => _wrongPhone = invalidPhoneMessage);
      return;
    }
    final instructions = text == (_before.instructions ?? '').trim() ? null : text;
    final number = typed == (_before.contactPhone ?? '') || phone == _before.contactPhone ? null : phone;
    if (instructions == null && number == null) {
      Navigator.pop(context, false);
      return;
    }
    change(widget.order.id, (api) async {
      await api.updateInstructions(widget.order.id, instructions: instructions, contactPhone: number);
      if (mounted) _closeDone(context);
    });
  }

  @override
  Widget build(BuildContext context) {
    final parcel = widget.order.parcel != null;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Instructions for the rider', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 12),
        TextField(
          controller: _instructions,
          minLines: 2,
          maxLines: 5,
          maxLength: 300,
          textCapitalization: TextCapitalization.sentences,
          decoration: const InputDecoration(
            labelText: 'Delivery instructions',
            hintText: 'Gate code, landmark, floor…',
          ),
        ),
        const SizedBox(height: 8),
        TextField(
          controller: _phone,
          keyboardType: TextInputType.phone,
          onChanged: (_) {
            if (_wrongPhone != null) setState(() => _wrongPhone = null);
          },
          decoration: InputDecoration(
            labelText: parcel ? "Recipient's phone number" : 'Phone number',
            helperText: parcel
                ? 'The rider calls this number at the drop-off.'
                : 'The rider calls this number about your order.',
            helperMaxLines: 3,
            errorText: _wrongPhone,
            errorMaxLines: 3,
          ),
        ),
        ProblemText(problem),
        const SizedBox(height: 12),
        FilledButton(onPressed: busy ? null : _save, child: Text(busy ? 'Saving…' : 'Save')),
      ],
    );
  }
}

/// "I did not receive this order", while the server takes it. The server makes a support request of it by itself, where
/// the customer finds the answer.
class NotReceived extends StatelessWidget {
  const NotReceived({super.key, required this.order});
  final Order order;

  Future<void> _ask(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    if (await _openSheet(context, _NotReceivedSheet(order: order))) {
      messenger.showSnackBar(
        const SnackBar(content: Text('Sent to our team. You will see their answer in Support, under Your tickets.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!(order.actions?.notReceived ?? false)) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          OutlinedButton(
            onPressed: () => _ask(context),
            child: Text(
              isPackage(order) ? 'My package did not arrive' : 'I did not receive this order',
              textAlign: TextAlign.center,
            ),
          ),
          if (order.disputeUntil != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                'You can tell us until ${formatLocalWhen(order.disputeUntil)}',
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
        ],
      ),
    );
  }
}

/// It asks for a clear yes and for what happened, because this stops the order until the team has looked into it. The
/// question stays open until the server has answered.
class _NotReceivedSheet extends ConsumerStatefulWidget {
  const _NotReceivedSheet({required this.order});
  final Order order;

  @override
  ConsumerState<_NotReceivedSheet> createState() => _NotReceivedSheetState();
}

class _NotReceivedSheetState extends ConsumerState<_NotReceivedSheet> with OneAtATime {
  final _reason = TextEditingController();
  bool _empty = false;

  /// The answer to a try got lost, this one or one before it.
  bool _maybeSent = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final reason = _reason.text.trim();
    if (reason.isEmpty) {
      setState(() => _empty = true);
      return;
    }
    await change(widget.order.id, (api) async {
      await api.dispute(widget.order.id, reason: reason);
      if (mounted) _closeDone(context);
    });
    _maybeSent |= unanswered;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final forSomeoneElse = isPackage(widget.order);
    // Without an answer the order says whether our team has it: a second try would only be told that they do. When
    // nothing was sent they look at it for another reason, and what was typed stays.
    ref.listen(orderProvider(widget.order.id), (_, now) {
      if (_maybeSent && now.value?.status == 'disputed') _closeDone(context);
    });
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          forSomeoneElse ? 'Your package did not arrive?' : 'You did not receive this order?',
          style: theme.textTheme.titleLarge,
        ),
        const SizedBox(height: 8),
        Text(
          forSomeoneElse
              ? 'Please ask the recipient and the people around them first. If nobody has it, tell us and our team will '
                    'look into it.'
              : 'Please ask around first: a neighbour, the gate or the reception may have it. If nobody does, tell us '
                    'and our team will look into it.',
        ),
        const SizedBox(height: 14),
        TextField(
          controller: _reason,
          minLines: 2,
          maxLines: 5,
          maxLength: 500,
          textCapitalization: TextCapitalization.sentences,
          onChanged: (_) {
            if (_empty) setState(() => _empty = false);
          },
          decoration: InputDecoration(
            labelText: 'What happened?',
            hintText: 'e.g. nobody called and nothing came',
            errorText: _empty ? 'Tell us in a few words what happened' : null,
            errorMaxLines: 3,
          ),
        ),
        ProblemText(problem),
        const SizedBox(height: 12),
        FilledButton(
          style: FilledButton.styleFrom(
            backgroundColor: theme.colorScheme.error,
            foregroundColor: theme.colorScheme.onError,
          ),
          onPressed: busy ? null : _send,
          child: Text(busy ? 'Sending…' : 'Yes, it did not arrive', textAlign: TextAlign.center),
        ),
        TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Go back')),
      ],
    );
  }
}

/// "How was it?" on a finished order, as on the website: real shops show "New" until customers rate them.
class RateOrder extends ConsumerStatefulWidget {
  const RateOrder({super.key, required this.order});
  final Order order;

  @override
  ConsumerState<RateOrder> createState() => _RateOrderState();
}

class _RateOrderState extends ConsumerState<RateOrder> with OneAtATime {
  final _comment = TextEditingController();
  int _stars = 0;
  bool _sent = false;

  @override
  void dispose() {
    _comment.dispose();
    super.dispose();
  }

  void _send() {
    final comment = _comment.text.trim();
    change(widget.order.id, (api) async {
      await api.reviewOrder(
        widget.order.id,
        foodRating: _stars,
        deliveryRating: widget.order.fulfillment == 'pickup' ? null : _stars,
        comment: comment.isEmpty ? null : comment,
      );
      if (mounted) setState(() => _sent = true);
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final may = widget.order.actions?.review ?? false;
    if (_sent || (unanswered && !may)) {
      return Padding(
        padding: const EdgeInsets.only(top: 12),
        child: Semantics(
          liveRegion: true,
          child: const Text('Thank you for your review.', style: TextStyle(fontWeight: FontWeight.w700)),
        ),
      );
    }
    // A refusal stays readable when it is because the order can't be rated any more.
    if (!may) return ProblemText(problem);
    return OrderCard(
      children: [
        const Text('How was it?', style: TextStyle(fontWeight: FontWeight.w800)),
        Row(
          children: [
            for (var n = 1; n <= 5; n++)
              IconButton(
                tooltip: n == 1 ? '1 star' : '$n stars',
                isSelected: n <= _stars,
                onPressed: busy ? null : () => setState(() => _stars = n),
                icon: Icon(
                  n <= _stars ? Icons.star_rounded : Icons.star_outline_rounded,
                  color: theme.colorScheme.primary,
                  size: 30,
                ),
              ),
          ],
        ),
        if (_stars > 0) ...[
          TextField(
            controller: _comment,
            maxLength: 1000,
            minLines: 1,
            maxLines: 4,
            decoration: InputDecoration(
              labelText: isPackage(widget.order)
                  ? 'Tell us how it went (optional)'
                  : 'Tell others what you loved (optional)',
            ),
          ),
          FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : 'Send rating')),
        ],
        ProblemText(problem),
      ],
    );
  }
}

/// "Order again": what the shop still sells goes into the cart, at today's prices, and the cart opens. When it no longer
/// sells everything, the customer reads first what is left out.
class OrderAgainButton extends ConsumerStatefulWidget {
  const OrderAgainButton({super.key, required this.orderId});
  final String orderId;

  @override
  ConsumerState<OrderAgainButton> createState() => _OrderAgainButtonState();
}

class _OrderAgainButtonState extends ConsumerState<OrderAgainButton> with OneAtATime {
  Set<String> _missing = const {};

  Future<void> _orderAgain() => once(() async {
    final quote = await ref.read(apiProvider).reorder(widget.orderId);
    if (!mounted) return; // they have left the page: nothing goes into their cart behind their back
    final cart = ref.read(cartProvider.notifier);
    for (final line in quote.lines) {
      cart.add(
        quote.restaurantId,
        quote.restaurantName,
        CartItem(
          itemId: line.itemId,
          name: line.name,
          unitPriceKobo: line.unitPriceKobo + line.optionsUnitPriceKobo,
          quantity: line.quantity,
          selections: line.selections,
          selectionLabels: line.selectionLabels,
          notes: line.notes,
        ),
      );
    }
    if (quote.missing.isNotEmpty) {
      setState(() => _missing = quote.missing.toSet());
      return;
    }
    context.push('/cart');
    // Busy until the cart is open: once more would put everything into it twice.
    await WidgetsBinding.instance.endOfFrame;
  });

  void _openCart() {
    setState(() => _missing = const {});
    context.push('/cart');
  }

  @override
  Widget build(BuildContext context) {
    if (_missing.isNotEmpty) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Semantics(
            liveRegion: true,
            child: Text('Not sold any more: ${_missing.join(', ')}. Everything else is in your cart.'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(onPressed: _openCart, child: const Text('Open your cart')),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        OutlinedButton.icon(
          onPressed: busy ? null : _orderAgain,
          icon: const Icon(Icons.replay_rounded),
          label: const Text('Order again'),
        ),
        ProblemText(problem),
      ],
    );
  }
}
