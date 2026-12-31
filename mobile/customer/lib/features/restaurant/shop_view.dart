import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../favourites.dart';
import '../../providers.dart';
import '../../shops.dart';
import '../../ui/components.dart';
import '../cart/cart_controller.dart';
import '../cart/widgets/cart_widgets.dart' show SoftBanner;

/// A shop that sells products by the aisle (Shop & Groceries, Pharmacy, Buy Foodstuff), laid out the way people know
/// from supermarket and market delivery apps (ADR-0018): search, what's popular, the aisles, a few products per
/// aisle with "View more", sizes or market measures, "From" prices and out-of-stock labels.
class ShopView extends StatefulWidget {
  const ShopView({super.key, required this.detail, required this.canOrder, required this.onOpen});
  final RestaurantDetail detail;
  final bool canOrder;
  final void Function(MenuItem item, RestaurantDetail detail) onOpen;

  @override
  State<ShopView> createState() => _ShopViewState();
}

/// The top of a shop's page: its picture with the way back and the heart. When the page is scrolled, a bar with the name
/// stays. The whole name stands under the picture ([ShopName]).
class ShopHead extends StatelessWidget {
  const ShopHead(this.shop, {super.key});
  final RestaurantCard shop;

  static const _height = 180.0;

  @override
  Widget build(BuildContext context) => SliverAppBar(
        expandedHeight: _height,
        pinned: true,
        // On a white disc like the heart: a picture can have any colour.
        leading: ModalRoute.of(context)?.impliesAppBarDismissal ?? false
            ? const Padding(
                padding: EdgeInsets.all(4),
                child: Material(color: Colors.white, shape: CircleBorder(), elevation: 2, child: BackButton(color: Color(0xFF2A0D06))),
              )
            : null,
        title: Builder(builder: (context) {
          final page = Scrollable.of(context).position;
          return ListenableBuilder(
            listenable: page,
            // By then the name under the picture is out of sight.
            builder: (_, _) => page.pixels < _height ? const SizedBox.shrink() : Text(shop.name),
          );
        }),
        actions: [FavouriteHeart(shop), const SizedBox(width: 8)],
        flexibleSpace: FlexibleSpaceBar(background: MerchantArt(merchant: shop, height: 220)),
      );
}

/// The name of a shop, under its picture. It is what is read out when the page opens, like the title of another page.
class ShopName extends StatelessWidget {
  const ShopName(this.name, {super.key});
  final String name;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 6),
        child: Semantics(
          header: true,
          namesRoute: true,
          child: Text(name, style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900)),
        ),
      );
}

/// Why nobody can order from the shop now, at the top of its page.
class ShopNote extends StatelessWidget {
  const ShopNote(this.why, {super.key});
  final String why;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 12),
        child: Text(why, style: TextStyle(color: Theme.of(context).colorScheme.error, fontWeight: FontWeight.w700)),
      );
}

/// What a delivery costs where they are and how long it takes, and the shop's offers, whole and with their codes.
class ShopTerms extends ConsumerWidget {
  const ShopTerms(this.shop, {super.key});
  final RestaurantCard shop;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final delivery = deliveryLabel(shop);
    final comes = shop.deliversToLocation != false;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (delivery.isNotEmpty)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Row(children: [
            Icon(Icons.delivery_dining_rounded, size: 20, color: Theme.of(context).colorScheme.onSurfaceVariant),
            const SizedBox(width: 8),
            Expanded(
              child: Text.rich(TextSpan(children: [
                TextSpan(text: delivery, style: const TextStyle(fontWeight: FontWeight.w800)),
                if (shop.etaMinutes case final minutes? when comes && shop.whyNoOrders == null) TextSpan(text: ' · $minutes min'),
                TextSpan(text: ' ${comes ? 'to' : 'for'} ${ref.watch(areaProvider).name}'),
              ])),
            ),
          ]),
        ),
      for (final offer in shop.promotions) Padding(padding: const EdgeInsets.only(top: 8), child: _Offer(offer)),
    ]);
  }
}

