import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// A server that accepts only the tokens in [accepted] and refuses the rest with 401, as the API does.
class _Server implements HttpClientAdapter {
  _Server(this.accepted);
  final Set<String> accepted;
  final seen = <String?>[];

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async {
    final header = options.headers['Authorization'] as String?;
    final token = header?.substring('Bearer '.length);
    seen.add(token);
    final ok = token != null && accepted.contains(token);
    return ResponseBody.fromString(
      ok ? '[]' : jsonEncode({'error': {'code': 'unauthenticated', 'message': 'Session revoked; please sign in again'}}),
      ok ? 200 : 401,
      headers: {Headers.contentTypeHeader: [Headers.jsonContentType]},
    );
  }

  @override
  void close({bool force = false}) {}
}

GudMealApi _api(_Server server, TokenProvider token, TokenProvider? recheck) => GudMealApi(
      baseUrl: 'http://api.test',
      token: token,
      recheck: recheck,
      dio: Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = server,
    );

Matcher _refused() => throwsA(isA<ApiException>().having((e) => e.status, 'status', 401));

void main() {
  test('a refused request gets a new token from Firebase and is sent once more', () async {
    final server = _Server({'new'});
    var current = 'old';
    var rechecks = 0;
    final api = _api(server, () async => current, () async {
      rechecks++;
      return current = 'new';
    });
    expect(await api.offers(), isEmpty);
    expect(server.seen, ['old', 'new']);
    expect(rechecks, 1);
  });

  test('requests refused together share one check (a rider screen asks three things at once)', () async {
    final server = _Server({'new'});
    var current = 'old';
    var renewals = 0;
    final recheck = SessionRecheck(({required bool force}) async {
      renewals++;
      await Future<void>.delayed(const Duration(milliseconds: 20));
      return current = 'new';
    });
    final api = _api(server, () async => current, recheck.call);
    await Future.wait([api.offers(), api.offers(), api.offers()]);
    expect(renewals, 1);
    expect(server.seen.where((t) => t == 'new'), hasLength(3));
  });

  test('an ended session is not retried: the refusal reaches the screen', () async {
    final server = _Server({});
    final api = _api(server, () async => 'old', () async => null);
    await expectLater(api.offers(), _refused());
    expect(server.seen, ['old']);
  });

  test('Firebase out of reach: the refusal stands and nothing is retried', () async {
    final server = _Server({});
    final api = _api(server, () async => 'old', () async => throw Exception('no connection'));
    await expectLater(api.offers(), _refused());
    expect(server.seen, ['old']);
  });

  test('refused again with a new token: one retry, then no more until a new token comes', () async {
    final server = _Server({}); // e.g. the server cannot reach Google to check tokens
    var current = 'old';
    var now = DateTime(2026, 12, 23, 14);
    final forced = <bool>[];
    final recheck = SessionRecheck(({required bool force}) async {
      forced.add(force);
      if (force) current = 'new';
      return current;
    }, clock: () => now);
    final api = _api(server, () async => current, recheck.call);

    await expectLater(api.offers(), _refused());
    expect(server.seen, ['old', 'new'], reason: 'one retry with the renewed token');

    await expectLater(api.offers(), _refused());
    expect(server.seen, ['old', 'new', 'new'], reason: 'renewed a moment ago: the same token, so no retry');
    expect(forced, [true, false]);

    now = now.add(const Duration(minutes: 2));
    await expectLater(api.offers(), _refused());
    expect(forced, [true, false, true], reason: 'a minute later Firebase is asked again');
  });

  test('a token that cannot be had fails the request instead of leaving it waiting', () async {
    final server = _Server({'t'});
    final api = _api(server, () async => throw Exception('no connection'), null);
    await expectLater(
      api.offers().timeout(const Duration(seconds: 5)),
      throwsA(isA<ApiException>().having((e) => e.code, 'code', 'network_error')),
    );
    expect(server.seen, isEmpty);
  });

  test('without a recheck (older callers) a 401 is passed on as before', () async {
    final server = _Server({});
    final api = _api(server, () async => 't', null);
    await expectLater(api.offers(), _refused());
    expect(server.seen, ['t']);
  });

  group('FakeAuthRepository, as the apps see Firebase', () {
    test('a session over elsewhere signs out and says so; a sign-out of their own clears it', () async {
      final auth = FakeAuthRepository(const GmUser(uid: 'r1'));
      auth.sessionOver = true;
      expect(await auth.recheckSession(), isNull);
      expect(auth.currentUser, isNull);
      expect(auth.sessionEnded.value, isTrue);
      await auth.signInWithEmail('rider@yummychops.test', 'secret-123');
      await auth.signOut();
      expect(auth.sessionEnded.value, isFalse);
    });

    test('a guest whose session ended is not told (there is nothing to sign in to)', () async {
      final auth = FakeAuthRepository(const GmUser(uid: 'g1', isAnonymous: true))..sessionOver = true;
      expect(await auth.recheckSession(), isNull);
      expect(auth.sessionEnded.value, isFalse);
    });

    test('a session that stands gets a renewed token, which later requests carry', () async {
      final auth = FakeAuthRepository(const GmUser(uid: 'r1'));
      expect(await auth.recheckSession(), 'fake-token-r1-renewed');
      expect(await auth.idToken(), 'fake-token-r1-renewed');
      expect(auth.currentUser, isNotNull);
    });
  });
}
