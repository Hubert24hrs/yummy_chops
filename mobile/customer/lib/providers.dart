import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart' show ThemeMode;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';

/// Overridden in main() (Firebase) and in tests (fakes).
final configProvider = Provider<AppConfig>((ref) => AppConfig.fromEnvironment());
final authRepositoryProvider = Provider<AuthRepository>((ref) => throw UnimplementedError('override in main'));

/// The notices on this phone. None in tests that are about something else, nor in browser builds.
final phoneNoticesProvider = Provider<PhoneNotices>((ref) => PhoneNotices.none(PhoneApp.customer));

final authStateProvider = StreamProvider<GmUser?>((ref) => ref.watch(authRepositoryProvider).authStateChanges());

/// Who is signed in (null for a visitor). Until the first sign-in news arrives, it is who the app already knows.
final signedInUidProvider = Provider<String?>((ref) {
  final auth = ref.watch(authRepositoryProvider);
  return ref.watch(authStateProvider.select((state) => state.hasValue ? state.value?.uid : auth.currentUser?.uid));
});

final apiProvider = Provider<GudMealApi>((ref) {
  final auth = ref.watch(authRepositoryProvider);
  // A new client for each user: everything read through it (orders, addresses, points...) is fetched again for
  // them. When a user leaves, `PerUserScope` in main() also throws away what was kept in memory, the cart included.
  ref.watch(signedInUidProvider);
  // A refused session is checked with Firebase; when it is over, the customer is signed out and told why (AppShell).
  return GudMealApi(baseUrl: ref.watch(configProvider).apiUrl, token: auth.idToken, recheck: auth.recheckSession);
});

final agentsApiProvider = Provider<GudMealAgentsApi>((ref) {
  final auth = ref.watch(authRepositoryProvider);
  return GudMealAgentsApi(baseUrl: ref.watch(configProvider).agentsUrl, token: auth.idToken, recheck: auth.recheckSession);
});

// ------------------------------------------------------------------------------------------ where am I
/// A neighbourhood we deliver to (approximate centre; replaced by map pins once Google Maps is configured).
class Area {
  const Area(this.name, this.location, {this.city = 'lagos'});
  final String name;
  final GeoPoint location;
  final String city;

  String get cityName => city == 'enugu' ? 'Enugu' : 'Lagos';

  @override
  bool operator ==(Object other) => other is Area && other.name == name && other.city == city;

  @override
  int get hashCode => Object.hash(name, city);
}

/// Offline fallback; the live list comes from GET /v1/places/areas.
const lagosAreas = [
  Area('Lekki Phase 1', GeoPoint(lat: 6.4478, lng: 3.4723)),
  Area('Victoria Island', GeoPoint(lat: 6.4281, lng: 3.4219)),
  Area('Ikoyi', GeoPoint(lat: 6.4520, lng: 3.4350)),
  Area('Oniru', GeoPoint(lat: 6.4366, lng: 3.4517)),
  Area('Yaba', GeoPoint(lat: 6.5095, lng: 3.3711)),
  Area('Surulere', GeoPoint(lat: 6.4969, lng: 3.3602)),
  Area('Ikeja GRA', GeoPoint(lat: 6.5833, lng: 3.3500)),
];
const enuguAreas = [
  Area('Independence Layout', GeoPoint(lat: 6.4473, lng: 7.5214), city: 'enugu'),
  Area('Enugu GRA', GeoPoint(lat: 6.4590, lng: 7.5050), city: 'enugu'),
  Area('Trans-Ekulu', GeoPoint(lat: 6.4840, lng: 7.5160), city: 'enugu'),
  Area('New Haven', GeoPoint(lat: 6.4400, lng: 7.5150), city: 'enugu'),
];

final areasProvider = FutureProvider<List<Area>>((ref) async {
  try {
    final live = await ref.watch(apiProvider).areas();
    if (live.isNotEmpty) return [for (final a in live) Area(a.name, GeoPoint(lat: a.lat, lng: a.lng), city: a.city)];
  } on ApiException {
    // fall through to the built-in list
  }
  return const [...lagosAreas, ...enuguAreas];
});

/// The delivery area chosen last, kept on this phone: the app opens with the shops around it, not Lekki's.
abstract class AreaStore {
  Area? read();
  Future<void> save(Area area);
}

/// In memory (tests, and when the phone's storage can't be read).
class MemoryAreaStore implements AreaStore {
  MemoryAreaStore([this.area]);
  Area? area;

  @override
  Area? read() => area;

  @override
  Future<void> save(Area value) async => area = value;
}

/// In the app's shared preferences, read once in `main()`.
class SharedPrefsAreaStore implements AreaStore {
  SharedPrefsAreaStore._(this._prefs);
  final SharedPreferences _prefs;
  static const _key = 'delivery_area';

  /// The store, or one in memory when the phone's storage can't be read.
  static Future<AreaStore> open() async {
    try {
      return SharedPrefsAreaStore._(await SharedPreferences.getInstance());
    } catch (_) {
      return MemoryAreaStore();
    }
  }

