import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show LengthLimitingTextInputFormatter;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../favourites.dart';
import '../features/location/address_picker.dart' show LocationUnavailable, customerLocationProvider;
import '../providers.dart';
import '../shops.dart';
import 'illustrations.dart';

/// The red of the Yummy Chops logo (design tokens), and the warm orange-red the header gradient starts from.
const brandRed = GmLight.primary;
const brandWarm = Color(0xFFF25C22);
const brandGradient = LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [brandWarm, brandRed]);

/// Bottom edge shaped like a soft wave (home and discover headers).
class WaveClipper extends CustomClipper<Path> {
  const WaveClipper();

  @override
  Path getClip(Size size) {
    final h = size.height, w = size.width;
    return Path()
      ..lineTo(0, h - 30)
      ..cubicTo(w * .25, h - 4, w * .55, h - 46, w, h - 18)
      ..lineTo(w, 0)
      ..close();
  }

  @override
  bool shouldReclip(covariant CustomClipper<Path> oldClipper) => false;
}

/// The address pill at the top of Home and the service pages: shows the delivery area, opens the area picker.
class AddressPill extends ConsumerWidget {
  const AddressPill({super.key, this.onDark = false});
  final bool onDark;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final area = ref.watch(areaProvider);
    final fg = onDark ? const Color(0xFF3A1A0C) : Theme.of(context).colorScheme.onSurface;
    return Semantics(
      button: true,
      label: 'Delivering to ${area.name}, ${area.cityName}. Change area',
      child: Material(
        color: onDark ? Colors.white.withValues(alpha: .9) : Theme.of(context).colorScheme.surfaceContainerHighest,
        shape: const StadiumBorder(),
        child: InkWell(
          customBorder: const StadiumBorder(),
          onTap: () => showAreaPicker(context, ref),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(Icons.location_on_rounded, size: 18, color: brandRed),
              const SizedBox(width: 6),
              Flexible(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 210),
                  // Large letters get smaller here rather than cut off: the end of "Lekki Phase 1" says which one it is.
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text('${area.name}, ${area.cityName}', style: TextStyle(fontWeight: FontWeight.w700, color: fg, fontSize: 15)),
                  ),
                ),
              ),
              Icon(Icons.keyboard_arrow_down_rounded, color: fg),
            ]),
          ),
        ),
      ),
    );
  }
}

Future<void> showAreaPicker(BuildContext context, WidgetRef ref) async {
  final picked = await showModalBottomSheet<Area>(
    context: context,
    useRootNavigator: true, // above the bar at the bottom and Yummy's button
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) => const _AreaPicker(),
  );
  if (picked != null) ref.read(areaProvider.notifier).select(picked);
}

class _AreaPicker extends ConsumerStatefulWidget {
  const _AreaPicker();

  @override
  ConsumerState<_AreaPicker> createState() => _AreaPickerState();
}

class _AreaPickerState extends ConsumerState<_AreaPicker> {
  String _q = '';
  bool _locating = false;
  String? _gpsNote;

  @override
  void initState() {
    super.initState();
    areasWhenOpened(ref);
  }

