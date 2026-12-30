import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show PlatformException;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:geolocator/geolocator.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/cart/cart_controller.dart';
import 'package:gud_meal_customer/features/cart/checkout_screen.dart';
import 'package:gud_meal_customer/features/location/address_picker.dart';
import 'package:gud_meal_customer/features/location/nearby_map_screen.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:gud_meal_customer/ui/gm_map.dart';

const admiralty = GeoPoint(lat: 6.4478, lng: 3.4723);
const yaba = GeoPoint(lat: 6.5095, lng: 3.3711);

/// The maps endpoints, faked. Records what the screens asked for; never hits the network.
class MapsApi extends GudMealApi {
  MapsApi() : super(baseUrl: 'http://fake', token: () async => 'tok');

  final searches = <(String, String)>[];
  final details = <(String, String?)>[];
  final reversed = <GeoPoint>[];
  final quoted = <DeliveryAddress?>[];
  var trackingCalls = 0;
  bool serviceable = true;
  LiveTracking? live; // null: the connection is gone

  /// How long the look-up of a spot takes.
  Duration? slow;

  @override
  Future<int> unreadNotices(String app) async => 0;
  @override
  Future<List<PlaceSuggestion>> placeSuggestions(String query, {required String session, GeoPoint? near, String? city}) async {
    searches.add((query, session));
    return const [PlaceSuggestion(placeId: 'ChIJ-admiralty', title: '5 Admiralty Way', subtitle: 'Lekki Phase 1, Lagos', distanceM: 900, source: 'google')];
  }

  @override
  Future<PlaceLookup> placeDetails(String placeId, {String? session}) async {
    details.add((placeId, session));
    return PlaceLookup(
      place: PlaceResult(
        placeId: placeId,
        formattedAddress: '5 Admiralty Way, Lekki Phase 1, Lagos',
        location: admiralty,
        area: 'Lekki Phase 1',
        city: 'lagos',
        precision: 'rooftop',
        source: 'google',
      ),
      serviceable: serviceable,
      zone: serviceable ? 'island' : null,
      city: 'lagos',
    );
  }

  @override
  Future<PlaceLookup> reverseGeocode(GeoPoint point) async {
    reversed.add(point);
    if (slow != null) await Future<void>.delayed(slow!);
    return PlaceLookup(
      place: PlaceResult(formattedAddress: 'Near Yaba, Lagos', location: point, area: 'Yaba', city: 'lagos', precision: 'area', source: 'local'),
      serviceable: true,
      zone: 'mainland',
      city: 'lagos',
    );
  }

  List<DeliveryAddress> book = const [];
  @override
  Future<List<DeliveryAddress>> addresses() async => book;

  @override
  Future<Quote> quote({required String restaurantId, required List<CartLine> lines, required String fulfillment, DeliveryAddress? address, String? voucher, DateTime? scheduledFor, String? ifUnavailable}) async {
    quoted.add(address);
    return Quote(
      id: 'q1', restaurantName: 'Suya Lane', fulfillment: fulfillment, etaMinutes: 35,
      breakdown: const PriceBreakdown(subtotalKobo: 900000, deliveryFeeKobo: 150000, serviceFeeKobo: 45000, vatKobo: 14625, totalKobo: 1109625),
      estimatedDeliveryAt: DateTime.utc(2026, 11, 15, 19, 30), expiresAt: DateTime.utc(2026, 11, 15, 19, 0),
    );
  }

  @override
  Future<List<RewardVoucher>> myVouchers() async => const [];

  @override
  Future<PlusOverview> plus() async => const PlusOverview(plan: PlusPlan(priceKobo: 150000), member: true);

  @override
  Future<LiveTracking> liveTracking(String orderId) async {
    trackingCalls++;
    return live ?? (throw ApiException(0, 'network_error', "We couldn't reach Yummy Chops."));
  }

  @override
  Future<List<MapPlace>> nearbyOnMap({required GeoPoint near, String vertical = 'food', bool openNow = false, int limit = 30}) async => const [
        MapPlace(id: 'r-jollof', name: 'Jollof Junction', location: GeoPoint(lat: 6.4490, lng: 3.4730), area: 'Lekki Phase 1', rating: 4.7, isOpen: true, etaMinutes: 28, distanceKm: 0.3),
        MapPlace(id: 'r-suya', name: 'Suya Lane', location: GeoPoint(lat: 6.4310, lng: 3.4210), area: 'Victoria Island', rating: 4.8, isOpen: true, etaMinutes: 41, distanceKm: 5.6),
        MapPlace(id: 'r-amala', name: "Mama Ayo's Kitchen", location: GeoPoint(lat: 6.5090, lng: 3.3710), area: 'Yaba', rating: 4.6, etaMinutes: 55, distanceKm: 12.4),
      ];
}

