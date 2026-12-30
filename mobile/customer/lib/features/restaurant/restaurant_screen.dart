import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../shops.dart';
import '../../ui/components.dart';
import '../../widgets.dart';
import '../cart/cart_controller.dart';
import '../group/group_screens.dart' show StartGroupSheet;
import '../orders/order_forms.dart' show OneAtATime;
import '../orders/order_parts.dart' show ProblemText;
import 'shop_view.dart';

class RestaurantScreen extends ConsumerStatefulWidget {
  /// [initialItemId] opens that dish straight away (e.g. "Order food" on a Discover dish).
  const RestaurantScreen({super.key, required this.id, this.initialItemId});
  final String id;
  final String? initialItemId;

  @override
  ConsumerState<RestaurantScreen> createState() => _RestaurantScreenState();
}

class _RestaurantScreenState extends ConsumerState<RestaurantScreen> {
  bool _openedInitialItem = false;

  @override
  void initState() {
    super.initState();
    againWhenOpened(ref, restaurantDetailProvider(widget.id));
  }

  void _openItem(MenuItem item, RestaurantDetail d) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (_) => _ItemNow(item: item, detail: d),
    );
  }

  /// Opens [RestaurantScreen.initialItemId] once, after the menu has loaded, if it can be ordered now.
  void _maybeOpenInitialItem(RestaurantDetail d) {
    final wanted = widget.initialItemId;
    if (wanted == null || _openedInitialItem) return;
    _openedInitialItem = true;
    final r = d.restaurant;
    final item = [for (final s in d.sections) ...s.items].where((i) => i.id == wanted).firstOrNull;
    if (item == null || !item.isAvailable || r.whyNoOrders != null) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _openItem(item, d);
    });
  }

  @override
  Widget build(BuildContext context) {
    final provider = restaurantDetailProvider(widget.id);
    final menu = ref.watch(provider);
    Future<void> readAgain() => ref.refresh(provider.future).then((_) {}, onError: (_) {});
    final cart = ref.watch(cartProvider);
    return Scaffold(
      appBar: menu.hasValue ? null : AppBar(), // the way back, until the shop's own bar is there
      floatingActionButton: !cart.isEmpty
          ? FloatingActionButton.extended(
              onPressed: () => context.push('/cart'),
              icon: const Icon(Icons.shopping_bag_rounded),
              label: Text('View cart · ${formatNaira(cart.subtotalKobo)}'),
            )
          : null,
      body: RefreshIndicator(
        onRefresh: readAgain,
        child: menu.when(
          // The menu that was there stays, the server decides what can still be ordered.
          skipError: true,
          skipLoadingOnReload: true,
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => ErrorRetry(error: e, onRetry: readAgain),
          data: (d) {
            final r = d.restaurant;
            final why = r.whyNoOrders;
            final canOrder = why == null;
            _maybeOpenInitialItem(d);
            // Supermarkets, pharmacies and markets are browsed by the aisle, not as a menu.
            if (serviceCopy(r.vertical).isRetail) {
              return ShopView(detail: d, canOrder: canOrder, onOpen: _openItem);
            }
            return CustomScrollView(slivers: [
              ShopHead(r),
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    ShopName(r.name),
                    if (r.description.isNotEmpty) Text(r.description),
                    const SizedBox(height: 8),
                    Text('${ratingSummary(r.rating, r.ratingCount)} · ${serviceCopy(r.vertical).readyIn} ~${d.avgPrepMinutes} min · ${d.address}',
                        style: Theme.of(context).textTheme.bodySmall),
                    ShopTerms(r),
                    if (canOrder && d.groupOrders)
                      Padding(
                        padding: const EdgeInsets.only(top: 12),
                        child: OutlinedButton.icon(
                          key: const ValueKey('order-with-friends'),
                          onPressed: () => showModalBottomSheet<void>(
                            context: context,
                            isScrollControlled: true,
                            showDragHandle: true,
                            builder: (_) => StartGroupSheet(shop: r),
                          ),
                          icon: const Icon(Icons.groups_rounded),
                          label: const Text('Order with friends'),
                        ),
                      ),
                    if (why != null) ShopNote(why),
                  ]),
                ),
              ),
              for (final section in d.sections) ...[
                SliverToBoxAdapter(
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                    child: Text(section.category.name, style: Theme.of(context).textTheme.titleLarge),
                  ),
                ),
                SliverList.builder(
                  itemCount: section.items.length,
                  itemBuilder: (_, i) {
                    final item = section.items[i];
                    return ListTile(
                      enabled: canOrder && item.isAvailable,
                      leading: item.imageUrl == null
                          ? null
                          : ClipRRect(
                              borderRadius: BorderRadius.circular(10),
                              child: SizedBox.square(dimension: 56, child: MenuPhoto(url: item.imageUrl, fallback: const SizedBox())),
                            ),
                      title: Text(item.unitLabel == null ? item.name : '${item.name} · ${item.unitLabel}', style: const TextStyle(fontWeight: FontWeight.w700)),
                      subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text([formatNaira(item.priceKobo), if (item.serves > 1) 'Serves ${item.serves}', if (!item.isAvailable) 'Sold out'].join(' · ')),
                        if (item.onlyLeft case final left?) Text(left, style: const TextStyle(fontWeight: FontWeight.w700)),
                      ]),
                      trailing: const Icon(Icons.add_circle_rounded),
                      onTap: () => _openItem(item, d),
                    );
                  },
                ),
              ],
              const SliverToBoxAdapter(child: SizedBox(height: 96)),
            ]);
          },
        ),
      ),
    );
  }
}

