import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';

import 'fake_server.dart';

/// A phone as its settings have it. The rider says [answer] when it asks whether the app may use the location.
class _Phone extends LocationSource {
  _Phone({this.on = true, this.allowed = true, this.precise = true, this.answer = true});
  bool on, allowed, precise, answer;
  int asked = 0;
  bool opensSettings = true;
  final opened = <LocationTrouble>[];
  final moves = StreamController<(GeoPoint, double)>.broadcast();

  @override
  Future<bool> hasPermission() async => allowed;

  @override
  Future<bool> ensurePermission() async {
    if (!on) return false;
    if (!allowed) {
      asked++;
      allowed = answer;
    }
    return allowed;
  }

  @override
  Future<LocationTrouble?> trouble() async {
    if (!on) return LocationTrouble.off;
    if (!allowed) return LocationTrouble.refused;
    return precise ? null : LocationTrouble.rough;
  }

  @override
  Future<bool> openSettings(LocationTrouble trouble) async {
    opened.add(trouble);
    return opensSettings;
  }

  @override
  Stream<(GeoPoint, double)> positions() => moves.stream;

  @override
  Future<(GeoPoint, double)?> current() async =>
      on && allowed ? (const GeoPoint(lat: 6.4478, lng: 3.4723), 12.0) : null;
}

FakeServer _server({bool online = true, List<Map<String, dynamic>> jobs = const []}) {
  final server = FakeServer(jobs);
  return server..profile = server.profile.copyWith(isOnline: online);
}

Earnings _earned(int kobo) => Earnings(
  balanceKobo: kobo,
  pendingPayoutsKobo: 0,
  availableKobo: kobo,
  deliveriesCompleted: 1,
  earnedLast7DaysKobo: kobo,
);

final _shared = find.textContaining('Location shared · updated ');
final _settings = buttonNamed('Open settings');
final _waiting = find.text('Waiting for orders near you…');
final _noOffers = find.text('No offers right now');
final _getsOffers = find.text('You get delivery offers near you');

