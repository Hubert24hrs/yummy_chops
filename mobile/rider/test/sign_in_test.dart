import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart' show FirebaseAuthException;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/sign_in_screen.dart';

import 'fake_server.dart';

/// Nobody is signed in yet; only who has an account can come in with a number or Google.
FakeAuthRepository _auth() => FakeAuthRepository()..knownAccountsOnly = true;

final _number = find.widgetWithText(TextField, 'Phone number');
final _code = find.widgetWithText(TextField, '6-digit code');

Future<void> _askForCode(WidgetTester tester, String number) async {
  await press(tester, buttonNamed('Sign in with your phone number'));
  await tester.enterText(_number, number);
  await press(tester, buttonNamed('Send code'));
}

void main() {
  group('with a phone number', () {
    testWidgets('the code, again after half a minute, and in', (tester) async {
      final auth = _auth()
        ..existingAccounts.add('+2348031234567')
        ..sessionEnded.value = true;
      await openApp(tester, FakeServer(), auth: auth);
      expect(find.byType(RiderSignInScreen), findsOneWidget);
      await press(tester, buttonNamed('Sign in with your phone number'));
      await press(tester, buttonNamed('Send code'));
      expect(find.text('Enter a valid Nigerian mobile number'), findsOneWidget);
      await tester.enterText(_number, '0803 123 4567');
      await press(tester, buttonNamed('Send code'));
      expect(auth.codesSent, ['+2348031234567']);
      expect(find.text('We sent a code to 0803 123 4567.'), findsOneWidget);
      expect(isOn(tester, buttonNamed('Send the code again in 0:30')), isFalse);
      for (var second = 0; second < 30; second++) {
        await tester.pump(const Duration(seconds: 1));
      }
      await press(tester, buttonNamed('Send the code again'));
      expect(auth.codesSent, hasLength(2));

      await tester.enterText(_code, '123456');
      await press(tester, buttonNamed('Verify & continue'));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(auth.sessionEnded.value, isFalse); // told, and over
      await closeApp(tester);
    });

    testWidgets('what goes wrong is said in clear words, and the code stays typed', (tester) async {
      final auth = _auth()..existingAccounts.add('+2348031234567');
      await openApp(tester, FakeServer(), auth: auth);
      auth.signInError = FirebaseAuthException(code: 'network-request-failed');
      await _askForCode(tester, '08031234567');
      expect(find.text('No internet connection. Check it and try again.'), findsOneWidget);
      auth.signInError = null;
      await press(tester, buttonNamed('Send code'));
      await tester.enterText(_code, '123456');
      for (final (code, words) in [
        ('invalid-verification-code', "That code isn't right. Check the text message and try again."),
        ('session-expired', 'That code has expired. Ask for a new one.'),
        ('too-many-requests', 'Too many tries. Wait a few minutes, then try again.'),
      ]) {
        auth.signInError = FirebaseAuthException(code: code);
        await press(tester, buttonNamed('Verify & continue'));
        expect(find.text(words), findsOneWidget);
        expect(tester.widget<TextField>(_code).controller!.text, '123456');
      }
      await closeApp(tester);
    });

    testWidgets('a number that no account has: what to do, and no account is made', (tester) async {
      final auth = _auth();
      await openApp(tester, FakeServer(), auth: auth);
      await _askForCode(tester, '08031234567');
      await tester.enterText(_code, '123456');
      await press(tester, buttonNamed('Verify & continue'));
      expect(find.textContaining('No account has this phone number yet.'), findsOneWidget);
      expect(auth.currentUser, isNull);
      await closeApp(tester);
    });
  });

  group('with Google', () {
    testWidgets('a rider who has an account is in; the session that ended is told no more', (tester) async {
      final auth = _auth()
        ..existingAccounts.add('google.user@example.com')
        ..sessionEnded.value = true;
      await openApp(tester, FakeServer(), auth: auth);
      expect(find.byKey(const ValueKey('session-ended')), findsOneWidget);
      await press(tester, buttonNamed('Continue with Google'));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(auth.sessionEnded.value, isFalse);
      await closeApp(tester);
    });

    testWidgets("closing Google's list is no error; an address nobody has is explained", (tester) async {
      final auth = _auth()..signInError = FirebaseAuthException(code: 'canceled');
      await openApp(tester, FakeServer(), auth: auth);
      await press(tester, buttonNamed('Continue with Google'));
      expect(find.textContaining('failed'), findsNothing);
      expect(find.textContaining("didn't work"), findsNothing);
      expect(isOn(tester, buttonNamed('Continue with Google')), isTrue);
      auth.signInError = null;
      await press(tester, buttonNamed('Continue with Google'));
      expect(find.textContaining('No account has this Google address yet.'), findsOneWidget);
      auth.signInError = FirebaseAuthException(code: 'internal-error');
      await press(tester, buttonNamed('Continue with Google'));
      expect(find.textContaining("Signing in with Google didn't work."), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('on the test server it asks for the address, and may be left', (tester) async {
      final auth = _auth()
        ..googleAsksForTestEmail = true
        ..existingAccounts.add('chidi@gmail.com');
      await openApp(tester, FakeServer(), auth: auth);
      await press(tester, buttonNamed('Continue with Google'));
      await press(tester, buttonNamed('Cancel'));
      expect(find.byType(RiderSignInScreen), findsOneWidget);
      await press(tester, buttonNamed('Continue with Google'));
      await tester.enterText(find.widgetWithText(TextField, 'Google address'), 'chidi@gmail.com');
      await press(tester, buttonNamed('Continue'));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      await closeApp(tester);
    });
  });

  testWidgets('with a wrong password: the words, and one press is one try', (tester) async {
    final auth = _Slow();
    await openApp(tester, FakeServer(), auth: auth);
    await tester.enterText(find.widgetWithText(TextField, 'Email'), 'chidi@example.com');
    await tester.enterText(find.widgetWithText(TextField, 'Password'), 'long-enough');
    await tester.tap(buttonNamed('Sign in'));
    await tester.tap(buttonNamed('Sign in')); // before anything on the screen has changed
    await tester.pump();
    expect(isOn(tester, buttonNamed('Sign in')), isFalse);
    expect(isOn(tester, buttonNamed('Continue with Google')), isFalse);
    auth.answer.completeError(FirebaseAuthException(code: 'invalid-credential'));
    await tester.pumpAndSettle();
    expect(find.text("The email or the password isn't right. Check both and try again."), findsOneWidget);
    expect(auth.tries, 1);
    await closeApp(tester);
  });

  testWidgets('"Ways to sign in": a rider adds their number, so that a lost password locks nobody out', (tester) async {
    final auth = FakeAuthRepository(
      const GmUser(uid: 'demo-rider-1', email: 'chidi@example.com', ways: {SignInWay.email}),
    );
    await openApp(tester, FakeServer(), auth: auth);
    await press(tester, find.byTooltip('Your account'));
    await press(tester, find.text('Ways to sign in'));
    expect(find.byType(WaysToSignInScreen), findsOneWidget);
    expect(find.text('chidi@example.com'), findsOneWidget);
    expect(find.text('Confirm your address'), findsOneWidget);
    await press(tester, find.text('Add your phone number'));
    await tester.enterText(_number, '08031234567');
    await press(tester, buttonNamed('Send code'));
    await tester.enterText(_code, '123456');
    await press(tester, buttonNamed('Verify & continue'));
    expect(auth.currentUser!.ways, {SignInWay.email, SignInWay.phone});
    expect(find.text('0803 123 4567'), findsOneWidget);
    await press(tester, find.byType(BackButton));
    expect(find.byType(RiderHomeScreen), findsOneWidget);
    await closeApp(tester);
  });

  testWidgets('signing in fits a narrow phone with large letters', (tester) async {
    final auth = _auth();
    await openApp(tester, FakeServer(), auth: auth, screen: const Size(360, 3000), letters: 1.6);
    await _askForCode(tester, '08031234567');
    await usableByEverybody(tester, 'signing in');
    await closeApp(tester);

    final rider = FakeAuthRepository(
      const GmUser(uid: 'demo-rider-1', email: 'chidi@example.com', ways: {SignInWay.email}),
    );
    await openApp(tester, FakeServer(), auth: rider, screen: const Size(360, 3000), letters: 1.6);
    await goTo(tester, '/ways-to-sign-in');
    await usableByEverybody(tester, 'the ways to sign in');
    await closeApp(tester);
  });
}

/// Firebase takes its time.
class _Slow extends FakeAuthRepository {
  final answer = Completer<void>();
  int tries = 0;

  @override
  Future<void> signInWithEmail(String email, String password) {
    tries++;
    return answer.future;
  }
}
