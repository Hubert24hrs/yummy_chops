import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// The code from a text message (contract 4.4: "Send the code again" with a countdown of 30 seconds), and adding a second
/// way to sign in.

Future<void> _open(WidgetTester tester, Widget child, {double textScale = 1}) async {
  tester.platformDispatcher.textScaleFactorTestValue = textScale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildGudMealTheme(Brightness.light),
      home: Scaffold(
        body: SingleChildScrollView(padding: const EdgeInsets.all(16), child: child),
      ),
    ),
  );
  await tester.pump();
}

Finder _button(String text) => find.ancestor(of: find.text(text), matching: find.bySubtype<ButtonStyleButton>());
bool _enabled(WidgetTester tester, String text) => tester.widget<ButtonStyleButton>(_button(text)).enabled;

/// Firebase takes its time.
class _Slow extends FakeAuthRepository {
  _Slow(super.user);
  final answer = Completer<void>();
  int asked = 0;

  @override
  Future<void> addEmail(String email, String password) async {
    asked++;
    await answer.future;
    await super.addEmail(email, password);
  }
}

void main() {
  test('a Nigerian mobile number, however it is written', () {
    for (final written in [
      '0803 123 4567',
      '8031234567',
      '+234 803 123 4567',
      '2348031234567',
      '+234 (0) 803 123 4567',
      '00234 803-123-4567',
    ]) {
      expect(nigerianMobile(written), '+2348031234567', reason: written);
    }
    for (final other in ['12345', '', '+234 1234 5678', '+2341803123456', '+1 803 123 4567', '+90 803 123 4567']) {
      expect(nigerianMobile(other), isNull, reason: other);
    }
  });

  group('the code', () {
    late List<String> sent;
    late List<(String, String)> typed;
    Object? error;
    Completer<void>? slow;
    late bool done;

    setUp(() {
      sent = [];
      typed = [];
      error = null;
      slow = null;
      done = false;
    });

    Widget form({String id = 'v'}) => PhoneCodeForm(
      send: (number) async {
        sent.add(number);
        await slow?.future;
        if (error != null) throw error!;
        return id.isEmpty ? '' : '$id${sent.length}';
      },
      confirm: (id, code) async {
        typed.add((id, code));
        if (error != null) throw error!;
      },
      problem: signInProblem,
      onDone: () => done = true,
    );

    testWidgets('goes to the number, can be sent again after 30 seconds, and the newest one counts', (tester) async {
      await _open(tester, form());
      await tester.enterText(find.byType(TextField), '0803 123 456');
      await tester.tap(find.text('Send code'));
      await tester.pump();
      expect(find.text('Enter a valid Nigerian mobile number'), findsOneWidget);
      expect(sent, isEmpty);

      await tester.enterText(find.byType(TextField), '0803 123 4567');
      slow = Completer();
      await tester.tap(find.text('Send code'));
      await tester.tap(find.text('Send code')); // before anything on the screen has changed
      await tester.pump();
      expect(_enabled(tester, 'Sending…'), isFalse, reason: 'one message for one press');
      slow!.complete();
      slow = null;
      await tester.pump();
      expect(sent, ['+2348031234567']);
      expect(find.text('We sent a code to 0803 123 4567.'), findsOneWidget);

      expect(_enabled(tester, 'Send the code again in 0:30'), isFalse);
      await tester.pump(const Duration(seconds: 1));
      expect(find.textContaining('Send the code again in 0:2'), findsOneWidget);
      for (var i = 0; i < 29; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      await tester.tap(find.text('Send the code again'));
      await tester.pump();
      expect(sent, ['+2348031234567', '+2348031234567']);
      expect(find.text('Send the code again in 0:30'), findsOneWidget);

      await tester.enterText(find.byType(TextField), '123456');
      await tester.tap(find.text('Verify & continue'));
      await tester.pump();
      expect(typed, [('v2', '123456')]);
      expect(done, isTrue);
    });

    testWidgets('a wrong one stays typed, and sending it again that fails keeps the first one', (tester) async {
      await _open(tester, form());
      await tester.enterText(find.byType(TextField), '0803 123 4567');
      await tester.tap(find.text('Send code'));
      await tester.pump();
      await tester.tap(find.text('Verify & continue'));
      await tester.pump();
      expect(find.text('Enter the code from the text message'), findsOneWidget);

      error = fb.FirebaseAuthException(code: 'invalid-verification-code');
      await tester.enterText(find.byType(TextField), '000000');
      await tester.tap(find.text('Verify & continue'));
      await tester.pump();
      expect(find.text("That code isn't right. Check the text message and try again."), findsOneWidget);
      expect(find.text('000000'), findsOneWidget);

      for (var i = 0; i < 30; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      error = fb.FirebaseAuthException(code: 'too-many-requests');
      await tester.tap(find.text('Send the code again'));
      await tester.pump();
      expect(find.text('Too many tries. Wait a few minutes, then try again.'), findsOneWidget);
      error = null;
      await tester.enterText(find.byType(TextField), '123456');
      await tester.tap(find.text('Verify & continue'));
      await tester.pump();
      expect(typed.last, ('v1', '123456'));
    });

    testWidgets('another number starts again with what was typed; a phone that reads the message needs no code', (
      tester,
    ) async {
      await _open(tester, form());
      await tester.enterText(find.byType(TextField), '0803 123 4567');
      await tester.tap(find.text('Send code'));
      await tester.pump();
      await tester.tap(find.text('Change the number'));
      await tester.pump();
      expect(find.text('0803 123 4567'), findsOneWidget);
      expect(done, isFalse);

      await _open(
        tester,
        KeyedSubtree(
          key: UniqueKey(),
          child: form(id: ''),
        ),
      );
      await tester.enterText(find.byType(TextField), '0803 123 4567');
      await tester.tap(find.text('Send code'));
      await tester.pump();
      expect(done, isTrue);
    });
  });

  group('ways to sign in', () {
    const ada = GmUser(uid: 'ada', email: 'ada@example.com', ways: {SignInWay.email});

    testWidgets('a number is added with its code', (tester) async {
      final auth = FakeAuthRepository(ada);
      await _open(tester, WaysToSignIn(auth: auth));
      expect(find.text('ada@example.com'), findsOneWidget);
      await tester.tap(find.text('Add your phone number'));
      await tester.pump();
      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '08031234567');
      await tester.tap(find.text('Send code'));
      await tester.pump();
      await tester.enterText(find.widgetWithText(TextField, '6-digit code'), '123456');
      await tester.tap(find.text('Verify & continue'));
      await tester.pumpAndSettle();
      expect(auth.currentUser!.uid, 'ada');
      expect(auth.currentUser!.ways, {SignInWay.email, SignInWay.phone});
      expect(find.text('0803 123 4567'), findsOneWidget);
      expect(find.text('Added. You can sign in with it from now on.'), findsOneWidget);
      expect(find.text('Add your phone number'), findsNothing);
    });

    testWidgets("Google: closing its list says nothing, somebody else's account says so", (tester) async {
      final auth = FakeAuthRepository(ada)
        ..signInError = const GoogleSignInException(code: GoogleSignInExceptionCode.canceled);
      await _open(tester, WaysToSignIn(auth: auth));
      await tester.tap(find.text('Connect Google'));
      await tester.pumpAndSettle();
      expect(find.textContaining("couldn't"), findsNothing);
      auth
        ..signInError = null
        ..existingAccounts.add('google.user@example.com');
      await tester.tap(find.text('Connect Google'));
      await tester.pumpAndSettle();
      expect(
        find.text('This Google account already belongs to another Yummy Chops account. Choose another one.'),
        findsOneWidget,
      );
      auth.existingAccounts.clear();
      await tester.tap(find.text('Connect Google'));
      await tester.pumpAndSettle();
      expect(find.text('Connected'), findsOneWidget);
    });

    testWidgets('on the test server it asks which Google address', (tester) async {
      final auth = FakeAuthRepository(ada)..googleAsksForTestEmail = true;
      await _open(tester, WaysToSignIn(auth: auth));
      await tester.tap(find.text('Connect Google'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Continue'));
      await tester.pump();
      expect(find.text('Enter a Google address, e.g. ada@gmail.com'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Google address'), 'Ada@gmail.com');
      final button = tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Continue')).onPressed!;
      button();
      button(); // pressed twice: the page under the question stays
      await tester.pumpAndSettle();
      expect(find.byType(WaysToSignIn), findsOneWidget);
      expect(auth.currentUser!.ways, contains(SignInWay.google));
    });

    testWidgets('"Confirm your address" until the link was opened', (tester) async {
      final auth = FakeAuthRepository(ada);
      await _open(tester, WaysToSignIn(auth: auth));
      expect(find.text('Confirm your address'), findsOneWidget);
      auth.signInError = fb.FirebaseAuthException(code: 'too-many-requests');
      await tester.tap(find.text('Send the e-mail again'));
      await tester.pump();
      expect(find.text('Too many tries. Wait a few minutes, then try again.'), findsOneWidget);
      auth.signInError = null;
      await tester.tap(find.text('Send the e-mail again'));
      await tester.pump();
      expect(auth.confirmationsSent, 1);
      expect(find.text('Sent to ada@example.com. Open the link in it, then come back here.'), findsOneWidget);

      auth.linkOpened = true;
      for (final state in [
        AppLifecycleState.inactive,
        AppLifecycleState.hidden,
        AppLifecycleState.paused,
        AppLifecycleState.hidden,
        AppLifecycleState.inactive,
        AppLifecycleState.resumed,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await tester.pumpAndSettle();
      expect(find.text('Confirm your address'), findsNothing);
    });

    testWidgets('an account made with Google gets an email and a password', (tester) async {
      final auth = _Slow(
        const GmUser(uid: 'ada', email: 'ada@gmail.com', ways: {SignInWay.google}, emailConfirmed: true),
      );
      await _open(tester, WaysToSignIn(auth: auth));
      expect(find.text('Confirm your address'), findsNothing);
      await tester.tap(find.text('Add an email address'));
      await tester.pump();
      await tester.tap(find.text('Add it'));
      await tester.pump();
      expect(find.text('Enter a valid email address.'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Email'), 'ada@example.com');
      await tester.enterText(find.widgetWithText(TextField, 'Password'), 'secret-123');
      await tester.tap(find.text('Add it'));
      await tester.tap(find.text('Add it')); // before anything on the screen has changed
      await tester.pump();
      expect(_enabled(tester, 'Adding…'), isFalse);
      auth.answer.complete();
      await tester.pumpAndSettle();
      expect(auth.asked, 1);
      expect(auth.currentUser!.ways, {SignInWay.google, SignInWay.email});
      expect(auth.confirmationsSent, 1);
    });

    testWidgets('fits on a narrow phone with large text', (tester) async {
      tester.view
        ..physicalSize = const Size(360, 740)
        ..devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final auth = FakeAuthRepository(ada);
      await _open(tester, WaysToSignIn(auth: auth), textScale: 1.6);
      await tester.tap(find.text('Add your phone number'));
      await tester.pump();
      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '08031234567');
      await tester.ensureVisible(find.text('Send code'));
      await tester.tap(find.text('Send code'));
      await tester.pump();
      expect(find.text('Send the code again in 0:30'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });
}