  /// "Use my current location": the delivery area nearest to the phone's GPS fix.
  Future<void> _useMyLocation(List<Area> all) async {
    setState(() {
      _locating = true;
      _gpsNote = null;
    });
    try {
      final here = await ref.read(customerLocationProvider).current();
      final nearest = nearestArea(here, all);
      if (!mounted) return;
      if (nearest == null) {
        setState(() => _gpsNote = 'Yummy Chops does not deliver where you are yet. Choose the area to deliver to.');
      } else {
        closeSheet(context, nearest);
      }
    } on LocationUnavailable catch (e) {
      if (mounted) setState(() => _gpsNote = e.message);
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  /// The areas that match what was typed, city by city.
  List<(String, List<Area>)> _byCity(List<Area> all) {
    final cities = <String, List<Area>>{};
    for (final a in all) {
      if (a.name.toLowerCase().contains(_q)) (cities[a.cityName] ??= []).add(a);
    }
    return [for (final city in cities.entries) (city.key, city.value)];
  }

  @override
  Widget build(BuildContext context) {
    final live = ref.watch(areasProvider);
    final areas = live.value ?? (live.hasError ? builtInAreas : null); // null: not known yet
    final current = ref.watch(areaProvider);
    // The list ends above the keyboard, or else above the phone's own bar.
    final end = MediaQuery.viewInsetsOf(context).bottom + MediaQuery.paddingOf(context).bottom;
    return SizedBox(
      height: MediaQuery.sizeOf(context).height * .75,
      child: Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Where should we deliver?', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 4),
            Text('Yummy Chops delivers in Lagos and Enugu.', style: Theme.of(context).textTheme.bodySmall),
            const SizedBox(height: 12),
            TextField(
              autofocus: false,
              decoration: const InputDecoration(prefixIcon: Icon(Icons.search_rounded), hintText: 'Search your area'),
              onChanged: (v) => setState(() => _q = v.toLowerCase().trim()),
            ),
          ]),
        ),
        Expanded(
          child: ListView(padding: EdgeInsets.only(bottom: end), children: [
            if (_q.isEmpty) ...[
              ListTile(
                key: const ValueKey('area-use-my-location'),
                leading: _locating
                    ? const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2))
                    : Icon(Icons.my_location_rounded, color: brandRed),
                title: const Text('Use my current location', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Semantics(liveRegion: _gpsNote != null, child: Text(_gpsNote ?? 'Finds the delivery area nearest to you')),
                onTap: _locating ? null : () => _useMyLocation(areas ?? builtInAreas),
              ),
              ListTile(
                leading: Icon(Icons.bookmark_border_rounded, color: brandRed),
                title: const Text('Use a saved address', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text('Or save a new one'),
                onTap: () {
                  if (ModalRoute.of(context)?.isCurrent == false) return; // pressed twice
                  final router = GoRouter.of(context);
                  Navigator.of(context).pop();
                  router.push('/addresses');
                },
              ),
            ],
            ...switch (areas) {
              null => const [Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()))],
              final list => switch (_byCity(list)) {
                [] => [Padding(padding: const EdgeInsets.all(24), child: Text('No area matches “$_q”. Try one near it.', textAlign: TextAlign.center))],
                final cities => [
                  for (final (city, areas) in cities) ...[
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                      child: Text(city.toUpperCase(), style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: .8, fontSize: 12)),
                    ),
                    for (final a in areas)
                      ListTile(
                        leading: const Icon(Icons.place_outlined),
                        title: Text(a.name),
                        selected: a == current,
                        trailing: a == current ? Icon(Icons.check_circle_rounded, color: brandRed) : null,
                        onTap: () => closeSheet(context, a),
                      ),
                  ],
                ],
              },
            },
          ]),
        ),
      ]),
    );
  }
}

class SectionTitle extends StatelessWidget {
  const SectionTitle(this.text, {super.key, this.onMore, this.info});
  final String text;
  final VoidCallback? onMore;
  final String? info;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 20, 8, 10),
      child: Row(children: [
        Expanded(
          child: Row(children: [
            Flexible(child: Text(text, style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800))),
            if (info != null)
              IconButton(
                tooltip: info,
                onPressed: () => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(info!))),
                icon: const Icon(Icons.info_outline_rounded, size: 18),
              ),
          ]),
        ),
        if (onMore != null)
          IconButton.filledTonal(tooltip: 'See all', onPressed: onMore, icon: const Icon(Icons.arrow_forward_rounded)),
      ]),
    );
  }
}

/// Branded art for a store until it uploads photos: warm gradient, initials and a faint illustration.
class MerchantArt extends StatelessWidget {
  const MerchantArt({super.key, required this.merchant, this.height = 150, this.compact = false});
  final RestaurantCard merchant;
  final double height;
  final bool compact;

