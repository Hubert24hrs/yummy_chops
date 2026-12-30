import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart' show invalidPhoneMessage;
import 'package:gud_meal_customer/features/parcel/waybill_screen.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart';

/// A package to another city: at which hub it is dropped off and collected, and whom the rider calls.

const _lekki = WaybillHub(id: 'lagos-lekki', name: 'Hub Lekki', city: 'lagos', address: '14 Test Road, Lekki', hours: 'Mon to Sat, 8am to 6pm');
const _yaba = WaybillHub(id: 'lagos-yaba', name: 'Hub Yaba', city: 'lagos', address: '3 Test Street, Yaba');
const _utako = WaybillHub(id: 'abuja-utako', name: 'Terminal Utako', city: 'abuja', address: 'Test Park, Utako', hours: 'Every day, 7am to 7pm');
const _wuse = WaybillHub(id: 'abuja-wuse', name: 'Terminal Wuse', city: 'abuja', address: '5 Test Market Road, Wuse');

class _Api extends TestApi {
  /// The hubs that a package from Lagos can be brought to.
  List<WaybillHub> hubs = const [_lekki, _yaba];
  final asked = <({String start, String end, String? from, String? to, String sender, String recipient})>[];

  @override
  Future<bool?> waybillsBookable() async => true;
  @override
  Future<List<WaybillOrigin>> waybillOrigins() async => const [
    WaybillOrigin(id: 'lagos', name: 'Lagos', homePickup: true),
    WaybillOrigin(id: 'enugu', name: 'Enugu', homePickup: true),
  ];
  @override
  Future<WaybillDestinations> waybillDestinations(String origin) async => WaybillDestinations(
    dropoffHubs: origin == 'lagos' ? hubs : const [],
    destinations: const [
      WaybillDestination(city: 'abuja', name: 'Abuja', doorDelivery: true, fromKobo: 559000, collectionHubs: [_utako, _wuse]),
      WaybillDestination(city: 'enugu', name: 'Enugu', doorDelivery: true, fromKobo: 505300),
    ],
  );

  @override
  Future<WaybillQuote> waybillQuote({
    required String originCity,
    required String destinationCity,
    required String firstMile,
    required String lastMile,
    String? originHubId,
    String? destinationHubId,
    required WaybillParty sender,
    required WaybillParty recipient,
    required String size,
    required double weightKg,
    required String category,
    String description = '',
  }) async {
    asked.add((start: firstMile, end: lastMile, from: originHubId, to: destinationHubId, sender: sender.phone, recipient: recipient.phone));
    throw ApiException(409, 'no_route', 'No price today');
  }
}

Finder _field(String label) => find.widgetWithText(TextField, label);

