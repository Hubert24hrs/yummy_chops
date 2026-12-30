import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/location/addresses_screen.dart';
import 'package:gud_meal_customer/features/profile/account_section.dart';
import 'package:gud_meal_customer/features/profile/profile_screen.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart' show down;

/// Profile: what happens when something is sold out, for the next orders, and addresses with the way to the door (the page
/// "Addresses" has its own tests: addresses_test.dart).

const _noConnection = "We couldn't reach Yummy Chops. Check your connection and try again.";

const _home = DeliveryAddress(
  id: 'a1',
  label: 'Home',
  line1: '5 Admiralty Way',
  area: 'Lekki Phase 1',
  location: GeoPoint(lat: 6.4478, lng: 3.4723),
  estate: 'Friends Colony Estate',
  building: 'Block C, flat 4',
  gate: 'Second gate',
);

class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 'tok');
  String choice = 'ask';
  bool offline = false;
  final sent = <Object>[];

  Future<T> _do<T>(T Function() answer) async {
    await Future<void>.delayed(const Duration(milliseconds: 50)); // a second press comes before it
    return offline ? throw ApiException(0, 'network_error', _noConnection) : answer();
  }

  @override
  Future<int> unreadNotices(String app) async => 0;
  @override
  Future<ProfileChoices> profileChoices() => _do(() => ProfileChoices(ifUnavailable: choice));
  @override
  Future<ProfileChoices> saveProfileChoices({String? name, String? ifUnavailable, Map<String, bool>? notices}) {
    sent.add(ifUnavailable ?? notices!);
    return _do(() {
      choice = ifUnavailable!;
      return ProfileChoices(ifUnavailable: choice);
    });
  }

  @override
  Future<List<DeliveryAddress>> addresses() async => const [_home];
}

Future<void> _open(
  WidgetTester tester,
  _Api api, {
  Widget page = const ProfileScreen(),
  Size phone = const Size(420, 2600),
  double letters = 1,
  Brightness brightness = Brightness.light,
}) async {
  tester.view
    ..physicalSize = phone
    ..devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = letters;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
        apiProvider.overrideWithValue(api),
      ],
      child: MaterialApp(theme: buildGudMealTheme(brightness), home: page),
    ),
  );
  await _wait(tester);
}

/// What was asked for is answered and drawn, and read again.
Future<void> _wait(WidgetTester tester) async {
  for (var i = 0; i < 3; i++) {
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pumpAndSettle();
  }
}

Future<void> _tap(WidgetTester tester, Finder what, {bool twice = false}) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  if (twice) await tester.tap(what, warnIfMissed: false);
  await _wait(tester);
}

final _tile = find.byKey(const ValueKey('sold-out-tile'));
Finder _onTile(String text) => find.descendant(of: _tile, matching: find.text(text));
String? _chosen(WidgetTester tester) => tester.widget<RadioGroup<String>>(find.byType(RadioGroup<String>)).groupValue;

void main() {
  group('if something is sold out', () {
    testWidgets('the account says what counts, and a choice is saved at once', (tester) async {
      final api = _Api();
      await _open(tester, api);
      expect(_onTile('Ask me'), findsOneWidget);
      await _tap(tester, _tile);
      expect(find.text('For your next orders. You can also change it when you pay.'), findsOneWidget);
      expect(_chosen(tester), 'ask');
      await _tap(tester, find.text('Take it off and refund me'), twice: true);
      expect(api.sent, ['remove']);
      expect(_chosen(tester), 'remove');
      expect(find.text('Saved'), findsOneWidget);
      expect(_onTile('Take it off and refund me'), findsOneWidget);
    });

    testWidgets('not saved: it says why, stays as it was, and can be chosen again', (tester) async {
      final api = _Api();
      await _open(tester, api);
      await _tap(tester, _tile);
      api.offline = true;
      await _tap(tester, find.text('Cancel the whole order'));
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Saved'), findsNothing);
      expect(_chosen(tester), 'ask');
      api.offline = false;
      await _tap(tester, find.text('Cancel the whole order'));
      expect(api.sent, ['cancel', 'cancel']);
      expect(_chosen(tester), 'cancel');
      expect(find.text(_noConnection), findsNothing);
    });

    testWidgets('closed before the answer: it is saved all the same', (tester) async {
      final api = _Api();
      await _open(tester, api);
      await _tap(tester, _tile);
      await tester.tap(find.text('Take it off and refund me'));
      await tester.pump();
      await tester.binding.handlePopRoute(); // the phone's Back button
      await _wait(tester);
      expect(find.byType(RadioGroup<String>), findsNothing);
      expect(_onTile('Take it off and refund me'), findsOneWidget);
    });

    testWidgets('it can’t be read: it says why, and tries again', (tester) async {
      final api = _Api()..offline = true;
      await _open(tester, api);
      expect(_onTile('Ask me'), findsNothing);
      await _tap(tester, _tile);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Ask me'), findsNothing, reason: 'nobody knows what counts');
      api.offline = false;
      await _tap(tester, find.text('Try again'));
      expect(_chosen(tester), 'ask');
    });
  });

  testWidgets('the Home address and the page of all addresses show it as a whole', (tester) async {
    const whole = 'Block C, flat 4, 5 Admiralty Way, Friends Colony Estate, Lekki Phase 1';
    await _open(tester, _Api());
    expect(find.descendant(of: find.byType(HomeAddressTile), matching: find.text(whole)), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await _open(tester, _Api(), page: const AddressesScreen());
    expect(find.text(whole), findsOneWidget);
    expect(find.text('Gate: Second gate'), findsOneWidget);
  });

  group('on a small phone', () {
    // An overflow fails the test by itself.
    testWidgets('they fit with large letters, also with the keyboard', (tester) async {
      for (final letters in [1.6, 2.0]) {
        await _open(
          tester,
          _Api(),
          page: const Scaffold(body: SoldOutTile()),
          phone: const Size(360, 640),
          letters: letters,
        );
        await _tap(tester, _tile);
        await _tap(tester, find.text('Cancel the whole order'));
        expect(_chosen(tester), 'cancel');
        await tester.pumpWidget(const SizedBox());

        await _open(tester, _Api(), page: const AddressesScreen(), phone: const Size(360, 640), letters: letters);
        await _tap(tester, find.text('Change'));
        tester.view.viewInsets = const FakeViewPadding(bottom: 300);
        await tester.pumpAndSettle();
        final gate = find.widgetWithText(TextField, 'Gate or entrance (optional)');
        await tester.scrollUntilVisible(gate, 100, scrollable: down);
        await _tap(tester, gate);
        expect(tester.getBottomLeft(gate).dy, lessThanOrEqualTo(340), reason: 'above the keyboard');
        tester.view.viewInsets = FakeViewPadding.zero;
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets('they can be used with fingers and with a screen reader', (tester) async {
      final semantics = tester.ensureSemantics();
      for (final brightness in Brightness.values) {
        Future<void> check(String what) async {
          for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
            await expectLater(tester, meetsGuideline(rule), reason: '$what, $brightness');
          }
        }

        await _open(tester, _Api(), phone: const Size(360, 2600), brightness: brightness);
        await _tap(tester, _tile);
        await _tap(tester, find.text('Take it off and refund me'));
        await check('the choice');
        await tester.pumpWidget(const SizedBox());
        await _open(tester, _Api(), page: const AddressesScreen(), phone: const Size(360, 2600), brightness: brightness);
        await check('the addresses');
        await _tap(tester, find.text('Change'));
        await check('an address');
        await tester.pumpWidget(const SizedBox());
      }
      semantics.dispose();
    });
  });
}
