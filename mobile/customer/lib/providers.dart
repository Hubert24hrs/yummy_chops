import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter/material.dart' show AppLifecycleListener, ThemeMode, WidgetsBinding;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show ProviderBase;
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';

import 'phone_store.dart';
import 'shops.dart';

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
const builtInAreas = [...lagosAreas, ...enuguAreas];

/// The delivery area nearest to [here], or null when even the nearest is more than [withinKm] away
/// (Yummy Chops does not deliver there).
Area? nearestArea(GeoPoint here, List<Area> areas, {double withinKm = 25}) {
  Area? nearest;
  var best = double.infinity;
  for (final area in areas) {
    final km = kmBetween(here, area.location);
    if (km < best) {
      best = km;
      nearest = area;
    }
  }
  return best <= withinKm ? nearest : null;
}

/// Great-circle distance in kilometres.
double kmBetween(GeoPoint a, GeoPoint b) {
  const toRad = math.pi / 180;
  final dLat = (b.lat - a.lat) * toRad;
  final dLng = (b.lng - a.lng) * toRad;
  final h = math.pow(math.sin(dLat / 2), 2) + math.cos(a.lat * toRad) * math.cos(b.lat * toRad) * math.pow(math.sin(dLng / 2), 2);
  return 2 * 6371 * math.asin(math.min(1, math.sqrt(h)));
}

/// Every area we deliver to. As long as the server has not said, the pages use the [builtInAreas].
final areasProvider = FutureProvider<List<Area>>(retry: failAtOnce, (ref) async {
  final live = await ref.watch(apiProvider).areas();
  return live.isEmpty ? builtInAreas : [for (final a in live) Area(a.name, GeoPoint(lat: a.lat, lng: a.lng), city: a.city)];
});

/// For the `initState` of a page where an area is chosen: the server is asked again when it did not answer before.
void areasWhenOpened(WidgetRef ref) {
  if (ref.read(areasProvider).hasError) againWhenOpened(ref, areasProvider);
}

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

  /// The area they chose, by its name or with an address. Null: none yet, and the state is only where the app starts.
  Area? get chosen => ref.read(areaStoreProvider).read();

  void select(Area area) {
    state = area;
    unawaited(ref.read(areaStoreProvider).save(area).catchError((Object _) {}));
  }
}

final areaProvider = NotifierProvider<AreaController, Area>(AreaController.new);

/// The saved address things go to now ([id] in the address book). Its area is the chosen one, its pin says what is near.
class UsedAddress {
  const UsedAddress({required this.id, required this.location});
  final String id;
  final GeoPoint location;
}

/// Kept on this phone, for the one it belongs to. None when another area was chosen by its name since.
class UsedAddressController extends Notifier<UsedAddress?> {
  static const _name = 'used_address';

  @override
  UsedAddress? build() {
    final area = ref.watch(areaProvider);
    final uid = ref.watch(signedInUidProvider);
    final store = ref.watch(phoneStoreProvider);
    if (store.read(_name)
        case {'uid': final String owner, 'id': final String id, 'lat': final num lat, 'lng': final num lng, 'area': final String name, 'city': final String city}) {
      if (owner == uid && name == area.name && city == area.city) {
        return UsedAddress(id: id, location: GeoPoint(lat: lat.toDouble(), lng: lng.toDouble()));
      }
      if (uid != null && owner != uid) store.save(_name, null); // somebody else's phone now
    }
    return null;
  }

  /// Things go to [address] from now on, and the app shows what is near it. False when it is too far from every area we
  /// deliver in: then everything stays as it was.
  bool use(DeliveryAddress address) {
    final area = nearestArea(address.location, ref.read(areasProvider).value ?? builtInAreas);
    if (area == null) return false;
    final (uid, id) = (ref.read(signedInUidProvider), address.id);
    ref.read(phoneStoreProvider).save(_name, uid == null || id == null ? null : {
      'uid': uid, 'id': id, 'lat': address.location.lat, 'lng': address.location.lng, 'area': area.name, 'city': area.city, //
    });
    ref.read(areaProvider.notifier).select(area);
    ref.invalidateSelf();
    return true;
  }