/// The window of a dish or product, as the menu has it now: the menu is read again while somebody chooses.
class _ItemNow extends ConsumerWidget {
  const _ItemNow({required this.item, required this.detail});

  /// As they were when it was opened.
  final MenuItem item;
  final RestaurantDetail detail;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final shop = detail.restaurant;
    final menu = ref.watch(restaurantDetailProvider(shop.id)).value ?? detail;
    final now = [for (final s in menu.sections) ...s.items].where((i) => i.id == item.id).firstOrNull;
    final inCart = ref.watch(
      cartProvider.select((cart) => [
            for (final line in cart.items)
              if (line.restaurantId == shop.id && line.itemId == item.id) line.quantity,
          ].fold(0, (all, quantity) => all + quantity)),
    );
    return ItemSheet(
      item: now ?? item.copyWith(isAvailable: false), // taken off the menu
      groups: menu.optionGroups,
      restaurantId: shop.id,
      restaurantName: shop.name,
      vertical: shop.vertical,
      inCart: inCart,
      whyNoOrders: menu.restaurant.whyNoOrders,
    );
  }
}

class ItemSheet extends ConsumerStatefulWidget {
  const ItemSheet({
    super.key,
    required this.item,
    required this.groups,
    required this.restaurantId,
    required this.restaurantName,
    this.vertical = 'food',
    this.inCart = 0,
    this.whyNoOrders,
    this.onAdd,
    this.allergies,
    this.onAllergies,
    this.goToCart = true,
  });
  final MenuItem item;
  final Map<String, OptionGroup> groups;
  final String restaurantId;
  final String restaurantName;

  /// The service of the shop: it says who reads the note.
  final String vertical;

  /// How many of it are in the cart already. When only a few are left, they count.
  final int inCart;

  /// Why the shop takes no orders (it can pause, or close, while somebody chooses), or null.
  final String? whyNoOrders;

  /// Group orders: the chosen line goes to the caller instead of into this phone's cart. The sheet stays open, with what
  /// was chosen and what is wrong, until it is done, and then closes with `true`.
  final Future<void> Function(CartLine line)? onAdd;

  /// Group orders: what this person is allergic to. Checkout asks it, but only the host of a group gets there. What is typed
  /// goes to [onAllergies], for their next dish.
  final String? allergies;
  final ValueChanged<String>? onAllergies;

  /// After adding, open the cart (false when the sheet was opened from the cart itself).
  final bool goToCart;

  @override
  ConsumerState<ItemSheet> createState() => _ItemSheetState();
}

class _ItemSheetState extends ConsumerState<ItemSheet> with OneAtATime {
  final Map<String, List<String>> _chosen = {};
  final _note = TextEditingController();
  late final _allergies = TextEditingController(text: widget.allergies);
  int _qty = 1;

  @override
  void dispose() {
    _note.dispose();
    _allergies.dispose();
    super.dispose();
  }

  /// The menu is read again while they choose. What the shop took off it is not chosen any more: here nobody could take it off,
  /// and nothing could be added with it.
  @override
  void didUpdateWidget(ItemSheet before) {
    super.didUpdateWidget(before);
    for (final MapEntry(key: group, value: chosen) in _chosen.entries.toList()) {
      final there = {for (final choice in widget.groups[group]?.choices ?? const <OptionChoice>[]) choice.id};
      _chosen[group] = [...chosen.where(there.contains)];
    }
  }

  void _toggle(OptionGroup g, String id) => setState(() {
        final current = [...(_chosen[g.id] ?? const <String>[])];
        if (g.maxSelect == 1) {
          // Tapping the chosen one again takes an optional extra off; a required choice always keeps one.
          _chosen[g.id] = current.contains(id) && g.minSelect == 0 ? [] : [id];
        } else if (current.contains(id)) {
          _chosen[g.id] = current..remove(id);
        } else if (current.length < g.maxSelect) {
          _chosen[g.id] = current..add(id);
        }
      });

  /// How many can be added now: 20 at once, and no more than are left.
  int get _room => switch (widget.item.stockLeft) {
        final left? => (left - widget.inCart).clamp(0, 20),
        null => 20,
      };

  /// What was asked for, as far as it is there. One at least: when there is none, the sheet says so.
  int get _quantity => _room == 0 ? 1 : _qty.clamp(1, _room);

  /// Why it can't be added, or null.
  String? get _why {
    final item = widget.item;
    if (widget.whyNoOrders case final why?) return why;
    if (!item.isAvailable || item.stockLeft == 0) return 'Sold out';
    if (_room == 0) return item.stockLeft == 1 ? 'The last one is in your cart already' : 'The last ${item.stockLeft} are in your cart already';
    return validateSelections(item, widget.groups, _chosen);
  }