Future<void> _press(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

/// The page, tall enough to see all of it, with who sends what to whom in Abuja.
Future<_Api> _open(
  WidgetTester tester, {
  _Api? server,
  ProviderContainer? app,
  Size size = const Size(420, 2600),
  double letters = 1,
}) async {
  final api = server ?? _Api();
  await pumpPage(tester, const WaybillScreen(), app ?? appWith(api), size: size, letters: letters);
  await _press(tester, find.byKey(const ValueKey('wb-to-lagos')));
  await _press(tester, find.textContaining('Abuja: from').last);
  await tester.enterText(_field('Sender name'), 'Ada Obi');
  await tester.enterText(_field('Sender phone'), '0803 123 4567');
  await tester.enterText(_field('Recipient name'), 'Musa Bello');
  await tester.enterText(_field('Recipient phone'), '+234 807 777 7777');
  return api;
}

final _price = find.byKey(const ValueKey('waybill-primary'));

/// The hub (by its id) that shows as chosen in the list that [name] is in.
String? _chosen(WidgetTester tester, String name) =>
    tester.widget<RadioGroup<String>>(find.ancestor(of: find.text(name), matching: find.byType(RadioGroup<String>)).first).groupValue;

void main() {
  group('the hub', () {
    testWidgets('is one of a list with its address and hours: what shows as chosen is what is sent', (tester) async {
      final api = await _open(tester);
      await _press(tester, find.text('I’ll drop it at a hub'));
      await _press(tester, find.text('Collect at a hub'));
      for (final words in [
        'Hub Lekki',
        '14 Test Road, Lekki\nMon to Sat, 8am to 6pm',
        '3 Test Street, Yaba',
        'Test Park, Utako\nEvery day, 7am to 7pm',
        '5 Test Market Road, Wuse',
      ]) {
        expect(find.text(words), findsOneWidget, reason: words);
      }
      expect(find.textContaining('Nearest'), findsNothing, reason: 'nobody knows which one is');
      expect((_chosen(tester, 'Hub Yaba'), _chosen(tester, 'Terminal Wuse')), ('lagos-lekki', 'abuja-utako'));
      await _press(tester, _price);
      expect((api.asked.single.from, api.asked.single.to), ('lagos-lekki', 'abuja-utako'), reason: 'the first one of each');

      await _press(tester, find.text('Hub Yaba'));
      await _press(tester, find.text('Terminal Wuse'));
      expect((_chosen(tester, 'Hub Yaba'), _chosen(tester, 'Terminal Wuse')), ('lagos-yaba', 'abuja-wuse'));
      await _press(tester, _price);
      expect((api.asked.last.from, api.asked.last.to), ('lagos-yaba', 'abuja-wuse'));
    });

    testWidgets('nearest to them comes first, and the one that a price is for stays chosen', (tester) async {
      final yaba = lagosAreas.firstWhere((a) => a.name == 'Yaba');
      final api = _Api()..hubs = [_yaba.copyWith(location: yaba.location), _lekki.copyWith(location: lagosAreas.first.location)];
      final app = appWith(api);
      await _open(tester, server: api, app: app);
      await _press(tester, find.text('I’ll drop it at a hub'));
      await _press(tester, find.text('Collect at a hub'));
      List<String> listed() => [
        for (final choice in tester.widgetList<RadioListTile<String>>(find.byType(RadioListTile<String>)))
          if (choice.value.startsWith('lagos-')) choice.value,
      ];
      expect(listed(), ['lagos-lekki', 'lagos-yaba'], reason: 'the app starts in Lekki');
      expect(_chosen(tester, 'Hub Yaba'), 'lagos-lekki');
      await _press(tester, _price);
      expect(api.asked.single.from, 'lagos-lekki');

      app.read(areaProvider.notifier).select(yaba); // they look at the shops of another area since
      await tester.pumpAndSettle();
      expect(listed(), ['lagos-yaba', 'lagos-lekki']);
      expect(_chosen(tester, 'Hub Yaba'), 'lagos-lekki');

      app.read(areaProvider.notifier).select(enuguAreas.first); // nobody goes from Enugu to the nearest hub in Lagos
      await tester.pumpAndSettle();
      expect(listed(), ['lagos-yaba', 'lagos-lekki'], reason: 'as the server lists them');
    });

    testWidgets('is not asked for, and not sent, when a rider picks it up', (tester) async {
      final api = await _open(tester);
      await _press(tester, find.text('Collect at a hub'));
      await _press(tester, find.text('I’ll drop it at a hub'));
      await _press(tester, find.text('Hub Yaba'));
      await _press(tester, find.text('A rider picks it up'));
      expect(find.text('Hub Yaba'), findsNothing);
      await _press(tester, find.byKey(const ValueKey('Sender-area-lagos')));
      await _press(tester, find.text('Yaba').last);
      await tester.enterText(_field('Street address and landmark'), '4 Test Street');
      await _press(tester, _price);
      expect((api.asked.single.start, api.asked.single.from), ('pickup', null));
      expect((api.asked.single.end, api.asked.single.to), ('collect', 'abuja-utako'));
    });

    testWidgets('that was chosen counts only in its own city, and a city without one sends none', (tester) async {
      final api = await _open(tester);
      await _press(tester, find.text('I’ll drop it at a hub'));
      await _press(tester, find.text('Collect at a hub'));
      await _press(tester, find.text('Terminal Wuse'));
      await _press(tester, find.byKey(const ValueKey('wb-to-lagos')));
      await _press(tester, find.textContaining('Enugu: from').last);
      expect(find.text('Terminal Wuse'), findsNothing);
      await _press(tester, _price);
      expect((api.asked.single.from, api.asked.single.to), ('lagos-lekki', null), reason: 'the server says what is wrong');
    });
  });

  testWidgets('a number that nobody can call is refused at its field, and is sent as the rider dials it', (tester) async {
    final api = await _open(tester);
    await _press(tester, find.text('I’ll drop it at a hub'));
    await _press(tester, find.text('Collect at a hub'));
    Finder saidAt(String field) => find.descendant(of: _field(field), matching: find.text(invalidPhoneMessage));

    await tester.enterText(_field('Recipient phone'), '+44 20 7946 0000');
    await _press(tester, _price);
    expect(find.text('Check the recipient’s phone number'), findsOneWidget);
    expect((saidAt('Sender phone').evaluate().length, saidAt('Recipient phone').evaluate().length), (0, 1));
    expect(api.asked, isEmpty);

    await tester.enterText(_field('Recipient phone'), '0807 777 7777');
    await tester.pump();
    expect(saidAt('Recipient phone'), findsNothing, reason: 'they are at it');
    await _press(tester, _price);
    expect((api.asked.single.sender, api.asked.single.recipient), ('+2348031234567', '+2348077777777'));
  });

  testWidgets('fits a small phone with large letters', (tester) async {
    await _open(tester, size: const Size(360, 4200), letters: 1.6);
    await _press(tester, find.text('I’ll drop it at a hub'));
    await _press(tester, find.text('Collect at a hub'));
    await tester.enterText(_field('Sender phone'), '123');
    await _press(tester, _price); // an overflow anywhere fails the test by itself
    expect(find.text(invalidPhoneMessage), findsOneWidget);
    expect(namesCutOff(tester), isEmpty);
  });
}
