import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/screens/help_screen.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/kyc_screen.dart';
import 'package:gud_meal_rider/screens/sign_up_screen.dart';

import 'fake_server.dart';
import 'rider_test.dart' show FakeLocation;

const _notActive = 'Your rider account is not active, so you cannot take deliveries. Please contact support.';
const _notChecked = 'You can go online once the team has checked your ID card';

RiderProfile _rider(String status) => RiderProfile(uid: 'demo-rider-1', name: 'Chidi Okafor', status: status);

FakeServer _server(String status, {String? kyc, String? note}) => FakeServer()
  ..profile = _rider(status)
  ..kyc = {'status': kyc ?? 'verified', 'review_note': note};

/// Notes whether the phone was asked for the location.
class _Location extends FakeLocation {
  _Location() : super(allowed: false);
  int asked = 0;

  @override
  Future<bool> hasPermission() {
    asked++;
    return super.hasPermission();
  }
}

/// Can be followed again after the app has stopped.
class _FoundAgain extends FakeLocation {
  @override
  Stream<(GeoPoint, double)> positions() => const Stream.empty();
}

/// "Get help" leads to a page where they can write to our team, and back.
Future<void> _findsHelp(WidgetTester tester) async {
  await press(tester, buttonNamed('Get help').first);
  expect(find.byType(HelpScreen), findsOneWidget);
  expect(buttonNamed('Write to our team'), findsOneWidget);
  await press(tester, find.byType(BackButton).last);
}

