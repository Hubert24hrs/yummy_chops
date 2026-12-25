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

Future<T> read<T>(Object body, Future<T> Function(GudMealApi api) ask) async {
  final adapter = _Adapter(body);
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = adapter;
  final answer = await ask(GudMealApi(baseUrl: 'http://api.test', token: () async => null, dio: dio));
  expect(adapter.paths, ['/v1/config/public']);
  return answer;
}

void main() {
  test('the cash-on-delivery limit and fee are read from what the server publishes', () async {
    final cash = await read({
      'cash_on_delivery': {'max_kobo': 5000000, 'fee_bps': 150, 'fee_text': '1.5% of the amount, at least ₦100'},
    }, (api) => api.cashCollection());
    expect(cash, (maxKobo: 5000000, feeText: '1.5% of the amount, at least ₦100'));
  });

  test('no limit and no fee when the server does not publish them', () async {
    expect(await read({'support': {}}, (api) => api.cashCollection()), (maxKobo: null, feeText: null));
    expect(await read({'cash_on_delivery': {'max_kobo': 0}}, (api) => api.cashCollection()), (maxKobo: null, feeText: null));
  });

  test('how the fees work comes from the settings, not from the app', () async {
    expect(await read({'fees_text': 'A 4% service fee applies.'}, (api) => api.feesText()), 'A 4% service fee applies.');
    expect(await read({'fees_text': ''}, (api) => api.feesText()), isNull);
    expect(await read({'support': {}}, (api) => api.feesText()), isNull);
  });
}
