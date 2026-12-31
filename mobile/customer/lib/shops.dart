import 'package:flutter/foundation.dart' show immutable, setEquals;
import 'package:gud_meal_core/gud_meal_core.dart';

/// Why nobody can order from a shop now, or null when they can. A shop that only pauses is never called closed. The
/// website says the same words.
String? _whyNoOrders({
  required bool isOpen,
  required bool isAcceptingOrders,
  DateTime? pausedUntil,
  DateTime? nextOpeningAt,
}) {
  if (!isOpen) return nextOpeningAt == null ? 'Closed now' : 'Closed · opens ${formatLocalSoon(nextOpeningAt)}';
  if (isAcceptingOrders) return null;
  return 'Not taking orders right now${pausedUntil == null ? '' : ', back at ${formatLocalSoon(pausedUntil)}'}';
}

extension ShopState on RestaurantCard {
  String? get whyNoOrders => _whyNoOrders(
    isOpen: isOpen,
    isAcceptingOrders: isAcceptingOrders,
    pausedUntil: pausedUntil,
    nextOpeningAt: nextOpeningAt,
  );
}

extension ShopOnMapState on MapPlace {
  String? get whyNoOrders => _whyNoOrders(
    isOpen: isOpen,
    isAcceptingOrders: isAcceptingOrders,
    pausedUntil: pausedUntil,
    nextOpeningAt: nextOpeningAt,
  );
}

/// The shop of a dish on Discover; without times, which the server does not say there.
extension DishShopState on DiscoverDish {
  String? get whyNoOrders => _whyNoOrders(isOpen: isOpen, isAcceptingOrders: isAcceptingOrders);
}

/// How an order from these shops can go: as it was [chosen], or the only way that all of them have. `missing` says in the
/// server's words what is not possible. A shop that was not read yet may do both. The website does the same.
({String way, Map<String, String> missing}) possibleWay(String chosen, Iterable<RestaurantCard?> shops) {
  final missing = <String, String>{};
  for (final shop in shops.nonNulls) {
    if (!shop.supportsDelivery) missing.putIfAbsent('delivery', () => '${shop.name} does not offer delivery');
    if (!shop.supportsPickup) missing.putIfAbsent('pickup', () => '${shop.name} does not offer pickup');
  }
  final other = chosen == 'delivery' ? 'pickup' : 'delivery';
  return (way: missing.containsKey(chosen) && !missing.containsKey(other) ? other : chosen, missing: missing);
}

extension ItemStock on MenuItem {
  /// "Only 3 left", when a shop counts it and has few of it.
  String? get onlyLeft => switch (stockLeft) {
    final left? when isAvailable && left > 0 => 'Only $left left',
    _ => null,
  };
}

/// The orders a list of shops can have, by the name the server knows them by.
const shopSorts = {
  'recommended': 'Recommended',
  'eta': 'Soonest',
  'distance': 'Nearest',
  'rating': 'Best rated',
  'delivery_fee': 'Lowest delivery fee',
};

/// What narrows a list of shops down, one press each.
enum ShopChip {
  openNow('Open now'),
  pickup('Pickup'),
  rated('Rating 4+'),
  soon('Up to 30 min'),
  near('Up to 5 km'),
  low('₦', words: 'low prices', priceLevels: [1]),
  average('₦₦', words: 'average prices', priceLevels: [2]),
  higher('₦₦₦', words: 'higher prices', priceLevels: [3, 4]);

  const ShopChip(this.label, {this.words, this.priceLevels = const []});
  final String label;

  /// What a screen reader says when [label] is no word.
  final String? words;
  final List<int> priceLevels;
}

/// What somebody chose on the page of a service: what kind of shop, in which order, and the chips.
@immutable
class ShopFilters {
  const ShopFilters({this.category, this.cuisine, this.sort = 'recommended', this.chips = const {}});

  final String? category;
  final String? cuisine;

  /// One of [shopSorts].
  final String sort;
  final Set<ShopChip> chips;

  /// Whether shops are left out. (Another order leaves nothing out.)
  bool get narrow => category != null || cuisine != null || chips.isNotEmpty;

  bool has(ShopChip chip) => chips.contains(chip);

  ShopFilters inCategory(String? category) =>
      ShopFilters(category: category, cuisine: cuisine, sort: sort, chips: chips);
  ShopFilters withCuisine(String? cuisine) =>
      ShopFilters(category: category, cuisine: cuisine, sort: sort, chips: chips);
  ShopFilters sortedBy(String sort) => ShopFilters(category: category, cuisine: cuisine, sort: sort, chips: chips);
  ShopFilters toggled(ShopChip chip) => ShopFilters(
    category: category,
    cuisine: cuisine,
    sort: sort,
    chips: has(chip) ? chips.difference({chip}) : {...chips, chip},
  );

  /// "Clear filters": every shop again, in the same order.
  ShopFilters get cleared => ShopFilters(sort: sort);

  @override
  bool operator ==(Object other) =>
      other is ShopFilters &&
      other.category == category &&
      other.cuisine == cuisine &&
      other.sort == sort &&
      setEquals(other.chips, chips);

  @override
  int get hashCode => Object.hash(category, cuisine, sort, Object.hashAllUnordered(chips));
}
