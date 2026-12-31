import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../shops.dart';
import '../../ui/components.dart';
import '../../widgets.dart';

/// A service page (Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff): search, category bubbles,
/// the order of the shops and what narrows them down, popular shops, all shops.
class VerticalScreen extends ConsumerStatefulWidget {
  const VerticalScreen({super.key, required this.vertical, this.category});
  final String vertical;
  final String? category;

  @override
  ConsumerState<VerticalScreen> createState() => _VerticalScreenState();
}

class _VerticalScreenState extends ConsumerState<VerticalScreen> {
  final _search = TextEditingController();
  String _typed = '';
  Timer? _debounce;

  ServiceCopy get _service => serviceCopy(widget.vertical);

  /// What is typed into the search, once it is enough to look for.
  String? get _words => _typed.length < 2 ? null : _typed;

  @override
  void initState() {
    super.initState();
    final kept = ref.read(merchantsProvider(shopsNear(ref.read(placeProvider), widget.vertical)).exists);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      // A link can say which kind of shop ("/food?category=local"): that counts more than what was chosen here before.
      if (widget.category case final category?) _choose(ShopFilters(category: category));
      // The shops from the last time show at once, and are read again.
      if (kept) ref.invalidate(merchantsProvider);
    });
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  void _choose(ShopFilters filters) => ref.read(shopFiltersProvider(widget.vertical).notifier).choose(filters);

  void _type(String text) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 350), () => setState(() => _typed = text.trim()));
  }

  void _clearSearch() {
    _debounce?.cancel();
    _search.clear();
    setState(() => _typed = '');
  }

  /// One of [options] (what it is, and what it is called), or null when the sheet was closed.
  Future<String?> _ask(List<(String, String)> options, String chosen) => showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (sheet) => SafeArea(
      child: ListView(
        shrinkWrap: true,
        children: [
          for (final (id, label) in options)
            ListTile(
              title: Text(label),
              selected: id == chosen,
              trailing: id == chosen ? const Icon(Icons.check_rounded, color: brandRed) : null,
              onTap: () => closeSheet(sheet, id),
            ),
        ],
      ),
    ),
  );

  Future<void> _pickSort(ShopFilters now) async {
    final sort = await _ask([for (final e in shopSorts.entries) (e.key, e.value)], now.sort);
    if (sort != null && mounted) _choose(now.sortedBy(sort));
  }

  Future<void> _pickCuisine(ShopFilters now, List<RestaurantCard> shops) async {
    final kinds = {for (final shop in shops) ...shop.cuisines, ?now.cuisine}.toList()..sort();
    final kind = await _ask([('', 'Any'), for (final kind in kinds) (kind, kind)], now.cuisine ?? '');
    if (kind != null && mounted) _choose(now.withCuisine(kind.isEmpty ? null : kind));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final place = ref.watch(placeProvider);
    final area = ref.watch(areaProvider);
    final filters = ref.watch(shopFiltersProvider(widget.vertical));
    final kinds = ref.watch(categoriesProvider((vertical: widget.vertical, city: place.city)));
    final query = shopsNear(place, widget.vertical, filters: filters, words: _words);
    final shops = ref.watch(merchantsProvider(query));
    final all = ref.watch(merchantsProvider(shopsNear(place, widget.vertical)));
    final popular = [...?all.value]..sort((a, b) => b.rating.compareTo(a.rating));
    final closed = ref.watch(serviceClosedProvider(widget.vertical)).value ?? false;
    void open(RestaurantCard shop) => context.push('/restaurants/${shop.id}');

    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: RefreshIndicator(
          onRefresh: () {
            ref.invalidate(merchantsProvider);
            return ref.read(merchantsProvider(query).future).then((_) {}, onError: (_) {});
          },
          child: CustomScrollView(
            physics: const AlwaysScrollableScrollPhysics(),
            slivers: [
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(8, 8, 16, 0),
                  child: Row(
                    children: [
                      IconButton(
                        tooltip: 'Back',
                        onPressed: () => context.canPop() ? context.pop() : context.go('/'),
                        icon: const Icon(Icons.arrow_back_rounded),
                      ),
                      const Expanded(child: Center(child: AddressPill())),
                      if (closed)
                        const SizedBox(width: 48)
                      else
                        IconButton(
                          tooltip: 'Map of nearby ${_service.shops}',
                          onPressed: () => context.push('/map?vertical=${widget.vertical}'),
                          icon: const Icon(Icons.map_rounded),
                        ),
                    ],
                  ),
                ),
              ),
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 12),
                  child: Text(
                    _service.title,
                    style: theme.textTheme.headlineLarge?.copyWith(fontWeight: FontWeight.w900),
                  ),
                ),
              ),
              if (closed)
                SliverToBoxAdapter(
                  child: EmptyState(
                    icon: _service.icon,
                    title: '${_service.shops[0].toUpperCase()}${_service.shops.substring(1)} are coming soon',
                    body: "You can't order here yet. We'll open this section as soon as we may.",
                    action: OutlinedButton(
                      onPressed: () => context.go('/'),
                      child: const Text('See what else you can order'),
                    ),
                  ),
                )
              else ...[
                if (_service.note case final note?)
                  SliverToBoxAdapter(
                    child: Padding(padding: const EdgeInsets.fromLTRB(16, 0, 16, 12), child: ServiceNote(note)),
                  ),
                SliverToBoxAdapter(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    child: SearchBox(controller: _search, hint: 'Search in ${_service.searchIn}', onChanged: _type),
                  ),
                ),
                SliverToBoxAdapter(
                  child: switch (kinds) {
                    AsyncValue(value: final list?) => SideBySide(
                      padding: const EdgeInsets.fromLTRB(8, 16, 8, 0),
                      children: [
                        for (final kind in list)
                          CategoryBubble(
                            label: kind.name,
                            emoji: kind.emoji,
                            selected: filters.category == kind.id,
                            onTap: () => _choose(filters.inCategory(filters.category == kind.id ? null : kind.id)),
                          ),
                      ],
                    ),
                    AsyncValue(isLoading: true) => const SizedBox(
                      height: 112,
                      child: Center(child: CircularProgressIndicator()),
                    ),
                    _ => const SizedBox.shrink(), // the shops are what counts, and they say what is wrong
                  },
                ),
                SliverToBoxAdapter(
                  child: SideBySide(
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
                    gap: 8,
                    children: [
                      FilterPill(
                        label: filters.sort == 'recommended' ? 'Sort by' : shopSorts[filters.sort]!,
                        dropdown: true,
                        selected: filters.sort != 'recommended',
                        onTap: () => _pickSort(filters),
                      ),
                      FilterPill(
                        label: filters.cuisine ?? _service.typeFilter,
                        dropdown: true,
                        selected: filters.cuisine != null,
                        onTap: () => _pickCuisine(filters, all.value ?? const []),
                      ),
                      for (final chip in ShopChip.values)
                        FilterPill(
                          label: chip.label,
                          words: chip.words,
                          selected: filters.has(chip),
                          onTap: () => _choose(filters.toggled(chip)),
                        ),
                    ],
                  ),
                ),
                if (_words == null && !filters.narrow && popular.isNotEmpty) ...[
                  SliverToBoxAdapter(child: SectionTitle(_service.popular, info: 'Highest-rated near you')),
                  SliverToBoxAdapter(
                    child: SideBySide(
                      gap: 12,
                      children: [for (final shop in popular.take(10)) BrandTile(merchant: shop, onTap: () => open(shop))],
                    ),
                  ),
                ],
                if (_words != null) SliverToBoxAdapter(child: _ItemHits(query)),
                SliverToBoxAdapter(
                  child: SectionTitle(
                    filters.category == null
                        ? _service.allShops
                        : kinds.value?.where((kind) => kind.id == filters.category).firstOrNull?.name ?? 'Results',
                  ),
                ),
                ...switch (shops) {
                  AsyncValue(value: final list?) when list.isNotEmpty => [
                    SliverToBoxAdapter(
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                        // Read out again when a filter changes it.
                        child: Semantics(
                          liveRegion: true,
                          child: Text(
                            '${list.length} found near ${area.name}',
                            style: TextStyle(color: theme.colorScheme.onSurfaceVariant),
                          ),
                        ),
                      ),
                    ),
                    SliverList.builder(
                      itemCount: list.length,
                      itemBuilder: (_, i) =>
                          MerchantCard(key: ValueKey(list[i].id), merchant: list[i], onTap: () => open(list[i])),
                    ),
                  ],
                  AsyncValue(hasValue: true) => [SliverToBoxAdapter(child: _nothing(filters, area, all.value))],
                  AsyncValue(:final error?, isLoading: false) => [
                    SliverToBoxAdapter(
                      child: ErrorRetry(error: error, onRetry: () => ref.invalidate(merchantsProvider(query))),
                    ),
                  ],
                  _ => const [
                    SliverToBoxAdapter(
                      child: Padding(
                        padding: EdgeInsets.all(32),
                        child: Center(child: CircularProgressIndicator()),
                      ),
                    ),
                  ],
                },
              ],
              const SliverToBoxAdapter(child: SizedBox(height: 96)),
            ],
          ),
        ),
      ),
    );
  }

  /// Why there is no shop to show: none is near, none fits the filters, or none matches what was typed.
  Widget _nothing(ShopFilters filters, Area area, List<RestaurantCard>? all) {
    if (all != null && all.isEmpty) {
      return EmptyState(
        icon: _service.icon,
        title: 'No ${_service.shops} near you yet',
        body: 'We are adding partners in ${area.cityName}. Try another area, or check back soon.',
      );
    }
    if (filters.narrow) {
      return EmptyState(
        icon: Icons.search_off_rounded,
        title: 'No shop fits these filters',
        body: 'Try fewer of them, or another area.',
        action: OutlinedButton(onPressed: () => _choose(filters.cleared), child: const Text('Clear filters')),
      );
    }
    return EmptyState(
      icon: Icons.search_off_rounded,
      title: 'None of the ${_service.shops} here matches “$_typed”',
      body: 'Check the spelling, or try another word.',
      action: OutlinedButton(onPressed: _clearSearch, child: const Text('Clear search')),
    );
  }
}

