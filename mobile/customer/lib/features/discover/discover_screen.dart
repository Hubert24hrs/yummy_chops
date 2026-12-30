import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../shops.dart';
import '../../ui/components.dart';
import '../../widgets.dart';
import 'dish_orbit_carousel.dart';

/// Discover: the dish carousel (most loved dishes, new kitchens, top-rated kitchens), search across
/// food and beauty, and the stores most in demand near you.
class DiscoverScreen extends ConsumerStatefulWidget {
  const DiscoverScreen({super.key});

  @override
  ConsumerState<DiscoverScreen> createState() => _DiscoverScreenState();
}

class _DiscoverScreenState extends ConsumerState<DiscoverScreen> {
  String _query = '';
  Timer? _debounce;
  String? _section;

  @override
  void dispose() {
    _debounce?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final top = MediaQuery.paddingOf(context).top;
    final place = ref.watch(placeProvider);
    // Every kind of shop near the customer, as on the website's Discover page: first the ones that take orders now.
    final query = shopsNear(place, 'all', filters: const ShopFilters(sort: 'rating'));
    final shops = ref.watch(merchantsProvider(query));
    double demandFor(RestaurantCard shop) => (shop.whyNoOrders == null ? 1e6 : 0) + shop.rating * shop.ratingCount.clamp(1, 2000);
    final demand = [...?shops.value]..sort((a, b) => demandFor(b).compareTo(demandFor(a)));

    return Scaffold(
      body: RefreshIndicator(
        onRefresh: () {
          ref.invalidate(discoverFeedProvider);
          ref.invalidate(merchantsProvider);
          return ref.read(merchantsProvider(query).future).then((_) {}, onError: (_) {});
        },
        child: CustomScrollView(physics: const AlwaysScrollableScrollPhysics(), slivers: [
        SliverToBoxAdapter(
          child: ClipPath(
            clipper: const WaveClipper(),
            child: Container(
              height: top + 150,
              padding: EdgeInsets.fromLTRB(20, top + 28, 20, 0),
              decoration: const BoxDecoration(gradient: brandGradient),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(child: Text('Discover', style: theme.textTheme.headlineLarge?.copyWith(fontWeight: FontWeight.w900, color: Colors.white))),
                const Icon(Icons.travel_explore_rounded, size: 72, color: Colors.white70),
              ]),
            ),
          ),
        ),
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
            child: SearchBox(
              hint: 'Search Yummy Chops',
              onChanged: (v) {
                _debounce?.cancel();
                _debounce = Timer(const Duration(milliseconds: 350), () => setState(() => _query = v.trim()));
              },
            ),
          ),
        ),
        if (_query.length >= 2)
          SliverToBoxAdapter(child: _Results((place: place, words: _query, vertical: null)))
        else ...[
          SliverToBoxAdapter(child: _dishFeed(context, place)),
          const SliverToBoxAdapter(child: SectionTitle('Most in demand')),
          SliverToBoxAdapter(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
              child: Text('Where everyone’s ordering', style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
            ),
          ),
          switch (shops) {
            AsyncValue(value: []) => SliverToBoxAdapter(
                child: EmptyState(
                  icon: Icons.storefront_outlined,
                  title: 'No shops near you yet',
                  body: 'We are adding partners in ${ref.watch(areaProvider).cityName}. Try another area, or check back soon.',
                ),
              ),
            AsyncValue(hasValue: true) =>
              SliverList.builder(itemCount: demand.length.clamp(0, 12), itemBuilder: (_, i) => _DemandRow(merchant: demand[i])),
            AsyncValue(:final error?, isLoading: false) =>
              SliverToBoxAdapter(child: ErrorRetry(error: error, onRetry: () => ref.invalidate(merchantsProvider(query)))),
            _ => const SliverToBoxAdapter(child: Padding(padding: EdgeInsets.all(32), child: Center(child: CircularProgressIndicator()))),
          },
        ],
        const SliverToBoxAdapter(child: SizedBox(height: 96)),
      ]),
      ),
    );
  }

  /// Section chips + the dish orbit carousel. If the feed can't load, the stores below still work.
  Widget _dishFeed(BuildContext context, Place place) {
    final theme = Theme.of(context);
    final provider = discoverFeedProvider((place: place, uid: ref.watch(signedInUidProvider)));
    switch (ref.watch(provider)) {
      case AsyncValue(:final value?):
        final sections = value.nonEmpty;
        if (sections.isEmpty) return const SizedBox.shrink();
        final selected = sections.firstWhere((s) => s.id == _section, orElse: () => sections.first);
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const SizedBox(height: 8),
          SideBySide(
            gap: 8,
            children: [
              for (final s in sections)
                FilterPill(
                  label: s.shortTitle,
                  icon: switch (s.id) {
                    'for_you' => Icons.auto_awesome_rounded,
                    'most_loved' => Icons.local_fire_department_rounded,
                    'new_kitchens' => Icons.storefront_rounded,
                    _ => Icons.star_rounded,
                  },
                  selected: s.id == selected.id,
                  onTap: () => setState(() => _section = s.id),
                ),
            ],
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
            child: Text(selected.title, style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
          ),
          if (selected.subtitle.isNotEmpty)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 2, 16, 0),
              child: Text(selected.subtitle, style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
            ),
          DishOrbitCarousel(
            dishes: selected.dishes,
            onOrder: (dish) => context.push('/restaurants/${dish.restaurantId}?item=${Uri.encodeQueryComponent(dish.itemId)}'),
            onAskGudy: (dish) => context.push(
              '/assistant?q=${Uri.encodeQueryComponent('Tell me about the ${dish.name} from ${dish.restaurantName}. What does it come with, and what would it cost delivered to me?')}',
            ),
          ),
        ]);
      case AsyncValue(:final error?, isLoading: false):
        return Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
          child: ErrorRetry(error: error, onRetry: () => ref.invalidate(provider)),
        );
      default:
        return const _FeedPlaceholder();
    }
  }
}