  @override
  Area? read() {
    try {
      final j = jsonDecode(_prefs.getString(_key)!) as Map<String, dynamic>;
      return Area(
        j['name'] as String,
        GeoPoint(lat: (j['lat'] as num).toDouble(), lng: (j['lng'] as num).toDouble()),
        city: j['city'] as String,
      );
    } catch (_) {
      return null; // nothing saved yet, or not in a form this version knows
    }
  }

  @override
  Future<void> save(Area area) => _prefs.setString(
        _key,
        jsonEncode({'name': area.name, 'city': area.city, 'lat': area.location.lat, 'lng': area.location.lng}),
      );
}

final areaStoreProvider = Provider<AreaStore>((ref) => MemoryAreaStore());

class AreaController extends Notifier<Area> {
  @override
  Area build() => ref.watch(areaStoreProvider).read() ?? lagosAreas.first;

  void select(Area area) {
    state = area;
    unawaited(ref.read(areaStoreProvider).save(area).catchError((Object _) {}));
  }
}

final areaProvider = NotifierProvider<AreaController, Area>(AreaController.new);

// ------------------------------------------------------------------------------------------ catalogue
final servicesProvider = FutureProvider<List<ServiceInfo>>((ref) {
  final city = ref.watch(areaProvider).city;
  return ref.watch(apiProvider).services(city: city);
});

final categoriesProvider = FutureProvider.family<List<BrowseCategory>, String>((ref, vertical) {
  final city = ref.watch(areaProvider).city;
  return ref.watch(apiProvider).categories(vertical, city: city);
});

typedef MerchantQuery = ({String vertical, String? category, bool pickup, String sort, String? query, String? cuisine});

final merchantsProvider = FutureProvider.family<List<RestaurantCard>, MerchantQuery>((ref, q) {
  final area = ref.watch(areaProvider);
  return ref.watch(apiProvider).restaurants(
        near: area.location,
        city: area.city,
        vertical: q.vertical,
        category: q.category,
        pickup: q.pickup,
        sort: q.sort,
        query: q.query,
        cuisine: q.cuisine,
      );
});

/// Kept for screens that only need nearby restaurants.
final restaurantsProvider = FutureProvider<List<RestaurantCard>>((ref) => ref.watch(merchantsProvider(recommended('food')).future));

/// "These are for you": the best nearby restaurants and shops of every kind, featured first.
MerchantQuery recommended(String vertical) =>
    (vertical: vertical, category: null, pickup: false, sort: 'recommended', query: null, cuisine: null);

final forYouProvider = FutureProvider<List<RestaurantCard>>((ref) async {
  final food = await ref.watch(merchantsProvider(recommended('food')).future);
  final beauty = await ref.watch(merchantsProvider(recommended('beauty')).future);
  // One of each new kind of shop too, so people find Pharmacy, Shop & Groceries and Buy Foodstuff from the home screen.
  final shops = <RestaurantCard>[];
  for (final service in const [groceryService, pharmacyService, marketService]) {
    final list = await ref.watch(merchantsProvider(recommended(service.id)).future).catchError((_) => <RestaurantCard>[]);
    shops.addAll(list.take(1));
  }
  final all = [...food.take(6), ...shops, ...beauty.take(3)];
  final open = all.where((r) => r.isOpen && r.isAcceptingOrders).toList()
    ..sort((a, b) => (b.isFeatured ? 1 : 0).compareTo(a.isFeatured ? 1 : 0));
  return open.isEmpty ? all : open;
});

/// Whether a service is closed for now, so its page says "coming soon" instead of showing an empty list of shops.
/// Only pharmacies can be: they need a licence. Open when the server does not answer.
final serviceClosedProvider = FutureProvider.family<bool, String>((ref, vertical) async {
  if (vertical != pharmacyService.id) return false;
  try {
    return !await ref.watch(apiProvider).pharmaciesOpen();
  } on ApiException {
    return false;
  }
});

typedef SearchQuery = ({String query, String? vertical});

/// Dishes/products and stores matching a search, near the selected area.
final searchProvider = FutureProvider.family<({List<Map<String, dynamic>> items, List<RestaurantCard> merchants}), SearchQuery>((ref, q) {
  return ref.watch(apiProvider).search(q.query, vertical: q.vertical, near: ref.watch(areaProvider).location);
});

final restaurantDetailProvider =FutureProvider.family<RestaurantDetail, String>((ref, id) {
  return ref.watch(apiProvider).restaurant(id, near: ref.watch(areaProvider).location);
});

// ------------------------------------------------------------------------------------------ me
/// Statuses of an order that is still on its way (the Orders tab's "In progress"): every `OrderStatus` of the API
/// (`domain/order_state.py`) except draft, completed, cancelled, refunded and partially refunded.
const activeOrderStatuses = {
  'pending_payment', 'paid', 'submitted_to_restaurant', 'restaurant_accepted', 'preparing',
  'ready_for_pickup', 'rider_assigned', 'picked_up', 'in_transit', 'delivered', 'disputed', 'refund_pending',
};

