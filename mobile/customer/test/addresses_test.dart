import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/cart/checkout_draft.dart';
import 'package:gud_meal_customer/features/location/address_picker.dart';
import 'package:gud_meal_customer/features/location/addresses_screen.dart';
import 'package:gud_meal_customer/phone_store.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:gud_meal_customer/ui/components.dart';

import 'pages.dart';

/// Profile → Addresses: the address book, and the one things go to now, which says what is "near".

const home = DeliveryAddress(
  id: 'a1',
  label: 'Home',
  line1: '5 Bisola Durosinmi-Etti Drive',
  area: 'Lekki Phase 1',
  location: GeoPoint(lat: 6.4479, lng: 3.4725),
  estate: 'Friends Colony Estate',
  building: 'Block C, flat 4',
  gate: 'Gate 2',
  instructions: 'Call at the gate',
  contactPhone: '+2348011111111',
);
const work = DeliveryAddress(
  id: 'a2',
  label: 'Work',
  line1: '10 Herbert Macaulay Way',
  area: 'Yaba',
  location: GeoPoint(lat: 6.5090, lng: 3.3710),
);
const abuja = DeliveryAddress(
  id: 'a3',
  line1: '1 Aminu Kano Crescent',
  city: 'Abuja',
  location: GeoPoint(lat: 9.07, lng: 7.40),
);
const osibo = GeoPoint(lat: 6.4500, lng: 3.4700);

/// A server with an area that is not built in.
class _Areas extends TestApi {
  int asked = 0;

  @override
  Future<List<PlaceArea>> areas({String? city}) {
    asked++;
    return answer(() => const [
      PlaceArea(name: 'Lekki Phase 1', city: 'lagos', lat: 6.4478, lng: 3.4723),
      PlaceArea(name: 'Ajah', city: 'lagos', lat: 6.4698, lng: 3.5852),
    ]);
  }
}

class _Book extends TestApi {
  _Book([List<DeliveryAddress> saved = const []]) {
    book = saved;
  }
  final calls = <String>[];

  @override
  Future<DeliveryAddress> saveAddress(DeliveryAddress a) {
    calls.add('add');
    return answer(() {
      final saved = a.copyWith(id: 'new-${book.length}');
      book = [...book, saved];
      return saved;
    });
  }

  @override
  Future<void> updateAddress(String id, DeliveryAddress a) {
    calls.add('change $id');
    return answer(() => book = [for (final old in book) old.id == id ? a.copyWith(id: id) : old]);
  }

  @override
  Future<void> deleteAddress(String id) {
    calls.add('remove $id');
    return answer(() => book = [...book.where((a) => a.id != id)]);
  }

  @override
  Future<List<PlaceSuggestion>> placeSuggestions(
    String query, {
    required String session,
    GeoPoint? near,
    String? city,
  }) async {
    calls.add('look near ${near?.lat} in $city');
    return const [
      PlaceSuggestion(
        placeId: 'p1',
        title: '8 Fola Osibo Road',
        subtitle: 'Lekki Phase 1',
        distanceM: 300,
        source: 'google',
      ),
    ];
  }

  @override
  Future<PlaceLookup> reverseGeocode(GeoPoint point) => answer(
    () => PlaceLookup(
      serviceable: true,
      city: 'lagos',
      place: PlaceResult(
        formattedAddress: 'Where the phone is',
        location: point,
        area: 'Yaba',
        precision: 'rooftop',
        source: 'google',
      ),
    ),
  );

  @override
  Future<PlaceLookup> placeDetails(String placeId, {String? session}) async => const PlaceLookup(
    serviceable: true,
    city: 'lagos',
    place: PlaceResult(
      formattedAddress: '8 Fola Osibo Road, Lekki Phase 1',
      location: osibo,
      area: 'Lekki Phase 1',
      precision: 'rooftop',
      source: 'google',
    ),
  );
}

/// A phone that takes a while to find out where it is.
class _Slow implements CustomerLocation {
  late Completer<GeoPoint> _asked;

  @override
  Future<GeoPoint> current() => (_asked = Completer()).future;
  void found(GeoPoint here) => _asked.complete(here);
}

const page = AddressesScreen();
const tall = Size(400, 1600);

Finder card(String text) => find.ancestor(of: find.text(text), matching: find.byType(Card)).first;
Finder on(String address, String button) => find.descendant(of: card(address), matching: find.text(button));
Finder field(String label) => find.widgetWithText(TextField, label);
String typed(WidgetTester tester, String label) => tester.widget<TextField>(field(label)).controller!.text;