  /// [book] is what [uid] has in the address book: the one in use can have been changed or removed on another phone, or on
  /// the website.
  void compare(List<DeliveryAddress> book, String? uid) {
    final used = state;
    if (used == null || ref.read(signedInUidProvider) != uid) return;
    final now = book.where((address) => address.id == used.id).firstOrNull;
    if (now == null || (now.location != used.location && !use(now))) forget();
  }

  /// It is not in the address book any more. The area stays.
  void forget() {
    ref.read(phoneStoreProvider).save(_name, null);
    ref.invalidateSelf();
  }
}

final usedAddressProvider = NotifierProvider<UsedAddressController, UsedAddress?>(UsedAddressController.new);

/// What "near" means now: the pin of the address in use, or else the middle of the chosen area.
typedef Place = ({GeoPoint near, String city});
final placeProvider = Provider<Place>((ref) {
  final area = ref.watch(areaProvider);
  return (near: ref.watch(usedAddressProvider)?.location ?? area.location, city: area.city);
});

/// What they said about where things go: the address in use (its id), the area they chose (null: none yet), and every area we
/// deliver in.
typedef Here = ({String? used, Area? area, List<Area> areas});
Here whereThingsGo(WidgetRef ref) => (
      used: ref.read(usedAddressProvider)?.id,
      area: ref.read(areaProvider.notifier).chosen,
      areas: ref.read(areasProvider).value ?? builtInAreas,
    );

/// Whether [address] lies in the area they chose, for which the shops, times and delivery prices show. Without one it does.
bool isInArea(DeliveryAddress address, Here here) {
  final area = here.area;
  return area == null || address.area == area.name || nearestArea(address.location, [...here.areas, area]) == area;
}

/// The saved address an order starts with, as on the website: the one in use, else one in the area they chose, else the
/// first. The last can be in another part of town: the page has to say so ([isInArea]).
DeliveryAddress? addressToStartWith(List<DeliveryAddress> saved, Here here) =>
    saved.where((a) => a.id != null && a.id == here.used).firstOrNull ??
    saved.where((a) => isInArea(a, here)).firstOrNull ??
    saved.firstOrNull;

// ------------------------------------------------------------------------------------------ catalogue
/// Reads a provider again when the app comes back to the front, as soon as something shows it. What was there stays
/// until the answer comes.
void againOnResume(Ref ref) {
  final resumed = AppLifecycleListener(onResume: ref.invalidateSelf);
  ref.onDispose(resumed.dispose);
}

/// For the `initState` of a page: what is known from the last time shows at once, and is read again.
void againWhenOpened(WidgetRef ref, ProviderBase<Object?> provider) {
  if (!ref.read(provider.exists)) return; // read for the first time now
  WidgetsBinding.instance.addPostFrameCallback((_) {
    if (ref.context.mounted) ref.invalidate(provider);
  });
}

final categoriesProvider = FutureProvider.family<List<BrowseCategory>, ({String vertical, String city})>(
  retry: failAtOnce,
  (ref, q) {
    againOnResume(ref);
    return ref.watch(apiProvider).categories(q.vertical, city: q.city);
  },
);

/// What somebody chose on the page of a service, kept while the app is open.
class ShopFiltersController extends Notifier<ShopFilters> {
  ShopFiltersController(this.vertical);
  final String vertical;

  @override
  ShopFilters build() => const ShopFilters();

  void choose(ShopFilters filters) => state = filters;
}

final shopFiltersProvider = NotifierProvider.family<ShopFiltersController, ShopFilters, String>(ShopFiltersController.new);

/// The shops of a service near a place. The place is part of the question: when it can't be answered for a new place,
/// nothing of the old one shows. [words]: what was typed into the search.
typedef MerchantQuery = ({Place place, String vertical, ShopFilters filters, String? words});

MerchantQuery shopsNear(Place place, String vertical, {ShopFilters filters = const ShopFilters(), String? words}) =>
    (place: place, vertical: vertical, filters: filters, words: words);