class _WithAPausedPlace extends MapsApi {
  @override
  Future<List<MapPlace>> nearbyOnMap({required GeoPoint near, String vertical = 'food', bool openNow = false, int limit = 30}) async => [
        const MapPlace(id: 'r-buka', name: 'Buka Express', location: GeoPoint(lat: 6.4480, lng: 3.4740), area: 'Lekki Phase 1', isOpen: true, isAcceptingOrders: false),
        ...await super.nearbyOnMap(near: near, vertical: vertical, openNow: openNow, limit: limit),
      ];
}

class FakeLocation implements CustomerLocation {
  FakeLocation(this.result);
  final Object result;
  var asked = 0;

  @override
  Future<GeoPoint> current() async {
    asked++;
    final r = result;
    if (r is LocationUnavailable) throw r;
    return r as GeoPoint;
  }
}

/// A phone that may say where it is, and fails with [problem].
class _LostPhone extends GeolocatorPlatform {
  _LostPhone(this.problem);
  final Object problem;

  @override
  Future<bool> isLocationServiceEnabled() async => true;
  @override
  Future<LocationPermission> checkPermission() async => LocationPermission.whileInUse;
  @override
  Future<Position> getCurrentPosition({LocationSettings? locationSettings}) async => throw problem;
}

ProviderContainer _container(MapsApi api, {CustomerLocation? location}) {
  final c = ProviderContainer(overrides: [
    authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1'))),
    apiProvider.overrideWithValue(api),
    if (location != null) customerLocationProvider.overrideWithValue(location),
  ]);
  addTearDown(c.dispose);
  return c;
}

Widget _app(ProviderContainer c, Widget home) =>
    UncontrolledProviderScope(container: c, child: MaterialApp(theme: buildGudMealTheme(Brightness.light), home: home));

/// The map of an order that Musa has.
Widget _map(ProviderContainer c, String status, {DateTime? atShop, DateTime? atDoor}) => _app(
      c,
      Scaffold(
        body: LiveDeliveryMap(
          order: Order(
            id: 'o1', shortCode: 'MAP123', status: status, restaurantName: 'Suya Lane',
            rider: const OrderRider(name: 'Musa', phone: '+2348000000200', vehicle: 'motorcycle'),
            arrivedAtShopAt: atShop, arrivedAtDoorAt: atDoor,
          ),
        ),
      ),
    );

