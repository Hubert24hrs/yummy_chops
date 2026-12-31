import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/assistant/assistant_screen.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart';
import 'package:gud_meal_customer/features/group/group_screens.dart';
import 'package:gud_meal_customer/features/parcel/parcel_screen.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart' show namesCutOff;

/// Where things go and whom the rider calls: packages, group orders and Yummy use the customer's exact place and a
/// phone number, not the middle of the neighbourhood and nobody.

const _admiralty = GeoPoint(lat: 6.4478, lng: 3.4723);
const _herbert = GeoPoint(lat: 6.5061, lng: 3.3789);
const _home = DeliveryAddress(
  id: 'a-home',
  label: 'Home',
  line1: '5 Admiralty Way',
  area: 'Lekki Phase 1',
  location: _admiralty,
  contactPhone: '08035550000',
);

class _Api extends GudMealApi {
  _Api({this.saved = const []}) : super(baseUrl: 'http://fake', token: () async => 'tok');
  final List<DeliveryAddress> saved;
  final priced = <(ParcelStop, ParcelStop)>[];
  final groups = <DeliveryAddress?>[];

  /// What the server answers instead of a price or a booking.
  ApiException? refusal;

  /// A second press comes before the answer.
  Future<void> get _busyServer => Future.delayed(const Duration(milliseconds: 50));
  final booked = <String>[];

  @override
  Future<List<DeliveryAddress>> addresses() async => saved;
  @override
  Future<List<PlaceArea>> areas({String? city}) async => const [];
  @override
  Future<bool?> waybillsBookable() async => false;

  @override
  Future<List<PlaceSuggestion>> placeSuggestions(String query, {required String session, GeoPoint? near, String? city}) async => [
        query.startsWith('Herbert')
            ? const PlaceSuggestion(placeId: 'herbert', title: '4 Herbert Macaulay Way', subtitle: 'Yaba, Lagos', source: 'google')
            : const PlaceSuggestion(placeId: 'admiralty', title: '5 Admiralty Way', subtitle: 'Lekki Phase 1, Lagos', source: 'google'),
      ];

  @override
  Future<PlaceLookup> placeDetails(String placeId, {String? session}) async => PlaceLookup(
        place: PlaceResult(
          placeId: placeId,
          formattedAddress: placeId == 'herbert' ? '4 Herbert Macaulay Way, Yaba' : '5 Admiralty Way, Lekki Phase 1',
          location: placeId == 'herbert' ? _herbert : _admiralty,
          area: placeId == 'herbert' ? 'Yaba' : 'Lekki Phase 1',
          city: 'lagos',
          precision: 'rooftop',
          source: 'google',
        ),
        serviceable: true,
        city: 'lagos',
      );

  @override
  Future<ParcelQuote> parcelQuote({
    required ParcelStop pickup,
    required ParcelStop dropoff,
    required String size,
    required String category,
    String description = '',
    DateTime? scheduledFor,
  }) async {
    priced.add((pickup, dropoff));
    await _busyServer;
    if (refusal != null) throw refusal!;
    return ParcelQuote(
      id: 'pq${priced.length}',
      details: ParcelDetails(pickup: pickup, dropoff: dropoff, size: size, category: category),
      breakdown: const PriceBreakdown(subtotalKobo: 0, deliveryFeeKobo: 200000, serviceFeeKobo: 10000, vatKobo: 15750, totalKobo: 225750),
      distanceKm: 5.2,
      etaMinutes: 48,
      estimatedDeliveryAt: DateTime.utc(2026, 12, 24, 13, 30),
      expiresAt: DateTime.utc(2026, 12, 24, 12, 45),
    );
  }

  @override
  Future<Order> createParcel(String quoteId, String idempotencyKey) async {
    booked.add(quoteId);
    await _busyServer;
    if (refusal != null) throw refusal!;
    return Order(id: 'o1', shortCode: 'PKG123', status: 'draft', restaurantName: 'x');
  }

  @override
  Future<CheckoutResult> checkout(String orderId, String idempotencyKey) async => throw ApiException(0, 'network_error', 'No connection');