  static const _food = [
    [Color(0xFFE0040B), Color(0xFFF5A21A)],
    [Color(0xFFB4442A), Color(0xFFF28C5B)],
    [Color(0xFF7A2E12), Color(0xFFE2762E)],
    [Color(0xFF6B2410), Color(0xFFE8C468)],
  ];
  static const _beauty = [
    [Color(0xFFC2557A), Color(0xFFF6B9C6)],
    [Color(0xFF6E4AA8), Color(0xFFE2C7F4)],
    [Color(0xFF2E8B1E), Color(0xFFBFE5B0)],
  ];
  static const _grocery = [
    [Color(0xFF1F7A4D), Color(0xFFBFE8CF)],
    [Color(0xFF2B6CB0), Color(0xFFCFE3F7)],
    [Color(0xFF8A6A1F), Color(0xFFF3E2A9)],
  ];
  static const _pharmacy = [
    [Color(0xFF12746B), Color(0xFFBDEBE4)],
    [Color(0xFF2B5FA8), Color(0xFFCADDF6)],
  ];
  static const _market = [
    [Color(0xFF9A4A1B), Color(0xFFF4CF9C)],
    [Color(0xFF3F7A2E), Color(0xFFD6ECB8)],
  ];

  @override
  Widget build(BuildContext context) => switch (merchant.coverUrl) {
        final photo? => SizedBox(height: height, width: double.infinity, child: MenuPhoto(url: photo, fallback: _drawn())),
        null => _drawn(),
      };

  Widget _drawn() {
    final palette = switch (merchant.vertical) {
      'beauty' => _beauty,
      'grocery' => _grocery,
      'pharmacy' => _pharmacy,
      'market' => _market,
      _ => _food,
    };
    final CustomPainter art = switch (merchant.vertical) {
      'beauty' => const BeautyIllustration(),
      'grocery' => const GroceryIllustration(),
      'pharmacy' => const PharmacyIllustration(),
      'market' => const MarketIllustration(),
      _ => const FoodIllustration(),
    };
    final colors = palette[merchant.id.codeUnits.fold(0, (a, c) => a + c) % palette.length];
    final initials = merchant.name.split(RegExp(r'\s+')).where((w) => w.isNotEmpty && w != '&').take(2).map((w) => w[0]).join();
    return Container(
      height: height,
      width: double.infinity,
      decoration: BoxDecoration(gradient: LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [colors[1], colors[0]])),
      child: Stack(children: [
        Positioned(
          right: -height * .12,
          bottom: -height * .14,
          width: height * (compact ? .9 : 1.05),
          height: height * (compact ? .9 : 1.05),
          child: Opacity(
            opacity: .9,
            child: CustomPaint(painter: art),
          ),
        ),
        Positioned(
          left: 12,
          bottom: 10,
          // Not read out: the name always stands beside the picture.
          child: ExcludeSemantics(
            child: Text(initials,
                style: TextStyle(color: Colors.white, fontSize: compact ? 26 : 34, fontWeight: FontWeight.w800, shadows: const [Shadow(blurRadius: 8, color: Colors.black26)])),
          ),
        ),
      ]),
    );
  }
}

/// A shop's rating as people read it. The lowest rating a customer can give is 1, so 0 means that nobody has rated
/// the shop yet: it is new, not the worst one.
String ratingPercent(double rating) => rating > 0 ? '${(rating * 20).round()}%' : 'New';

String ratingSummary(double rating, int count) =>
    rating > 0 ? '${ratingPercent(rating)} positive ($count)' : 'New, no ratings yet';

/// "₦1,700 delivery": beside a shop, a price alone could be the price of anything. Empty while it is not known.
String deliveryLabel(RestaurantCard r) {
  if (r.deliversToLocation == false) return 'Pickup only';
  final fee = r.deliveryFeeKobo;
  if (fee == null) return '';
  return fee == 0 ? 'Free delivery' : '${formatNaira(fee)} delivery';
}

/// What somebody compares shops by, with a dot between two of them. A line never starts with the dot.
class ShopFacts extends StatelessWidget {
  const ShopFacts(this.shop, {super.key, this.brief = false});
  final RestaurantCard shop;

  /// Only the rating and the delivery fee.
  final bool brief;

  @override
  Widget build(BuildContext context) {
    final fee = deliveryLabel(shop);
    final facts = <(Icon?, String)>[
      (shop.rating > 0 ? const Icon(Icons.thumb_up_alt_outlined, size: 16, color: Color(0xFF2E8B1E)) : null, ratingPercent(shop.rating)),
      if (shop.etaMinutes case final minutes? when !brief) (null, '$minutes min'),
      if (fee.isNotEmpty) (const Icon(Icons.delivery_dining_rounded, size: 16), fee),
      if (shop.cuisines.isNotEmpty && !brief) (null, shop.cuisines.take(2).join(', ')),
    ];
    return Wrap(spacing: 6, runSpacing: 2, children: [
      for (final (i, (icon, words)) in facts.indexed)
        Row(mainAxisSize: MainAxisSize.min, spacing: 6, children: [?icon, Flexible(child: Text(words)), if (i < facts.length - 1) const Text('·')]),
    ]);
  }
}

