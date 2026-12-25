import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// The rider's ID card (docs/adr/0039-riders-one-id-card.md): what the app sends and what it reads.
class _Adapter implements HttpClientAdapter {
  _Adapter(this.answer);
  final ResponseBody Function() answer;
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async {
    requests.add(options);
    return answer();
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody _json(Object body, [int status = 200]) => ResponseBody.fromString(jsonEncode(body), status, headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    });

GudMealApi _api(_Adapter adapter) =>
    GudMealApi(baseUrl: 'http://api.test', token: () async => 't', dio: Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = adapter);

void main() {
  test('each step sends one thing and answers with the KYC as it is after it', () async {
    final adapter = _Adapter(() => _json({'status': 'draft', 'id_type': 'passport'}));
    final api = _api(adapter);
    final answers = [
      await api.riderKyc(),
      await api.updateRiderKyc('passport'),
      await api.uploadIdCard('aGVsbG8='),
      await api.submitRiderKyc(),
    ];
    expect(answers.map((kyc) => kyc['id_type']).toSet(), {'passport'});
    expect(adapter.requests.map((r) => [r.method, r.path, r.data]), [
      ['GET', '/v1/rider/kyc', null],
      ['PUT', '/v1/rider/kyc', {'id_type': 'passport'}],
      ['POST', '/v1/rider/kyc/documents/id_card', {'data': 'aGVsbG8='}],
      ['POST', '/v1/rider/kyc/submit', null],
    ]);
  });

  test("a refused step says why in the server's words", () async {
    final api = _api(_Adapter(() => _json({
          'error': {'code': 'validation_failed', 'message': 'Still to do: the kind of ID; a photo of the ID'},
        }, 422)));
    await expectLater(
      api.submitRiderKyc(),
      throwsA(isA<ApiException>()
          .having((e) => e.status, 'status', 422)
          .having((e) => e.message, 'message', 'Still to do: the kind of ID; a photo of the ID')),
    );
  });

  test('the photo comes back exactly as the server keeps it', () async {
    final photo = Uint8List.fromList([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x7B]); // not text, not JSON
    final adapter = _Adapter(() => ResponseBody.fromBytes(photo, 200, headers: {
          Headers.contentTypeHeader: ['image/jpeg'],
        }));
    expect(await _api(adapter).idCardPhoto(), photo);
    expect(adapter.requests.single.method, 'GET');
    expect(adapter.requests.single.path, '/v1/rider/kyc/documents/id_card');
  });
}