  @override
  Future<GroupOrder> createGroup({
    required String restaurantId,
    required String fulfillment,
    DeliveryAddress? address,
    String splitMode = 'each',
    String? name,
  }) async {
    groups.add(address);
    return const GroupOrder(id: 'g1', code: 'AB3K7P', status: 'open', hostName: 'Ada', restaurant: GroupRestaurant(id: 'r-jollof', name: 'Jollof Junction'));
  }
}

/// Asks for an approval, and does not hear the first answer.
class _DeafAgents extends _Agents {
  final decisions = <(String, bool)>[];
  @override
  Future<ChatResponse> chat(String message, {String? threadId, DeliveryAddress? address}) async => const ChatResponse(
        threadId: 't1',
        status: 'approval_required',
        approval: ChatApproval(tool: 'place_order', toolCallId: 'c1', preview: {'title': 'Place this order?'}),
      );
  @override
  Future<ChatResponse> decide(String threadId, {required bool approved, required String toolCallId}) async {
    decisions.add((toolCallId, approved));
    if (decisions.length == 1) throw ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    return const ChatResponse(threadId: 't1', status: 'ok', reply: 'Order placed.');
  }
}

class _Agents extends GudMealAgentsApi {
  _Agents() : super(baseUrl: 'http://fake', token: () async => 'tok');
  final sent = <(String?, DeliveryAddress?)>[];

  @override
  Future<ChatResponse> chat(String message, {String? threadId, DeliveryAddress? address}) async {
    sent.add((threadId, address));
    return const ChatResponse(threadId: 't1', status: 'completed', reply: 'Here you go');
  }
}

Future<void> _pump(WidgetTester tester, Widget home, _Api api, {GmUser user = const GmUser(uid: 'u1', name: 'Ada Obi'), MemoryContactPhoneStore? phones, _Agents? agents}) async {
  tester.view.physicalSize = const Size(1080, 6400);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  final router = GoRouter(routes: [
    GoRoute(path: '/', builder: (_, _) => home),
    GoRoute(path: '/group/:id', builder: (_, s) => Scaffold(body: Text('GROUP ${s.pathParameters['id']}'))),
    GoRoute(path: '/support', builder: (_, _) => const Scaffold(body: Text('SUPPORT'))),
    GoRoute(path: '/orders/:id', builder: (_, s) => Scaffold(body: Text('ORDER ${s.uri}'))),
  ]);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(user)),
      apiProvider.overrideWithValue(api),
      if (agents != null) agentsApiProvider.overrideWithValue(agents),
      contactPhoneStoreProvider.overrideWithValue(phones ?? MemoryContactPhoneStore()),
    ],
    child: MaterialApp.router(theme: buildGudMealTheme(Brightness.light), routerConfig: router),
  ));
  // Yummy's face blinks for as long as it is on screen, so that screen never settles.
  await (agents == null ? tester.pumpAndSettle() : tester.pump(const Duration(milliseconds: 300)));
}

/// Opens the address search from [button], picks the first match for [query] and confirms it.
Future<void> _find(WidgetTester tester, Finder button, String query, String title) async {
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  await tester.tap(button);
  await tester.pumpAndSettle();
  await tester.enterText(find.widgetWithText(TextField, 'Search street, estate or landmark'), query);
  await tester.pump(const Duration(milliseconds: 400));
  await tester.pumpAndSettle();
  await tester.tap(find.text(title));
  await tester.pumpAndSettle();
  await tester.tap(find.text('Use this address'));
  await tester.pumpAndSettle();
}