/// Shown while the dish feed loads: a soft plate and title placeholders.
class _FeedPlaceholder extends StatelessWidget {
  const _FeedPlaceholder();

  @override
  Widget build(BuildContext context) {
    final tone = Theme.of(context).colorScheme.onSurface.withValues(alpha: .06);
    Widget bar(double w, double h) => Container(width: w, height: h, decoration: BoxDecoration(color: tone, borderRadius: BorderRadius.circular(8)));
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 8),
      child: Column(children: [
        Container(width: 190, height: 190, decoration: BoxDecoration(color: tone, shape: BoxShape.circle)),
        const SizedBox(height: 18),
        bar(120, 12),
        const SizedBox(height: 10),
        bar(200, 28),
        const SizedBox(height: 8),
        bar(160, 34),
      ]),
    );
  }
}

class _DemandRow extends StatelessWidget {
  const _DemandRow({required this.merchant});
  final RestaurantCard merchant;

  @override
  Widget build(BuildContext context) {
    final r = merchant;
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
      child: Material(
        color: theme.colorScheme.surface,
        elevation: 1,
        borderRadius: BorderRadius.circular(GmRadius.lg),
        child: InkWell(
          borderRadius: BorderRadius.circular(GmRadius.lg),
          onTap: () => context.push('/restaurants/${r.id}'),
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Row(children: [
              ClipRRect(borderRadius: BorderRadius.circular(GmRadius.md), child: SizedBox(width: 72, height: 72, child: MerchantArt(merchant: r, height: 72, compact: true))),
              const SizedBox(width: 14),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(r.name, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                  const SizedBox(height: 4),
                  ShopFacts(r, brief: true),
                  if (r.whyNoOrders case final why?)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text(why, style: TextStyle(color: theme.colorScheme.onSurfaceVariant, fontWeight: FontWeight.w700)),
                    ),
                  if (r.promotions.isNotEmpty) ...[const SizedBox(height: 6), PromoTag(r.promotions.first.label)],
                  if (r.vertical != 'food')
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text(serviceCopy(r.vertical).title, style: TextStyle(color: theme.colorScheme.secondary, fontWeight: FontWeight.w700, fontSize: 12)),
                    ),
                ]),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}

/// What a search finds in every service, near the customer.
class _Results extends ConsumerWidget {
  const _Results(this.query);
  final SearchQuery query;

  @override
  Widget build(BuildContext context, WidgetRef ref) => switch (ref.watch(searchProvider(query))) {
        AsyncValue(value: (items: [], merchants: [])) => Padding(
            padding: const EdgeInsets.only(top: 16),
            child: EmptyState(
              icon: Icons.search_off_rounded,
              title: 'Nothing found for “${query.words}”',
              body: 'Try a dish, a product or the name of a shop.',
            ),
          ),
        AsyncValue(value: (:final items, :final merchants)?) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (merchants.isNotEmpty) ...[
              const SectionTitle('Shops'),
              for (final shop in merchants.take(6)) _DemandRow(merchant: shop),
            ],
            if (items.isNotEmpty) ...[
              const SectionTitle('Dishes and products'),
              for (final hit in items.take(10)) SearchHit(hit),
            ],
          ]),
        AsyncValue(:final error?, isLoading: false) => ErrorRetry(error: error, onRetry: () => ref.invalidate(searchProvider(query))),
        _ => const Padding(padding: EdgeInsets.all(32), child: Center(child: CircularProgressIndicator())),
      };
}
