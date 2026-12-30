import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../shops.dart';
import '../../ui/payment_picker.dart';
import '../../widgets.dart';
import '../cart/cart_controller.dart' show allergiesSaid;
import '../cart/contact_phone.dart';
import '../cart/widgets/order_summary.dart' show FeeRows;
import '../cart/widgets/sold_out_choice.dart';
import '../location/address_fields.dart';
import '../location/address_picker.dart';
import '../orders/order_parts.dart' show ArrivalTime, OrderSteps, ProblemText, StaleNote, arrival;
import '../orders/order_refunds.dart' show RefundCards;
import '../orders/payment_watch.dart' show PaymentCheck;
import '../restaurant/restaurant_screen.dart' show ItemSheet;

// ------------------------------------------------------------------------------------------ who is who
/// An account without a name: a guest's, or one made with a phone number. Everybody else in the group would read "Guest".
final _namelessProvider = Provider.autoDispose<bool>((ref) => ref.watch(authStateProvider).value?.name?.trim().isEmpty ?? true);

/// Where somebody starts a group or joins one: whoever has no name in their account gives one for this group.
mixin _AsksForName<T extends ConsumerStatefulWidget> on ConsumerState<T> {
  final _name = TextEditingController();
  final _nameField = FocusNode();
  bool _noName = false;

  /// What was typed, for the server. Null: the account's own name counts, and nobody was asked.
  String? get _typedName => ref.read(_namelessProvider) ? _name.text.trim() : null;

  /// Nobody goes on without a name: the field says so, and they are taken to it.
  bool _nameIsMissing() {
    if (_typedName?.isNotEmpty ?? true) return false;
    setState(() => _noName = true);
    _nameField.requestFocus();
    if (_nameField.context case final field?) unawaited(Scrollable.ensureVisible(field, alignment: .5));
    return true;
  }

  @override
  void dispose() {
    _name.dispose();
    _nameField.dispose();
    super.dispose();
  }

  Widget _yourName() => ref.watch(_namelessProvider)
      ? Padding(
          padding: const EdgeInsets.only(bottom: 20), // the next field's name stands on its edge
          child: TextField(
            key: const ValueKey('group-name'),
            controller: _name,
            focusNode: _nameField,
            textCapitalization: TextCapitalization.words,
            autofillHints: const [AutofillHints.name],
            maxLength: 40,
            decoration: InputDecoration(
              labelText: 'Your name',
              helperText: 'So the others know which dishes are yours.',
              helperMaxLines: 3,
              errorText: _noName ? 'Enter your name' : null,
              errorMaxLines: 3,
              counterText: '',
            ),
            onChanged: (_) {
              if (_noName) setState(() => _noName = false);
            },
          ),
        )
      : const SizedBox.shrink();
}

// ------------------------------------------------------------------------------------------ start a group
/// "Order with friends" from a store: delivery (where to, and the number the rider calls) or pickup, who pays, then
/// the group screen with its code.
class StartGroupSheet extends ConsumerStatefulWidget {
  const StartGroupSheet({super.key, required this.shop});
  final RestaurantCard shop;

  @override
  ConsumerState<StartGroupSheet> createState() => _StartGroupSheetState();
}

class _StartGroupSheetState extends ConsumerState<StartGroupSheet> with _AsksForName {
  final _line1 = TextEditingController();
  final _phone = TextEditingController();

  /// A saved address, or the exact place the customer found; without one, the street typed is in the delivery area.
  DeliveryAddress? _picked;

  /// The way from the street to the door, as it was typed here. Null: as the address has it.
  Door? _typedDoor;
  Door get _door => _typedDoor ?? _picked?.door ?? (estate: null, building: null, gate: null);