/// Large store card (image, promo badge, favourite heart, name, rating, ETA, fee).
class MerchantCard extends StatelessWidget {
  const MerchantCard({super.key, required this.merchant, required this.onTap});
  final RestaurantCard merchant;
  final VoidCallback onTap;

  static const _picture = 170.0;

  @override
  Widget build(BuildContext context) {
    final r = merchant;
    final theme = Theme.of(context);
    final why = r.whyNoOrders;
    final promo = r.promotions.firstOrNull;
    final card = Semantics(
      container: true,
      button: true,
      excludeSemantics: true,
      onTap: onTap,
      label: [
        r.name,
        r.rating > 0 ? '${ratingPercent(r.rating)} positive' : 'New',
        if (r.etaMinutes != null) '${r.etaMinutes} min',
        if (deliveryLabel(r) case final delivery when delivery.isNotEmpty) delivery,
        if (promo != null) ...[if (promo.label != promo.code) promo.label, 'code ${promo.code}'],
        ?why,
      ].join(', '),
      child: InkWell(
          borderRadius: BorderRadius.circular(GmRadius.xl),
          onTap: onTap,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            ClipRRect(
              borderRadius: BorderRadius.circular(GmRadius.xl),
              child: Stack(children: [
                Positioned.fill(child: Opacity(opacity: why == null ? 1 : .55, child: MerchantArt(merchant: r, height: _picture))),
                // The offer is beside the heart, and why nobody can order in the middle of the rest. Large letters make the picture
                // higher.
                Container(
                  constraints: const BoxConstraints(minHeight: _picture),
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    mainAxisAlignment: promo == null ? MainAxisAlignment.center : MainAxisAlignment.spaceBetween,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (promo != null)
                        Padding(padding: const EdgeInsets.only(right: 52), child: Align(alignment: Alignment.topLeft, child: PromoTag(promo))),
                      if (why != null)
                        Padding(
                          padding: const EdgeInsets.fromLTRB(48, 8, 48, 0),
                          child: Center(
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                              decoration: BoxDecoration(color: Colors.black54, borderRadius: BorderRadius.circular(18)),
                              child: Text(why,
                                  textAlign: TextAlign.center, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700)),
                            ),
                          ),
                        ),
                      if (promo != null) const SizedBox.shrink(),
                    ],
                  ),
                ),
              ]),
            ),
            const SizedBox(height: 10),
            Text(r.name, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
            const SizedBox(height: 3),
            DefaultTextStyle(
              style: theme.textTheme.bodyMedium!.copyWith(color: theme.colorScheme.onSurfaceVariant),
              child: ShopFacts(r),
            ),
          ]),
        ),
    );
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 18),
      // The heart is a button of its own.
      child: Stack(children: [card, Positioned(right: 10, top: 10, child: FavouriteHeart(r))]),
    );
  }
}

/// A shop's offer on its card, with the code that it needs. One without a text of its own has only the code.
class PromoTag extends StatelessWidget {
  const PromoTag(this.offer, {super.key});
  final PromoBadge offer;

  @override
  Widget build(BuildContext context) => Container(
        constraints: const BoxConstraints(maxWidth: 230),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(color: const Color(0xFFE0040B), borderRadius: BorderRadius.circular(6)),
        child: DefaultTextStyle.merge(
          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 12),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (offer.label != offer.code) Text(offer.label),
            Text('Code: ${offer.code}'),
          ]),
        ),
      );
}

/// Square store logo tile ("Popular brands", "These are for you").
class BrandTile extends StatelessWidget {
  const BrandTile({super.key, required this.merchant, required this.onTap, this.size = 104});
  final RestaurantCard merchant;
  final VoidCallback onTap;
  final double size;

