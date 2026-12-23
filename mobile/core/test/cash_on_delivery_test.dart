import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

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

Future<int?> limitFrom(Object body) async {
  final adapter = _Adapter(body);
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = adapter;
  final api = GudMealApi(baseUrl: 'http://api.test', token: () async => null, dio: dio);
  final max = await api.cashOnDeliveryMaxKobo();
  expect(adapter.paths, ['/v1/config/public']);
  return max;
}

void main() {
  test('the cash-on-delivery limit is read from what the server publishes', () async {
    expect(await limitFrom({'cash_on_delivery': {'max_kobo': 5000000, 'fee_bps': 150}}), 5000000);
  });

  test('no limit when the server does not publish one', () async {
    expect(await limitFrom({'support': {}}), isNull);
    expect(await limitFrom({'cash_on_delivery': {'max_kobo': 0}}), isNull);
  });
}