class _Offer extends StatelessWidget {
  const _Offer(this.offer);
  final PromoBadge offer;

  @override
  Widget build(BuildContext context) {
    final PromoBadge(:code, :label, minSubtotalKobo: least) = offer;
    // Our team writes it with a full stop, or without one.
    final what = label == code ? '' : '$label${RegExp(r'[.!?]$').hasMatch(label) ? '' : '.'} ';
    return SoftBanner(
      icon: Icons.local_offer_rounded,
      child: Row(children: [
        Expanded(
          child: Text.rich(TextSpan(text: '${what}Type ', children: [
            TextSpan(text: code, style: const TextStyle(fontWeight: FontWeight.w800)),
            TextSpan(text: ' at checkout.${least > 0 ? ' It works on orders of ${formatNaira(least)} or more, before delivery and fees.' : ''}'),
          ])),
        ),
        IconButton(
          tooltip: 'Copy the code $code',
          icon: const Icon(Icons.copy_rounded),
          onPressed: () {
            Clipboard.setData(ClipboardData(text: code));
            ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Copied')));
          },
        ),
      ]),
    );
  }
}

/// In-stock products first (as listed), then the ones that are out of stock.
List<MenuItem> _inStockFirst(Iterable<MenuItem> items) =>
    [...items.where((i) => i.isAvailable), ...items.where((i) => !i.isAvailable)];

class _ShopViewState extends State<ShopView> {
  String _query = '';

  void _openAisle(MenuSection aisle) {
    Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => AisleScreen(detail: widget.detail, aisle: aisle, onOpen: widget.onOpen),
    ));
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.detail;
    final r = d.restaurant;
    final service = serviceCopy(r.vertical);
    final theme = Theme.of(context);
    final all = [for (final s in d.sections) ...s.items];
    final q = _query.trim().toLowerCase();
    final hits = q.length < 2
        ? const <MenuItem>[]
        : _inStockFirst(all.where((i) => '${i.name} ${i.unitLabel ?? ''} ${i.brand ?? ''}'.toLowerCase().contains(q)));
    final popular = ([...all.where((i) => i.isAvailable)]..sort((a, b) => b.popularity.compareTo(a.popularity))).take(8).toList();

    return CustomScrollView(slivers: [
      ShopHead(r),
      SliverToBoxAdapter(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            ShopName(r.name),
            if (r.badge != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  Icon(Icons.verified_rounded, size: 18, color: theme.colorScheme.secondary),
                  const SizedBox(width: 6),
                  Text(r.badge!, style: TextStyle(fontWeight: FontWeight.w800, color: theme.colorScheme.secondary)),
                ]),
              ),
            if (r.description.isNotEmpty) Text(r.description),
            const SizedBox(height: 8),
            Text('${ratingSummary(r.rating, r.ratingCount)} · ${service.readyIn} ~${d.avgPrepMinutes} min · ${d.address}',
                style: theme.textTheme.bodySmall),
            ShopTerms(r),
            if (r.whyNoOrders case final why?) ShopNote(why),
            if (service.note != null) Padding(padding: const EdgeInsets.only(top: 12), child: ServiceNote(service.note!)),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('shop-search'),
              onChanged: (v) => setState(() => _query = v),
              textInputAction: TextInputAction.search,
              decoration: InputDecoration(
                prefixIcon: const Icon(Icons.search_rounded),
                hintText: 'Search in ${r.name}',
                filled: true,
                fillColor: theme.colorScheme.surfaceContainerHighest,
                isDense: true,
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(999), borderSide: BorderSide.none),
              ),
            ),
          ]),
        ),
      ),
      if (q.length >= 2) ...[
        SliverToBoxAdapter(child: SectionTitle(hits.isEmpty ? 'Nothing matches "$_query"' : '${hits.length} found')),
        _ProductGrid(items: hits, detail: d, canOrder: widget.canOrder, onOpen: widget.onOpen),
      ] else ...[
        if (popular.length >= 3) ...[
          const SliverToBoxAdapter(child: SectionTitle('Popular')),
          SliverToBoxAdapter(
            child: SizedBox(
              height: ProductCard.heightOf(context),
              child: ListView.separated(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                scrollDirection: Axis.horizontal,
                itemCount: popular.length,
                separatorBuilder: (_, _) => const SizedBox(width: 10),
                itemBuilder: (_, i) => SizedBox(
                  width: 112,
                  child: ProductCard(item: popular[i], groups: d.optionGroups, service: service, enabled: widget.canOrder, onTap: () => widget.onOpen(popular[i], d)),
                ),
              ),
            ),
          ),
        ],
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
            child: Text('Browse all', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
          ),
        ),
        SliverToBoxAdapter(
          child: SideBySide(gap: 8, children: [
            for (final aisle in d.sections) ActionChip(label: Text(aisle.category.name), onPressed: () => _openAisle(aisle)),
          ]),
        ),
        for (final aisle in d.sections) ...[
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 14, 8, 2),
              child: Row(children: [
                Expanded(child: Text(aisle.category.name, style: theme.textTheme.titleLarge)),
                if (aisle.items.length > 3)
                  TextButton(onPressed: () => _openAisle(aisle), child: Text('View more (${aisle.items.length})')),
              ]),
            ),
          ),
          _ProductGrid(items: _inStockFirst(aisle.items).take(3).toList(), detail: d, canOrder: widget.canOrder, onOpen: widget.onOpen),
        ],
      ],
      const SliverToBoxAdapter(child: SizedBox(height: 96)),
    ]);
  }
}

