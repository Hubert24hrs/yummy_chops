import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/components.dart';
import '../../widgets.dart';
import '../cart/cart_controller.dart';
import 'order_changes.dart' show PleaseChooseMark, isWaitingForChoice;
import 'order_forms.dart' show OrderAgainButton;
import 'order_parts.dart';

const _active = activeOrderStatuses;

/// Orders: in-progress tracking, the cart you haven't finished, history and what you've spent. The list is read
/// again each time the tab shows and when the app comes back to the front (a list read once, when there were no
/// orders yet, stayed empty after paying).
class OrdersScreen extends ConsumerStatefulWidget {
  const OrdersScreen({super.key});

  @override
  ConsumerState<OrdersScreen> createState() => _OrdersScreenState();
}

class _OrdersScreenState extends ConsumerState<OrdersScreen> with WidgetsBindingObserver, ReadAgainWhenShown {
  @override
  void readAgain() {
    ref.invalidate(myOrdersProvider);
    ref.invalidate(orderSummaryProvider);
  }

  @override
  Widget build(BuildContext context) {
    // No sign-in here: the app has signed in a guest (or the customer) before this tab shows (GuestGate in app.dart).
    final theme = Theme.of(context);
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(
          title: Text('Orders', style: theme.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
          bottom: const TabBar(tabs: [Tab(text: 'In progress'), Tab(text: 'History')]),
        ),
        body: TabBarView(children: [_InProgress(), _History()]),
      ),
    );
  }
}

/// Reads the list again and waits for the answer. The list itself shows what went wrong.
Future<void> _reload(WidgetRef ref) => ref.refresh(myOrdersProvider.future).then((_) {}, onError: (_) {});

/// The orders of one tab. When they can't be read again they stay, with a note about it.
class _OrderList extends ConsumerWidget {
  const _OrderList({required this.active, required this.empty});
  final bool active;
  final Widget empty;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final orders = ref.watch(myOrdersProvider);
    return orders.when(
      skipError: true,
      loading: () => const Padding(padding: EdgeInsets.all(32), child: Center(child: CircularProgressIndicator())),
      error: (e, _) => ErrorRetry(error: e, onRetry: () => _reload(ref)),
      data: (list) {
        final shown = list.where((o) => _active.contains(o.status) == active).toList();
        return Column(children: [
          if (orders.hasError)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 10),
              child: StaleNote(error: orders.error!, readAt: readAt(list), onRetry: () => _reload(ref)),
            ),
          if (shown.isEmpty) empty else for (final o in shown) _OrderRow(key: ValueKey(o.id), order: o),
        ]);
      },
    );
  }
}

class _InProgress extends ConsumerWidget {
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final cart = ref.watch(cartProvider);
    return RefreshIndicator(
      onRefresh: () => _reload(ref),
      child: ListView(padding: const EdgeInsets.only(top: 8, bottom: 96), children: [
        const _OrderList(
          active: true,
          empty: EmptyState(icon: Icons.shopping_bag_outlined, title: 'Track your orders', body: 'Your ongoing orders will be listed here'),
        ),
        const SectionTitle('Continue your order'),
        if (cart.isEmpty)
          const EmptyState(icon: Icons.shopping_cart_outlined, title: 'No carts yet', body: 'Add items from stores to create new carts')
        else
          Card(
            margin: const EdgeInsets.symmetric(horizontal: 16),
            child: ListTile(
              leading: const CircleAvatar(child: Icon(Icons.shopping_cart_rounded)),
              title: Text(cart.shops.length > 1 ? 'Your cart · ${cart.shops.length} shops' : cart.title, style: const TextStyle(fontWeight: FontWeight.w700)),
              subtitle: Text('${cart.count} ${cart.count == 1 ? 'item' : 'items'} · ${formatNaira(cart.subtotalKobo)}'),
              trailing: FilledButton(onPressed: () => context.push('/cart'), child: const Text('View cart')),
            ),
          ),
      ]),
    );
  }
}

class _History extends ConsumerWidget {
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final summary = ref.watch(orderSummaryProvider);
    return RefreshIndicator(
      onRefresh: () {
        ref.invalidate(orderSummaryProvider);
        return _reload(ref);
      },
      child: ListView(padding: const EdgeInsets.only(top: 8, bottom: 96), children: [
        summary.when(
          loading: () => const SizedBox.shrink(),
          error: (_, _) => const SizedBox.shrink(),
          data: (s) => s.ordersCount == 0 ? const SizedBox.shrink() : _SpendCard(summary: s),
        ),
        const _OrderList(
          active: false,
          empty: EmptyState(
              icon: Icons.receipt_long_outlined, title: 'No past orders yet', body: 'Completed, cancelled and refunded orders appear here'),
        ),
        const _OlderOrders(),
      ]),
    );
  }
}