void main() {
  group('on the dashboard', () {
    testWidgets('a suspended rider reads why, and gets help', (tester) async {
      final server = _server('suspended')..refuses['online true'] = ApiException(403, 'permission_denied', _notActive);
      final location = _Location();
      await openApp(tester, server, location: location);
      expect(find.text(_notActive), findsOneWidget);
      location.asked = 0;
      await press(tester, find.byType(Switch));
      expect(server.calls, ['online true']); // the server has the last word
      expect(find.text(_notActive), findsOneWidget);
      expect(location.asked, 0); // it is not needed for that
      await _findsHelp(tester);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets("whatever the server says is shown in its words", (tester) async {
      final server = _server('suspended')
        ..refuses['online true'] = ApiException(403, 'permission_denied', 'Please call us about your bike papers.');
      await openApp(tester, server);
      await press(tester, find.byType(Switch));
      expect(find.text('Please call us about your bike papers.'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('a rider who waits to be checked reads that, and gets help', (tester) async {
      final server = _server('pending', kyc: 'submitted')
        ..refuses['online true'] = ApiException(403, 'permission_denied', _notChecked);
      await openApp(tester, server);
      expect(find.text('With the team for review'), findsOneWidget);
      await press(tester, find.byType(Switch));
      expect(find.text(_notChecked), findsOneWidget);
      expect(find.text('Go online to start'), findsNothing); // they can't
      await _findsHelp(tester);
      await closeApp(tester);
    });

    testWidgets('one who was turned down reads the reason of the team, on both pages with a way to help', (
      tester,
    ) async {
      final server = _server('suspended', kyc: 'rejected', note: 'The card is of somebody else.');
      await openApp(tester, server);
      expect(find.text('Not approved'), findsOneWidget);
      expect(find.text('The card is of somebody else.'), findsOneWidget);
      await _findsHelp(tester);
      await press(tester, find.byKey(const ValueKey('kyc-status')));
      expect(find.byType(KycScreen), findsOneWidget);
      expect(find.text('The card is of somebody else.'), findsOneWidget);
      await _findsHelp(tester);
      expect(find.byType(KycScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('a rider who may ride again since the page was read goes online', (tester) async {
      final server = _server('suspended');
      await openApp(tester, server);
      server.profile = _rider('active');
      await press(tester, find.byType(Switch));
      expect(server.calls, ['online true']);
      expect(find.text("You're online"), findsOneWidget);
      expect(find.text('Get help'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('one who rode before ID cards were checked goes online, and is only asked for theirs', (tester) async {
      final server = _server('active', kyc: 'draft');
      await openApp(tester, server);
      expect(find.text('Complete your KYC'), findsOneWidget);
      expect(find.text('Get help'), findsNothing);
      await press(tester, find.byType(Switch));
      expect(server.calls, ['online true']);
      expect(find.text("You're online"), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('going online is asked once, however often it is pressed; without a connection it says so', (
      tester,
    ) async {
      final server = FakeServer()
        ..profile = _rider('active')
        ..slow = Completer();
      await openApp(tester, server, location: _FoundAgain());
      await tester.tap(find.byType(Switch));
      await tester.tap(find.byType(Switch));
      await tester.pump();
      expect(tester.widget<Switch>(find.byType(Switch)).onChanged, isNull);
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(server.calls, ['online true']);
      expect(find.text("You're online"), findsOneWidget);

      server.connection = false;
      await press(tester, find.byType(Switch));
      expect(find.text(unreachable), findsWidgets);
      expect(tester.widget<Switch>(find.byType(Switch)).onChanged, isNotNull);
      await closeApp(tester);
    });

    testWidgets('suspended while an offer was open: the refusal, and then the dashboard says so', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')])
        ..open = [anOffer]
        ..refuses['accept a1'] = ApiException(403, 'permission_denied', _notActive);
      await openApp(tester, server);
      expect(find.text('Get help'), findsNothing);
      server.profile = _rider('suspended');
      await press(tester, buttonNamed('Accept'));
      expect(find.text(_notActive), findsNWidgets(2)); // the answer, and the card
      expect(buttonNamed('Get help'), findsOneWidget);
      await closeApp(tester);
    });
  });

  group('signing up again', () {
    /// As somebody who is signed in.
    Future<void> fillIn(WidgetTester tester) async {
      for (final (key, text) in [('name', 'Chidi Okafor'), ('phone', '+2348033333333'), ('address', '4 Ogui Road')]) {
        await tester.enterText(find.byKey(ValueKey(key)), text);
      }
      await press(tester, find.byKey(const ValueKey('sign-up')));
    }

    Future<void> signUpAgain(WidgetTester tester) async {
      await goTo(tester, '/sign-up');
      await fillIn(tester);
    }

    final auth = FakeAuthRepository(const GmUser(uid: 'demo-rider-1', email: 'chidi@example.com'));

    testWidgets('after a no: from the card on the dashboard to the form, and on to a new photo of the ID', (
      tester,
    ) async {
      final server = _server('suspended', kyc: 'rejected', note: 'The card is of somebody else.');
      await openApp(tester, server, auth: auth);
      await press(tester, find.byKey(const ValueKey('kyc-status')));
      await press(tester, buttonNamed('Sign up again'));
      expect(find.byType(RiderSignUpScreen), findsOneWidget);
      server // it starts afresh
        ..profile = _rider('pending')
        ..kyc = {
          'status': 'draft',
          'editable': true,
          'missing': ['a photo of the ID'],
        };
      await fillIn(tester);
      expect(server.calls, ['sign up']);
      expect(find.byType(RiderSignUpScreen), findsNothing);
      expect(find.byType(KycScreen), findsOneWidget);
      expect(find.text('Complete your KYC'), findsOneWidget);
      expect(buttonNamed('Take a photo'), findsOneWidget);
      expect(find.text('Sign up again'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('is only for one who was turned down', (tester) async {
      for (final status in ['draft', 'submitted', 'needs_changes', 'verified', 'rejected']) {
        final server = FakeServer()..kyc = {'status': status, 'suspended': status == 'rejected'};
        await openApp(tester, server, auth: auth);
        await goTo(tester, '/kyc');
        expect(find.byType(KycStatusCard), findsWidgets, reason: status);
        expect(find.text('Sign up again'), findsNothing, reason: status);
        await closeApp(tester);
      }
    });

    testWidgets('as a rider who rides already: the words, and a button to the jobs', (tester) async {
      const words = 'You are a rider already. Sign in to Yummy Chops Rider with this account';
      final server = FakeServer()..refuses['sign up'] = ApiException(409, 'conflict', words);
      await openApp(tester, server, auth: auth);
      await signUpAgain(tester);
      expect(find.text(words), findsOneWidget);
      expect(find.text('Get help'), findsNothing);
      await press(tester, buttonNamed('Go to your jobs'));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(find.byType(RiderSignUpScreen), findsNothing);
      await closeApp(tester);
    });

    testWidgets('while suspended: the words, and a way to help', (tester) async {
      const words = 'Your rider account is suspended. Please contact our support team';
      final server = _server('suspended')..refuses['sign up'] = ApiException(409, 'conflict', words);
      await openApp(tester, server, auth: auth);
      await signUpAgain(tester);
      expect(find.text(words), findsOneWidget);
      expect(find.text('Go to your jobs'), findsNothing);
      await press(tester, buttonNamed('Get help').last);
      expect(find.byType(HelpScreen), findsOneWidget);
      await press(tester, find.byType(BackButton).last);
      expect(find.byType(RiderSignUpScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('while the first one is looked at: on to the ID card', (tester) async {
      final server = _server('pending', kyc: 'draft')
        ..refuses['sign up'] = ApiException(409, 'conflict', 'You already have an application under review');
      await openApp(tester, server, auth: auth);
      await signUpAgain(tester);
      expect(find.byType(KycScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('when nobody can say how far they are: the words, help, and the form is still there', (tester) async {
      const words = 'You already have an application under review';
      final server = FakeServer()..refuses['sign up'] = ApiException(409, 'conflict', words);
      await openApp(tester, server, auth: auth);
      server.refuses['profile'] = ApiException(404, 'not_found', 'Rider profile not found');
      await signUpAgain(tester);
      expect(find.text(words), findsOneWidget);
      expect(buttonNamed('Get help'), findsOneWidget);
      expect(find.text('4 Ogui Road'), findsOneWidget);

      server.refuses['sign up'] = serverTrouble; // the next try says something else
      await press(tester, find.byKey(const ValueKey('sign-up')));
      expect(find.text(words), findsNothing);
      expect(find.text('Something went wrong.'), findsOneWidget);
      expect(find.text('Get help'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('the form fits a narrow phone with large letters, and so does what comes of it', (tester) async {
      const words = 'Your rider account is suspended. Please contact our support team';
      final server = _server('suspended')..refuses['sign up'] = ApiException(409, 'conflict', words);
      await openApp(tester, server, auth: auth, screen: const Size(360, 3000), letters: 1.6);
      await signUpAgain(tester);
      expect(find.text(words), findsOneWidget);
      await usableByEverybody(tester, 'signing up');
      await closeApp(tester);
    });

    testWidgets('somebody who signed in with a phone number can type their address', (tester) async {
      await openApp(
        tester,
        FakeServer()..refuses['profile'] = ApiException(403, 'permission_denied', 'Rider account required'),
        auth: FakeAuthRepository(const GmUser(uid: 'u1', phone: '+2348033333333', ways: {SignInWay.phone})),
      );
      await goTo(tester, '/sign-up');
      expect(tester.widget<TextField>(find.byKey(const ValueKey('email'))).enabled, isTrue);
      await closeApp(tester);

      await openApp(tester, FakeServer(), auth: auth);
      await goTo(tester, '/sign-up');
      expect(tester.widget<TextField>(find.byKey(const ValueKey('email'))).enabled, isFalse); // the one of the account
      await closeApp(tester);
    });
  });

  testWidgets('the ID page of a verified rider needs no way to help', (tester) async {
    await openApp(tester, FakeServer());
    await goTo(tester, '/kyc');
    expect(find.text('Get help'), findsNothing);
    await closeApp(tester);
  });

  testWidgets('all of it fits a narrow phone with large letters', (tester) async {
    final server = _server('suspended', kyc: 'rejected', note: 'The card is of somebody else.')
      ..refuses['online true'] = ApiException(403, 'permission_denied', 'Please call us about your bike papers.');
    await openApp(tester, server, screen: const Size(360, 3000), letters: 1.6);
    await press(tester, find.byType(Switch));
    await usableByEverybody(tester, 'the dashboard of a rider who was turned down');
    await press(tester, find.byKey(const ValueKey('kyc-status')));
    await usableByEverybody(tester, 'their ID page');
    await closeApp(tester);

    final suspended = _server('suspended')..kyc['suspended'] = true;
    await openApp(tester, suspended, screen: const Size(360, 3000), letters: 1.6);
    await goTo(tester, '/kyc');
    expect(find.text('Your rider account is suspended'), findsOneWidget);
    await usableByEverybody(tester, 'the ID page of a suspended rider');
    await closeApp(tester);
  });

  test('somebody without a rider profile is told from one whose profile can not be read', () {
    AsyncValue<RiderProfile> failed(int status) => AsyncError(ApiException(status, 'x', 'x'), StackTrace.empty);
    expect(isNoRider(failed(403)), isTrue);
    expect(isNoRider(failed(404)), isTrue);
    expect(isNoRider(failed(0)), isFalse);
    expect(isNoRider(AsyncData(_rider('active'))), isFalse);
  });
}