  @override
  Widget build(BuildContext context) {
    final r = merchant;
    final why = r.whyNoOrders;
    final promo = r.promotions.firstOrNull;
    final fee = deliveryLabel(r);
    return SizedBox(
      width: size,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(GmRadius.lg),
        child: Column(crossAxisAlignment: CrossAxisAlignment.center, children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(GmRadius.lg),
            child: Opacity(
              opacity: why == null ? 1 : .55,
              child: SizedBox(width: size, height: size, child: MerchantArt(merchant: r, height: size, compact: true)),
            ),
          ),
          const SizedBox(height: 6),
          Text(r.name, maxLines: 2, overflow: TextOverflow.ellipsis, textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w600)),
          if (why != null) ...[
            const SizedBox(height: 4),
            Text(why, textAlign: TextAlign.center, style: TextStyle(fontSize: 12, color: Theme.of(context).colorScheme.onSurfaceVariant)),
          ] else if (promo != null || fee.isNotEmpty) ...[
            const SizedBox(height: 4),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
              decoration: BoxDecoration(
                color: promo == null ? const Color(0xFFF4E8E3) : const Color(0xFFE0040B),
                borderRadius: BorderRadius.circular(6),
              ),
              child: DefaultTextStyle.merge(
                style: TextStyle(color: promo == null ? const Color(0xFF3A0D05) : Colors.white, fontWeight: FontWeight.w700, fontSize: 11),
                textAlign: TextAlign.center,
                child: promo == null ? Text(fee) : Column(children: [const Text('Promo'), Text('Code: ${promo.code}')]),
              ),
            ),
          ],
        ]),
      ),
    );
  }
}

/// Round category bubble ("Promotions", "Local food", "Skincare"...).
class CategoryBubble extends StatelessWidget {
  const CategoryBubble({super.key, required this.label, required this.emoji, required this.selected, required this.onTap});
  final String label;
  final String emoji;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      selected: selected,
      button: true,
      label: label,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(40),
        child: SizedBox(
          width: 86,
          child: Column(children: [
            AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              width: 70,
              height: 70,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: selected ? scheme.primaryContainer : scheme.surfaceContainerHighest,
                border: Border.all(color: selected ? brandRed : Colors.transparent, width: 2),
              ),
              alignment: Alignment.center,
              child: ExcludeSemantics(child: Text(emoji, style: const TextStyle(fontSize: 32))),
            ),
            const SizedBox(height: 6),
            Text(label,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.center,
                style: TextStyle(fontWeight: selected ? FontWeight.w800 : FontWeight.w500, fontSize: 13)),
          ]),
        ),
      ),
    );
  }
}

/// Pill-shaped filter button ("Food type ▾", "Pickup", "Sort by ▾").
class FilterPill extends StatelessWidget {
  const FilterPill({super.key, required this.label, required this.onTap, this.words, this.icon, this.selected = false, this.dropdown = false});
  final String label;

  /// Read out after [label] when that is no word ("₦₦").
  final String? words;
  final VoidCallback onTap;
  final IconData? icon;
  final bool selected;
  final bool dropdown;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return MergeSemantics(
      child: Semantics(
        button: true,
        selected: selected,
        child: Material(
          type: MaterialType.transparency,
          child: InkWell(
            customBorder: const StadiumBorder(),
            onTap: onTap,
            // The pill looks lower than it can be touched.
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Ink(
                decoration: ShapeDecoration(
                  color: selected ? scheme.primaryContainer : scheme.surfaceContainerHighest,
                  shape: StadiumBorder(side: BorderSide(color: selected ? brandRed : Colors.transparent)),
                ),
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 28),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    if (selected && !dropdown) ...[const Icon(Icons.check_rounded, size: 18), const SizedBox(width: 6)]
                    else if (icon != null) ...[Icon(icon, size: 18), const SizedBox(width: 6)],
                    Text(label, semanticsLabel: words == null ? null : '$label $words', style: const TextStyle(fontWeight: FontWeight.w600)),
                    if (dropdown) const Icon(Icons.keyboard_arrow_down_rounded, size: 20),
                  ]),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Things side by side that scroll sideways: as high as the highest of them, so large letters have room.
class SideBySide extends StatelessWidget {
  const SideBySide({super.key, required this.children, this.gap = 0, this.padding = const EdgeInsets.symmetric(horizontal: 16)});
  final List<Widget> children;
  final double gap;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        padding: padding,
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, spacing: gap, children: children),
      );
}

/// The round search box at the top of a page.
class SearchBox extends StatelessWidget {
  const SearchBox({super.key, required this.hint, required this.onChanged, this.controller});
  final String hint;
  final ValueChanged<String> onChanged;
  final TextEditingController? controller;