/// How often the orders list looks again while an order is in progress: its status moves on without the customer
/// doing anything (paid, accepted, picked up...), so a list read once would go stale.
const ordersRefreshInterval = Duration(seconds: 10);

/// The customer's orders. Read again whenever the Orders tab shows, when the app comes back to the front, right
/// after a checkout, every [ordersRefreshInterval] while one is in progress or the last read failed (so the list comes
/// back by itself with the connection), and on pull-to-refresh.
final myOrdersProvider = FutureProvider<List<Order>>(retry: _failAtOnce, (ref) async {
  var again = true;
  try {
    final orders = _justRead(await ref.watch(apiProvider).myOrders());
    again = orders.any((o) => activeOrderStatuses.contains(o.status));
    return orders;
  } finally {
    // Read again while this read was waiting (the tab showing, a checkout, pull-to-refresh): the newer read keeps the
    // list up to date, and a timer started here would fire on a provider that is gone.
    if (ref.mounted && again) {
      final timer = Timer(ordersRefreshInterval, ref.invalidateSelf);
      ref.onDispose(timer.cancel);
    }
  }
});
final orderProvider = FutureProvider.family<Order, String>(
  retry: _failAtOnce,
  (ref, id) async => _justRead(await ref.watch(apiProvider).order(id)),
);

/// Riverpod would read again by itself ten times and say "loading" until then. The pages of the orders look again
/// anyway: they say at once what is wrong, and keep what they knew.
Duration? _failAtOnce(int tries, Object error) => null;

/// When the server gave this answer ([myOrdersProvider], [orderProvider], [myGroupsProvider], [groupProvider]), by the
/// phone's clock: a page that can't be read again keeps showing it, and says from when it is.
DateTime? readAt(Object answer) => _readAt[answer];
final _readAt = Expando<DateTime>();

T _justRead<T extends Object>(T answer) {
  _readAt[answer] = DateTime.now();
  return answer;
}

final addressesProvider = FutureProvider<List<DeliveryAddress>>((ref) => ref.watch(apiProvider).addresses());
final orderSummaryProvider = FutureProvider<OrderSummary>((ref) => ref.watch(apiProvider).orderSummary());

/// The receipt of a paid order, and the receipts the customer has printed (ADR-0019).
final receiptProvider = FutureProvider.autoDispose.family<Receipt, String>((ref, orderId) => ref.watch(apiProvider).receipt(orderId));
final receiptsProvider = FutureProvider.autoDispose<List<Receipt>>((ref) => ref.watch(apiProvider).receipts());

/// The customer's support tickets with the team's answers (none while nobody is signed in yet).
final myTicketsProvider = FutureProvider<List<MyTicket>>(
  (ref) async => ref.watch(signedInUidProvider) == null ? const [] : await ref.watch(apiProvider).myTickets(),
);
final supportContactsProvider = FutureProvider<SupportContacts>((ref) => ref.watch(apiProvider).supportContacts());

/// How the fees work, with the rates of now (null: the server did not say).
final feesTextProvider = FutureProvider<String?>((ref) => ref.watch(apiProvider).feesText());

// ------------------------------------------------------------------------------------------ growth (phase 4)
final plusProvider = FutureProvider<PlusOverview>((ref) => ref.watch(apiProvider).plus());
final rewardsProvider = FutureProvider<RewardsOverview>((ref) => ref.watch(apiProvider).rewards());
final myVouchersProvider = FutureProvider<List<RewardVoucher>>((ref) => ref.watch(apiProvider).myVouchers());
/// The customer's group orders, read again each time their page is opened: they move on without this phone.
final myGroupsProvider = FutureProvider.autoDispose<List<GroupOrder>>(
  retry: _failAtOnce,
  (ref) async => _justRead(await ref.watch(apiProvider).myGroups()),
);
final groupProvider = FutureProvider.family<GroupOrder, String>(
  retry: _failAtOnce,
  (ref, id) async => _justRead(await ref.watch(apiProvider).group(id)),
);
final whatsAppStatusProvider = FutureProvider<WhatsAppStatus>((ref) => ref.watch(apiProvider).whatsAppStatus());

/// Opens a link outside the app (the dialer, Google Maps). Replaced in tests.
typedef UrlOpener = Future<bool> Function(Uri uri);
final urlOpenerProvider = Provider<UrlOpener>((ref) => (uri) => launchUrl(uri, mode: LaunchMode.externalApplication));

/// Favourite stores (hearts). Kept on the device for now.
class FavouritesController extends Notifier<Set<String>> {
  @override
  Set<String> build() => <String>{};

  void toggle(String merchantId) {
    final next = {...state};
    if (!next.remove(merchantId)) next.add(merchantId);
    state = next;
  }
}

final favouritesProvider = NotifierProvider<FavouritesController, Set<String>>(FavouritesController.new);

/// Light / dark / system appearance (Profile → App settings).
class ThemeModeController extends Notifier<ThemeMode> {
  @override
  ThemeMode build() => ThemeMode.system;
  void set(ThemeMode mode) => state = mode;
}

final themeModeProvider = NotifierProvider<ThemeModeController, ThemeMode>(ThemeModeController.new);
