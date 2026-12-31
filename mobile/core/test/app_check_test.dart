import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// The proof that a request comes from our app (Firebase App Check): it goes along when there is one, and a phone that
/// cannot give one is never held up.
class _Server implements HttpClientAdapter {
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancel) async {
    requests.add(options);
    return ResponseBody.fromString(
      '[]',
      200,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

Future<Object?> _sent(AppCheck? check) async {
  final server = _Server();
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = server;
  await GudMealApi(baseUrl: 'http://api.test', token: () async => 't', dio: dio, appCheck: check).myOrders();
  return server.requests.single.headers['X-Firebase-AppCheck'];
}

void main() {
  test('the proof goes with every request', () async {
    expect(await _sent(AppCheck(() async => 'proof')), 'proof');
  });

  test('a build that proves nothing sends nothing', () async {
    expect(AppCheck.phone, isNull);
    expect(await _sent(null), isNull);
    await AppCheck.start(''); // every build except the ones for Google Play
    expect(AppCheck.phone, isNull);
  });

  test('without a proof the request goes out all the same', () async {
    expect(await _sent(AppCheck(() async => null)), isNull);
    expect(await _sent(AppCheck(() async => throw StateError('no Google services'))), isNull);
    final never = AppCheck(() => Completer<String?>().future, wait: const Duration(milliseconds: 20));
    expect(await _sent(never), isNull);
  });

  test('after a failure it asks again only when some time has passed', () async {
    var now = DateTime.utc(2026, 12, 25, 12);
    var asked = 0;
    var works = false;
    final check = AppCheck(() async => ++asked > 0 && works ? 'proof' : throw StateError('not now'), now: () => now);
    expect(await check.token(), isNull);
    works = true;
    now = now.add(const Duration(seconds: 30));
    expect(await check.token(), isNull);
    expect(asked, 1);
    now = now.add(const Duration(seconds: 31));
    expect(await check.token(), 'proof');
    expect(await check.token(), 'proof');
    expect(asked, 3);
  });
}