  @override
  Widget build(BuildContext context) => TextField(
        controller: controller,
        onChanged: onChanged,
        textInputAction: TextInputAction.search,
        inputFormatters: [LengthLimitingTextInputFormatter(60)], // the server looks for no more
        decoration: InputDecoration(
          prefixIcon: const Icon(Icons.search_rounded),
          hintText: hint,
          filled: true,
          fillColor: Theme.of(context).colorScheme.surfaceContainerHighest,
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(999), borderSide: BorderSide.none),
          enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(999), borderSide: BorderSide.none),
        ),
      );
}

/// A dish or product that a search found ([hit]: one of `items` of the search). A press opens it in the shop that was
/// named with it; when it is sold out only the shop.
class SearchHit extends StatelessWidget {
  const SearchHit(this.hit, {super.key, this.vertical});
  final Map<String, dynamic> hit;

  /// The service, when all hits are from one. Else the hit says it.
  final String? vertical;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final item = hit['item'] as Map;
    final available = item['is_available'] != false;
    final id = item['id'];
    return ListTile(
      leading: CircleAvatar(
        backgroundColor: scheme.primaryContainer,
        child: Icon(serviceCopy(vertical ?? '${hit['vertical']}').icon, color: brandRed),
      ),
      title: Text([item['name'], ?item['unit_label']].join(' · ')),
      subtitle: Text('${hit['restaurant_name']}'),
      trailing: Text(
        [formatNaira(item['price_kobo'] as int?), if (!available) 'Sold out'].join('\n'),
        textAlign: TextAlign.end,
        style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: available ? scheme.onSurface : scheme.onSurfaceVariant),
      ),
      onTap: () => context.push(
        '/restaurants/${hit['restaurant_id']}${available && id != null ? '?item=${Uri.encodeQueryComponent('$id')}' : ''}',
      ),
    );
  }
}

/// Something customers should know before they shop in a service (over-the-counter only, market measures).
class ServiceNote extends StatelessWidget {
  const ServiceNote(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(color: scheme.secondaryContainer, borderRadius: BorderRadius.circular(GmRadius.md)),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(Icons.info_outline_rounded, size: 18, color: scheme.onSecondaryContainer),
        const SizedBox(width: 8),
        Expanded(child: Text(text, style: TextStyle(color: scheme.onSecondaryContainer, height: 1.3))),
      ]),
    );
  }
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.title, required this.body, this.action});
  final IconData icon;
  final String title;
  final String body;
  final Widget? action;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 28),
      decoration: BoxDecoration(borderRadius: BorderRadius.circular(GmRadius.lg), border: Border.all(color: scheme.outline)),
      child: Column(children: [
        Container(
          width: 76,
          height: 76,
          decoration: BoxDecoration(shape: BoxShape.circle, color: scheme.surfaceContainerHighest),
          child: Icon(icon, size: 36, color: scheme.onSurfaceVariant),
        ),
        const SizedBox(height: 14),
        Text(title, textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
        const SizedBox(height: 6),
        Text(body, textAlign: TextAlign.center, style: TextStyle(color: scheme.onSurfaceVariant)),
        if (action != null) ...[const SizedBox(height: 14), action!],
      ]),
    );
  }
}


/// A shop's photo of an item (partner dashboard), filling its box; [fallback] while there is none, while it loads
/// and when it cannot be loaded (no connection), so a menu never shows a broken picture.
class MenuPhoto extends StatelessWidget {
  const MenuPhoto({super.key, required this.url, required this.fallback});
  final String? url;
  final Widget fallback;

  @override
  Widget build(BuildContext context) {
    final src = url;
    if (src == null || src.isEmpty) return Center(child: fallback);
    return Image.network(
      src,
      fit: BoxFit.cover,
      width: double.infinity,
      height: double.infinity,
      loadingBuilder: (_, child, progress) => progress == null ? child : Center(child: fallback),
      errorBuilder: (_, _, _) => Center(child: fallback),
    );
  }
}