  /// Only as their shop does it: a group can't change that any more.
  late final _ways = possibleWay('delivery', [widget.shop]);
  late String _fulfillment = _ways.way;
  String _split = 'each';
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _fillIn();
  }

  /// Starts at the customer's first saved address, with the number the rider called last, as checkout does.
  Future<void> _fillIn() async {
    final address = await usualAddress(ref);
    if (!mounted) return;
    setState(() {
      if (address.id != null && _picked == null && _line1.text.trim().isEmpty) {
        _picked = address;
        _line1.text = address.line1;
      }
      if (_phone.text.trim().isEmpty) _phone.text = address.contactPhone ?? '';
    });
  }

  Future<void> _find() async {
    final picked = await pickDeliveryAddress(context);
    if (picked == null || !mounted) return;
    setState(() {
      _picked = picked.address;
      _line1.text = picked.address.line1;
      _typedDoor = null; // the new address brings its own
      if (_phone.text.trim().isEmpty) _phone.text = picked.address.contactPhone ?? '';
      _error = null;
    });
  }

  @override
  void dispose() {
    _line1.dispose();
    _phone.dispose();
    super.dispose();
  }

  Future<void> _start() async {
    if (_busy || _nameIsMissing()) return; // busy: pressed twice before the button is drawn as busy
    final area = ref.read(areaProvider);
    final line1 = _line1.text.trim();
    final phone = riderContactPhone(_phone.text);
    DeliveryAddress? address;
    if (_fulfillment == 'delivery') {
      final problem = line1.length < 3
          ? 'Enter the street address for the delivery'
          : phone == null
              ? (_phone.text.trim().isEmpty ? missingPhoneMessage : invalidPhoneMessage)
              : null;
      if (problem != null) {
        setState(() => _error = problem);
        return;
      }
      address = (_picked ??
              DeliveryAddress(line1: line1, area: area.name, city: area.cityName, state: area.cityName, location: area.location))
          .withDoor(_door)
          .copyWith(line1: line1, contactPhone: phone);
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final g = await ref.read(apiProvider).createGroup(
            restaurantId: widget.shop.id,
            fulfillment: _fulfillment,
            address: address,
            splitMode: _split,
            name: _typedName,
          );
      if (!mounted) return;
      if (address != null && phone != null) unawaited(rememberContactPhone(ref, phone, deliveredTo: _picked));
      final router = GoRouter.of(context);
      closeSheet(context);
      router.push('/group/${g.id}');
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final area = ref.watch(areaProvider);
    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
      child: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 12),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('Order with friends', style: Theme.of(context).textTheme.headlineSmall),
            const Text('Friends join with a code and add their own items. You place one order when everyone is ready.'),
            const SizedBox(height: 12),
            _yourName(),
            SegmentedButton<String>(
              segments: [
                for (final (way, name) in const [('delivery', 'Delivery'), ('pickup', 'Pickup')])
                  ButtonSegment(value: way, label: Text(name), enabled: !_ways.missing.containsKey(way)),
              ],
              selected: {_fulfillment},
              onSelectionChanged: (s) => setState(() => _fulfillment = s.first),
            ),
            for (final why in _ways.missing.values)
              Padding(padding: const EdgeInsets.only(top: 6), child: Text(why, style: Theme.of(context).textTheme.bodySmall)),
            if (_fulfillment == 'delivery') ...[
              const SizedBox(height: 8),
              TextField(
                controller: _line1,
                decoration: InputDecoration(
                  label: const WholeText('Street address'),
                  helperText: 'In ${_picked?.area ?? area.name}, ${_picked?.city ?? area.cityName}',
                  suffixIcon: IconButton(
                    key: const ValueKey('group-find-address'),
                    tooltip: 'Find the exact address',
                    onPressed: _busy ? null : _find,
                    icon: const Icon(Icons.search_rounded),
                  ),
                ),
              ),
              ListTile(
                key: const ValueKey('group-door'),
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.home_work_outlined),
                title: const Text('Estate, house and gate'),
                subtitle: Text(doorLine(_door)),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: _busy
                    ? null
                    : () async {
                        final typed = await showDoorSheet(context, _door);
                        if (typed != null && mounted) setState(() => _typedDoor = typed);
                      },
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _phone,
                keyboardType: TextInputType.phone,
                decoration: const InputDecoration(label: WholeText('Phone number'), helperText: 'The rider calls this number'),
              ),
            ],
            const SizedBox(height: 12),
            SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'each', label: Text('Everyone pays')),
                ButtonSegment(value: 'host', label: Text('I pay for all')),
              ],
              selected: {_split},
              onSelectionChanged: (s) => setState(() => _split = s.first),
            ),
            ProblemText(_error),
            const SizedBox(height: 12),
            FilledButton(key: const ValueKey('start-group'), onPressed: _busy ? null : _start, child: Text(_busy ? 'Please wait…' : 'Start and get a code')),
          ]),
        ),
      ),
    );
  }
}

