import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// Answers every request with [body] (the server's public config) and remembers the paths asked for.
class _Adapter implements HttpClientAdapter {
  _Adapter(this.body);
  final Object body;
  final paths = <String>[];

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async {
    paths.add(options.path);
    return ResponseBody.fromString(jsonEncode(body), 200, headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    });
  }

  @override
  void close({bool force = false}) {}
}

Future<bool?> bookableFrom(Object body) async {
  final adapter = _Adapter(body);
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = adapter;
  final api = GudMealApi(baseUrl: 'http://api.test', token: () async => null, dio: dio);
  final open = await api.waybillsBookable();
  expect(adapter.paths, ['/v1/config/public']);
  return open;
}

void main() {
  test('pharmacies are open unless the server says they are closed', () async {
    Future<bool> openFrom(Object body) {
      final dio = Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = _Adapter(body);
      return GudMealApi(baseUrl: 'http://api.test', token: () async => null, dio: dio).pharmaciesOpen();
    }

    expect(await openFrom({'features': {'pharmacies': false}}), isFalse);
    expect(await openFrom({'features': {'pharmacies': true}}), isTrue);
    expect(await openFrom({'support': {}}), isTrue); // a server from before the switch
  });

  test('how the fees work comes from the settings, not from the app', () async {
    Future<String?> feesFrom(Object body) {
      final dio = Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = _Adapter(body);
      return GudMealApi(baseUrl: 'http://api.test', token: () async => null, dio: dio).feesText();
    }

    expect(await feesFrom({'fees_text': 'A 4% service fee applies.'}), 'A 4% service fee applies.');
    expect(await feesFrom({'fees_text': ''}), isNull);
    expect(await feesFrom({'support': {}}), isNull);
  });

  test('whether interstate waybills can be booked is read from what the server publishes', () async {
    expect(await bookableFrom({'waybills': {'bookable': false}}), isFalse);
    expect(await bookableFrom({'waybills': {'bookable': true}}), isTrue);
  });

  test('unknown when the server does not say (a server from before the flag booked every route it listed)', () async {
    expect(await bookableFrom({'support': {}}), isNull);
    expect(await bookableFrom({'waybills': {'bookable': 'yes'}}), isNull);
  });
}