/// Read again when the app comes back to the front and when a page that shows them opens. What was typed is not kept.
final merchantsProvider = FutureProvider.autoDispose.family<List<RestaurantCard>, MerchantQuery>(retry: failAtOnce, (ref, q) async {
  againOnResume(ref);
  if (q.words == null) ref.keepAlive();
  final filters = q.filters;
  final shops = await ref.watch(apiProvider).restaurants(
        near: q.place.near,
        city: q.place.city,
        vertical: q.vertical,
        category: filters.category,
        cuisine: filters.cuisine,
        sort: filters.sort,
        query: q.words,
        openNow: filters.has(ShopChip.openNow),
        pickup: filters.has(ShopChip.pickup),
        minRating: filters.has(ShopChip.rated) ? 4 : null,
        maxMinutes: filters.has(ShopChip.soon) ? 30 : null,
        maxKm: filters.has(ShopChip.near) ? 5 : null,
        priceLevels: [for (final chip in ShopChip.values) if (filters.has(chip)) ...chip.priceLevels],
        limit: 100,
      );
  // The server answers (again): so it can say which of them have a heart.
  if (ref.mounted && ref.read(profileChoicesProvider.exists)) {
    if (ref.read(profileChoicesProvider) case AsyncValue(hasError: true, isLoading: false)) ref.invalidate(profileChoicesProvider);
  }
  return shops;
});

/// "These are for you": the best nearby restaurants and shops of every kind, featured first.
final forYouProvider = FutureProvider<List<RestaurantCard>>(retry: failAtOnce, (ref) async {
  final place = ref.watch(placeProvider);
  // When they can't be read again, the ones that were there stay.
  Future<List<RestaurantCard>> near(ServiceCopy service, {bool needed = false}) async {
    final list = merchantsProvider(shopsNear(place, service.id));
    try {
      return await ref.watch(list.future);
    } on ApiException {
      if (ref.mounted) if (ref.read(list).value case final known?) return known;
      if (needed) rethrow;
      return const [];
    }
  }

  final [food, beauty, ...others] = await Future.wait([
    near(foodService, needed: true),
    near(beautyService, needed: true),
    // One of each other kind too, so people find Shop & Groceries, Pharmacy and Buy Foodstuff from the home screen.
    for (final service in const [groceryService, pharmacyService, marketService]) near(service),
  ]);
  final all = [...food.take(6), for (final shops in others) ...shops.take(1), ...beauty.take(3)];
  final open = all.where((r) => r.whyNoOrders == null).toList()
    ..sort((a, b) => (b.isFeatured ? 1 : 0).compareTo(a.isFeatured ? 1 : 0));
  return _about(place, open.isEmpty ? all : open);
});

/// Dish-first feed for the Discover tab near a place: dishes for the one who is signed in ([uid], guests too) when there
/// is something to go by, then most loved, new kitchens, top rated.
final discoverFeedProvider = FutureProvider.family<DiscoverFeed, ({Place place, String? uid})>(retry: failAtOnce, (ref, q) async {
  againOnResume(ref);
  final api = ref.watch(apiProvider);
  final (:near, :city) = q.place;
  // Both at once, so that nothing moves under a finger. When "For you" can't be read, the others still show.
  final forYou = q.uid == null
      ? null
      : api.forYou(city: city, near: near, limit: 8).then<DiscoverSection?>((dishes) => dishes, onError: (Object _) => null);
  final feed = await api.discover(city: city, near: near, limit: 8);
  return DiscoverFeed(city: feed.city, sections: [?await forYou, ...feed.sections]);
});

/// Whether a service is closed for now, so its page says "coming soon" instead of showing an empty list of shops.
/// Only pharmacies can be: they need a licence. Open when the server does not answer.
final serviceClosedProvider = FutureProvider.family<bool, String>((ref, vertical) async {
  if (vertical != pharmacyService.id) return false;
  againOnResume(ref);
  try {
    return !await ref.watch(apiProvider).pharmaciesOpen();
  } on ApiException {
    return false;
  }
});

/// Dishes or products, and shops, that match [words], near a place.
typedef SearchQuery = ({Place place, String words, String? vertical});
final searchProvider = FutureProvider.autoDispose.family<({List<Map<String, dynamic>> items, List<RestaurantCard> merchants}), SearchQuery>(
  retry: failAtOnce,
  (ref, q) {
    againOnResume(ref);
    return ref.watch(apiProvider).search(q.words, vertical: q.vertical, near: q.place.near, city: q.place.city);
  },
);

