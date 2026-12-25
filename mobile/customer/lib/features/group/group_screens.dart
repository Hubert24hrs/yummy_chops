import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../providers.dart';
import '../../ui/payment_picker.dart';
import '../../widgets.dart';
import '../cart/contact_phone.dart';
import '../location/address_picker.dart';
import '../orders/order_parts.dart' show ArrivalTime, OrderSteps, StaleNote, arrival;
import '../restaurant/restaurant_screen.dart' show ItemSheet;

// ------------------------------------------------------------------------------------------ start a group
/// "Order with friends" from a store: delivery (where to, and the number the rider calls) or pickup, who pays, then
/// the group screen with its code.
class StartGroupSheet extends ConsumerStatefulWidget {
  const StartGroupSheet({super.key, required this.restaurantId});
  final String restaurantId;

  @override
  ConsumerState<StartGroupSheet> createState() => _StartGroupSheetState();
}

class _StartGroupSheetState extends ConsumerState<StartGroupSheet> {
  final _line1 = TextEditingController();
  final _phone = TextEditingController();

  /// A saved address, or the exact place the customer found; without one, the street typed is in the delivery area.
  DeliveryAddress? _picked;
  String _fulfillment = 'delivery';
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
    if (_busy) return; // pressed twice before the button is drawn as busy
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
          .copyWith(line1: line1, contactPhone: phone);
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final g = await ref.read(apiProvider).createGroup(
            restaurantId: widget.restaurantId,
            fulfillment: _fulfillment,
            address: address,
            splitMode: _split,
          );
      if (!mounted) return;
      if (address != null && phone != null) unawaited(rememberContactPhone(ref, phone, deliveredTo: _picked));
      final router = GoRouter.of(context);
      Navigator.pop(context);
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
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(left: 20, right: 20, bottom: MediaQuery.viewInsetsOf(context).bottom + 12),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('Order with friends', style: Theme.of(context).textTheme.headlineSmall),
          const Text('Friends join with a code and add their own items. You place one order when everyone is ready.'),
          const SizedBox(height: 12),
          SegmentedButton<String>(
            segments: const [ButtonSegment(value: 'delivery', label: Text('Delivery')), ButtonSegment(value: 'pickup', label: Text('Pickup'))],
            selected: {_fulfillment},
            onSelectionChanged: (s) => setState(() => _fulfillment = s.first),
          ),
          if (_fulfillment == 'delivery') ...[
            const SizedBox(height: 8),
            TextField(
              controller: _line1,
              decoration: InputDecoration(
                labelText: 'Street address',
                helperText: 'In ${_picked?.area ?? area.name}, ${_picked?.city ?? area.cityName}',
                suffixIcon: IconButton(
                  key: const ValueKey('group-find-address'),
                  tooltip: 'Find the exact address',
                  onPressed: _busy ? null : _find,
                  icon: const Icon(Icons.search_rounded),
                ),
              ),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: _phone,
              keyboardType: TextInputType.phone,
              decoration: const InputDecoration(labelText: 'Phone number', helperText: 'The rider calls this number'),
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
          if (_error != null)
            Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
          const SizedBox(height: 12),
          FilledButton(key: const ValueKey('start-group'), onPressed: _busy ? null : _start, child: Text(_busy ? 'Please wait…' : 'Start and get a code')),
        ]),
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

class _GroupHubScreenState extends ConsumerState<GroupHubScreen> {
  late final _code = TextEditingController(text: widget.initialCode ?? '');
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _join() async {
    if (_busy) return; // pressed twice before the button is drawn as busy
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final g = await ref.read(apiProvider).joinGroup(_code.text.trim());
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
        const Text('Order together from one store. Everyone picks their own food, and pays their own share or lets the host pay.'),
        const SizedBox(height: 16),
        Row(children: [
          Expanded(child: TextField(controller: _code, textCapitalization: TextCapitalization.characters, decoration: const InputDecoration(labelText: 'Group code'))),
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
  String? _error;

  @override
  void initState() {
    super.initState();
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
    super.dispose();
  }

  @override
  void paymentChecked() => ref.invalidate(groupProvider(widget.id));

  List<CartLine> _myLines(GroupOrder g, {String? except}) {
    final me = g.members.where((m) => m.me).firstOrNull;
    return [
      for (final l in g.lines)
        if (l.memberUid == me?.uid && l.id != except) CartLine(itemId: l.itemId, quantity: l.quantity, selections: l.selections, notes: l.notes),
    ];
  }

  Future<void> _act(Future<void> Function(GudMealApi api) run) async {
    if (_busy) return; // pressed twice before the buttons are drawn as busy
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await run(ref.read(apiProvider));
      if (mounted) ref.invalidate(groupProvider(widget.id));
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pay({required bool rest}) => _act((api) async {
        final res = await (rest ? _restKey : _shareKey).send(widget.id, (key) => api.payGroupShare(widget.id, key, coverRest: rest));
        // Checked when the customer comes back to the app: there is nothing to check before they have paid.
        paymentPageOpened(res.payment.reference);
        await launchUrl(Uri.parse(res.payment.authorizationUrl), mode: LaunchMode.inAppBrowserView);
      });

  void _addItems(GroupOrder g) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (sheetContext) => Consumer(builder: (context, ref, _) {
        final detail = ref.watch(restaurantDetailProvider(g.restaurant.id));
        return SizedBox(
          height: MediaQuery.sizeOf(context).height * 0.75,
          child: detail.when(
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (e, _) => Center(child: Text(e is ApiException ? e.message : 'Menu unavailable')),
            data: (d) => ListView(children: [
              for (final s in d.sections) ...[
                Padding(padding: const EdgeInsets.fromLTRB(16, 12, 16, 4), child: Text(s.category.name, style: Theme.of(context).textTheme.titleMedium)),
                for (final item in s.items)
                  ListTile(
                    enabled: item.isAvailable,
                    title: Text(item.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text(formatNaira(item.priceKobo)),
                    trailing: const Icon(Icons.add_circle_rounded),
                    onTap: () => showModalBottomSheet<void>(
                      context: context,
                      isScrollControlled: true,
                      showDragHandle: true,
                      builder: (_) => ItemSheet(
                        item: item,
                        groups: d.optionGroups,
                        restaurantId: d.restaurant.id,
                        restaurantName: d.restaurant.name,
                        onAdd: (line) {
                          Navigator.pop(sheetContext);
                          _act((api) => api.setGroupLines(g.id, [..._myLines(g), line]));
                        },
                      ),
                    ),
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
        data: (g) {
          final me = g.members.where((m) => m.me).firstOrNull;
          final beforeOrder = g.status == 'open' || g.status == 'locked';
          final order = _orderOf(g);
          return ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 32), children: [
            if (group.hasError)
              Padding(
                padding: const EdgeInsets.only(bottom: 16),
                child: StaleNote(error: group.error!, readAt: readAt(g), onRetry: _reload),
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
                  subtitle: l.problem != null
                      ? Text(l.problem!, style: TextStyle(color: theme.colorScheme.error))
                      : (l.options.isEmpty ? null : Text(l.options.join(' · '))),
                  trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                    Text(formatNaira(l.lineTotalKobo)),
                    if (m.me && g.status == 'open')
                      IconButton(
                        tooltip: 'Remove ${l.name}',
                        onPressed: _busy ? null : () => _act((api) => api.setGroupLines(g.id, _myLines(g, except: l.id))),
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
              const SizedBox(height: 8),
              TextField(controller: _voucher, textCapitalization: TextCapitalization.characters, decoration: const InputDecoration(labelText: 'Voucher (optional)')),
              const SizedBox(height: 8),
              Wrap(spacing: 8, runSpacing: 8, children: [
                OutlinedButton(
                  onPressed: _busy ? null : () => _act((api) => api.lockGroup(g.id, g.status == 'open')),
                  child: Text(g.status == 'open' ? 'Lock the cart' : 'Unlock'),
                ),
                FilledButton(
                  key: const ValueKey('place-group-order'),
                  onPressed: _busy || g.lines.isEmpty
                      ? null
                      : () => _act((api) async {
                            final v = _voucher.text.trim();
                            final voucher = v.isEmpty ? null : v.toUpperCase();
                            // A retry keeps the key; a changed voucher, or a "no" from the server (an item sold
                            // out, say), makes the next attempt a new request.
                            await _checkoutKey.send(voucher, (key) => api.checkoutGroup(g.id, key, voucher: voucher));
                          }),
                  child: const Text('Place group order'),
                ),
                TextButton(onPressed: _busy ? null : () => _act((api) => api.cancelGroup(g.id)), child: const Text('Cancel')),
              ]),
            ],
            if (!g.isHost && beforeOrder && me != null)
              TextButton(
                onPressed: _busy
                    ? null
                    : () => _act((api) async {
                          await api.leaveGroup(g.id, me.uid);
                          ref.invalidate(myGroupsProvider);
                          if (context.mounted) context.go('/group');
                        }),
                child: const Text('Leave this group order'),
              ),
            if (g.status == 'ordered') ...[
              const Divider(height: 32),
              GroupBillCard(group: g),
              if (g.canPay || g.canCoverRest) ...[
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
              ],
              if (g.splitMode == 'host' && g.isHost && groupIsUnpaid(g))
                FilledButton(onPressed: () => context.push('/orders/${g.order!.id}'), child: Text('Pay ${formatNaira(g.totalKobo)} on the order page')),
              if (g.isHost && g.order != null)
                TextButton(onPressed: () => context.push('/orders/${g.order!.id}'), child: const Text('Track the order')),
            ],
            if (_error != null)
              Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error, fontWeight: FontWeight.w600))),
          ]);
        },
      ),
    );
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

/// Everyone's share once the host placed the order, and who has paid.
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
      const Text('Each person pays for their own items; delivery, fees, VAT and discounts are shared in proportion.',
          style: TextStyle(fontSize: 12)),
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