  void _add() {
    if (!(ModalRoute.of(context)?.isCurrent ?? true)) return; // pressed twice: the sheet is closing already
    final item = widget.item;
    final note = _note.text.trim();
    final line = CartLine(
      itemId: item.id,
      quantity: _quantity,
      selections: [
        for (final gid in item.optionGroupIds)
          if (_chosen[gid] case final chosen? when chosen.isNotEmpty) OptionSelection(groupId: gid, choiceIds: chosen),
      ],
      notes: note.isEmpty ? null : note,
    );
    if (widget.onAdd case final add?) {
      once(() async {
        await add(withAllergies([line], _allergies.text).first);
        if (mounted && (ModalRoute.isCurrentOf(context) ?? false)) Navigator.pop(context, true);
      });
      return;
    }
    ref.read(cartProvider.notifier).add(widget.restaurantId, widget.restaurantName, CartItem.of(line, item, widget.groups)!);
    // One cart holds every shop's items: the customer goes straight to it.
    final router = GoRouter.maybeOf(context);
    Navigator.pop(context);
    if (widget.goToCart) router?.push('/cart');
  }

  @override
  Widget build(BuildContext context) {
    final item = widget.item;
    final error = _why;
    final unit = item.priceKobo + optionsPriceKobo(item, widget.groups, _chosen);
    final service = serviceCopy(widget.vertical);
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(left: 20, right: 20, bottom: MediaQuery.viewInsetsOf(context).bottom + 12),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Flexible(
            child: SingleChildScrollView(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(item.unitLabel == null ? item.name : '${item.name} · ${item.unitLabel}', style: Theme.of(context).textTheme.headlineSmall),
                if (item.onlyLeft case final left?)
                  Padding(padding: const EdgeInsets.only(top: 4), child: Text(left, style: const TextStyle(fontWeight: FontWeight.w700))),
                if (item.description.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 4), child: Text(item.description)),
                if (item.allergens.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 4), child: Text('Contains: ${item.allergens.join(', ')}', style: Theme.of(context).textTheme.bodySmall)),
                for (final gid in item.optionGroupIds)
                  if (widget.groups[gid] case final g?) ...[
                    const SizedBox(height: 16),
                    Text('${g.name}${g.minSelect > 0 ? ' (required)' : ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
                    Wrap(spacing: 8, runSpacing: 4, children: [
                      for (final c in g.choices)
                        if ((_chosen[g.id] ?? const []).contains(c.id) case final picked)
                          FilterChip(
                            label: Text([
                              c.name,
                              if (!c.isAvailable) '· Sold out' else if (c.priceDeltaKobo > 0) '+${formatNaira(c.priceDeltaKobo)}',
                            ].join(' ')),
                            selected: picked,
                            // What sold out since it was chosen can be taken off.
                            onSelected: c.isAvailable || picked ? (_) => _toggle(g, c.id) : null,
                          ),
                    ]),
                  ],
                const SizedBox(height: 20),
                if (widget.onAdd != null) ...[
                  TextField(
                    controller: _allergies,
                    onChanged: widget.onAllergies,
                    maxLength: allergiesMaxLength,
                    decoration: const InputDecoration(
                      label: WholeText('Any allergies? (optional)'),
                      hintText: 'e.g. peanuts, shellfish',
                      helperText: 'The shop gets a warning with it. Your group sees it too.',
                      helperMaxLines: 3,
                    ),
                  ),
                  const SizedBox(height: 12),
                ],
                TextField(
                  controller: _note,
                  minLines: 1,
                  maxLines: 3,
                  maxLength: noteMaxLength,
                  textCapitalization: TextCapitalization.sentences,
                  decoration: InputDecoration(
                    label: WholeText('Notes for ${service.notesFor} (optional)'),
                    hintText: service.notesHint,
                  ),
                ),
              ]),
            ),
          ),
          // Always in sight, however much there is to choose.
          const SizedBox(height: 12),
          Row(children: [
            IconButton.outlined(
                tooltip: 'Fewer', onPressed: _quantity > 1 ? () => setState(() => _qty = _quantity - 1) : null, icon: const Icon(Icons.remove)),
            Padding(padding: const EdgeInsets.symmetric(horizontal: 12), child: Text('$_quantity', style: Theme.of(context).textTheme.titleLarge)),
            IconButton.outlined(
                tooltip: 'More', onPressed: _quantity < _room ? () => setState(() => _qty = _quantity + 1) : null, icon: const Icon(Icons.add)),
            const SizedBox(width: 12),
            Expanded(
              child: FilledButton(
                onPressed: error == null && !busy ? _add : null,
                child: Text(busy ? 'Adding…' : 'Add to cart · ${formatNaira(unit * _quantity)}', textAlign: TextAlign.center),
              ),
            ),
          ]),
          if (error != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Semantics(liveRegion: true, child: Text(error, style: Theme.of(context).textTheme.bodySmall)),
            ),
          ProblemText(problem),
        ]),
      ),
    );
  }
}