/// How long a menu is shown before it is read again.
const menuIsFreshFor = Duration(minutes: 2);

/// A shop with its menu. Things are sold out, or come back, while people choose: it is read again after [menuIsFreshFor]
/// and when the app comes back to the front, as soon as a page shows it. What was there stays until the answer comes, also
/// when it does not come.
final restaurantDetailProvider = FutureProvider.family<RestaurantDetail, String>(retry: failAtOnce, (ref, id) async {
  againOnResume(ref);
  try {
    return await ref.watch(apiProvider).restaurant(id, near: ref.watch(placeProvider).near);
  } finally {
    if (ref.mounted) {
      final timer = Timer(menuIsFreshFor, ref.invalidateSelf);
      ref.onDispose(timer.cancel);
    }
  }
});

// ------------------------------------------------------------------------------------------ me
/// Statuses of an order that still moves on (the Orders tab's "In progress"): every `OrderStatus` of the API
/// (`domain/order_state.py`) except completed, cancelled, refunded and partially refunded. One that is not paid yet
/// (`draft`, `pending_payment`) can still be paid, and is called off after a while.
const activeOrderStatuses = {
  'draft', 'pending_payment', 'paid', 'submitted_to_restaurant', 'restaurant_accepted', 'preparing',
  'ready_for_pickup', 'rider_assigned', 'picked_up', 'in_transit', 'delivered', 'disputed', 'refund_pending',
};

/// How often the orders list looks again while an order is in progress: its status moves on without the customer
/// doing anything (paid, accepted, picked up...), so a list read once would go stale.
const ordersRefreshInterval = Duration(seconds: 10);

