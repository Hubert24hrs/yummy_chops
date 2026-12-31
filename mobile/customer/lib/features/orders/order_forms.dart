import 'dart:math' as math;

import 'package:flutter/gestures.dart' show VerticalDragGestureRecognizer;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart' show WholeText, areYouSure;
import '../cart/cart_controller.dart';
import '../cart/contact_phone.dart';
import '../location/address_fields.dart';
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
/// it is for was done. One with a form ([FormInSheet]) asks before it throws away what was typed.
Future<bool> openSheet(BuildContext context, Widget sheet) async =>
    await showModalBottomSheet<bool>(
      context: context,
      useRootNavigator: true, // on a tab, above the bar at the bottom and Yummy's button
      isScrollControlled: true,
      showDragHandle: false, // it has its own: see [_Sheet]
      useSafeArea: true,
      builder: (_) => _Sheet(sheet),
    ) ??
    false;

/// For what is typed or chosen in a sheet of [openSheet]: once it is [filledIn], a touch beside the sheet, a swipe down and
/// the back button of the phone ask before they close it.
mixin FormInSheet<T extends StatefulWidget> on State<T> {
  _SheetState? _sheet;

  /// Something would be lost now.
  bool get filledIn;

  /// It is being sent. Then nobody is asked: the sheet closes by itself, or says what is wrong.
  bool get busy;

  @override
  void initState() {
    super.initState();
    _sheet = context.findAncestorStateOfType<_SheetState>()?.._form = this;
  }

  @override
  void dispose() {
    if (_sheet?._form == this) _sheet?._form = null;
    super.dispose();
  }
}

class _Sheet extends StatefulWidget {
  const _Sheet(this.child);
  final Widget child;

  @override
  State<_Sheet> createState() => _SheetState();
}

class _SheetState extends State<_Sheet> {
  FormInSheet? _form;

  /// How far a finger has pulled a sheet with a filled-in form down.
  double _pulled = 0;
  bool _asking = false;

  Future<void> _leave() async {
    final form = _form;
    if (form != null && form.filledIn) {
      if (form.busy || _asking) return;
      _asking = true;
      final sure = await areYouSure(context, 'Leave without saving?', yes: 'Leave', no: 'Stay here');
      _asking = false;
      if (!sure) return;
    }
    if (mounted) closeSheet(context, false);
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: false,
    onPopInvokedWithResult: (closed, _) {
      if (!closed) _leave();
    },
    // Flutter's own swipe closes a sheet without asking anybody. With something to lose, this one is there first.
    child: RawGestureDetector(
      behavior: HitTestBehavior.opaque,
      excludeFromSemantics: true,
      gestures: {
        _PullDown: GestureRecognizerFactoryWithHandlers<_PullDown>(
          () => _PullDown(() => _form?.filledIn ?? false),
          (pull) => pull
            ..onStart = ((_) => _pulled = 0)
            ..onUpdate = ((drag) => _pulled += drag.primaryDelta ?? 0)
            ..onEnd = (_) {
              if (_pulled > 40) _leave();
            },
        ),
      },
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Semantics(
            label: MaterialLocalizations.of(context).modalBarrierDismissLabel,
            container: true,
            button: true,
            onTap: _leave,
            child: SizedBox.square(
              dimension: kMinInteractiveDimension,
              child: Center(
                child: Container(
                  width: 32,
                  height: 4,
                  decoration: BoxDecoration(
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
            ),
          ),
          Flexible(
            // The keyboard takes its room from the sheet, so everything in it can be scrolled to above the keyboard.
            child: Padding(
              padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
              child: SafeArea(
                child: SingleChildScrollView(padding: const EdgeInsets.fromLTRB(16, 0, 16, 16), child: widget.child),
              ),
            ),
          ),
        ],
      ),
    ),
  );
}

/// Only while [_when] says so.
class _PullDown extends VerticalDragGestureRecognizer {
  _PullDown(this._when);
  final bool Function() _when;

  @override
  bool isPointerAllowed(PointerEvent event) => _when() && super.isPointerAllowed(event);
}

/// Why orders are cancelled, in words that our team reads as they are.
const _whyCancel = [
  'Ordered by mistake',
  'It takes too long',
  'I want to change my order',
  'Wrong address or phone number',
];
const _whyCancelBooking = [
  'Booked by mistake',
  'It takes too long',
  'I want to change the booking',
  "I don't need to send it any more",
];
const _anotherReason = 'Something else';

/// Asks for a clear yes before an order is cancelled, because that cannot be undone, and with [why] also for the reason.
/// Nobody has to give one. Null when they keep the order.
Future<({String? reason})?> askToCancel(BuildContext context, Order order, {bool why = true}) =>
    showModalBottomSheet<({String? reason})>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (_) => _CancelSheet(order: order, why: why),
    );