// ------------------------------------------------------------------------------------------ group hub
class GroupHubScreen extends ConsumerStatefulWidget {
  const GroupHubScreen({super.key, this.initialCode});
  final String? initialCode;

  @override
  ConsumerState<GroupHubScreen> createState() => _GroupHubScreenState();
}

class _GroupHubScreenState extends ConsumerState<GroupHubScreen> with _AsksForName {
  late final _code = TextEditingController(text: widget.initialCode ?? '');
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _join() async {
    if (_busy || _nameIsMissing()) return; // busy: pressed twice before the button is drawn as busy
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final g = await ref.read(apiProvider).joinGroup(_code.text.trim(), name: _typedName);
      if (mounted) unawaited(_open(g.id));
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// The page of one group, and the list again afterwards: the order has moved on meanwhile.
  Future<void> _open(String id) async {
    await context.push('/group/$id');
    if (mounted) ref.invalidate(myGroupsProvider);
  }

  /// Reads the list again and waits for the answer. The list itself shows what went wrong.
  Future<void> _reload() => ref.refresh(myGroupsProvider.future).then((_) {}, onError: (_) {});

  @override
  Widget build(BuildContext context) {
    final groups = ref.watch(myGroupsProvider);
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Group orders')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        const Text('Order together from one restaurant or shop. Everyone picks their own things, and pays their own share or lets the host pay.'),
        const SizedBox(height: 16),
        _yourName(),
        Row(children: [
          Expanded(
            child: TextField(
              controller: _code,
              textCapitalization: TextCapitalization.characters,
              decoration: const InputDecoration(label: WholeText('Group code')),
            ),
          ),
          const SizedBox(width: 8),
          FilledButton(onPressed: _busy ? null : _join, child: const Text('Join')),
        ]),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
        const SizedBox(height: 20),
        Text('Your group orders', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
        groups.when(
          skipError: true,
          loading: () => const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          error: (e, _) => ErrorRetry(error: e, onRetry: _reload),
          data: (list) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (groups.hasError)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: StaleNote(error: groups.error!, readAt: readAt(list), onRetry: _reload),
              ),
            if (list.isEmpty)
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text('No group orders yet. Open any restaurant or beauty shop and tap "Order with friends", then share the code.'),
              ),
            for (final g in list)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.groups_rounded),
                title: Text(g.restaurant.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text('${groupStatusLabel(g)} · ${g.members.length} ${g.members.length == 1 ? 'person' : 'people'}'
                    '${g.isHost ? ' · you\'re the host' : ''}'),
                trailing: g.myShare == null ? const Icon(Icons.chevron_right_rounded) : Text(formatNaira(g.myShare!.amountKobo)),
                onTap: () => _open(g.id),
              ),
          ]),
        ),
      ]),
    );
  }
}

// ------------------------------------------------------------------------------------------ one group
class GroupScreen extends ConsumerStatefulWidget {
  const GroupScreen({super.key, required this.id});
  final String id;

  @override
  ConsumerState<GroupScreen> createState() => _GroupScreenState();
}

class _GroupScreenState extends ConsumerState<GroupScreen> with WidgetsBindingObserver, PaymentReturn<GroupScreen> {
  Timer? _poll;
  final _voucher = TextEditingController();
  final _checkoutKey = IdempotencyKey('group');
  final _shareKey = IdempotencyKey('share');
  final _restKey = IdempotencyKey('rest');
  bool _busy = false;
  ApiException? _problem;

  /// The payment that was started last is for what the others did not pay.
  bool _paysRest = false;

  /// What the host wants when something is sold out, once they have chosen it here. Until then what they chose the last
  /// time counts, and the server knows it.
  String? _ifSoldOut;

  /// What this person typed here about their allergies. Until then what they said with an item of theirs.
  String? _allergies;

