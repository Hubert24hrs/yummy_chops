import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/bubbles.dart';
import '../../ui/components.dart';
import '../../ui/illustrations.dart';
import '../../widgets.dart';
import '../notices/notices_screen.dart' show NoticeBell;

/// Home, kept minimal like Glovo's: the six services as floating bubbles on the red header (two rows of three, in
/// the owner's order: Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff, Package Delivery),
/// then the places picked for the customer. No banners or explanations (the website and Profile have those); deals show as
/// a "Promo" tag on the shop tiles, and Yummy floats over every tab.
class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(authStateProvider).value;
    // No name (a guest, or an account without one): no "Ada, …" in front of the title.
    final first = (user?.name?.trim() ?? '').split(' ').first;
    final forYou = ref.watch(forYouProvider).only(ref.watch(placeProvider));
    final area = ref.watch(areaProvider);
    final top = MediaQuery.paddingOf(context).top;
    Future<void> readAgain() {
      ref.invalidate(merchantsProvider); // these shops are made of the lists of every service
      ref.invalidate(forYouProvider);
      return ref.read(forYouProvider.future).then((_) {}, onError: (_) {});
    }

    return Scaffold(
      body: RefreshIndicator(
        onRefresh: readAgain,
        child: CustomScrollView(slivers: [
          SliverToBoxAdapter(
            child: ClipPath(
              clipper: const WaveClipper(),
              child: Container(
                decoration: const BoxDecoration(gradient: brandGradient),
                padding: EdgeInsets.only(top: top + 12, bottom: 44),
                child: Column(children: [
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 8),
                    child: Row(children: [Expanded(child: Center(child: AddressPill(onDark: true))), NoticeBell()]),
                  ),
                  const SizedBox(height: 8),
                  ServiceBubbleField(
                    height: 352,
                    bubbles: [
                      BubbleSpec(
                          id: 'food', label: foodService.title, art: const FoodIllustration(), relSize: 1.08, onTap: () => context.push(foodService.route)),
                      BubbleSpec(
                          id: 'pharmacy', label: pharmacyService.title, art: const PharmacyIllustration(), onTap: () => context.push(pharmacyService.route)),
                      BubbleSpec(id: 'beauty', label: beautyService.title, art: const BeautyIllustration(), onTap: () => context.push(beautyService.route)),
                      BubbleSpec(
                          id: 'grocery', label: groceryService.title, art: const GroceryIllustration(), onTap: () => context.push(groceryService.route)),
                      BubbleSpec(id: 'market', label: marketService.title, art: const MarketIllustration(), onTap: () => context.push(marketService.route)),
                      BubbleSpec(id: 'parcel', label: 'Package Delivery', art: const ParcelIllustration(), onTap: () => context.push('/send')),
                    ],
                  ),
                ]),
              ),
            ),
          ),
          SliverToBoxAdapter(
            child: SectionTitle(first.isEmpty ? 'These are for you' : '$first, these are for you',
                info: 'Top-rated places near ${area.name}, picked for you', onMore: () => context.go('/discover')),
          ),
          SliverToBoxAdapter(
            child: forYou.when(
              // What was there stays while the shops are read again.
              skipLoadingOnReload: true,
              skipError: true,
              loading: () => const SizedBox(height: 150, child: Center(child: CircularProgressIndicator())),
              error: (e, _) => ErrorRetry(error: e, onRetry: readAgain),
              data: (list) => list.isEmpty
                  ? EmptyState(
                      icon: Icons.storefront_outlined,
                      title: 'Nothing nearby yet',
                      body: 'We are adding partners in ${area.cityName}. Try another area.',
                      action: OutlinedButton(onPressed: () => showAreaPicker(context, ref), child: const Text('Change area')),
                    )
                  : SideBySide(
                      gap: 12,
                      children: [
                        for (final shop in list) BrandTile(merchant: shop, onTap: () => context.push('/restaurants/${shop.id}')),
                      ],
                    ),
            ),
          ),
          const SliverToBoxAdapter(child: SizedBox(height: 96)),
        ]),
      ),
    );
  }
}