class _CancelSheet extends StatefulWidget {
  const _CancelSheet({required this.order, required this.why});
  final Order order;
  final bool why;

  @override
  State<_CancelSheet> createState() => _CancelSheetState();
}

class _CancelSheetState extends State<_CancelSheet> {
  final _words = TextEditingController();
  String? _reason;

  @override
  void dispose() {
    _words.dispose();
    super.dispose();
  }

  void _cancel() {
    final reason = _reason == _anotherReason ? _words.text.trim() : _reason;
    closeSheet(context, (reason: reason == null || reason.isEmpty ? null : reason));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final o = widget.order;
    final thing = orderThing(o);
    final money = moneyBack(o);
    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
      child: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text('Cancel this $thing?', style: theme.textTheme.titleLarge),
              const SizedBox(height: 8),
              Text(
                '${isPackage(o) ? 'Booking' : 'Order'} #${o.shortCode} will be cancelled'
                '${money == null ? '' : ', and $money'}. This cannot be undone.',
              ),
              if (widget.why) ...[
                const SizedBox(height: 14),
                const Text("Why? You don't have to say.", style: TextStyle(fontWeight: FontWeight.w700)),
                RadioGroup<String>(
                  groupValue: _reason,
                  onChanged: (reason) => setState(() => _reason = reason),
                  child: Column(
                    children: [
                      for (final reason in [...(isPackage(o) ? _whyCancelBooking : _whyCancel), _anotherReason])
                        RadioListTile(
                          value: reason,
                          toggleable: true,
                          contentPadding: EdgeInsets.zero,
                          title: Text(reason),
                        ),
                    ],
                  ),
                ),
                if (_reason == _anotherReason)
                  TextField(
                    controller: _words,
                    minLines: 1,
                    maxLines: 4,
                    maxLength: 300,
                    textCapitalization: TextCapitalization.sentences,
                    decoration: const InputDecoration(label: WholeText('Tell us in a few words')),
                  ),
              ],
              const SizedBox(height: 12),
              FilledButton(
                key: const ValueKey('confirm-cancel-order'),
                style: FilledButton.styleFrom(
                  backgroundColor: theme.colorScheme.error,
                  foregroundColor: theme.colorScheme.onError,
                ),
                onPressed: _cancel,
                child: Text('Cancel $thing'),
              ),
              TextButton(onPressed: () => closeSheet(context, null), child: Text('Keep my $thing')),
            ],
          ),
        ),
      ),
    );
  }
}

/// How the rider finds the door. The customer can change it while the server allows it, and the rider hears of it.
class DeliveryInstructions extends StatelessWidget {
  const DeliveryInstructions({super.key, required this.order});
  final Order order;

  Future<void> _change(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    if (await openSheet(context, _InstructionsSheet(order: order))) {
      messenger.showSnackBar(const SnackBar(content: Text('Saved')));
    }
  }

  @override
  Widget build(BuildContext context) {
    final address = order.deliveryAddress;
    if (address == null || !(order.actions?.editInstructions ?? false)) return const SizedBox.shrink();
    final muted = TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant);
    final instructions = address.instructions?.trim() ?? '';
    final door = [address.building, address.estate].nonNulls.join(', ');
    final gate = address.gate ?? '';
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
        if (door.isNotEmpty) Text(door),
        if (gate.isNotEmpty) Text('Gate: $gate'),
        if (instructions.isNotEmpty)
          Text(instructions)
        else if (door.isEmpty && gate.isEmpty)
          Text('None yet. A gate code, a landmark or the floor helps the rider.', style: muted),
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

class _InstructionsSheetState extends ConsumerState<_InstructionsSheet> with OneAtATime, FormInSheet {
  late final _before = widget.order.deliveryAddress!;
  late final _door = DoorText(_before.door);
  late final _instructions = TextEditingController(text: _before.instructions);
  late final _phone = TextEditingController(text: _before.contactPhone);
  String? _wrongPhone;

  @override
  void dispose() {
    _door.dispose();
    _instructions.dispose();
    _phone.dispose();
    super.dispose();
  }

  @override
  bool get filledIn {
    final now = _door.door;
    return [
      _new(_before.estate, now.estate),
      _new(_before.building, now.building),
      _new(_before.gate, now.gate),
      _new(_before.instructions, _instructions.text),
      _new(_before.contactPhone, _phone.text),
    ].nonNulls.isNotEmpty;
  }

  /// What is typed now, when it is something else than before ('' takes it away).
  static String? _new(String? before, String? now) {
    final text = (now ?? '').trim();
    return text == (before ?? '').trim() ? null : text;
  }

