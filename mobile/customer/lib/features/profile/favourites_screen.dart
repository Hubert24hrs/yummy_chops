import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../favourites.dart';
import '../../providers.dart';
import '../../ui/components.dart';
import '../../widgets.dart' show ErrorRetry;

/// Shops by their ids ("a,b"), near a place and too far from it.
final _shopsProvider = FutureProvider.autoDispose
    .family<({List<RestaurantCard> near, List<RestaurantCard> far}), ({Place place, String ids})>(retry: failAtOnce, (
      ref,
      q,
    ) async {
      againOnResume(ref);
      final api = ref.watch(apiProvider);
      final ids = q.ids.split(',');
      final near = await api.restaurants(vertical: 'all', ids: ids, near: q.place.near, limit: 100);
      // With a place the server leaves out what is too far away, but a shop in another city is still a favourite.
      final others = [...ids.where((id) => !near.any((shop) => shop.id == id))];
      final far = others.isEmpty
          ? const <RestaurantCard>[]
          : await api.restaurants(vertical: 'all', ids: others, limit: 100);
      return (near: near, far: far);
    });

/// The shops that somebody gave a heart, on whichever phone or computer.
class FavouritesScreen extends ConsumerStatefulWidget {
  const FavouritesScreen({super.key});

  @override
  ConsumerState<FavouritesScreen> createState() => _FavouritesScreenState();
}

class _FavouritesScreenState extends ConsumerState<FavouritesScreen> {
  /// Every shop that had a heart while the page was open. One that lost it just now stays, so that a wrong press can be
  /// put right.
  final _shown = <String>{};

  Widget _list(BuildContext context, List<String> liked) {
    final place = ref.watch(placeProvider);
    _shown.addAll(liked);
    if (_shown.isEmpty) {
      return EmptyState(
        icon: Icons.favorite_border_rounded,
        title: 'No favourites yet',
        body: 'Press the heart on a shop you like, and you find it here.',
        action: TextButton(onPressed: () => context.go('/discover'), child: const Text('Find a shop')),
      );
    }
    final provider = _shopsProvider((place: place, ids: (_shown.toList()..sort()).join(',')));
    return switch (ref.watch(provider)) {
      AsyncValue(value: (near: [], far: [])) => const EmptyState(
        icon: Icons.favorite_border_rounded,
        title: 'None of your favourites is here right now',
        body: 'A shop can take a break from Yummy Chops. When it is back, you find it here again.',
      ),
      AsyncValue(value: (:final near, :final far)?) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final shop in near) _card(context, shop),
          if (far.isNotEmpty) ...[
            SectionTitle('Too far from ${ref.watch(areaProvider).name}'),
            for (final shop in far) _card(context, shop),
          ],
        ],
      ),
      AsyncValue(:final error?, isLoading: false) => ErrorRetry(
        error: error,
        onRetry: () => ref.refresh(provider.future).then((_) {}, onError: (_) {}),
      ),
      _ => const _Reading(),
    };
  }

  Widget _card(BuildContext context, RestaurantCard shop) =>
      MerchantCard(merchant: shop, onTap: () => context.push('/restaurants/${shop.id}'));

  @override
  Widget build(BuildContext context) {
    final liked = ref.watch(favouritesProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Favourites')),
      body: RefreshIndicator(
        onRefresh: () {
          ref.invalidate(_shopsProvider);
          return ref.refresh(profileChoicesProvider.future).then((_) {}, onError: (_) {});
        },
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.only(top: 12, bottom: 32),
          children: [
            switch ((liked, ref.watch(profileChoicesProvider))) {
              (final liked?, _) => _list(context, liked),
              (_, AsyncValue(:final error?, isLoading: false)) => ErrorRetry(
                error: error,
                onRetry: () => ref.refresh(profileChoicesProvider.future).then((_) {}, onError: (_) {}),
              ),
              _ => const _Reading(),
            },
          ],
        ),
      ),
    );
  }
}

class _Reading extends StatelessWidget {
  const _Reading();

  @override
  Widget build(BuildContext context) => const Padding(
    padding: EdgeInsets.all(48),
    child: Center(child: CircularProgressIndicator()),
  );
}