class _ProductGrid extends StatelessWidget {
  const _ProductGrid({required this.items, required this.detail, required this.canOrder, required this.onOpen});
  final List<MenuItem> items;
  final RestaurantDetail detail;
  final bool canOrder;
  final void Function(MenuItem item, RestaurantDetail detail) onOpen;

  @override
  Widget build(BuildContext context) {
    final service = serviceCopy(detail.restaurant.vertical);
    return SliverPadding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
      sliver: SliverGrid.builder(
        gridDelegate: SliverGridDelegateWithMaxCrossAxisExtent(
          maxCrossAxisExtent: 150,
          mainAxisExtent: ProductCard.heightOf(context),
          crossAxisSpacing: 10,
          mainAxisSpacing: 10,
        ),
        itemCount: items.length,
        itemBuilder: (_, i) =>
            ProductCard(item: items[i], groups: detail.optionGroups, service: service, enabled: canOrder, onTap: () => onOpen(items[i], detail)),
      ),
    );
  }
}

/// One product: its picture (or a placeholder), the price ("From ₦..." when a choice changes it), the name and
/// the size or market measure. Out-of-stock products stay listed, greyed out.
class ProductCard extends StatelessWidget {
  const ProductCard({super.key, required this.item, required this.groups, required this.service, required this.enabled, required this.onTap});
  final MenuItem item;
  final Map<String, OptionGroup> groups;
  final ServiceCopy service;
  final bool enabled;
  final VoidCallback onTap;

  static const _picture = 108.0;