void main() {
  group("when the phone's settings are in the way of the location", () {
    testWidgets('switched off: where to switch it on, and then they go online', (tester) async {
      final server = _server(online: false);
      final phone = _Phone(on: false);
      await openApp(tester, server, location: phone);
      expect(_settings, findsNothing); // it does not matter yet
      await press(tester, find.byType(Switch));
      const words = 'Location is off on this phone. Switch it on to go online.';
      expect(find.text(words), findsOneWidget);
      expect(find.textContaining('permission is required'), findsNothing); // that is not what is wrong
      expect(server.calls, isEmpty);
      await press(tester, _settings);
      expect(phone.opened, [LocationTrouble.off]);

      phone.on = true;
      await comeBack(tester);
      expect(find.text(words), findsNothing);
      expect(_settings, findsNothing);
      await press(tester, find.byType(Switch));
      expect(server.calls, ['online true']);
      expect(_shared, findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('refused to a rider who is online: asked once, and allowing it later is all it takes', (tester) async {
      final phone = _Phone(allowed: false, answer: false);
      await openApp(tester, _server(), location: phone);
      await press(tester, buttonNamed('Agree'));
      const words = 'This app may not use your location. Allow it under Permissions, or you get no offers.';
      expect(find.text(words), findsOneWidget);
      expect(find.text('Finding your location…'), findsNothing); // nobody is looking for it
      expect(_noOffers, findsOneWidget);
      expect(_waiting, findsNothing);
      expect(_getsOffers, findsNothing);
      for (var i = 0; i < 2; i++) {
        await comeBack(tester);
        await later(tester);
      }
      expect(find.text('Agree'), findsNothing);
      expect(phone.asked, 1);
      await press(tester, _settings);
      expect(phone.opened, [LocationTrouble.refused]);

      phone.allowed = true;
      await comeBack(tester);
      expect(find.text(words), findsNothing);
      expect(_shared, findsOneWidget);
      expect(_noOffers, findsNothing);
      expect(_waiting, findsOneWidget);
      expect(_getsOffers, findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('a phone that was not asked yet is asked, and not sent to its settings', (tester) async {
      final server = _server(online: false);
      final phone = _Phone(on: false, allowed: false);
      await openApp(tester, server, location: phone);
      await press(tester, find.byType(Switch));
      await press(tester, buttonNamed('Agree'));
      expect(find.text('Location is off on this phone. Switch it on to go online.'), findsOneWidget);
      phone.on = true;
      await comeBack(tester);
      expect(_settings, findsNothing);
      await press(tester, find.byType(Switch));
      await press(tester, buttonNamed('Agree'));
      expect(phone.asked, 1);
      expect(server.calls, ['online true']);
      await closeApp(tester);
    });

    testWidgets('a new phone of a rider who is online: explained once while it is off, and asked once it is on', (
      tester,
    ) async {
      final phone = _Phone(on: false, allowed: false);
      await openApp(tester, _server(), location: phone);
      await press(tester, buttonNamed('Agree'));
      expect(find.text('Location is off on this phone. Switch it on, or you get no offers.'), findsOneWidget);
      await comeBack(tester);
      expect(find.text('Agree'), findsNothing);
      phone.on = true;
      await comeBack(tester);
      await press(tester, buttonNamed('Agree'));
      expect(phone.asked, 1);
      expect(_shared, findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('switched off on the way: said, and once it is on the phone is found at once', (tester) async {
      final phone = _Phone();
      await openApp(tester, _server(), location: phone);
      expect(_shared, findsOneWidget);
      phone
        ..on = false
        ..moves.addError('location is off');
      await comeBack(tester);
      const words = 'Location is off on this phone. Switch it on, or you get no offers.';
      expect(find.text(words), findsOneWidget);
      expect(_noOffers, findsOneWidget);
      phone.on = true;
      await comeBack(tester);
      expect(find.text(words), findsNothing);
      expect(_shared, findsOneWidget);
      expect(_waiting, findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('with a delivery in hand it matters offline too', (tester) async {
      final phone = _Phone(on: false);
      await openApp(tester, _server(online: false, jobs: [jobJson('o1', 'AB12CD')]), location: phone);
      const words = "Location is off on this phone. Switch it on, or the customer can't see where you are.";
      expect(find.text(words), findsOneWidget);
      phone.on = true;
      await comeBack(tester);
      expect(find.text(words), findsNothing);
      expect(find.text('Location shared until your delivery ends'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('only roughly: shared all the same, with what that means', (tester) async {
      final phone = _Phone(precise: false)..opensSettings = false;
      await openApp(tester, _server(), location: phone);
      const words =
          'This app knows only roughly where you are, so offers can be far away. '
          'Allow the precise location under Permissions.';
      expect(find.text(words), findsOneWidget);
      expect(find.byIcon(Icons.my_location_rounded), findsOneWidget);
      expect(_waiting, findsOneWidget);
      await press(tester, _settings);
      expect(phone.opened, [LocationTrouble.rough]);
      expect(find.text("Please open your phone's settings yourself."), findsOneWidget); // it can't be opened from here
      phone.precise = true;
      await comeBack(tester);
      expect(find.text(words), findsNothing);
      expect(_shared, findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('whoever said "Not now" is left in peace, and can read what that means', (tester) async {
      final phone = _Phone(allowed: false);
      await openApp(tester, _server(), location: phone);
      await press(tester, buttonNamed('Not now'));
      await comeBack(tester);
      expect(find.text('Agree'), findsNothing);
      expect(_settings, findsNothing);
      expect(find.textContaining("You're not sharing your location, so you get no offers."), findsOneWidget);
      expect(_noOffers, findsOneWidget);
      expect(phone.asked, 0);
      await closeApp(tester);
    });

    for (final trouble in ['off', 'refused', 'rough']) {
      testWidgets('$trouble: fits a narrow phone with large letters, and everybody can use it', (tester) async {
        final phone = _Phone(
          on: trouble != 'off',
          precise: trouble != 'rough',
          allowed: trouble != 'refused',
          answer: false,
        );
        await openApp(tester, _server(), location: phone, screen: const Size(320, 640), letters: 1.6);
        if (trouble == 'refused') await press(tester, buttonNamed('Agree'));
        await tester.ensureVisible(_settings);
        await tester.pumpAndSettle();
        await usableByEverybody(tester, trouble);
        await closeApp(tester);
      });
    }
  });

  group('the figures', () {
    testWidgets('a rating that nobody gave is none', (tester) async {
      final server = _server()..profile = _server().profile.copyWith(rating: 5, ratingCount: 0);
      await openApp(tester, server);
      expect(find.textContaining('★'), findsNothing);
      expect(find.text('None yet'), findsOneWidget);
      server.profile = server.profile.copyWith(rating: 4.7, ratingCount: 3);
      await comeBack(tester);
      expect(find.text('motorcycle · ★ 4.7'), findsOneWidget);
      expect(find.text('4.70'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('what a delivery brought shows by itself, also when it is booked a little later', (tester) async {
      final server = _server(jobs: [jobJson('o1', 'AB12CD')..['status'] = 'in_transit']);
      await openApp(tester, server);
      await press(tester, tripCard);
      await giveCode(tester, '4118');
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(find.text(formatNaira(60990)), findsNothing);
      await later(tester);
      server
        ..money = _earned(60990)
        ..profile = server.profile.copyWith(completedDeliveries: 1);
      await later(tester);
      expect(find.text(formatNaira(60990)), findsNWidgets(2)); // earned, and ready to withdraw
      expect(find.text('1'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('are read again when the rider comes back to the app', (tester) async {
      final server = _server();
      await openApp(tester, server);
      server.money = _earned(850000);
      await comeBack(tester);
      expect(find.text(formatNaira(850000)), findsNWidgets(2));
      await closeApp(tester);
    });
  });

  testWidgets('Earnings asks again when it opens, when the rider comes back, and when they pull it down', (
    tester,
  ) async {
    final server = _server();
    await openApp(tester, server, screen: const Size(400, 900));
    server.money = _earned(100000);
    await press(tester, find.byTooltip('Earnings'));
    expect(find.text('Withdraw ${formatNaira(100000)}'), findsOneWidget);
    server.money = _earned(200000);
    await comeBack(tester);
    expect(find.text('Withdraw ${formatNaira(200000)}'), findsOneWidget);
    server.money = _earned(300000);
    await tester.fling(find.text('Available to withdraw'), const Offset(0, 500), 1500);
    await tester.pumpAndSettle();
    expect(find.text('Withdraw ${formatNaira(300000)}'), findsOneWidget);
    await closeApp(tester);
  });

  testWidgets('at the pickup point of a package, without a connection', (tester) async {
    final server = _server(jobs: [packageJson()]);
    await openApp(tester, server);
    await press(tester, find.text('Package from Ada · #PK12GE'));
    server.connection = false;
    await press(tester, buttonNamed("I'm at the pickup point"));
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('#PK12GE · At the pickup point'), findsOneWidget);
    await closeApp(tester);
  });
}