/// What is further back than the latest orders, for who wants to see it.
class _OlderOrders extends ConsumerWidget {
  const _OlderOrders();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final latest = ref.watch(myOrdersProvider).value ?? const <Order>[];
    final older = ref.watch(olderOrdersProvider);
    if (older.value case final all?) {
      return Column(children: [
        for (final o in all)
          if (!latest.any((known) => known.id == o.id)) _OrderRow(key: ValueKey(o.id), order: o),
        if (all.length >= mostOrders) const Text('These are your last $mostOrders orders.'),
      ]);
    }
    if (latest.length < latestOrders) return const SizedBox.shrink(); // these are all
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: Column(children: [
        OutlinedButton(
          onPressed: older.isLoading ? null : ref.read(olderOrdersProvider.notifier).read,
          child: Text(older.isLoading ? 'Looking for them…' : 'Show older orders'),
        ),
        if (older.hasError && !older.isLoading) ProblemText('${older.error}'),
      ]),
    );
  }
}

class _SpendCard extends StatelessWidget {
  const _SpendCard({required this.summary});
  final OrderSummary summary;

  static const _names = serviceNames;

  @override
  Widget build(BuildContext context) {
    final s = summary;
    return Container(
      margin: const EdgeInsets.fromLTRB(16, 8, 16, 12),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(gradient: brandGradient, borderRadius: BorderRadius.circular(GmRadius.lg)),
      child: DefaultTextStyle(
        style: const TextStyle(color: Colors.white),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('You’ve spent', style: TextStyle(fontWeight: FontWeight.w600)),
          Text(formatNaira(s.totalSpentKobo), style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w900)),
          Text('${s.ordersCount} paid ${s.ordersCount == 1 ? 'order' : 'orders'} · ${formatNaira(s.thisMonthSpentKobo)} this month'),
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 6, children: [
            for (final e in s.byVertical.entries)
              if (e.value.orders > 0)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(color: Colors.white24, borderRadius: BorderRadius.circular(999)),
                  child: Text('${_names[e.key] ?? e.key}: ${formatNaira(e.value.spentKobo)}', style: const TextStyle(fontWeight: FontWeight.w700)),
                ),
          ]),
          if (s.refundedKobo > 0) ...[const SizedBox(height: 8), Text('Refunded: ${formatNaira(s.refundedKobo)}')],
        ]),
      ),
    );
  }
}

class _OrderRow extends StatelessWidget {
  const _OrderRow({super.key, required this.order});
  final Order order;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final o = order;
    final icon = switch (o.vertical) {
      'parcel' => Icons.local_shipping_rounded,
      'waybill' => Icons.alt_route_rounded,
      _ => serviceCopy(o.vertical).icon,
    };
    final calledOff = o.cancellation?.text ?? '';
    return Card(
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 10),
      clipBehavior: Clip.antiAlias,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        MergeSemantics(
          child: InkWell(
            onTap: () => context.push('/orders/${o.id}'),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                CircleAvatar(backgroundColor: theme.colorScheme.primaryContainer, child: Icon(icon, color: brandRed)),
                const SizedBox(width: 16),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    SizedBox(
                      width: double.infinity,
                      // The price goes under the name when there is no room next to it.
                      child: Wrap(alignment: WrapAlignment.spaceBetween, spacing: 8, children: [
                        Text(orderTitle(o), style: const TextStyle(fontWeight: FontWeight.w700)),
                        Text(formatNaira(o.breakdown?.totalKobo), style: const TextStyle(fontWeight: FontWeight.w800)),
                      ]),
                    ),
                    const SizedBox(height: 6),
                    if (isWaitingForChoice(o)) const Padding(padding: EdgeInsets.only(bottom: 6), child: PleaseChooseMark()),
                    StatusChip(o.status, label: o.progress?.label),
                    const SizedBox(height: 6),
                    ChosenTime(o),
                    ArrivalTime(o),
                    if (calledOff.isNotEmpty) Text(calledOff),
                    Text(
                      ['#${o.shortCode}', if (o.createdAt != null) formatLocalWhen(o.createdAt)].join(' · '),
                      style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
                    ),
                  ]),
                ),
              ]),
            ),
          ),
        ),
        if (o.actions?.reorder ?? false)
          Padding(padding: const EdgeInsets.fromLTRB(16, 0, 16, 16), child: OrderAgainButton(order: o)),
      ]),
    );
  }
}