  /// The picture, and the words under it as large as they are read.
  static double heightOf(BuildContext context) => _picture + 6 + MediaQuery.textScalerOf(context).scale(78);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final price = listPrice(item.priceKobo, [
      for (final gid in item.optionGroupIds)
        if (groups[gid] case final g?) (minSelect: g.minSelect, deltas: [for (final c in g.choices) c.priceDeltaKobo]),
    ]);
    final priceText = '${price.from ? 'From ' : ''}${formatNaira(price.kobo)}';
    final available = item.isAvailable;
    return Semantics(
      button: true,
      enabled: enabled && available,
      label: [item.name, ?item.unitLabel, priceText, if (!available) 'out of stock', ?item.onlyLeft].join(', '),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: enabled && available ? onTap : null,
        child: Opacity(
          opacity: available ? 1 : .55,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SizedBox(
              height: _picture,
              child: Stack(children: [
                Container(
                  width: double.infinity,
                  decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerHighest, borderRadius: BorderRadius.circular(14)),
                  alignment: Alignment.center,
                  clipBehavior: Clip.antiAlias,
                  child: ExcludeSemantics(
                    child: MenuPhoto(
                      url: item.imageUrl,
                      fallback: item.emoji != null
                          ? Text(item.emoji!, style: const TextStyle(fontSize: 38))
                          : Icon(service.icon, size: 34, color: theme.colorScheme.primary),
                    ),
                  ),
                ),
                if (available ? item.onlyLeft : 'Out of stock' case final stock?)
                  Positioned(
                    left: 6,
                    right: 6,
                    top: 6,
                    child: ExcludeSemantics(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        alignment: Alignment.topLeft,
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                          decoration: BoxDecoration(color: theme.colorScheme.inverseSurface, borderRadius: BorderRadius.circular(999)),
                          child: Text(stock, style: TextStyle(color: theme.colorScheme.onInverseSurface, fontSize: 11, fontWeight: FontWeight.w700)),
                        ),
                      ),
                    ),
                  ),
                if (available && enabled)
                  Positioned(
                    right: 6,
                    bottom: 6,
                    child: Container(
                      width: 30,
                      height: 30,
                      decoration: BoxDecoration(color: theme.colorScheme.primary, shape: BoxShape.circle),
                      child: Icon(Icons.add_rounded, size: 20, color: theme.colorScheme.onPrimary),
                    ),
                  ),
              ]),
            ),
            const SizedBox(height: 6),
            ExcludeSemantics(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(priceText, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w800)),
                Text(item.name, maxLines: 2, overflow: TextOverflow.ellipsis, style: theme.textTheme.bodySmall?.copyWith(height: 1.2)),
                if (item.unitLabel != null)
                  Text(item.unitLabel!,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelSmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
              ]),
            ),
          ]),
        ),
      ),
    );
  }
}

/// Everything in one aisle ("View more").
class AisleScreen extends ConsumerWidget {
  const AisleScreen({super.key, required this.detail, required this.aisle, required this.onOpen});

  /// The shop and the aisle as they were when the page opened. It shows what is in them now.
  final RestaurantDetail detail;
  final MenuSection aisle;
  final void Function(MenuItem item, RestaurantDetail detail) onOpen;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final cart = ref.watch(cartProvider);
    final detail = ref.watch(restaurantDetailProvider(this.detail.restaurant.id)).value ?? this.detail;
    final aisle = detail.sections.where((s) => s.category.id == this.aisle.category.id).firstOrNull ?? this.aisle;
    final shop = detail.restaurant;
    return Scaffold(
      appBar: AppBar(
        title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(aisle.category.name),
          Text(shop.name, style: Theme.of(context).textTheme.bodySmall),
        ]),
      ),
      floatingActionButton: !cart.isEmpty
          ? FloatingActionButton.extended(
              onPressed: () => context.push('/cart'),
              icon: const Icon(Icons.shopping_bag_rounded),
              label: Text('View cart · ${formatNaira(cart.subtotalKobo)}'),
            )
          : null,
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(restaurantDetailProvider(shop.id).future).then((_) {}, onError: (_) {}),
        child: CustomScrollView(slivers: [
          const SliverToBoxAdapter(child: SizedBox(height: 8)),
          _ProductGrid(items: _inStockFirst(aisle.items), detail: detail, canOrder: shop.whyNoOrders == null, onOpen: onOpen),
          const SliverToBoxAdapter(child: SizedBox(height: 96)),
        ]),
      ),
    );
  }
}