/// The dishes or products that match the search, of every shop that fits the filters.
class _ItemHits extends ConsumerWidget {
  const _ItemHits(this.query);
  final MerchantQuery query;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final (:place, :vertical, :filters, :words) = query;
    final search = searchProvider((place: place, words: words!, vertical: vertical));
    final found = ref.watch(search);
    // The search itself knows no filters.
    final fitting = filters.narrow
        ? ref.watch(merchantsProvider(shopsNear(place, vertical, filters: filters))).value ?? const []
        : null;
    final hits = [
      for (final hit in found.value?.items ?? const <Map<String, dynamic>>[])
        if (fitting == null || fitting.any((shop) => shop.id == hit['restaurant_id'])) hit,
    ];
    if (found.hasValue && hits.isEmpty) return const SizedBox.shrink(); // the shops say when nothing is found at all
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionTitle(serviceCopy(vertical).items),
        if (found.hasValue)
          for (final hit in hits.take(6)) SearchHit(hit, vertical: vertical)
        else if (found.hasError && !found.isLoading)
          ErrorRetry(error: found.error!, onRetry: () => ref.invalidate(search))
        else
          const Padding(
            padding: EdgeInsets.all(16),
            child: Center(child: CircularProgressIndicator()),
          ),
      ],
    );
  }
}