  /// For a group that collects its order: a delivery has its number with the address.
  final _phone = TextEditingController();
  String? _phoneProblem;

  @override
  void initState() {
    super.initState();
    final account = ref.read(authRepositoryProvider).currentUser;
    _phone.text = ref.read(contactPhoneStoreProvider).phoneFor(account?.uid) ?? account?.phone ?? '';
    // Others are adding items and paying at the same time: refresh every few seconds. A slow answer is waited for:
    // asking again would throw it away.
    _poll = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!ref.read(groupProvider(widget.id)).isLoading) ref.invalidate(groupProvider(widget.id));
    });
  }

  /// Reads the group again and waits for the answer. The page itself shows what went wrong.
  Future<void> _reload() => ref.refresh(groupProvider(widget.id).future).then((_) {}, onError: (_) {});

  @override
  void dispose() {
    _poll?.cancel();
    _voucher.dispose();
    _phone.dispose();
    super.dispose();
  }

  @override
  void paymentChecked() => ref.invalidate(groupProvider(widget.id));

  static List<CartLine> _myLines(GroupOrder g) {
    final me = g.members.where((m) => m.me).firstOrNull;
    return [
      for (final l in g.lines)
        if (l.memberUid == me?.uid) _asOrdered(l),
    ];
  }

  static CartLine _asOrdered(GroupLineView l) =>
      CartLine(itemId: l.itemId, quantity: l.quantity, selections: l.selections, notes: l.notes);

  /// The group as the server answered the last change of their items, and when.
  (GroupOrder, DateTime)? _answered;

  /// The change that was started last. The next one waits for it.
  Future<void> _lastChange = Future.value();

  /// [read] is the group as it was read last. What the server answered since then is newer.
  GroupOrder _newest(GroupOrder read) => switch (_answered) {
        (final answer, final at) when !(readAt(read)?.isAfter(at) ?? false) => answer,
        _ => read,
      };

  /// The server takes all items of a person at once, instead of those they had. So each change is made to the newest ones, and
  /// not to those that were on the page when the button was pressed: a dish that was added just before would be lost.
  Future<void> _changeLines(GroupOrder shown, List<CartLine> Function(List<CartLine> mine) change) {
    // Read now: they can leave this page before it is this one's turn, and it goes out all the same.
    final container = ProviderScope.containerOf(context, listen: false);
    final group = groupProvider(widget.id);
    final sent = _lastChange.then((_) async {
      final now = _newest(container.read(group).value ?? shown);
      final answer = await container.read(apiProvider).setGroupLines(widget.id, change(_myLines(now)));
      _answered = (answer, DateTime.now());
      if (mounted) setState(() {});
      container.invalidate(group);
    });
    _lastChange = sent.then((_) {}, onError: (_) {});
    return sent;
  }

  /// For one window of a dish. When no answer came, nobody knows whether the dish was added: sent again with what they had
  /// before it, it is not there twice.
  Future<void> Function(CartLine line) _adding(GroupOrder g) {
    List<CartLine>? before;
    return (line) => _changeLines(g, (mine) => [...before ??= mine, line]);
  }

  Future<void> _act(Future<void> Function(GudMealApi api) run) async {
    if (_busy) return; // pressed twice before the buttons are drawn as busy
    setState(() {
      _busy = true;
      _problem = null;
    });
    try {
      await run(ref.read(apiProvider));
    } on ApiException catch (e) {
      if (mounted) setState(() => _problem = e);
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        ref.invalidate(groupProvider(widget.id)); // also after a refusal: each line says what is wrong with it
      }
    }
  }

  /// One order for everybody. A retry keeps the key; another voucher, choice or number, or a "no" from the server (an item
  /// sold out, say), makes the next attempt a new request.
  Future<void> _place(GroupOrder g) async {
    final phone = g.fulfillment == 'pickup' ? riderContactPhone(_phone.text) : null;
    if (g.fulfillment == 'pickup' && phone == null && _phone.text.trim().isNotEmpty) {
      setState(() => _phoneProblem = invalidPhoneMessage);
      return;
    }
    await _act((api) async {
      final typed = _voucher.text.trim();
      final voucher = typed.isEmpty ? null : typed.toUpperCase();
      final ifSoldOut = _ifSoldOut;
      await _checkoutKey.send((voucher, ifSoldOut, phone),
          (key) => api.checkoutGroup(g.id, key, voucher: voucher, ifUnavailable: ifSoldOut, contactPhone: phone));
      if (!mounted) return;
      ref.invalidate(profileChoicesProvider); // the server remembers the choice for the next time
      if (phone != null) unawaited(rememberContactPhone(ref, phone));
    });
  }

  Future<void> _cancel(GroupOrder g) async {
    if (await areYouSure(context, 'Cancel it for everybody?', body: 'What they chose is lost.', yes: 'Yes, cancel it', no: 'Keep it')) {
      await _act((api) => api.cancelGroup(g.id));
    }
  }

  Future<void> _leave(GroupOrder g, String me) async {
    if (!await areYouSure(context, 'Leave this group order?', body: 'What you chose is taken out of it.', yes: 'Yes, leave', no: 'Stay')) {
      return;
    }
    if (!mounted) return;
    final app = ProviderScope.containerOf(context, listen: false); // the page can be closed by the time of the answer
    await _act((api) async {
      await api.leaveGroup(g.id, me);
      app.invalidate(myGroupsProvider);
      if (mounted) context.go('/group');
    });
  }

  Future<void> _pay({required bool rest}) => _act((api) async {
        final res = await (rest ? _restKey : _shareKey).send(widget.id, (key) => api.payGroupShare(widget.id, key, coverRest: rest));
        if (!mounted) return;
        _paysRest = rest;
        await openPaymentPage(res.payment);
      });

  void _addItems(GroupOrder g) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (sheetContext) => Consumer(builder: (context, ref, _) {
        final menu = restaurantDetailProvider(g.restaurant.id);
        return SizedBox(
          height: MediaQuery.sizeOf(context).height * 0.75,
          child: ref.watch(menu).when(
            skipError: true, // the menu that was there stays, the server decides what can still be ordered
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (e, _) => ErrorRetry(error: e, onRetry: () => ref.refresh(menu.future).then((_) {}, onError: (_) {})),
            data: (d) => ListView(children: [
              for (final s in d.sections) ...[
                Padding(padding: const EdgeInsets.fromLTRB(16, 12, 16, 4), child: Text(s.category.name, style: Theme.of(context).textTheme.titleMedium)),
                for (final item in s.items)
                  ListTile(
                    enabled: item.isAvailable,
                    title: Text([item.name, ?item.unitLabel].join(' · '), style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text([formatNaira(item.priceKobo), if (!item.isAvailable) 'Sold out'].join(' · ')),
                    trailing: const Icon(Icons.add_circle_rounded),
                    onTap: () async {
                      final add = _adding(g);
                      final added = await showModalBottomSheet<bool>(
                        context: context,
                        isScrollControlled: true,
                        showDragHandle: true,
                        builder: (_) => ItemSheet(
                          item: item,
                          groups: d.optionGroups,
                          restaurantId: d.restaurant.id,
                          restaurantName: d.restaurant.name,
                          vertical: d.restaurant.vertical,
                          onAdd: add,
                          allergies: _allergies ?? allergiesSaid(_myLines(g)),
                          onAllergies: (text) => _allergies = text,
                        ),
                      );
                      if (added == true && sheetContext.mounted) closeSheet(sheetContext);
                    },
                  ),
              ],
            ]),
          ),
        );
      }),
    );
  }

  @override
  Widget build(BuildContext context) {
    final group = ref.watch(groupProvider(widget.id));
    final theme = Theme.of(context);
    // Somebody who is no longer in the group is told so. Without a connection the page keeps what it knew.
    final gone = switch (group.error) { ApiException(status: 404) => true, _ => false };
    return Scaffold(
      appBar: AppBar(title: const Text('Group order')),
      body: group.when(
        skipLoadingOnRefresh: true,
        skipError: !gone,
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => gone
            ? const Center(
                child: Padding(
                  padding: EdgeInsets.all(24),
                  child: Text('This group order isn\'t available. Ask the host for the code and join from Group orders.'),
                ),
              )
            : ErrorRetry(error: e, onRetry: _reload),
        data: (read) {
          final g = _newest(read);
          final me = g.members.where((m) => m.me).firstOrNull;
          final beforeOrder = g.status == 'open' || g.status == 'locked';
          final order = _orderOf(g);
          final iPaid = g.shares.any((s) => s.me && s.status == 'paid' && !s.paidByHost);
          // Paid here, and the group does not say it yet: nobody pays again.
          final paidNow = payment == PaymentCheck.succeeded && (_paysRest ? g.canCoverRest : g.canPay);
          return ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 32), children: [
            if (group.hasError)
              Padding(
                padding: const EdgeInsets.only(bottom: 16),
                child: StaleNote(error: group.error!, readAt: readAt(read), onRetry: _reload),
              ),
            Text(g.restaurant.name, style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800)),
            Text('${g.isHost ? 'You\'re the host' : 'Hosted by ${g.hostName}'} · '
                '${g.fulfillment == 'delivery' ? 'delivery to ${g.deliveryArea ?? 'the host'}' : 'pickup'} · '
                '${g.splitMode == 'each' ? 'everyone pays their share' : '${g.hostName} pays'}'),
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerLeft,
              child: Semantics(
                liveRegion: true, // a screen reader says the new state by itself
                child: StatusChip(g.order?.status ?? g.status, key: const ValueKey('group-status'), label: groupStatusLabel(g)),
              ),
            ),
            if (order != null && arrival(order) != null)
              Padding(padding: const EdgeInsets.only(top: 8), child: ArrivalTime(order, style: theme.textTheme.titleMedium)),
            if (order != null && order.progress!.step >= 0)
              Padding(padding: const EdgeInsets.only(top: 12), child: OrderSteps(order: order)),
            if (g.status == 'open')
              Card(
                child: ListTile(
                  leading: const Icon(Icons.qr_code_2_rounded),
                  title: SelectableText(g.code, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900, letterSpacing: 3)),
                  subtitle: Text('${g.members.length}/${g.maxMembers} people. Friends join with this code.'),
                  trailing: IconButton(
                    tooltip: 'Copy invite',
                    icon: const Icon(Icons.copy_rounded),
                    onPressed: () async {
                      await Clipboard.setData(ClipboardData(text: 'Join my Yummy Chops group order at ${g.restaurant.name} with code ${g.code}'));
                      if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Invite copied')));
                    },
                  ),
                ),
              ),
            if (g.cancelReason != null) Text(g.cancelReason!, style: TextStyle(color: theme.colorScheme.error)),
            // Only the host can open the order itself: everybody sees here what comes back of what they have paid. Also when
            // they paid too late, or for a share that was paid already: the list of shares does not say that.
            if (g.order case final order?)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: RefundCards(
                  orderId: order.id,
                  news: (g, payment),
                  expected: iPaid &&
                      (g.status == 'cancelled' || const ['refund_pending', 'partially_refunded', 'refunded'].contains(order.status)),
                  late: !iPaid,
                ),
              ),
            const SizedBox(height: 12),
            Wrap(alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center, spacing: 8, children: [
              Text('Everyone\'s items', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              if (g.status == 'open') FilledButton.tonalIcon(onPressed: _busy ? null : () => _addItems(g), icon: const Icon(Icons.add), label: const Text('Add items')),
            ]),
            for (final m in g.members) ...[
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text('${m.me ? 'You' : m.name}${m.isHost ? ' (host)' : ''}${m.ready ? ' · ready' : ''} · ${formatNaira(m.itemsKobo)}',
                    style: const TextStyle(fontWeight: FontWeight.w700)),
              ),
              for (final l in g.lines.where((l) => l.memberUid == m.uid))
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: Text('${l.quantity} × ${l.name}'),
                  subtitle: _about(l),
                  trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                    Text(formatNaira(l.lineTotalKobo)),
                    if (m.me && g.status == 'open')
                      IconButton(
                        tooltip: 'Remove ${l.name}',
                        onPressed: _busy ? null : () => _act((_) => _changeLines(g, (mine) => [...mine]..remove(_asOrdered(l)))),
                        icon: const Icon(Icons.delete_outline),
                      ),
                  ]),
                ),
            ],
            if (g.status == 'open' && me != null)
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: me.ready,
                title: const Text('I\'m done choosing'),
                onChanged: _busy ? null : (v) => _act((api) => api.setGroupReady(g.id, v)),
              ),
            if (g.isHost && beforeOrder) ...[
              const Divider(height: 32),
              Text('Place the order', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              const SizedBox(height: 8),
              SegmentedButton<String>(
                segments: const [ButtonSegment(value: 'each', label: Text('Everyone pays')), ButtonSegment(value: 'host', label: Text('I pay for all'))],
                selected: {g.splitMode},
                onSelectionChanged: _busy ? null : (s) => _act((api) => api.setGroupSplitMode(g.id, s.first)),
              ),
              if (_ifSoldOut ?? ref.watch(profileChoicesProvider).value?.ifUnavailable case final choice?) ...[
                const SizedBox(height: 16),
                Text(soldOutTitle, style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                const Text('This counts for everyone in the group.'),
                ListTileTheme.merge(
                  contentPadding: EdgeInsets.zero,
                  child: SoldOutChoice(value: choice, onChanged: _busy ? null : (choice) => setState(() => _ifSoldOut = choice)),
                ),
              ],
              const SizedBox(height: 8),
              if (g.fulfillment == 'pickup') ...[
                TextField(
                  key: const ValueKey('group-phone'),
                  controller: _phone,
                  keyboardType: TextInputType.phone,
                  onChanged: (_) => setState(() => _phoneProblem = null),
                  decoration: InputDecoration(
                    label: const WholeText('Your phone number'),
                    helperText: collectorsPhoneNote,
                    helperMaxLines: 3,
                    errorText: _phoneProblem,
                    errorMaxLines: 3,
                  ),
                ),
                const SizedBox(height: 12),
              ],
              TextField(
                controller: _voucher,
                textCapitalization: TextCapitalization.characters,
                decoration: const InputDecoration(label: WholeText('Voucher (optional)')),
              ),
              const SizedBox(height: 8),
              Wrap(spacing: 8, runSpacing: 8, children: [
                OutlinedButton(
                  onPressed: _busy ? null : () => _act((api) => api.lockGroup(g.id, g.status == 'open')),
                  child: Text(g.status == 'open' ? 'Lock the cart' : 'Unlock'),
                ),
                FilledButton(
                  key: const ValueKey('place-group-order'),
                  onPressed: _busy || g.lines.isEmpty ? null : () => _place(g),
                  child: const Text('Place group order'),
                ),
              ]),
              // On a line of its own: nobody presses it instead of the one that places the order.
              Padding(
                padding: const EdgeInsets.only(top: 24),
                child: TextButton(
                  key: const ValueKey('cancel-group-order'),
                  style: TextButton.styleFrom(foregroundColor: theme.colorScheme.error),
                  onPressed: _busy ? null : () => _cancel(g),
                  child: const Text('Cancel group order'),
                ),
              ),
            ],
            if (!g.isHost && beforeOrder && me != null)
              TextButton(onPressed: _busy ? null : () => _leave(g, me.uid), child: const Text('Leave this group order')),
            if (g.status == 'ordered') ...[
              const Divider(height: 32),
              GroupBillCard(group: g),
              if (paidNow)
                const Padding(
                  padding: EdgeInsets.only(top: 12),
                  child: Text('Payment received. It shows here in a moment.', style: TextStyle(fontWeight: FontWeight.w800)),
                )
              else if (g.canPay || g.canCoverRest) ...[
                const SizedBox(height: 8),
                const HowToPay(),
                if (g.canPay && g.myShare != null)
                  FilledButton(
                    key: const ValueKey('pay-share'),
                    onPressed: _busy ? null : () => _pay(rest: false),
                    child: Text('Pay my share · ${formatNaira(g.myShare!.amountKobo)}'),
                  ),
                if (g.canCoverRest)
                  OutlinedButton(onPressed: _busy ? null : () => _pay(rest: true), child: Text('Pay the rest · ${formatNaira(g.remainingKobo)}')),
                PaymentNote(payment),
              ],
              if (g.splitMode == 'host' && g.isHost && groupIsUnpaid(g))
                FilledButton(onPressed: () => context.push('/orders/${g.order!.id}'), child: Text('Pay ${formatNaira(g.totalKobo)} on the order page')),
              if (g.isHost && g.order != null)
                TextButton(onPressed: () => context.push('/orders/${g.order!.id}'), child: const Text('Track the order')),
            ],
            PayProblem(_problem),
          ]);
        },
      ),
    );
  }

  /// Under one of the items: what is wrong with it now, what they must not eat in it, what was chosen for it, and what the
  /// shop should know.
  Widget? _about(GroupLineView line) {
    final alarm = TextStyle(color: Theme.of(context).colorScheme.error, fontWeight: FontWeight.w700);
    final lines = [
      if (line.problem case final problem?) Text(problem, style: TextStyle(color: Theme.of(context).colorScheme.error)),
      if (line.allergies.isNotEmpty) ...[
        Text('Contains or may contain: ${line.allergies.join(', ')}', style: alarm),
        const Text('Your profile says you are allergic to this. Take it out unless you are sure you can have it.'),
      ],
      if (line.options.isNotEmpty) Text(line.options.join(' · ')),
      if (line.notes case final note? when note.isNotEmpty) Text('“$note”', style: const TextStyle(fontStyle: FontStyle.italic)),
    ];
    return lines.isEmpty ? null : Column(crossAxisAlignment: CrossAxisAlignment.start, children: lines);
  }
}