void main() {
  group('packages', () {
    Future<void> type(WidgetTester tester, String label, String text, {int index = 0}) =>
        tester.enterText(find.widgetWithText(TextField, label).at(index), text);

    Future<void> people(WidgetTester tester) async {
      await type(tester, 'Sender phone', '+2348011111111');
      await type(tester, 'Recipient name', 'Ngozi');
      await type(tester, 'Recipient phone', '+2348055555555');
    }

    testWidgets('go between the exact places that were found, not the middle of two neighbourhoods', (tester) async {
      final api = _Api();
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
      await people(tester);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      final (pickup, dropoff) = api.priced.single;
      expect(pickup.location, _admiralty);
      expect(pickup.line1, '5 Admiralty Way, Lekki Phase 1');
      expect(pickup.area, 'Lekki Phase 1');
      expect(dropoff.location, _herbert);
      expect(dropoff.area, 'Yaba');
      expect(find.text('Exact place set · change'), findsNWidgets(2));
    });

    testWidgets('choosing another area afterwards leaves the exact place behind', (tester) async {
      final api = _Api();
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
      await tester.tap(find.byType(DropdownButtonFormField<Area>).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Surulere, Lagos').last);
      await tester.pumpAndSettle();
      await people(tester);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      final dropoff = api.priced.single.$2;
      expect(dropoff.area, 'Surulere');
      expect(dropoff.location, lagosAreas.firstWhere((a) => a.name == 'Surulere').location);
    });

    testWidgets('instructions typed after the price are not lost: the price is asked for again with them', (tester) async {
      final api = _Api();
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
      await people(tester);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      expect(find.text('Book & pay ₦2,257.50'), findsOneWidget);
      await type(tester, 'Instructions for the rider (optional)', 'Leave it with the gateman', index: 1);
      await tester.pumpAndSettle();
      expect(find.text('See price'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      expect(api.priced.last.$2.instructions, 'Leave it with the gateman');
    });
  });

  testWidgets('a package: a number that nobody can call is refused at its field, and is sent as the rider dials it', (tester) async {
    final api = _Api();
    await _pump(tester, const ParcelScreen(), api);
    await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
    await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
    final button = find.byKey(const ValueKey('parcel-primary'));
    Finder saidAt(String field) => find.descendant(of: find.widgetWithText(TextField, field), matching: find.text(invalidPhoneMessage));
    Future<void> type(String field, String text) => tester.enterText(find.widgetWithText(TextField, field), text);
    Future<void> price() async {
      await tester.tap(button);
      await tester.pumpAndSettle();
    }

    await price();
    expect(find.text('Check the sender’s phone number'), findsOneWidget);
    expect(saidAt('Sender phone'), findsOneWidget, reason: 'none is typed yet');
    expect(saidAt('Recipient phone'), findsNothing, reason: 'one after the other');

    await type('Sender phone', '0803 123 4567');
    await tester.pump();
    expect(saidAt('Sender phone'), findsNothing, reason: 'they are at it');
    await type('Recipient name', 'Ngozi');
    await type('Recipient phone', '12345678'); // long enough, and no phone rings
    await price();
    expect(find.text('Check the recipient’s phone number'), findsOneWidget);
    expect(saidAt('Recipient phone'), findsOneWidget);
    expect(api.priced, isEmpty);

    await type('Recipient phone', '0805 555 5555');
    await price();
    final (pickup, dropoff) = api.priced.single;
    expect((pickup.phone, dropoff.phone), ('+2348031234567', '+2348055555555'));
    expect(find.text(invalidPhoneMessage), findsNothing);
  });

  group('the way to the door of a package', () {
    const mum = DeliveryAddress(
      id: 'a-mum',
      label: 'Mum',
      line1: '4 Herbert Macaulay Way',
      area: 'Yaba',
      location: _herbert,
      estate: 'Test Estate',
      building: 'Block C, flat 4',
      gate: 'Second gate',
      instructions: 'Ring twice',
      contactPhone: '+2348055550000',
    );
    Finder field(String label) => find.widgetWithText(TextField, label).last; // of the drop-off
    const street = 'Street address and landmark', notes = 'Instructions for the rider (optional)';
    String said(WidgetTester tester, String label) => tester.widget<TextField>(field(label)).controller!.text;

    Future<void> choose(WidgetTester tester, String label) async {
      await tester.ensureVisible(find.byKey(const ValueKey('find-address-Recipient')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('find-address-Recipient')));
      await tester.pumpAndSettle();
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
    }

    testWidgets('comes with a saved address: the house and the estate with the street, the gate with the instructions', (tester) async {
      final api = _Api(saved: [_home, mum]);
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await tester.enterText(find.widgetWithText(TextField, 'Sender phone'), '+2348011111111');
      await choose(tester, 'Mum');
      await tester.enterText(field('Recipient name'), 'Ngozi');
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      final dropoff = api.priced.single.$2;
      expect(dropoff.line1, 'Block C, flat 4, 4 Herbert Macaulay Way, Test Estate');
      expect((dropoff.area, dropoff.phone), ('Yaba', '+2348055550000'));
      expect(dropoff.instructions, 'Gate: Second gate · Ring twice');
    });

    testWidgets('another address leaves nothing of the first one behind, and what was typed stays', (tester) async {
      await _pump(tester, const ParcelScreen(), _Api(saved: [_home, mum]));
      await choose(tester, 'Mum');
      await tester.enterText(field(notes), '${said(tester, notes)} · Handle with care');
      await choose(tester, 'Home');
      expect(said(tester, street), '5 Admiralty Way');
      expect(said(tester, notes), 'Handle with care');
      expect(said(tester, 'Recipient phone'), '08035550000');
      await choose(tester, 'Mum');
      expect(said(tester, notes), 'Gate: Second gate · Ring twice · Handle with care');
      expect(said(tester, 'Recipient phone'), '+2348055550000');
      await tester.enterText(field('Recipient phone'), '+2348099999999');
      await choose(tester, 'Home');
      expect(said(tester, 'Recipient phone'), '+2348099999999', reason: 'they typed it themselves');
    });

    testWidgets('is never longer than the server takes', (tester) async {
      final long = mum.copyWith(line1: 'Way ' * 50, instructions: 'Left, right ' * 25);
      await _pump(tester, const ParcelScreen(), _Api(saved: [long]));
      await choose(tester, 'Mum');
      expect(said(tester, street).length, 200);
      expect(said(tester, notes), hasLength(300));
      expect(said(tester, notes), startsWith('Gate: Second gate'));
      await choose(tester, 'Mum');
      expect(said(tester, notes), hasLength(300));
      expect('Gate'.allMatches(said(tester, notes)), hasLength(1));
    });
  });

  group('booking a package', () {
    Future<_Api> priced(WidgetTester tester) async {
      final api = _Api();
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
      await tester.enterText(find.widgetWithText(TextField, 'Sender phone'), '+2348011111111');
      await tester.enterText(find.widgetWithText(TextField, 'Recipient name'), 'Ngozi');
      await tester.enterText(find.widgetWithText(TextField, 'Recipient phone'), '+2348055555555');
      return api;
    }

    final button = find.byKey(const ValueKey('parcel-primary'));

    testWidgets('a blocked account reads the server’s words and can write to Support', (tester) async {
      final api = await priced(tester);
      await tester.tap(button);
      await tester.tap(button); // at once again
      await tester.pumpAndSettle();
      expect(api.priced, hasLength(1));
      expect(find.textContaining('delivered around 24 Dec, 2:30 PM · price held until 1:45 PM'), findsOneWidget);
      const blocked = 'You can’t place orders at the moment. Please write to our support team.';
      api.refusal = ApiException(403, 'account_blocked', blocked);
      await tester.tap(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(api.booked, ['pq1']);
      expect(find.text(blocked), findsOneWidget);
      await tester.tap(find.text('Write to Support'));
      await tester.pumpAndSettle();
      expect(find.text('SUPPORT'), findsOneWidget);
    });

    testWidgets('a price that comes after they have changed something is not shown: it was for something else', (tester) async {
      final api = await priced(tester);
      await tester.tap(button);
      await tester.pump(); // it is on its way
      await tester.enterText(find.widgetWithText(TextField, 'Recipient name'), 'Ngozi Okafor');
      await tester.pumpAndSettle();
      expect(find.text('See price'), findsOneWidget);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text('Book & pay ₦2,257.50'), findsOneWidget);
      expect(api.priced.map((p) => p.$2.name), ['Ngozi', 'Ngozi Okafor']);
    });

    testWidgets('booked, and paying can’t start now: its own page goes on with it, so nothing is booked twice', (tester) async {
      final api = await priced(tester);
      await tester.tap(button);
      await tester.pumpAndSettle();
      await tester.tap(button); // it is booked, and then the connection goes
      await tester.pumpAndSettle();
      expect(api.booked, ['pq1']);
      expect(find.text('ORDER /orders/o1'), findsOneWidget);
      expect(find.text('No connection'), findsOneWidget, reason: 'it says why');
    });

    testWidgets('fits a small phone with large letters, also with a long refusal', (tester) async {
      tester.platformDispatcher.textScaleFactorTestValue = 1.6;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      final api = await priced(tester);
      await tester.tap(button);
      await tester.pumpAndSettle();
      api.refusal = ApiException(403, 'account_blocked', 'You can’t place orders at the moment. ' * 12);
      await tester.tap(button);
      await tester.pumpAndSettle();
      tester.view
        ..physicalSize = const Size(360, 640)
        ..devicePixelRatio = 1;
      await tester.pumpAndSettle();
      final list = find.byType(Scrollable).first;
      for (var i = 0; i < 12; i++) {
        await tester.drag(list, const Offset(0, 250)); // all of the page comes past: an overflow fails the test by itself
        await tester.pumpAndSettle();
        expect(namesCutOff(tester), isEmpty);
      }
      expect(tester.getRect(find.byType(AppBar)).bottom, lessThan(tester.getRect(find.textContaining('You can’t place')).top));
      await tester.tap(find.text('Write to Support'));
      await tester.pumpAndSettle();
      expect(find.text('SUPPORT'), findsOneWidget);
    });

    testWidgets('no price: it says why, keeps what was typed, and asks again', (tester) async {
      final api = await priced(tester);
      api.refusal = ApiException(409, 'out_of_range', 'This is too far for a bike');
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text('This is too far for a bike'), findsOneWidget);
      expect(find.text('Write to Support'), findsNothing);
      await tester.enterText(find.widgetWithText(TextField, 'Recipient name'), 'N');
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text('Enter the recipient’s name'), findsOneWidget);
      expect(find.text('This is too far for a bike'), findsNothing);
      await tester.enterText(find.widgetWithText(TextField, 'Recipient name'), 'Ngozi');
      api.refusal = null;
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text('Enter the recipient’s name'), findsNothing);
      expect(find.text('Book & pay ₦2,257.50'), findsOneWidget);
      expect(api.priced.last.$2.name, 'Ngozi');
    });
  });

  group('starting a group order', () {
    Future<void> start(WidgetTester tester) async {
      await tester.tap(find.byKey(const ValueKey('start-group')));
      await tester.pumpAndSettle();
    }

    final opener = Scaffold(
      body: Builder(
        builder: (context) => FilledButton(
          onPressed: () => showModalBottomSheet<void>(context: context, isScrollControlled: true, builder: (_) => const StartGroupSheet(shop: RestaurantCard(id: 'r-jollof', name: 'Jollof Junction'))),
          child: const Text('open'),
        ),
      ),
    );

    Future<void> open(WidgetTester tester, _Api api, {GmUser user = const GmUser(uid: 'u1', name: 'Ada Obi'), MemoryContactPhoneStore? phones}) async {
      await _pump(tester, opener, api, user: user, phones: phones);
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
    }

    testWidgets('asks a guest for the number the rider calls, and sends it with the address', (tester) async {
      final api = _Api();
      final phones = MemoryContactPhoneStore();
      await open(tester, api, user: const GmUser(uid: 'g1', isAnonymous: true), phones: phones);
      await tester.enterText(find.byKey(const ValueKey('group-name')), 'Ngozi');
      await tester.enterText(find.widgetWithText(TextField, 'Street address'), '12 Admiralty Way');
      await start(tester);
      expect(find.text(missingPhoneMessage), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '12345');
      await start(tester);
      expect(find.text(invalidPhoneMessage), findsOneWidget);
      expect(api.groups, isEmpty);

      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '0803 123 4567');
      await start(tester);
      expect(api.groups.single?.contactPhone, '+2348031234567');
      expect(api.groups.single?.line1, '12 Admiralty Way');
      expect(phones.phone, '+2348031234567', reason: 'the next checkout is filled in');
      expect(find.text('GROUP g1'), findsOneWidget);
    });

    testWidgets('a pickup needs no number', (tester) async {
      final api = _Api();
      await open(tester, api);
      await tester.tap(find.text('Pickup'));
      await tester.pumpAndSettle();
      expect(find.widgetWithText(TextField, 'Phone number'), findsNothing);
      await start(tester);
      expect(api.groups, [null]);
    });

    testWidgets('starts with the first saved address and its number, as checkout does', (tester) async {
      final api = _Api(saved: const [_home]);
      await open(tester, api);
      expect(find.text('5 Admiralty Way'), findsOneWidget);
      await start(tester);
      final address = api.groups.single!;
      expect(address.location, _admiralty);
      expect(address.contactPhone, '+2348035550000');
    });

    testWidgets('the way to the door goes with it: as the address has it, or as it is typed here', (tester) async {
      final api = _Api(saved: [_home.copyWith(estate: 'Friends Colony Estate', building: 'Block C', gate: 'Second gate')]);
      await open(tester, api);
      expect(find.text('Friends Colony Estate · Block C · Second gate'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('group-door')));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Gate or entrance (optional)'), 'Main gate');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      await start(tester);
      final address = api.groups.single!;
      expect((address.line1, address.estate, address.building, address.gate), ('5 Admiralty Way', 'Friends Colony Estate', 'Block C', 'Main gate'));
    });

    testWidgets('another address brings its own way to the door', (tester) async {
      final api = _Api(saved: [_home.copyWith(estate: 'Friends Colony Estate', gate: 'Second gate')]);
      await open(tester, api);
      await _find(tester, find.byKey(const ValueKey('group-find-address')), 'Herbert', '4 Herbert Macaulay Way');
      expect(find.text('They help the rider find your door'), findsOneWidget);
      await start(tester);
      final address = api.groups.single!;
      expect((address.location, address.estate, address.gate), (_herbert, null, null));
    });

    testWidgets('goes to the exact place found by the address search', (tester) async {
      final api = _Api();
      await open(tester, api, phones: MemoryContactPhoneStore('08031234567'));
      await _find(tester, find.byKey(const ValueKey('group-find-address')), 'Herbert', '4 Herbert Macaulay Way');
      await start(tester);
      expect(api.groups.single?.location, _herbert);
      expect(api.groups.single?.area, 'Yaba');
      expect(api.groups.single?.contactPhone, '+2348031234567');
    });
  });

  group('Yummy', () {
    Future<void> say(WidgetTester tester, String text) async {
      await tester.enterText(find.byType(TextField), text);
      await tester.testTextInput.receiveAction(TextInputAction.send);
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
    }

    testWidgets('delivers to the saved address in the area they chose, before the first one', (tester) async {
      const work = DeliveryAddress(id: 'a-work', label: 'Work', line1: '4 Herbert Macaulay Way', area: 'Yaba', location: _herbert);
      final agents = _Agents();
      await _pump(tester, const AssistantScreen(), _Api(saved: const [_home, work]), agents: agents);
      ProviderScope.containerOf(tester.element(find.byType(AssistantScreen)), listen: false)
          .read(areaProvider.notifier)
          .select(lagosAreas.firstWhere((a) => a.name == 'Yaba'));
      await tester.pump(const Duration(milliseconds: 300));
      await say(tester, 'jollof for two');
      expect(agents.sent.single.$2?.line1, work.line1);
      expect(agents.sent.single.$2?.contactPhone, '+2348035550000', reason: 'the number of Home still reaches them');
    });

    testWidgets('delivers to the first saved address, with its number', (tester) async {
      final agents = _Agents();
      await _pump(tester, const AssistantScreen(), _Api(saved: const [_home]), agents: agents);
      await say(tester, 'jollof for two');
      expect(agents.sent.single.$2?.line1, '5 Admiralty Way');
      expect(agents.sent.single.$2?.location, _admiralty);
      expect(agents.sent.single.$2?.contactPhone, '+2348035550000');
    });

    testWidgets('with nothing saved, uses the delivery area and the number on this phone', (tester) async {
      final agents = _Agents();
      await _pump(tester, const AssistantScreen(), _Api(), agents: agents, phones: MemoryContactPhoneStore('08031234567'));
      await say(tester, 'jollof for two');
      expect(agents.sent.single.$2?.location, lagosAreas.first.location);
      expect(agents.sent.single.$2?.contactPhone, '+2348031234567');
    });

    testWidgets('an approval that did not get through can be given again', (tester) async {
      final agents = _DeafAgents();
      await _pump(tester, const AssistantScreen(), _Api(saved: const [_home]), agents: agents);
      await say(tester, 'order it');
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text("We couldn't reach Yummy Chops."), findsOneWidget);
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(agents.decisions, [('c1', true), ('c1', true)]);
      expect(find.text('Order placed.', findRichText: true), findsOneWidget);
      expect(find.text('Approve'), findsNothing);
    });
  });
}