void main() {
  testWidgets('checkout pins the exact address from search and quotes with that pin', (tester) async {
    tester.view.physicalSize = const Size(1080, 5400); // the whole checkout on screen
    tester.view.devicePixelRatio = 2.6;
    addTearDown(tester.view.reset);
    final api = MapsApi();
    final c = _container(api);
    c.read(cartProvider.notifier).add('r-suya', 'Suya Lane', const CartItem(itemId: 'sl-beef', name: 'Beef Suya', unitPriceKobo: 450000, quantity: 2));
    await tester.pumpWidget(_app(c, const CheckoutScreen()));

    await tester.tap(find.text('Pin your exact address'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Search street, estate or landmark'), 'Admiralty');
    await tester.pump(const Duration(milliseconds: 400)); // debounce
    await tester.pumpAndSettle();
    await tester.tap(find.text('5 Admiralty Way'));
    await tester.pumpAndSettle();

    expect(find.text('Yummy Chops delivers here'), findsOneWidget);
    expect(find.byType(SchematicMap), findsOneWidget); // no key in tests: schematic map
    // One billing session: the search and the pick share a token.
    expect(api.searches.single.$2, api.details.single.$2);
    await tester.tap(find.text('Use this address'));
    await tester.pumpAndSettle();

    // The new address is priced straight away: no button to press.
    expect(find.byTooltip('Change address'), findsOneWidget);
    await tester.pumpAndSettle();
    final sent = api.quoted.single!;
    expect(sent.location, admiralty);
    expect(sent.line1, '5 Admiralty Way, Lekki Phase 1, Lagos');
    expect(sent.area, 'Lekki Phase 1');
  });

  testWidgets('use my location asks once, keeps the device fix and needs a street for an area-level pin', (tester) async {
    final api = MapsApi();
    final location = FakeLocation(yaba);
    final c = _container(api, location: location);
    PickedAddress? result;
    await tester.pumpWidget(_app(
      c,
      Builder(builder: (context) => Scaffold(body: TextButton(onPressed: () async => result = await pickDeliveryAddress(context), child: const Text('open')))),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Use my current location'));
    await tester.pumpAndSettle();
    expect(location.asked, 1);
    expect(api.reversed.single, yaba);
    expect(find.textContaining('This is the neighbourhood centre'), findsOneWidget);

    await tester.tap(find.text('Use this address'));
    await tester.pump();
    expect(find.text('Add your street and house number so the rider can find you'), findsOneWidget);

    Future<void> type(String label, String text) async {
      final field = find.widgetWithText(TextField, label);
      await tester.scrollUntilVisible(field, 80, scrollable: find.byType(Scrollable).first);
      await tester.enterText(field, text);
    }

    await type('Street and house number', '12 Herbert Macaulay Way');
    await type('Estate (optional)', ' Sabo Estate ');
    await type('House, block, floor or flat (optional)', 'Block 4, flat 2');
    await type('Gate or entrance (optional)', 'Second gate');
    await type('Landmark or directions (optional)', 'Opposite the filling station');
    await tester.tap(find.text('Use this address'));
    await tester.pumpAndSettle();
    final address = result!.address;
    expect(address.location, yaba); // the device's own fix, never a made-up point
    expect(address.line1, '12 Herbert Macaulay Way');
    expect((address.estate, address.building, address.gate), ('Sabo Estate', 'Block 4, flat 2', 'Second gate'));
    expect(address.instructions, 'Opposite the filling station');
    expect(result!.precise, isFalse);
  });

  testWidgets('another place in the search has another door, and a saved address is shown and used as a whole', (tester) async {
    tester.view.physicalSize = const Size(400, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    const home = DeliveryAddress(
      label: 'Home', line1: '5 Admiralty Way', area: 'Lekki Phase 1', location: admiralty,
      estate: 'Friends Colony Estate', building: 'Block C, flat 4', gate: 'Second gate, by the pharmacy',
    );
    const old = DeliveryAddress(line1: '12 Herbert Macaulay Way, Yaba', area: 'Yaba', location: yaba); // from before all this
    final c = _container(MapsApi()..book = const [home, old], location: FakeLocation(yaba));
    PickedAddress? result;
    await tester.pumpWidget(_app(
      c,
      Builder(builder: (context) => Scaffold(body: TextButton(onPressed: () async => result = await pickDeliveryAddress(context), child: const Text('open')))),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Use my current location'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Gate or entrance (optional)'), 'Second gate');
    await tester.tap(find.byTooltip('Back to search'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Use my current location'));
    await tester.pumpAndSettle();
    expect(find.text('Second gate'), findsNothing);
    await tester.tap(find.byTooltip('Back to search'));
    await tester.pumpAndSettle();

    expect(find.text('Block C, flat 4, 5 Admiralty Way, Friends Colony Estate, Lekki Phase 1'), findsOneWidget);
    expect(find.text('Gate: Second gate, by the pharmacy'), findsOneWidget);
    expect(find.text('12 Herbert Macaulay Way, Yaba'), findsOneWidget);
    await tester.tap(find.text('Home'));
    await tester.pumpAndSettle();
    expect(result!.address, home);
  });

  testWidgets('closed before the answer comes: nothing happens', (tester) async {
    final c = _container(MapsApi()..slow = const Duration(seconds: 1), location: FakeLocation(yaba));
    await tester.pumpWidget(_app(
      c,
      Builder(builder: (context) => Scaffold(body: TextButton(onPressed: () => pickDeliveryAddress(context), child: const Text('open')))),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Use my current location'));
    await tester.pump();
    await tester.tap(find.byType(CloseButton));
    await tester.pump();
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(find.text('open'), findsOneWidget);
  });

  testWidgets('location problems are explained and outside-area addresses cannot be used', (tester) async {
    final api = MapsApi()..serviceable = false;
    final c = _container(api, location: FakeLocation(const LocationUnavailable('Location permission is off. Search for your address instead.')));
    await tester.pumpWidget(_app(c, const AddressPickerScreen()));

    await tester.tap(find.text('Use my current location'));
    await tester.pumpAndSettle();
    expect(find.text('Location permission is off. Search for your address instead.'), findsOneWidget);

    await tester.enterText(find.widgetWithText(TextField, 'Search street, estate or landmark'), 'Admiralty');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    await tester.tap(find.text('5 Admiralty Way'));
    await tester.pumpAndSettle();
    expect(find.text('Outside our delivery area for now'), findsOneWidget);
    final button = tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Use this address'));
    expect(button.onPressed, isNull);
    expect(find.text('Choose another address'), findsOneWidget);
  });

  test('whatever goes wrong while the phone looks for its place is told in words', () async {
    final phone = GeolocatorPlatform.instance;
    addTearDown(() => GeolocatorPlatform.instance = phone);
    for (final problem in [
      TimeoutException('no fix'),
      const LocationServiceDisabledException(), // switched off meanwhile
      const PermissionRequestInProgressException('asked already'),
      const PositionUpdateException('no signal'),
      PlatformException(code: 'ERROR'),
    ]) {
      GeolocatorPlatform.instance = _LostPhone(problem);
      await expectLater(
        GeolocatorCustomerLocation().current(),
        throwsA(isA<LocationUnavailable>().having((e) => e.message, 'what it says', contains('search for your address'))),
        reason: '$problem',
      );
    }
  });

  testWidgets('live delivery map shows the rider and says whether the time is measured', (tester) async {
    final api = MapsApi()
      ..live = const LiveTracking(
        orderId: 'o1',
        status: 'in_transit',
        phase: 'to_you',
        riderName: 'Musa',
        riderLocation: GeoPoint(lat: 6.4400, lng: 3.4500),
        etaMinutes: 9,
        etaSource: 'google',
        routePolyline: '_p~iF~ps|U_ulLnnqC',
        pickupLocation: GeoPoint(lat: 6.4310, lng: 3.4210),
        dropoffLocation: admiralty,
      );
    final c = _container(api);
    await tester.pumpWidget(_map(c, 'in_transit'));
    await tester.pump();
    expect(find.text('Musa is on the way to you'), findsOneWidget);
    expect(find.text('Arrives in about 9 min (live traffic)'), findsOneWidget);
    expect(find.text('Motorcycle · +2348000000200'), findsOneWidget);
    expect(find.byType(SchematicMap), findsOneWidget);

    LiveTracking toShop(String? phase) => LiveTracking(
          orderId: 'o1',
          status: 'rider_assigned',
          phase: phase,
          riderName: 'Musa',
          riderLocation: const GeoPoint(lat: 6.4300, lng: 3.4200),
          etaMinutes: 31,
          etaSource: 'estimate',
          pickupLocation: const GeoPoint(lat: 6.4310, lng: 3.4210),
          dropoffLocation: admiralty,
        );
    api.live = toShop('to_shop');
    await tester.pumpWidget(_map(c, 'rider_assigned')); // asked at once, not only after 10 seconds
    await tester.pump();
    await tester.pump();
    expect(find.text('Musa is on the way to Suya Lane'), findsOneWidget);
    expect(find.text('Arrives in about 31 min (estimate)'), findsOneWidget, reason: 'the server counts to the door also then');

    api.live = toShop('at_shop');
    await tester.pumpWidget(_map(c, 'rider_assigned', atShop: DateTime.utc(2026, 12, 25, 12)));
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(find.text('Musa is at Suya Lane'), findsOneWidget);
    expect(find.text('Arrives in about 31 min (estimate)'), findsOneWidget);

    api.live = toShop(null);
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(find.textContaining('Arrives in'), findsNothing, reason: 'an older server counts to the shop first');

    api.live = const LiveTracking(orderId: 'o1', status: 'in_transit', phase: 'to_you');
    await tester.pumpWidget(_map(c, 'in_transit'));
    await tester.pump();
    await tester.pump();
    const notYet = 'Musa will show on the map as soon as their phone shares its location.';
    expect(find.text(notYet), findsOneWidget);

    // Sooner than every 10 seconds until the first position is there, but not for ever.
    var asked = api.trackingCalls;
    await tester.pump(const Duration(seconds: 3));
    await tester.pump();
    expect(api.trackingCalls, asked + 1);
    for (var i = 0; i < 25; i++) {
      await tester.pump(const Duration(seconds: 3));
      await tester.pump();
    }
    asked = api.trackingCalls;
    await tester.pump(const Duration(seconds: 9));
    expect(api.trackingCalls, lessThanOrEqualTo(asked + 1), reason: 'after a minute it is every 10 seconds again');

    await tester.pumpWidget(_map(c, 'in_transit', atDoor: DateTime.utc(2026, 12, 25, 13)));
    await tester.pump();
    expect(find.text('Musa is outside'), findsOneWidget);
    expect(find.text(notYet), findsNothing);

    await tester.pumpWidget(const SizedBox());
    final calls = api.trackingCalls;
    await tester.pump(const Duration(seconds: 30));
    expect(api.trackingCalls, calls, reason: 'the page takes the map away once it is delivered: nothing is asked any more');
  });

  testWidgets('without a connection the rider and their number stay, and the map comes back by itself', (tester) async {
    final api = MapsApi();
    final opened = <Uri>[];
    var works = true;
    final c = ProviderContainer(overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1'))),
      apiProvider.overrideWithValue(api),
      urlOpenerProvider.overrideWithValue((uri) async {
        opened.add(uri);
        return works;
      }),
    ]);
    addTearDown(c.dispose);
    await tester.pumpWidget(_map(c, 'in_transit'));
    await tester.pump();
    expect(find.byType(CircularProgressIndicator), findsNothing, reason: 'it would turn for ever');
    expect(find.byType(GmMap), findsNothing);
    expect(find.text('Musa is on the way to you'), findsOneWidget);
    await tester.tap(find.text('Call Musa'));
    await tester.pump();
    expect(opened, [Uri.parse('tel:+2348000000200')]);

    api.live = const LiveTracking(
      orderId: 'o1', status: 'in_transit', phase: 'to_you', riderLocation: yaba, etaMinutes: 9, etaSource: 'google', dropoffLocation: admiralty,
    );
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(find.byType(GmMap), findsOneWidget);
    expect(find.text('Arrives in about 9 min (live traffic)'), findsOneWidget);

    api.live = null;
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(find.byType(GmMap), findsOneWidget, reason: 'the last map stays');
    expect(find.textContaining('Arrives in'), findsNothing, reason: 'the minutes would be wrong soon');

    works = false; // a tablet that can't call
    await tester.tap(find.text('Call Musa'));
    await tester.pump();
    expect(find.text('Could not open that on this phone'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('nearby map lists places closest first and can show only those that take orders now', (tester) async {
    final c = _container(_WithAPausedPlace());
    await tester.pumpWidget(_app(c, const NearbyMapScreen()));
    await tester.pumpAndSettle();
    expect(find.text('Restaurants near Lekki Phase 1'), findsOneWidget);
    expect(find.text('4 found'), findsOneWidget);
    expect(find.text('~28 min'), findsOneWidget);
    expect(find.textContaining('Distances and times are estimates'), findsOneWidget);

    await tester.tap(find.widgetWithText(FilterChip, 'Open now'));
    await tester.pumpAndSettle();
    expect(find.text('2 found'), findsOneWidget);
    expect(find.text("Mama Ayo's Kitchen"), findsNothing);
    expect(find.text('Buka Express'), findsNothing, reason: 'open, but it has paused');
  });

  testWidgets('a tap on a pin brings that shop to the top of the list, with its own number', (tester) async {
    final c = _container(_WithAPausedPlace());
    await tester.pumpWidget(_app(c, const NearbyMapScreen()));
    await tester.pumpAndSettle();
    final map = tester.widget<GmMap>(find.byType(GmMap));
    final shops = [for (final p in map.pins) if (p.id != null) p];
    await tester.drag(find.byType(ListView), const Offset(0, -300)); // they looked further down
    await tester.pumpAndSettle();
    map.onPinTap!(shops.last.id!);
    await tester.pumpAndSettle();
    final first = find.byType(ListTile).first;
    expect(find.descendant(of: first, matching: find.text(shops.last.label!)), findsOneWidget);
    expect(find.descendant(of: first, matching: find.text('${shops.length}')), findsOneWidget);
  });

  test('schematic projection keeps north up and every pin inside the box', () {
    const size = Size(300, 200);
    final p = MapProjection(const [admiralty, yaba], size);
    final a = p.toScreen(admiralty), y = p.toScreen(yaba);
    expect(y.dy, lessThan(a.dy)); // Yaba is north of Lekki
    expect(y.dx, lessThan(a.dx)); // and west
    for (final o in [a, y]) {
      expect(o.dx, inInclusiveRange(0, size.width));
      expect(o.dy, inInclusiveRange(0, size.height));
    }
    final single = MapProjection(const [admiralty], size).toScreen(admiralty);
    expect(single, const Offset(150, 100));
  });
}