/// The order of a group as everybody in it may see it: where it is and when it arrives (only the host can open the
/// order itself). Null while there is none, and from an older server, which doesn't say where it is.
Order? _orderOf(GroupOrder g) {
  final o = g.order;
  if (o == null || o.progress == null) return null;
  return Order(
    id: o.id,
    shortCode: o.shortCode,
    status: o.status,
    restaurantName: g.restaurant.name,
    vertical: g.vertical,
    fulfillment: g.fulfillment,
    progress: o.progress,
    estimatedDeliveryAt: o.estimatedDeliveryAt,
  );
}

/// The bill once the host placed the order: what it is made of, everyone's share, and who has paid.
class GroupBillCard extends StatelessWidget {
  const GroupBillCard({super.key, required this.group});
  final GroupOrder group;

  @override
  Widget build(BuildContext context) {
    final g = group;
    final each = g.splitMode == 'each';
    final text = Theme.of(context).textTheme;
    // An amount goes under its name when there is no room next to it.
    Widget line(Widget name, Widget amount) => SizedBox(
          width: double.infinity,
          child: Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8,
            children: [name, amount],
          ),
        );
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      line(
        Text(each ? 'Who pays what' : '${g.hostName} is paying', style: text.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
        Text(formatNaira(g.totalKobo), style: const TextStyle(fontWeight: FontWeight.w900)),
      ),
      if (g.order?.breakdown case final breakdown?)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: FeeRows(breakdown: breakdown, delivery: g.fulfillment == 'delivery'),
        ),
      Text(
        '${each ? 'Each person pays for their own items. ' : ''}'
        'Delivery, fees, VAT and any discount are shared in proportion to what each person ordered.',
        style: const TextStyle(fontSize: 12),
      ),
      for (final s in g.shares)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: line(
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(s.me ? 'You' : s.name, style: TextStyle(fontWeight: s.me ? FontWeight.w800 : FontWeight.w500)),
              Text('Items ${formatNaira(s.itemsKobo)}', style: text.bodySmall),
            ]),
            Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
              Text(formatNaira(s.amountKobo), style: const TextStyle(fontWeight: FontWeight.w800)),
              if (each) Text(s.status == 'paid' ? (s.paidByHost ? 'Paid by ${g.hostName}' : 'Paid') : 'Not paid yet', style: const TextStyle(fontSize: 12)),
            ]),
          ),
        ),
      if (each && g.remainingKobo > 0)
        Text('${formatNaira(g.paidKobo)} paid, ${formatNaira(g.remainingKobo)} to go'
            '${g.payBy != null ? ' · pay by ${formatLocalWhen(g.payBy)} or the order is cancelled and refunded' : ''}.'),
    ]);
  }
}