  /// Only what is new is sent: a number that was fine for the server must not stop them from changing the gate code.
  void _save() {
    final typed = _phone.text.trim();
    final phone = riderContactPhone(typed);
    if (typed != (_before.contactPhone ?? '') && phone == null) {
      setState(() => _wrongPhone = invalidPhoneMessage);
      return;
    }
    final number = typed == (_before.contactPhone ?? '') || phone == _before.contactPhone ? null : phone;
    final instructions = _new(_before.instructions, _instructions.text);
    final now = _door.door;
    final estate = _new(_before.estate, now.estate);
    final building = _new(_before.building, now.building);
    final gate = _new(_before.gate, now.gate);
    if ([number, instructions, estate, building, gate].nonNulls.isEmpty) {
      closeSheet(context, false);
      return;
    }
    change(widget.order.id, (api) async {
      await api.updateInstructions(
        widget.order.id,
        instructions: instructions,
        contactPhone: number,
        estate: estate,
        building: building,
        gate: gate,
      );
      if (mounted) closeSheet(context);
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
        if (!parcel) DoorFields(_door), // where a package goes has only its street, and the instructions
        TextField(
          controller: _instructions,
          minLines: 2,
          maxLines: 5,
          maxLength: 300,
          textCapitalization: TextCapitalization.sentences,
          decoration: const InputDecoration(
            label: WholeText('Delivery instructions'),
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
            label: WholeText(parcel ? "Recipient's phone number" : 'Phone number'),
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

  /// True once our team has it.
  static Future<bool> ask(BuildContext context, Order order) async {
    final container = ProviderScope.containerOf(context, listen: false);
    final sent = await openSheet(context, _NotReceivedSheet(order: order));
    if (sent) container.invalidate(myTicketsProvider);
    return sent;
  }

  Future<void> _ask(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    if (await ask(context, order)) {
      messenger.showSnackBar(
        const SnackBar(content: Text('Sent to our team. You will see their answer in Support, under Your requests.')),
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

class _NotReceivedSheetState extends ConsumerState<_NotReceivedSheet> with OneAtATime, FormInSheet {
  final _reason = TextEditingController();
  bool _empty = false;

  @override
  bool get filledIn => _reason.text.trim().isNotEmpty;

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
      if (mounted) closeSheet(context);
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
      if (_maybeSent && now.value?.status == 'disputed') closeSheet(context);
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
            label: const WholeText('What happened?'),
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
        TextButton(onPressed: () => closeSheet(context, false), child: const Text('Go back')),
      ],
    );
  }
}

/// One to five stars.
class StarPicker extends StatelessWidget {
  const StarPicker({super.key, required this.stars, required this.onChanged, this.about});
  final int stars;

  /// What they are for, where there is more than one row of them.
  final String? about;

  /// Null while they can't be changed.
  final ValueChanged<int>? onChanged;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      for (var n = 1; n <= 5; n++)
        IconButton(
          tooltip: '${n == 1 ? '1 star' : '$n stars'}${about == null ? '' : ' for $about'}',
          isSelected: n <= stars,
          onPressed: onChanged == null ? null : () => onChanged!(n),
          icon: Icon(
            n <= stars ? Icons.star_rounded : Icons.star_outline_rounded,
            color: Theme.of(context).colorScheme.primary,
            size: 30,
          ),
        ),
    ],
  );
}

/// "How was it?" on a finished order, as on the website: real shops show "New" until customers rate them. The shop and the
/// delivery get their own stars: neither pays for what the other did. An order that they collect has no delivery, and a
/// package no shop.
class RateOrder extends ConsumerStatefulWidget {
  const RateOrder({super.key, required this.order});
  final Order order;

  @override
  ConsumerState<RateOrder> createState() => _RateOrderState();
}

class _RateOrderState extends ConsumerState<RateOrder> with OneAtATime {
  final _comment = TextEditingController();
  int _stars = 0;
  int _delivery = 0;
  bool _sent = false;
  bool _missing = false;

  bool get _delivered => widget.order.fulfillment != 'pickup';
  bool get _apart => _delivered && !isPackage(widget.order);

  @override
  void dispose() {
    _comment.dispose();
    super.dispose();
  }

  void _send() {
    if (_stars == 0) {
      setState(() => _missing = true);
      return;
    }
    final comment = _comment.text.trim();
    final delivery = _apart ? _delivery : (_delivered ? _stars : 0);
    change(widget.order.id, (api) async {
      await api.reviewOrder(
        widget.order.id,
        foodRating: _stars,
        deliveryRating: delivery == 0 ? null : delivery,
        comment: comment.isEmpty ? null : comment,
      );
      if (mounted) setState(() => _sent = true);
    });
  }

  @override
  Widget build(BuildContext context) {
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
    final shop = widget.order.restaurantName;
    return OrderCard(
      children: [
        const Text('How was it?', style: TextStyle(fontWeight: FontWeight.w800)),
        if (_apart) Padding(padding: const EdgeInsets.only(top: 8), child: Text(shop)),
        StarPicker(
          about: _apart ? shop : null,
          stars: _stars,
          onChanged: busy ? null : (stars) => setState(() => _stars = stars),
        ),
        if (_apart) ...[
          const Padding(padding: EdgeInsets.only(top: 8), child: Text('The delivery')),
          StarPicker(
            about: 'the delivery',
            stars: _delivery,
            onChanged: busy ? null : (stars) => setState(() => _delivery = stars),
          ),
        ],
        if (_stars > 0 || _delivery > 0) ...[
          TextField(
            controller: _comment,
            maxLength: 1000,
            minLines: 1,
            maxLines: 4,
            decoration: InputDecoration(
              label: WholeText(
                isPackage(widget.order) ? 'Tell us how it went (optional)' : 'Tell others what you loved (optional)',
              ),
            ),
          ),
          if (_missing && _stars == 0) ProblemText('Choose stars for $shop too'),
          FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : 'Send rating')),
        ],
        ProblemText(problem),
      ],
    );
  }
}

/// What a shop still sells of an order, ready for the cart, at today's prices.
typedef SameAgain = ({String shopId, String shopName, List<CartItem> items, Set<String> missing});

/// The things of [order] once more, as they were chosen then. `missing` has the names of what the shop doesn't sell any
/// more. Nothing goes into the cart yet, so a failed call changes nothing.
Future<SameAgain> sameAgain(ProviderContainer container, Order order) async {
  final found = await container.read(apiProvider).reorderLines(order.id);
  final items = <CartItem>[];
  final missing = {...found.missing};
  if (found.lines.isNotEmpty) {
    // The answer says which things and how many. Their names and prices are on the menu.
    final menu = await container.refresh(restaurantDetailProvider(found.restaurantId).future);
    for (final line in found.lines) {
      final item = cartItemFrom(line, menu);
      if (item != null) {
        items.add(item);
      } else {
        missing.addAll(order.lines.where((old) => old.itemId == line.itemId).map((old) => old.name).take(1));
      }
    }
  }
  return (shopId: found.restaurantId, shopName: found.restaurantName, items: items, missing: missing);
}

/// "Order again": what the shop still sells goes into the cart, and the cart opens; it says what is left out. When nothing
/// of it is sold any more, the cart stays as it was.
class OrderAgainButton extends ConsumerStatefulWidget {
  const OrderAgainButton({super.key, required this.order});
  final Order order;

  @override
  ConsumerState<OrderAgainButton> createState() => _OrderAgainButtonState();
}

class _OrderAgainButtonState extends ConsumerState<OrderAgainButton> with OneAtATime {
  /// Nothing of the order is sold any more: the shop, where they may find something else.
  SameAgain? _nothing;

  Future<void> _orderAgain() => once(() async {
    final again = await sameAgain(ProviderScope.containerOf(context, listen: false), widget.order);
    // They have left the page, or are just leaving: nothing goes into their cart behind their back.
    if (!mounted || !(ModalRoute.isCurrentOf(context) ?? true)) return;
    if (again.items.isEmpty) {
      setState(() => _nothing = again);
      return;
    }
    final cart = ref.read(cartProvider.notifier);
    // What is in the cart already is not wanted twice.
    final there = {for (final i in ref.read(cartProvider).items) i.key: i.quantity};
    for (final item in again.items) {
      final key = item.copyWith(restaurantId: again.shopId).key;
      final has = math.min(item.quantity, there[key] ?? 0);
      there[key] = (there[key] ?? 0) - has;
      if (item.quantity > has) cart.add(again.shopId, again.shopName, item.copyWith(quantity: item.quantity - has));
    }
    cart.tell(again.missing.isEmpty ? null : CartNotice('Not sold any more: ${again.missing.join(', ')}'));
    context.push('/cart');
    // Busy until the cart is open: once more would put everything into it twice.
    await WidgetsBinding.instance.endOfFrame;
  });

  @override
  Widget build(BuildContext context) {
    if (_nothing case final nothing?) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Semantics(
            liveRegion: true,
            child: const Text('Nothing of this order is sold any more. Your cart is as it was.'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            onPressed: () => context.push('/restaurants/${nothing.shopId}'),
            child: Text('See what ${nothing.shopName} has', textAlign: TextAlign.center),
          ),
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