/// The customer's orders. Read again whenever the Orders tab shows, when the app comes back to the front, right
/// after a checkout, every [ordersRefreshInterval] while one is in progress or the last read failed (so the list comes
/// back by itself with the connection), and on pull-to-refresh.
final myOrdersProvider = FutureProvider<List<Order>>(retry: failAtOnce, (ref) async {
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

/// How many orders [myOrdersProvider] has at most, and how many the server gives at most.
const latestOrders = 20, mostOrders = 100;

/// The orders from before the latest ones, once somebody asks for them in History (null until then). They don't change any
/// more, so they are read once.
class OlderOrders extends AsyncNotifier<List<Order>?> {
  @override
  FutureOr<List<Order>?> build() {
    ref.watch(apiProvider); // nobody sees those of somebody else
    return null;
  }

  Future<void> read() async {
    final ref = this.ref;
    state = const AsyncLoading();
    final answer = await AsyncValue.guard<List<Order>?>(() => ref.read(apiProvider).lastOrders(mostOrders));
    if (ref.mounted) state = answer;
  }
}

final olderOrdersProvider = AsyncNotifierProvider<OlderOrders, List<Order>?>(OlderOrders.new);
final orderProvider = FutureProvider.family<Order, String>(
  retry: failAtOnce,
  (ref, id) async => _justRead(await ref.watch(apiProvider).order(id)),
);

/// Where the rider of an order is. The map on its page reads it again and again (`LiveDeliveryMap`).
final trackingProvider = FutureProvider.autoDispose.family<LiveTracking, String>(
  retry: failAtOnce,
  (ref, orderId) => ref.watch(apiProvider).liveTracking(orderId),
);

/// What goes back to this customer for an order, one after another. Nothing for a friend who has paid nothing of it.
final refundsProvider = FutureProvider.autoDispose.family<List<CustomerRefund>, String>(retry: failAtOnce, (ref, orderId) async {
  try {
    return await ref.watch(apiProvider).refunds(orderId);
  } on ApiException catch (e) {
    if (e.status == 404) return const [];
    rethrow;
  }
});

/// The banks an account can be with, for a refund.
final banksProvider = FutureProvider.autoDispose<List<BankOption>>(retry: failAtOnce, (ref) => ref.watch(apiProvider).banks());

/// What happens when something is sold out, their favourite shops, and what they want to hear and where.
class ProfileChoicesController extends AsyncNotifier<ProfileChoices> {
  @override
  Future<ProfileChoices> build() async {
    againOnResume(ref);
    final uid = ref.watch(signedInUidProvider);
    return _about(uid, await ref.watch(apiProvider).profileChoices());
  }

  /// The server answered a change with all of them.
  void changed(ProfileChoices choices) {
    final reading = state.isLoading;
    state = AsyncData(_about(ref.read(signedInUidProvider), choices));
    if (reading) ref.invalidateSelf(); // that answer may be from before the change
  }
}

final profileChoicesProvider = AsyncNotifierProvider<ProfileChoicesController, ProfileChoices>(ProfileChoicesController.new, retry: failAtOnce);

/// Whose answer it is (their uid), or of which [Place]. While another one is read (a guest signed in to an account they
/// already had), Riverpod still has the one before: [of] and [only] leave it out.
final _whose = Expando<Object>();

T _about<T extends Object>(Object? whose, T answer) {
  _whose[answer] = whose;
  return answer;
}

extension AnswerOf<T extends Object> on AsyncValue<T> {
  T? of(Object? whose) => switch (value) {
        final answer? when (_whose[answer] ?? whose) == whose => answer,
        _ => null,
      };

  /// As if no answer but that of [whose] had ever been there.
  AsyncValue<T> only(Object? whose) => switch (this) {
        _ when !hasValue || of(whose) != null => this,
        AsyncValue(:final error?, :final stackTrace, isLoading: false) => AsyncError(error, stackTrace ?? StackTrace.empty),
        _ => AsyncLoading<T>(),
      };
}

/// Riverpod would read again by itself ten times and say "loading" until then. A page says at once what is wrong, keeps
/// what it knew, and has a "Try again" or looks again by itself.
Duration? failAtOnce(int tries, Object error) => null;

/// When the server gave this answer ([myOrdersProvider], [orderProvider], [myGroupsProvider], [groupProvider],
/// [myNoticesProvider], [receiptsProvider]), by the phone's clock: a page that can't be read again keeps showing it, and
/// says from when it is.
DateTime? readAt(Object answer) => _readAt[answer];
final _readAt = Expando<DateTime>();

T _justRead<T extends Object>(T answer) {
  _readAt[answer] = DateTime.now();
  return answer;
}

/// The address book. Checkout starts with the first one: the one in use, when there is one. Tried twice more by itself:
/// checkout has no "Try again" for it.
final addressesProvider = FutureProvider<List<DeliveryAddress>>(
  retry: (tries, error) => tries > 1 || (error is ApiException && error.isFinalAnswer) ? null : const Duration(seconds: 1),
  (ref) async {
    againOnResume(ref);
    final uid = ref.watch(signedInUidProvider);
    final used = ref.watch(usedAddressProvider.select((address) => address?.id));
    final all = await ref.watch(apiProvider).addresses();
    if (ref.mounted) ref.read(usedAddressProvider.notifier).compare(all, uid);
    return _about(uid, [...all.where((a) => a.id == used), ...all.where((a) => a.id != used)]);
  },
);
final orderSummaryProvider = FutureProvider<OrderSummary>((ref) => ref.watch(apiProvider).orderSummary());

/// The receipt of a paid order, and the receipts the customer has printed (ADR-0019).
final receiptProvider = FutureProvider.autoDispose
    .family<Receipt, String>(retry: failAtOnce, (ref, orderId) => ref.watch(apiProvider).receipt(orderId));
final receiptsProvider = FutureProvider.autoDispose<List<Receipt>>(
  retry: failAtOnce,
  (ref) async => _justRead(await ref.watch(apiProvider).receipts()),
);

/// The customer's requests to our team with what was written since (none while nobody is signed in yet), the newest first.
/// What the same person asks as a rider or for a shop is not among them.
final myTicketsProvider = FutureProvider<List<MyTicket>>(
  retry: failAtOnce,
  (ref) async =>
      ref.watch(signedInUidProvider) == null ? const [] : await ref.watch(apiProvider).myTickets(role: 'customer'),
);

/// One request to our team, with everything that was written in it.
final ticketProvider = FutureProvider.autoDispose.family<MyTicket, String>(
  retry: failAtOnce,
  (ref, id) => ref.watch(apiProvider).ticket(id),
);

/// A photo of a request; [number] counts from 0. Only its owner can load it.
typedef TicketPhoto = ({String ticketId, int number});
final ticketPhotoProvider = FutureProvider.autoDispose.family<Uint8List, TicketPhoto>(
  retry: failAtOnce,
  (ref, photo) => ref.watch(apiProvider).ticketPhoto(photo.ticketId, photo.number),
);
final supportContactsProvider = FutureProvider<SupportContacts>(
  retry: failAtOnce,
  (ref) => ref.watch(apiProvider).supportContacts(),
);

/// The last news for this app, the newest first (none while nobody is signed in yet).
final myNoticesProvider = FutureProvider<List<PersonalNotice>>(
  retry: failAtOnce,
  (ref) async =>
      _justRead(ref.watch(signedInUidProvider) == null ? const [] : await ref.watch(apiProvider).notices('customer')),
);

/// How many of them were not read yet.
final unreadNoticesProvider = FutureProvider<int>(
  retry: failAtOnce,
  (ref) async => ref.watch(signedInUidProvider) == null ? 0 : await ref.watch(apiProvider).unreadNotices('customer'),
);

/// The requests to our team with news that was not read yet.
final requestsWithNewsProvider = Provider<Set<String>>(
  (ref) => {
    for (final notice in ref.watch(myNoticesProvider).value ?? const <PersonalNotice>[])
      if (notice.readAt == null && notice.kind == 'support')
        if (notice.data['ticket_id'] case final String id) id,
  },
);

/// How the fees work, with the rates of now (null: the server did not say).
final feesTextProvider = FutureProvider<String?>((ref) => ref.watch(apiProvider).feesText());

/// Orders below this sum pay the small order fee, in kobo (null: the server did not say). For `FeeRows`.
final smallOrderBelowProvider = FutureProvider<int?>(retry: failAtOnce, (ref) => ref.watch(apiProvider).smallOrderBelowKobo());

// ------------------------------------------------------------------------------------------ growth (phase 4)
final plusProvider = FutureProvider<PlusOverview>(retry: failAtOnce, (ref) async {
  againOnResume(ref);
  final uid = ref.watch(signedInUidProvider);
  return _about(uid, await ref.watch(apiProvider).plus());
});
final rewardsProvider = FutureProvider<RewardsOverview>(retry: failAtOnce, (ref) async {
  againOnResume(ref);
  final uid = ref.watch(signedInUidProvider);
  return _about(uid, await ref.watch(apiProvider).rewards());
});
final myVouchersProvider = FutureProvider<List<RewardVoucher>>((ref) {
  againOnResume(ref); // a friend's first order can have brought one
  return ref.watch(apiProvider).myVouchers();
});

/// The customer's group orders, read again each time their page is opened: they move on without this phone.
final myGroupsProvider = FutureProvider.autoDispose<List<GroupOrder>>(
  retry: failAtOnce,
  (ref) async => _justRead(await ref.watch(apiProvider).myGroups()),
);
final groupProvider = FutureProvider.family<GroupOrder, String>(
  retry: failAtOnce,
  (ref, id) async => _justRead(await ref.watch(apiProvider).group(id)),
);
final whatsAppStatusProvider = FutureProvider<WhatsAppStatus>(retry: failAtOnce, (ref) async {
  final uid = ref.watch(signedInUidProvider);
  return _about(uid, await ref.watch(apiProvider).whatsAppStatus());
});

/// Opens a link outside the app (the dialer, Google Maps). Replaced in tests.
typedef UrlOpener = Future<bool> Function(Uri uri);
final urlOpenerProvider = Provider<UrlOpener>((ref) => (uri) => launchUrl(uri, mode: LaunchMode.externalApplication));

/// Light / dark / system appearance (Profile → App settings).
class ThemeModeController extends Notifier<ThemeMode> {
  @override
  ThemeMode build() => ThemeMode.system;
  void set(ThemeMode mode) => state = mode;
}

final themeModeProvider = NotifierProvider<ThemeModeController, ThemeMode>(ThemeModeController.new);