/// Types a place into the picker's search and takes the first one found.
Future<void> findPlace(WidgetTester tester) async {
  await tester.enterText(field('Search street, estate or landmark'), 'Fola Osibo');
  await tester.pump(const Duration(milliseconds: 400));
  await settle(tester);
  await tester.tap(find.text('8 Fola Osibo Road'));
  await settle(tester);
}

void main() {
  group('the one that is used', () {
    testWidgets('"Deliver here" shows what is near it, puts it first for checkout, and lasts', (tester) async {
      final api = _Book([home, work]);
      final phone = PhoneStore();
      final app = appWith(api, phone: phone);
      await pumpPage(tester, page, app, size: tall);
      expect(find.text('Used now'), findsNothing, reason: 'nobody chose one yet');
      expect(find.text('You see the shops near Lekki Phase 1, Lagos.'), findsOneWidget);
      // At checkout they had typed another one, and went away from there.
      app.read(checkoutDraftProvider.notifier).keep((
        wanted: 'pickup',
        scheduledFor: null,
        allergies: 'Peanuts',
        ifSoldOut: null,
        phone: '08060000000',
        address: (picked: null, line1: '5 Test Close', needsStreet: false, door: null, instructions: null, byHand: true, choseIn: null),
      ));

      await tester.tap(on('Work', 'Deliver here'));
      await settle(tester);
      expect(on('Work', 'Used now'), findsOneWidget);
      final typed = app.read(checkoutDraftProvider)!;
      expect(typed.address, isNull, reason: 'the next order goes to Work');
      expect((typed.wanted, typed.allergies, typed.phone), ('pickup', 'Peanuts', '08060000000'));
      expect(on('Work', 'Deliver here'), findsNothing);
      expect(find.text('You see the shops near Yaba, Lagos.'), findsOneWidget);
      expect(app.read(placeProvider), (near: work.location, city: 'lagos'));
      expect(app.read(addressesProvider).value!.first.id, 'a2', reason: 'checkout starts with it');

      // The app starts again: the area comes from its own store, the address from the phone.
      final again = ProviderContainer(
        overrides: [
          authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'ada'))),
          apiProvider.overrideWithValue(api),
          phoneStoreProvider.overrideWithValue(phone),
          areaStoreProvider.overrideWithValue(MemoryAreaStore(app.read(areaProvider))),
        ],
      );
      addTearDown(again.dispose);
      expect(again.read(usedAddressProvider)?.id, 'a2');
      expect(again.read(placeProvider).near, work.location);

      // Another person on this phone.
      final other = ProviderContainer(
        overrides: [
          authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'obi'))),
          apiProvider.overrideWithValue(api),
          phoneStoreProvider.overrideWithValue(phone),
          areaStoreProvider.overrideWithValue(MemoryAreaStore(app.read(areaProvider))),
        ],
      );
      addTearDown(other.dispose);
      expect(other.read(usedAddressProvider), isNull);
      expect(phone.read('used_address'), isNull, reason: 'nobody keeps the place of the one before');
    });

    testWidgets('it was changed, or removed, on another phone: this one follows', (tester) async {
      final api = _Book([home, work]);
      final app = appWith(api);
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(on('Work', 'Deliver here'));
      await settle(tester);
      api.book = [home, work.copyWith(location: osibo, line1: '8 Fola Osibo Road')];
      await comeBack(tester);
      expect(on('Work', 'Used now'), findsOneWidget);
      expect(app.read(placeProvider).near, osibo);
      expect(find.text('You see the shops near Lekki Phase 1, Lagos.'), findsOneWidget);

      api.book = [home];
      await comeBack(tester);
      expect(find.text('Work'), findsNothing);
      expect(find.text('Used now'), findsNothing);
      expect(app.read(placeProvider).near, lekki, reason: 'the area stays');
    });

    testWidgets('another area chosen by its name: none of them is used', (tester) async {
      final app = appWith(_Book([home, work]));
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(on('Work', 'Deliver here'));
      await settle(tester);
      app.read(areaProvider.notifier).select(lagosAreas[2]); // Ikoyi
      await settle(tester);
      expect(find.text('Used now'), findsNothing);
      expect(app.read(placeProvider).near, lagosAreas[2].location);
    });

    testWidgets('too far from every area we deliver in: it says so, and nothing changes', (tester) async {
      final app = appWith(_Book([home, abuja]));
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(on('Home', 'Deliver here'));
      await settle(tester);
      await tester.tap(on('1 Aminu Kano Crescent', 'Deliver here'));
      await settle(tester);
      expect(on('1 Aminu Kano Crescent', 'This address is outside our delivery area for now.'), findsOneWidget);
      expect(on('Home', 'Used now'), findsOneWidget);
      expect(app.read(placeProvider).near, home.location);
    });
  });

  group('add', () {
    testWidgets('the first one: with its name, its door and the number, and it is used at once', (tester) async {
      final api = _Book();
      final app = appWith(api);
      await pumpPage(tester, page, app, size: tall);
      expect(find.text('No addresses yet'), findsOneWidget);
      await tester.tap(find.text('Add an address'));
      await settle(tester);
      expect(find.text('Saved addresses'), findsNothing);
      await findPlace(tester);
      expect(api.calls, ['look near null in null'], reason: 'nobody chose an area, and the phone does not say where it is');
      await tester.enterText(field('Name (optional)'), 'Mum');
      await tester.enterText(field('House, block, floor or flat (optional)'), 'Flat 9');
      await tester.enterText(field('Gate or entrance (optional)'), 'Blue gate');
      await tester.enterText(field('Phone number'), '0803 123 4567');
      final save = find.text('Save address');
      await tester.tap(save);
      await tester.tap(save); // twice
      await tester.pump();
      expect(find.text('Saving…'), findsOneWidget);
      await settle(tester);

      expect(api.calls.where((c) => c == 'add'), hasLength(1));
      final saved = api.book.single;
      expect(
        (saved.label, saved.line1, saved.building, saved.gate),
        ('Mum', '8 Fola Osibo Road, Lekki Phase 1', 'Flat 9', 'Blue gate'),
      );
      expect((saved.contactPhone, saved.location), ('+2348031234567', osibo));
      expect(on('Mum', 'Used now'), findsOneWidget);
      expect(app.read(placeProvider).near, osibo);
    });

    testWidgets("when it can't be saved, the server's words show and nothing typed is lost", (tester) async {
      final api = _Book([home]);
      final app = appWith(api);
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(find.text('Add an address'));
      await settle(tester);
      await findPlace(tester);
      await tester.enterText(field('Name (optional)'), 'Shop');
      api.fails = ApiException(409, 'conflict', 'You can save up to 20 addresses');
      await tester.tap(find.text('Save address'));
      await settle(tester);
      expect(find.text('You can save up to 20 addresses'), findsOneWidget);
      expect(typed(tester, 'Name (optional)'), 'Shop');

      api.fails = null;
      await tester.tap(find.text('Save address'));
      await settle(tester);
      expect(api.book.map((a) => a.label), ['Home', 'Shop']);
      expect(find.text('Used now'), findsNothing, reason: 'only the first one is used at once');
    });

    testWidgets('a number that is none is not sent', (tester) async {
      final api = _Book();
      await pumpPage(tester, page, appWith(api), size: tall);
      await tester.tap(find.text('Add an address'));
      await settle(tester);
      await findPlace(tester);
      await tester.enterText(field('Phone number'), '12345');
      await tester.tap(find.text('Save address'));
      await settle(tester);
      expect(find.textContaining('Enter a Nigerian phone number'), findsOneWidget);
      expect(api.book, isEmpty);
    });
  });

  testWidgets('the search looks near the area they chose or the address in use, else near the phone', (tester) async {
    Future<String> looked({void Function(ProviderContainer app)? before, GeoPoint? phone}) async {
      final api = _Book([home, work]);
      final app = appWith(api, more: [knownPositionProvider.overrideWith((ref) async => phone)]);
      before?.call(app);
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(find.text('Add an address'));
      await settle(tester);
      await findPlace(tester);
      return api.calls.single;
    }

    final yaba = lagosAreas.firstWhere((area) => area.name == 'Yaba');
    expect(await looked(before: (app) => app.read(areaProvider.notifier).select(yaba)), 'look near ${yaba.location.lat} in lagos');
    expect(
      await looked(before: (app) => app.read(usedAddressProvider.notifier).use(work), phone: osibo),
      'look near ${work.location.lat} in lagos',
      reason: 'they said where things go',
    );
    expect(await looked(phone: osibo), 'look near ${osibo.lat} in lagos');
  });

  testWidgets('a position that is found too late does not count: not after "back", nor when another place was chosen', (
    tester,
  ) async {
    final gps = _Slow();
    await pumpPage(
      tester,
      page,
      appWith(_Book([home]), more: [customerLocationProvider.overrideWithValue(gps)]),
      size: tall,
    );
    await tester.tap(on('Home', 'Change'));
    await settle(tester);
    Future<void> lookFromHere() async {
      await tester.tap(find.text('Is it another place now?'));
      await settle(tester);
      await tester.tap(find.text('Use my current location'));
      await tester.pump();
    }

    await lookFromHere();
    await tester.tap(find.byTooltip('Back to the address'));
    await settle(tester);
    gps.found(work.location);
    await settle(tester);
    expect(typed(tester, 'Street and house number'), home.line1);

    await lookFromHere();
    await tester.enterText(field('Search street, estate or landmark'), 'Fola Osibo');
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(find.text('8 Fola Osibo Road'));
    await settle(tester);
    await tester.enterText(field('Gate or entrance (optional)'), 'Blue gate');
    gps.found(work.location);
    await settle(tester);
    expect(typed(tester, 'Street and house number'), '8 Fola Osibo Road, Lekki Phase 1');
    expect(typed(tester, 'Gate or entrance (optional)'), 'Blue gate');
  });

  group('change', () {
    testWidgets('starts with what is there and sends all of it', (tester) async {
      final api = _Book([home, work]);
      final app = appWith(api);
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(on('Home', 'Change'));
      await settle(tester);
      expect(typed(tester, 'Name (optional)'), 'Home');
      expect(typed(tester, 'Street and house number'), home.line1);
      expect(typed(tester, 'Estate (optional)'), home.estate);
      expect(typed(tester, 'Phone number'), home.contactPhone);
      await tester.enterText(field('Gate or entrance (optional)'), 'Gate 5');
      await tester.enterText(field('Landmark or directions (optional)'), '');
      await tester.tap(find.text('Save address'));
      await settle(tester);
      expect(api.calls, ['change a1']);
      expect(api.book.first, home.copyWith(gate: 'Gate 5', instructions: null));
      expect(find.text('Gate: Gate 5'), findsOneWidget);
      expect(find.text('Used now'), findsNothing);
    });

    testWidgets('another place: the pin moves, and what is near with it', (tester) async {
      final api = _Book([home, work]);
      final app = appWith(api);
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(on('Home', 'Deliver here'));
      await settle(tester);
      await tester.tap(on('Home', 'Change'));
      await settle(tester);
      await tester.tap(find.text('Is it another place now?'));
      await settle(tester);
      await findPlace(tester);
      expect(typed(tester, 'Name (optional)'), 'Home', reason: 'it is called the same');
      expect(typed(tester, 'Gate or entrance (optional)'), '', reason: 'another place has another gate');
      await tester.tap(find.text('Save address'));
      await settle(tester);
      expect(api.book.first.location, osibo);
      expect(on('Home', 'Used now'), findsOneWidget);
      expect(app.read(placeProvider).near, osibo);
    });

    testWidgets('"back" goes one step and keeps what was typed', (tester) async {
      await pumpPage(tester, page, appWith(_Book([home])), size: tall);
      await tester.tap(on('Home', 'Change'));
      await settle(tester);
      await tester.enterText(field('Gate or entrance (optional)'), 'Gate 5');
      await tester.tap(find.text('Is it another place now?'));
      await settle(tester);
      await tester.binding.handlePopRoute(); // the phone's own "back"
      await settle(tester);
      expect(typed(tester, 'Gate or entrance (optional)'), 'Gate 5');

      await tester.tap(find.text('Is it another place now?'));
      await settle(tester);
      await findPlace(tester);
      await tester.tap(find.byTooltip('Back to search'));
      await settle(tester);
      await tester.tap(find.byTooltip('Back to the address'));
      await settle(tester);
      expect(typed(tester, 'Street and house number'), home.line1);
      expect(typed(tester, 'Gate or entrance (optional)'), home.gate);
      await tester.binding.handlePopRoute();
      await settle(tester);
      expect(find.byType(AddressPickerScreen), findsNothing);
    });
  });

  group('remove', () {
    testWidgets('asks first; the one in use is forgotten, the area stays', (tester) async {
      final api = _Book([home, work]);
      final app = appWith(api);
      await pumpPage(tester, page, app, size: tall);
      await tester.tap(on('Work', 'Deliver here'));
      await settle(tester);
      await tester.tap(on('Work', 'Remove'));
      await settle(tester);
      expect(find.text('Remove this address?'), findsOneWidget);
      await tester.tap(find.text('Keep it'));
      await settle(tester);
      expect(api.calls, isEmpty);

      await tester.tap(on('Work', 'Remove'));
      await settle(tester);
      await tester.tap(find.text('Yes, remove it'));
      await tester.pump(const Duration(milliseconds: 20));
      expect(find.text('Removing…'), findsOneWidget);
      await settle(tester);
      expect(api.calls, ['remove a2']);
      expect(find.text('Work'), findsNothing);
      expect(app.read(usedAddressProvider), isNull);
      expect(app.read(areaProvider).name, 'Yaba');
    });

    testWidgets("when it can't be removed it stays, with the server's words next to it", (tester) async {
      final api = _Book([home, work]);
      await pumpPage(tester, page, appWith(api), size: tall);
      await tester.tap(on('Work', 'Remove'));
      await settle(tester);
      api.fails = offline;
      await tester.tap(find.text('Yes, remove it'));
      await settle(tester);
      expect(on('Work', offline.message), findsOneWidget);
      expect(find.text('Home'), findsOneWidget);
    });
  });

  testWidgets('no connection: the words and "Try again"; later what was there stays', (tester) async {
    final api = _Book([home])..fails = offline;
    await pumpPage(tester, page, appWith(api));
    await tester.pump(const Duration(seconds: 1)); // it tries twice more by itself
    await tester.pump(const Duration(seconds: 1));
    await settle(tester);
    expect(find.text(offline.message), findsOneWidget);
    api.fails = null;
    await tester.tap(find.text('Try again'));
    await settle(tester);
    expect(find.text('Home'), findsOneWidget);
    api.fails = offline;
    await comeBack(tester);
    await tester.pump(const Duration(seconds: 3));
    expect(find.text('Home'), findsOneWidget);
  });

  testWidgets('the list of areas leads to the addresses, and says when nothing matches', (tester) async {
    final app = appWith(_Book([home]));
    await pumpPage(
      tester,
      const Scaffold(body: Center(child: AddressPill())),
      app,
      size: const Size(360, 740),
      letters: 1.6,
    );
    await tester.tap(find.text('Lekki Phase 1, Lagos'));
    await settle(tester);
    expect(tester.takeException(), isNull);
    await tester.enterText(field('Search your area'), 'yab');
    await settle(tester);
    expect(find.text('Use a saved address'), findsNothing);
    expect(find.text('Yaba'), findsOneWidget);
    await tester.enterText(field('Search your area'), 'xyz');
    await settle(tester);
    expect(find.text('No area matches “xyz”. Try one near it.'), findsOneWidget);
    await tester.enterText(field('Search your area'), '');
    await settle(tester);
    await findAndPress(tester, find.text('Use a saved address'));
    expect(find.text('PAGE /addresses'), findsOneWidget);
  });

  testWidgets('started without a connection: the app knows some areas, and asks again when the list is opened', (tester) async {
    final api = _Areas()..fails = offline;
    await pumpPage(tester, const Scaffold(body: Center(child: AddressPill())), appWith(api));
    Future<void> search(String name) async {
      await tester.tap(find.byType(AddressPill));
      await settle(tester);
      await tester.enterText(field('Search your area'), name);
      await settle(tester);
    }

    await search('ajah');
    expect(find.text('No area matches “ajah”. Try one near it.'), findsOneWidget);
    await tester.enterText(field('Search your area'), 'yaba');
    await settle(tester);
    expect(find.text('Yaba'), findsOneWidget);
    await tester.binding.handlePopRoute();
    await settle(tester);

    api.fails = null; // the connection is back
    await search('ajah');
    await tester.tap(find.text('Ajah'));
    await settle(tester);
    expect(find.text('Ajah, Lagos'), findsOneWidget);
    expect(api.asked, 2);

    api.fails = offline;
    await search('ajah');
    expect(find.text('Ajah'), findsOneWidget);
    expect(api.asked, 2, reason: 'known by now');
  });

  testWidgets('large letters on a small phone', (tester) async {
    final semantics = tester.ensureSemantics();
    final app = appWith(_Book([home, work, abuja]));
    await pumpPage(tester, page, app, size: const Size(360, 740), letters: 1.6);
    app.read(usedAddressProvider.notifier).use(home);
    await settle(tester);
    await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
    await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
    expect(find.bySemanticsLabel('Change Home'), findsOneWidget);
    await readToTheEnd(tester);
    await findAndPress(tester, find.bySemanticsLabel('Remove Home'), step: -200);
    expect(tester.takeException(), isNull);
    await tester.tap(find.text('Keep it'));
    await settle(tester);
    await findAndPress(tester, find.bySemanticsLabel('Change Home'), step: -200);
    expect(find.text('Save address'), findsOneWidget);
    await readToTheEnd(tester);
    expect(namesCutOff(tester), isEmpty);
    await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
    semantics.dispose();
  });
}
