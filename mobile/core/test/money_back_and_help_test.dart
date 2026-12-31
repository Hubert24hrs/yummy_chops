import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// Refunds (ADR-0041), requests to our team (ADR-0042), a rider's own figures (ADR-0043), notices and accounts (ADR-0044),
/// finding food (ADR-0045) and what is sold out after the order (ADR-0046): what the apps send, and how they read the
/// answers, which are shortened ones of the server.
class _Server implements HttpClientAdapter {
  _Server(this.body, {this.status = 200, this.file});
  final Object body;
  final int status;
  final List<int>? file;
  final requests = <RequestOptions>[];

  RequestOptions get last => requests.last;
  String get call => '${last.method} ${last.uri.path}${last.uri.hasQuery ? '?${last.uri.query}' : ''}';

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancel) async {
    requests.add(options);
    if (file != null) return ResponseBody.fromBytes(file!, status);
    return ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

GudMealApi _api(_Server server) => GudMealApi(
  baseUrl: 'http://api.test',
  token: () async => 't',
  dio: Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = server,
);

const _order = <String, dynamic>{
  'id': 'o1',
  'short_code': 'ABC123',
  'status': 'accepted',
  'restaurant_name': 'Jollof Junction',
};

const _change = <String, dynamic>{
  'id': 'till-3-0001',
  'item_id': 'drink-0',
  'name': 'Chapman',
  'options': <String>[],
  'quantity': 2,
  'allergies': ['egg'],
  'note': 'The Chapman mix is finished',
  'state': 'waiting',
  'asked_at': '2026-12-25T16:55:38Z',
  'answer_by': '2026-12-25T17:03:38Z',
  'answered_at': null,
  'refund_kobo': 0,
  'replacement': {
    'item_id': 'jj-moimoi',
    'name': 'Moi Moi',
    'quantity': 2,
    'line_total_kobo': 300000,
    'selection_labels': <String>[],
  },
  'text': '2 × Chapman is sold out at Jollof Junction. They offer 2 × Moi Moi instead.',
  'choices': [
    {'answer': 'accept', 'refund_kobo': 210750},
    {'answer': 'remove', 'refund_kobo': 526875},
    {'answer': 'cancel_order', 'refund_kobo': 1772000},
  ],
};

const _ticket = <String, dynamic>{
  'id': 't1',
  'reference': 'HELP-6XMF9A',
  'order_id': 'o1',
  'order_code': '6YXXN3',
  'restaurant_name': 'Jollof Junction',
  'category': 'missing_item',
  'category_label': 'Something is missing',
  'description': 'The drink was not in the bag.',
  'lines': [
    {'line': 0, 'name': 'Party Jollof Rice', 'quantity': 1},
  ],
  'photos': 1,
  'status': 'in_progress',
  'status_label': 'Our team is on it',
  'resolution': 'Sorry! We asked for your money back.',
  'messages': [
    {'at': '2026-12-25T17:45:54Z', 'from': 'team', 'text': 'Sorry! We asked for your money back.'},
  ],
  'rating': null,
  'created_at': '2026-12-25T17:45:53Z',
  'updated_at': '2026-12-25T17:45:54Z',
  'refund': {
    'id': 'f1',
    'amount_kobo': 550000,
    'status': 'reviewing',
    'text': 'We are checking this refund, and tell you as soon as it is decided.',
  },
  'answer_text': null,
  'can': {'reply': true, 'photo': true, 'escalate': true, 'reopen': false, 'rate': false},
};

void main() {
  group('something is sold out after the order', () {
    test('the question has what is offered, the allergy, and what every answer pays back', () {
      final order = Order.fromJson({
        ..._order,
        'if_unavailable': 'ask',
        'changes': [_change],
      });
      final change = order.changes.single;
      expect(change.isWaiting, isTrue);
      expect(change.replacement?.name, 'Moi Moi');
      expect(change.allergies, ['egg']);
      expect(change.answerBy, DateTime.utc(2026, 12, 25, 17, 3, 38));
      expect(
        {for (final c in change.choices) c.answer: c.refundKobo},
        {'accept': 210750, 'remove': 526875, 'cancel_order': 1772000},
      );
      expect(order.ifUnavailable, 'ask');
    });

    test('an order of a server from before has none, and nothing to choose', () {
      final order = Order.fromJson(_order);
      expect(order.changes, isEmpty);
      expect(order.ifUnavailable, isNull);
      expect(order.customerIsChoosing, isFalse);
      expect(order.photoAt, isNull);
    });

    test('the answer goes to that question, and one that comes too late says so', () async {
      final server = _Server(_order);
      await _api(server).answerChange('o1', 'till-3-0001', 'remove');
      expect(server.call, 'POST /v1/orders/o1/changes/till-3-0001');
      expect(server.last.data, {'answer': 'remove'});

      final late = _Server({
        'error': {'code': 'already_decided', 'message': 'This was decided already.'},
      }, status: 409);
      await expectLater(
        _api(late).answerChange('o1', 'till-3-0001', 'accept'),
        throwsA(isA<ApiException>().having((e) => e.isAlreadyDecided, 'decided', isTrue)),
      );
    });

    test('checkout sends the choice only when there is one, and the quote says what counts', () async {
      final quote = {
        'id': 'q1',
        'restaurant_name': 'Jollof Junction',
        'breakdown': {'subtotal_kobo': 1, 'total_kobo': 1},
        'fulfillment': 'delivery',
        'eta_minutes': 30,
        'estimated_delivery_at': '2026-12-25T17:00:00Z',
        'expires_at': '2026-12-25T17:00:00Z',
      };
      final server = _Server({...quote, 'if_unavailable': 'remove'});
      final api = _api(server);
      expect((await api.quote(restaurantId: 'r1', lines: const [], fulfillment: 'delivery')).ifUnavailable, 'remove');
      expect((server.last.data as Map).containsKey('if_unavailable'), isFalse);
      await api.quote(restaurantId: 'r1', lines: const [], fulfillment: 'delivery', ifUnavailable: 'cancel');
      expect((server.last.data as Map)['if_unavailable'], 'cancel');
      expect(Quote.fromJson(quote).ifUnavailable, 'ask');
    });
  });

  group('money back', () {
    test('a refund comes with its words, and says when the bank account is needed', () async {
      final server = _Server([
        {
          'id': 'f1',
          'amount_kobo': 1772000,
          'status': 'needs_details',
          'text': 'The bank could not tell which account you paid from. Add your bank account, and we send it there.',
          'destination': 'the bank account you paid from',
          'requested_at': '2026-12-25T17:45:46Z',
          'completed_at': null,
        },
      ]);
      final refund = (await _api(server).refunds('o1')).single;
      expect(server.call, 'GET /v1/orders/o1/refunds');
      expect(refund.needsDetails, isTrue);
      expect(refund.text, startsWith('The bank could not tell'));
      expect(refund.completedAt, isNull);
    });

    test('the bank account is looked up first and sent only once it is confirmed', () async {
      final server = _Server({'bank_name': 'Access Bank', 'account_name': 'ADA OBI', 'sent': false});
      final api = _api(server);
      final found = await api.refundBankDetails('o1', 'f1', bankCode: '044', accountNumber: '0123456789');
      expect((found.accountName, found.sent, found.refund), ('ADA OBI', false, null));
      expect(server.call, 'POST /v1/orders/o1/refunds/f1/bank-details');
      expect(server.last.data, {'bank_code': '044', 'account_number': '0123456789', 'confirm': false});
      await api.refundBankDetails('o1', 'f1', bankCode: '044', accountNumber: '0123456789', confirm: true);
      expect((server.last.data as Map)['confirm'], isTrue);
    });

    test('paying for what was sold in the meantime names it', () async {
      final server = _Server({
        'error': {
          'code': 'no_longer_available',
          'message': 'Chapman is sold out now.',
          'details': {
            'items': ['Chapman'],
          },
        },
      }, status: 409);
      await expectLater(
        _api(server).checkout('o1', 'key-1'),
        throwsA(
          isA<ApiException>().having((e) => e.isNoLongerAvailable, 'gone', isTrue).having(
            (e) => e.unavailableItems,
            'items',
            ['Chapman'],
          ),
        ),
      );
      expect(ApiException(409, 'no_longer_available', 'The shop is closed.').unavailableItems, isEmpty);
    });
  });

  test('cancelling says why, when the customer did', () async {
    final server = _Server(_order);
    final api = _api(server);
    await api.cancel('o1', reason: 'It takes too long');
    expect(server.call, 'POST /v1/orders/o1/cancel');
    expect(server.last.data, {'reason': 'It takes too long'});
    await api.cancel('o1');
    expect(server.last.data, {'reason': 'Cancelled in app'});
  });

  test('too many tries: plain words, and how long the server asks to wait', () async {
    final server = _Server({
      'error': {
        'code': 'rate_limited',
        'message': 'Too many requests; please slow down',
        'details': {'retry_after_seconds': 12.5},
      },
    }, status: 429);
    await expectLater(
      _api(server).replyToTicket('t1', 'Hello'),
      throwsA(
        isA<ApiException>()
            .having((e) => e.message, 'message', 'Too many tries. Please wait a moment.')
            .having((e) => e.code, 'code', 'rate_limited')
            .having((e) => e.details['retry_after_seconds'], 'seconds', 12.5)
            .having((e) => e.isFinalAnswer, 'final', isFalse),
      ),
    );
    // One that doesn't come from our own server (a proxy in front of it).
    await expectLater(
      _api(_Server('busy', status: 429)).myTickets(),
      throwsA(isA<ApiException>().having((e) => e.message, 'message', 'Too many tries. Please wait a moment.')),
    );
  });

  group('requests to our team', () {
    test('one request has everything its page shows', () {
      final t = MyTicket.fromJson(_ticket);
      expect(
        (t.reference, t.orderCode, t.categoryLabel, t.statusLabel),
        ('HELP-6XMF9A', '6YXXN3', 'Something is missing', 'Our team is on it'),
      );
      expect(t.lines.single.line, 0);
      expect(t.photos, 1);
      expect(t.messages.single.isFromTeam, isTrue);
      expect(t.refund?.amountKobo, 550000);
      expect((t.can.reply, t.can.escalate, t.can.reopen, t.can.rate), (true, true, false, false));
      expect(t.answerText, isNull);
      expect(t.paymentReference, isNull);
      expect(MyTicket.fromJson({..._ticket, 'payment_reference': 'YC-ABC123'}).paymentReference, 'YC-ABC123');
    });

    test('one of a server from before still reads, and has no buttons', () {
      final t = MyTicket.fromJson({
        'id': 't0',
        'category': 'other',
        'description': 'Hello',
        'status': 'in_progress',
        'resolution': 'We are on it.',
        'created_at': '2026-12-01T10:00:00Z',
      });
      expect(t.statusLabel, 'Being looked into');
      expect(t.can.reply, isFalse);
      expect(t.messages, isEmpty);
      expect(t.resolution, 'We are on it.');
    });

    test('is answered once our team has written or decided something', () {
      bool answered(String status, [List<String> from = const []]) => MyTicket.fromJson({
        ..._ticket,
        'status': status,
        'messages': [
          for (final who in from) {'from': who, 'text': 'Hello'},
        ],
      }).isAnswered;
      expect([answered('open'), answered('open', ['customer']), answered('escalated')], [false, false, false]);
      expect([answered('open', ['customer', 'team']), answered('escalated', ['team'])], [true, true]);
      expect([answered('in_progress'), answered('resolved'), answered('closed')], [true, true, true]);
    });

    test('a new one names the things, and a rider asks as a rider', () async {
      final server = _Server(_ticket);
      final api = _api(server);
      final made = await api.openSupportTicket(
        category: 'missing_item',
        description: 'The drink was not in the bag.',
        orderId: 'o1',
        lines: {1: 2},
      );
      expect(made.reference, 'HELP-6XMF9A');
      expect(server.last.data, {
        'category': 'missing_item',
        'description': 'The drink was not in the bag.',
        'order_id': 'o1',
        'lines': [
          {'line': 1, 'quantity': 2},
        ],
        'channel': 'app',
      });
      await api.openSupportTicket(category: 'payment', description: 'My payout is late.', role: 'rider');
      expect((server.last.data as Map)['role'], 'rider');
      expect((server.last.data as Map).containsKey('lines'), isFalse);
    });

    test('what is done with it goes to its own address', () async {
      final server = _Server(_ticket);
      final api = _api(server);
      await api.replyToTicket('t1', 'It was the big one.');
      await api.addTicketPhoto('t1', Uint8List.fromList([1, 2, 3]));
      await api.escalateTicket('t1', 'Nobody answered.');
      await api.reopenTicket('t1', 'It is still missing.');
      await api.rateTicket('t1', 5);
      expect(
        {for (final r in server.requests) r.uri.path.replaceFirst('/v1/support/tickets/t1/', ''): r.data},
        {
          'reply': {'text': 'It was the big one.'},
          'photos': {'data': 'AQID'},
          'escalate': {'reason': 'Nobody answered.'},
          'reopen': {'text': 'It is still missing.'},
          'rating': {'stars': 5},
        },
      );
    });

    test('a photo comes as bytes, with the token and not in the address', () async {
      final server = _Server(const {}, file: [255, 216, 255]);
      expect(await _api(server).ticketPhoto('t1', 0), [255, 216, 255]);
      expect(server.call, 'GET /v1/support/tickets/t1/photos/0');
      expect(server.last.headers['Authorization'], 'Bearer t');
    });

    test('every category has words, and only those about things ask which ones', () {
      expect({for (final c in ticketCategories) c.id}.length, ticketCategories.length);
      expect(ticketCategories.where((c) => c.aboutThings).every((c) => c.needsOrder), isTrue);
    });
  });

  group('choosing food', () {
    test('filters go along only when they are set, and distance only with a place', () async {
      final server = _Server(const <Object>[]);
      final api = _api(server);
      await api.restaurants(maxKm: 5, maxMinutes: 45);
      expect(server.last.queryParameters.containsKey('max_km'), isFalse);
      expect(server.last.queryParameters.containsKey('min_rating'), isFalse);
      await api.restaurants(
        near: const GeoPoint(lat: 6.44, lng: 3.47),
        maxKm: 5,
        maxMinutes: 45,
        minRating: 4.5,
        priceLevels: const [1, 2],
        ids: const ['r1', 'r2'],
        sort: 'eta',
      );
      final query = server.last.uri.queryParametersAll;
      expect(query['price_level'], ['1', '2']);
      expect(
        [query['max_km'], query['max_minutes'], query['min_rating']],
        [
          ['5.0'],
          ['45'],
          ['4.5'],
        ],
      );
      expect(
        [query['ids'], query['sort']],
        [
          ['r1,r2'],
          ['eta'],
        ],
      );
    });

    test('a shop that takes a break says until when; something sold out today says when it is back', () {
      final card = RestaurantCard.fromJson({
        'id': 'r1',
        'name': 'Jollof Junction',
        'is_open': true,
        'is_accepting_orders': false,
        'paused_until': '2026-12-25T18:00:00Z',
      });
      expect((card.isOpen, card.isAcceptingOrders, card.pausedUntil), (true, false, DateTime.utc(2026, 12, 25, 18)));
      final item = MenuItem.fromJson({
        'id': 'i1',
        'restaurant_id': 'r1',
        'name': 'Dodo',
        'price_kobo': 150000,
        'is_available': false,
        'sold_out_until': '2026-12-25T23:00:00Z',
        'stock_left': 3,
      });
      expect((item.soldOutUntil, item.stockLeft), (DateTime.utc(2026, 12, 25, 23), 3));
    });

    test('order again gives the cart its lines and names what is gone', () async {
      final server = _Server({
        'restaurant_id': 'r1',
        'restaurant_name': 'Jollof Junction',
        'vertical': 'food',
        'lines': [
          {
            'item_id': 'jj-party-jollof',
            'quantity': 1,
            'selections': [
              {
                'group_id': 'protein',
                'choice_ids': ['chicken'],
              },
            ],
            'notes': null,
          },
        ],
        'missing': ['Chapman'],
      });
      final again = await _api(server).reorderLines('o1');
      expect(server.last.data, {'cart_only': true});
      expect(again.lines.single.selections.single.choiceIds, ['chicken']);
      expect(again.missing, ['Chapman']);
    });

    test('an address has its estate, house and gate, and sends only what is there', () {
      const address = DeliveryAddress(
        line1: '12 Admiralty Way',
        location: GeoPoint(lat: 6.44, lng: 3.47),
        estate: 'Lekki Gardens',
        gate: 'Second gate',
      );
      final json = address.toJson();
      expect((json['estate'], json['gate'], json.containsKey('building')), ('Lekki Gardens', 'Second gate', false));
      expect(DeliveryAddress.fromJson({...json, 'building': 'Block C, flat 4'}).building, 'Block C, flat 4');
    });
  });

  group('accounts and notices', () {
    test('the profile keeps the favourites, the choices, and says what this server can send', () async {
      final server = _Server({
        'favourite_restaurant_ids': ['r-suya-lane'],
        'if_unavailable': 'remove',
        'notices': {'rewards': false, 'email': true, 'sms': true, 'whatsapp': false},
      });
      final api = _api(server);
      final choices = await api.setFavourite('r-suya-lane', true);
      expect(server.call, 'PUT /v1/me/favourites/r-suya-lane');
      expect(
        [choices.favourites, choices.ifUnavailable, choices.rewards],
        [
          ['r-suya-lane'],
          'remove',
          false,
        ],
      );
      await api.saveProfileChoices(notices: {'rewards': true});
      expect(server.last.data, {
        'notices': {'rewards': true},
      });
      final old = ProfileChoices.fromJson(const {});
      expect([old.favourites, old.ifUnavailable, old.rewards, old.whatsapp], [isEmpty, 'ask', true, false]);

      final public = _Server({
        'notices': {'email': true, 'sms': false, 'whatsapp': false},
      });
      expect(await _api(public).otherNoticeWays(), {'email'});
      expect(await _api(_Server(const <String, Object>{})).otherNoticeWays(), isEmpty);
    });

    test('the list of notices is the one of this app', () async {
      final server = _Server([
        {
          'id': 'n1',
          'kind': 'order',
          'title': 'Order cancelled',
          'body': 'You get all your money back.',
          'data': {'order_id': 'o1'},
          'created_at': '2026-12-25T17:46:07Z',
          'read_at': null,
        },
      ]);
      final notice = (await _api(server).notices('customer')).single;
      expect(server.call, 'GET /v1/me/notifications?app=customer');
      expect((notice.data['order_id'], notice.readAt), ('o1', null));
      final read = _Server({'unread': 0});
      expect(await _api(read).readNotices('customer', ids: ['n1']), 0);
      expect(read.last.data, {
        'app': 'customer',
        'ids': ['n1'],
      });
    });
  });

  group('riders', () {
    test('their own figures, with nothing where there is nothing to work out', () async {
      final server = _Server({
        'days': 30,
        'offers': 4,
        'accepted': 3,
        'missed': 1,
        'delivered': 3,
        'acceptance_rate': 0.75,
        'on_time_rate': 1,
        'to_shop_minutes': null,
        'reasons': [
          {'text': 'My bike has a problem', 'count': 1},
        ],
        'complaints': 0,
        'rating': 4.7,
        'rating_count': 101,
      });
      final record = await _api(server).riderRecord();
      expect(server.call, 'GET /v1/rider/record?days=30');
      expect((record.acceptanceRate, record.onTimeRate, record.toShopMinutes), (0.75, 1.0, null));
      expect(record.reasons.single.count, 1);
    });

    test('a job says when the customer is still choosing; the photo goes as base64', () async {
      expect(Order.fromJson({..._order, 'customer_is_choosing': true}).customerIsChoosing, isTrue);
      final server = _Server({'photo_at': '2026-12-25T17:00:00Z'});
      await _api(server).addDeliveryPhoto('o1', Uint8List.fromList([1, 2, 3]));
      expect(server.call, 'POST /v1/rider/deliveries/o1/photo');
      expect(server.last.data, {'data': 'AQID'});
    });
  });
}
