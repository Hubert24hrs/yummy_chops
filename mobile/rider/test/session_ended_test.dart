import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/app.dart';
import 'package:gud_meal_rider/providers.dart';

/// The API refusing every request (HTTP 401), as it did on 23 Dec 2026 after the rider's password was reset
/// elsewhere seconds after they signed in: 271 refusals in 7 minutes, and the app never sent them back to sign in.
class _RefusingServer implements HttpClientAdapter {
  final tokens = <String?>[];
  int retried = 0;

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async {
    tokens.add(options.headers['Authorization'] as String?);
    if (options.extra.containsKey('gm-sign-in-retried')) retried++;
    return ResponseBody.fromString(
      jsonEncode({'error': {'code': 'unauthenticated', 'message': 'Session revoked; please sign in again'}}),
      401,
      headers: {Headers.contentTypeHeader: [Headers.jsonContentType]},
    );
  }

  @override
  void close({bool force = false}) {}
}

class _NoLocation implements LocationSource {
  @override
  Future<bool> hasPermission() async => false;
  @override
  Future<bool> ensurePermission() async => false;

  @override
  Stream<(GeoPoint, double)> positions() => const Stream.empty();

  @override
  Future<(GeoPoint, double)?> current() async => null;
}

/// The rider app as main() builds it (everything starts afresh when the rider leaves), with the real API client.
Widget _app(FakeAuthRepository auth, _RefusingServer server) => PerUserScope(
      auth: auth,
      child: ProviderScope(
        overrides: [
          authRepositoryProvider.overrideWithValue(auth),
          locationSourceProvider.overrideWithValue(_NoLocation()),
          apiProvider.overrideWith((ref) {
            ref.watch(signedInUidProvider);
            return GudMealApi(
              baseUrl: 'http://api.test',
              token: auth.idToken,
              recheck: auth.recheckSession,
              dio: Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = server,
            );
          }),
        ],
        child: const RiderApp(),
      ),
    );

const _notice = "You've been signed out because this account's password or access changed. Sign in again to carry on.";

Future<void> _wait(WidgetTester tester, Duration total) async {
  for (var t = Duration.zero; t < total; t += const Duration(milliseconds: 250)) {
    await tester.pump(const Duration(milliseconds: 250));
  }
}

void main() {
  testWidgets('a session ended elsewhere: back to sign-in with the reason, and the asking stops', (tester) async {
    final auth = FakeAuthRepository(const GmUser(uid: 'demo-rider-1'))..sessionOver = true;
    final server = _RefusingServer();
    await tester.pumpWidget(_app(auth, server));
    await _wait(tester, const Duration(seconds: 3));

    expect(auth.currentUser, isNull);
    expect(find.text(_notice), findsOneWidget);
    expect(find.widgetWithText(FilledButton, 'Sign in'), findsOneWidget);
    expect(server.retried, 0, reason: 'an ended session is not tried again');

    final asked = server.tokens.length;
    await _wait(tester, const Duration(seconds: 30));
    expect(server.tokens.length, asked, reason: 'nothing more is asked once the rider is signed out');

    // Signing in again clears the notice.
    await tester.enterText(find.widgetWithText(TextField, 'Email'), 'rider@yummychops.test');
    await tester.enterText(find.widgetWithText(TextField, 'Password'), 'test-password');
    auth.sessionOver = false;
    await tester.ensureVisible(find.widgetWithText(FilledButton, 'Sign in'));
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
    await _wait(tester, const Duration(seconds: 1));
    expect(auth.sessionEnded.value, isFalse);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('Firebase out of reach while the server refuses: the rider stays signed in', (tester) async {
    final auth = FakeAuthRepository(const GmUser(uid: 'demo-rider-1'))..recheckError = Exception('no connection');
    final server = _RefusingServer();
    await tester.pumpWidget(_app(auth, server));
    await _wait(tester, const Duration(seconds: 12));

    expect(auth.currentUser, isNotNull);
    expect(find.text(_notice), findsNothing);
    expect(find.widgetWithText(FilledButton, 'Sign in'), findsNothing);
    expect(server.retried, 0);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('refused even with a renewed token: still signed in, and no request is sent over and over', (tester) async {
    final auth = FakeAuthRepository(const GmUser(uid: 'demo-rider-1')); // Firebase renews the token every time
    final server = _RefusingServer();
    await tester.pumpWidget(_app(auth, server));
    await _wait(tester, const Duration(seconds: 30));

    expect(auth.currentUser, isNotNull);
    expect(find.text(_notice), findsNothing);
    final withOldToken = server.tokens.where((t) => t == 'Bearer fake-token-demo-rider-1').length;
    expect(server.retried, lessThanOrEqualTo(withOldToken), reason: 'only requests refused with the old token are sent again, once');
    expect(server.tokens.last, 'Bearer fake-token-demo-rider-1-renewed');

    await tester.pumpWidget(const SizedBox());
  });
}
