import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// Reliable orders (docs/adr/0040-reliable-orders.md): what customers and riders get and send. The answers are shortened
/// ones of the server.
class _Server implements HttpClientAdapter {
  _Server(this.body, [this.status = 200]);
  final Object body;
  final int status;
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? requestStream, Future<void>? cancel) async {
    requests.add(options);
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

/// An order as the server sent it before ADR-0040.
const _old = <String, dynamic>{
  'id': 'o1',
  'short_code': 'ABC123',
  'status': 'preparing',
  'restaurant_name': 'Jollof Junction',
  'estimated_delivery_at': '2026-12-24T13:20:00Z',
};

final _customers = <String, dynamic>{
  ..._old,
  'actions': {
    'pay': false,
    'cancel': true,
    'edit_instructions': true,
    'reorder': false,
    'review': false,
    'report_problem': true,
    'not_received': false,
  },
  'cancel_note': 'Free: no rider has been found yet.',
  'cancellation': null,
  'rider': {'name': 'Tunde', 'phone': '+2340000000001', 'vehicle': 'motorcycle'},
  'waiting': {'kind': 'rider', 'since': '2026-12-24T12:20:00Z', 'text': 'We are still looking for a rider.'},
  'late': true,
  'promised_delivery_at': '2026-12-24T13:05:00Z',
  'accept_by': '2026-12-24T12:08:00Z',
  'dispute_until': null,
  'arrived_at_shop_at': '2026-12-24T12:40:00Z',
  'arrived_at_door_at': null,
};

final _riders = <String, dynamic>{
  ..._old,
  'status': 'rider_assigned',
  'ready': false,
  'ready_by': '2026-12-24T12:45:00Z',
  'ready_at': null,
  'arrived_at_shop_at': '2026-12-24T12:40:00Z',
  'picked_up_at': null,
  'arrived_at_door_at': null,
  'can_hand_back': true,
  'pickup_code_required': true,
};

void main() {
  group('answers', () {
    test('an order from before has nothing new to show', () {
      final o = Order.fromJson(_old);
      expect((o.actions, o.cancelNote, o.cancellation, o.rider, o.waiting), (null, null, null, null, null));
      expect((o.isLate, o.canHandBack, o.pickupCodeRequired), (false, false, false));
      expect(
        (o.promisedDeliveryAt, o.acceptBy, o.disputeUntil, o.readyBy, o.pickedUpAt),
        (null, null, null, null, null),
      );
      expect(o.ready, isNull); // the server doesn't say, so nobody is kept from collecting it
    });

    test("the customer's order says what they may do, who brings it and why it takes longer", () {
      final o = Order.fromJson(_customers);
      expect(o.actions, const OrderActions(cancel: true, editInstructions: true, reportProblem: true));
      expect(o.cancelNote, 'Free: no rider has been found yet.');
      expect(o.rider, const OrderRider(name: 'Tunde', phone: '+2340000000001', vehicle: 'motorcycle'));
      expect(
        (o.waiting?.since, o.waiting?.text),
        (DateTime.utc(2026, 12, 24, 12, 20), 'We are still looking for a rider.'),
      );
      expect((o.isLate, o.promisedDeliveryAt), (true, DateTime.utc(2026, 12, 24, 13, 5)));
      expect((o.acceptBy, o.arrivedAtShopAt), (DateTime.utc(2026, 12, 24, 12, 8), DateTime.utc(2026, 12, 24, 12, 40)));
      expect((o.cancellation, o.disputeUntil, o.arrivedAtDoorAt), (null, null, null));
    });

    test('values this app does not know, and gaps, never break an order', () {
      final o = Order.fromJson({
        ..._old,
        'actions': {'cancel': true, 'send_a_drone': true, 'pay': null},
        'cancellation': {'by': 'weather', 'text': 'The road is flooded.'},
        'rider': {'name': null, 'phone': null},
        'waiting': {'kind': 'sunshine'},
        'late': null,
      });
      expect(o.actions, const OrderActions(cancel: true));
      expect(o.cancellation, const OrderCancellation(by: 'weather', text: 'The road is flooded.'));
      expect(o.rider, const OrderRider());
      expect(o.waiting, const OrderWaiting(kind: 'sunshine'));
      expect(o.isLate, isFalse);
      expect(
        Order.fromJson({
          ..._old,
          'cancellation': {'by': null, 'text': 'It was cancelled.'},
        }).cancellation?.by,
        isNull,
      );
    });

    test("the rider's order says whether it is ready and what they may do", () {
      final o = Order.fromJson(_riders);
      expect((o.ready, o.readyBy, o.readyAt), (false, DateTime.utc(2026, 12, 24, 12, 45), null));
      expect((o.arrivedAtShopAt, o.pickedUpAt), (DateTime.utc(2026, 12, 24, 12, 40), null));
      expect((o.canHandBack, o.pickupCodeRequired), (true, true));
    });

    test('what a job that is over brought the rider, how many people rated them, and the rules of an invitation', () {
      expect(Order.fromJson({..._riders, 'status': 'refunded', 'earned_kobo': 85000}).earnedKobo, 85000);
      const rider = {'uid': 'r1', 'name': 'Tunde', 'rating': 4.7, 'rating_count': 3};
      expect(RiderProfile.fromJson(rider).ratingCount, 3);
      const terms = 'You can earn this for 10 friends a month.';
      expect(RewardsReferral.fromJson(const {'code': 'ADA1', 'terms': terms}).terms, terms);
      // A server from before does not say it.
      expect(Order.fromJson(_riders).earnedKobo, isNull);
      expect(RiderProfile.fromJson(const {'uid': 'r1', 'name': 'Tunde'}).ratingCount, 0);
      expect(RewardsReferral.fromJson(const {'code': 'ADA1'}).terms, '');
    });

    test('a stop of a trip says when it will be ready and whether the rider is there', () {
      final stop = TripStop.fromJson(const {
        'kind': 'pickup',
        'order_id': 'o1',
        'ready': false,
        'ready_by': '2026-12-24T12:45:00Z',
        'arrived': true,
      });
      expect((stop.readyBy, stop.arrived, stop.ready), (DateTime.utc(2026, 12, 24, 12, 45), true, false));
      final old = TripStop.fromJson(const {'kind': 'pickup', 'order_id': 'o1', 'ready': true});
      expect((old.readyBy, old.arrived, old.ready), (null, false, true));
    });

    test('the live map says where the rider is', () {
      final live = LiveTracking.fromJson(const {
        'order_id': 'o1',
        'status': 'rider_assigned',
        'phase': 'at_shop',
        'rider_name': 'Tunde',
        'rider': {'name': 'Tunde', 'phone': '+2340000000001', 'vehicle': 'motorcycle'},
        'rider_location': {'lat': 6.4478, 'lng': 3.4723},
        'eta_minutes': 45,
        'eta_source': 'estimate',
        'updated_at': '2026-12-24T12:46:00Z',
        'estimated_delivery_at': '2026-12-24T13:31:00Z',
      });
      expect((live.phase, live.rider?.phone, live.riderName), ('at_shop', '+2340000000001', 'Tunde'));
      expect((live.isLive, live.riderLocation?.lng, live.etaMinutes, live.etaSource), (true, 3.4723, 45, 'estimate'));
      expect(live.estimatedDeliveryAt, DateTime.utc(2026, 12, 24, 13, 31));
      // The rider has the job, and their phone has not sent a position yet.
      final waiting = LiveTracking.fromJson(const {
        'order_id': 'o1',
        'status': 'rider_assigned',
        'phase': null,
        'rider_name': 'Tunde',
        'rider': {'name': 'Tunde', 'phone': '+2340000000001', 'vehicle': 'motorcycle'},
        'rider_location': null,
        'eta_minutes': null,
        'eta_source': null,
        'updated_at': null,
      });
      expect((waiting.isLive, waiting.phase, waiting.etaMinutes, waiting.rider?.name), (false, null, null, 'Tunde'));
      final old = LiveTracking.fromJson(const {'order_id': 'o1', 'status': 'rider_assigned', 'rider_name': 'Tunde'});
      expect((old.phase, old.rider, old.riderName), (null, null, 'Tunde'));
    });
  });

  group('the customer', () {
    test('reads what happened with an order', () async {
      final server = _Server([
        {
          'id': 'e1',
          'to_status': 'paid',
          'at': '2026-12-24T12:00:00Z',
          'kind': 'step',
          'text': 'You paid for the order',
        },
        {'id': 'e2', 'to_status': 'preparing', 'at': '2026-12-24T12:15:00Z', 'kind': 'note', 'text': 'It takes longer'},
        {'id': 'e3', 'to_status': 'preparing', 'at': '2026-12-24T12:16:00Z', 'actor_id': 'system', 'metadata': {}},
      ]);
      final events = await _api(server).orderEvents('o1');
      expect((server.requests.single.method, server.requests.single.path), ('GET', '/v1/orders/o1/events'));
      expect(events.map((e) => (e.kind, e.text)), [
        ('step', 'You paid for the order'),
        ('note', 'It takes longer'),
        ('step', ''), // from an older server: no words for it
      ]);
      expect(events.first.at, DateTime.utc(2026, 12, 24, 12));
    });

    test('reads further back than the last 20 orders', () async {
      final server = _Server([
        _old,
        {..._old, 'id': 'o2'},
      ]);
      final api = _api(server);
      await api.myOrders();
      expect((await api.lastOrders(100)).map((o) => o.id), ['o1', 'o2']);
      expect(server.requests.map((r) => '${r.uri}'), ['http://api.test/v1/orders', 'http://api.test/v1/orders?limit=100']);
    });

    test('finds the order that was made for a price, if there is one', () async {
      for (final id in ['o1', null]) {
        final server = _Server({'id': 'q1', 'order_id': id});
        expect(await _api(server).orderOfQuote('q1'), id);
        expect(server.requests.map((r) => '${r.method} ${r.uri}'), ['GET http://api.test/v1/quotes/q1']);
      }
    });

    test('changes the instructions and says that an order never came', () async {
      final server = _Server(_customers);
      final api = _api(server);
      expect((await api.updateInstructions('o1', instructions: 'Blue gate')).actions?.editInstructions, isTrue);
      await api.updateInstructions('o1', instructions: '', contactPhone: '08000000001'); // empty: clears them
      await api.dispute('o1', reason: 'Nobody came');
      await api.dispute('o1');
      expect(server.requests.map((r) => (r.method, r.path)), [
        ('PATCH', '/v1/orders/o1/instructions'),
        ('PATCH', '/v1/orders/o1/instructions'),
        ('POST', '/v1/orders/o1/dispute'),
        ('POST', '/v1/orders/o1/dispute'),
      ]);
      expect(server.requests.map((r) => r.data), [
        {'instructions': 'Blue gate'},
        {'instructions': '', 'contact_phone': '08000000001'},
        {'reason': 'Nobody came'},
        <String, dynamic>{},
      ]);
    });

    test('sees where the order of a group is, whoever placed it', () {
      GroupOrder group(String status, {String split = 'each', Map<String, dynamic> more = const {}}) =>
          GroupOrder.fromJson({
            'id': 'g1',
            'code': 'D8ATRW',
            'status': 'ordered',
            'split_mode': split,
            'vertical': 'beauty',
            'restaurant': {'id': 'r1', 'name': 'Jollof Junction'},
            'order': {'id': 'o1', 'short_code': 'VAATMM', 'status': status, 'total_kobo': 2878438, ...more},
          });
      final now = group(
        'restaurant_accepted',
        more: {
          'progress': {'step': 2, 'total_steps': 5, 'label': 'Shop accepted'},
          'estimated_delivery_at': '2026-12-25T17:21:34Z',
          'breakdown': {
            'subtotal_kobo': 2620000,
            'delivery_fee_kobo': 80000,
            'service_fee_kobo': 131000,
            'small_order_fee_kobo': 30000,
            'vat_kobo': 17438,
            'total_kobo': 2878438,
            'discount_funded_by': null,
          },
        },
      );
      expect((now.vertical, now.order?.progress?.step, groupStatusLabel(now)), ('beauty', 2, 'Shop accepted'));
      expect(now.order?.estimatedDeliveryAt, DateTime.utc(2026, 12, 25, 17, 21, 34));
      expect((now.order?.breakdown?.smallOrderFeeKobo, now.order?.breakdown?.totalKobo), (30000, 2878438));

      // Not paid yet: who it is waiting for says more than "Awaiting payment".
      const unpaid = {
        'progress': {'step': 0, 'total_steps': 5, 'label': 'Awaiting payment'},
        'estimated_delivery_at': null,
      };
      for (final status in ['draft', 'pending_payment']) {
        expect(groupIsUnpaid(group(status, more: unpaid)), isTrue);
        expect(groupStatusLabel(group(status, more: unpaid)), 'Waiting for everyone to pay');
        expect(groupStatusLabel(group(status, split: 'host', more: unpaid)), 'Waiting for the host to pay');
      }

      final old = group('restaurant_accepted'); // an answer without the new fields
      expect((old.order?.progress, old.order?.estimatedDeliveryAt, old.order?.breakdown), (null, null, null));
      expect((groupIsUnpaid(old), groupStatusLabel(old)), (false, 'restaurant accepted'));
      final open = GroupOrder.fromJson(const {
        'id': 'g1',
        'code': 'D8ATRW',
        'status': 'open',
        'restaurant': {'id': 'r1', 'name': 'Jollof Junction'},
        'order': null,
      });
      expect((open.vertical, groupIsUnpaid(open), groupStatusLabel(open)), ('food', false, 'Collecting orders'));
    });

    test('orders the same again: a new price for the same items', () async {
      final server = _Server({
        'id': 'q9',
        'restaurant_id': 'r-jollof',
        'restaurant_name': 'Jollof Junction',
        'lines': [
          {
            'item_id': 'jollof',
            'name': 'Party Jollof Rice',
            'quantity': 2,
            'unit_price_kobo': 550000,
            'options_unit_price_kobo': 50000,
            'line_total_kobo': 1200000,
            'selections': [
              {
                'group_id': 'protein',
                'choice_ids': ['turkey'],
              },
            ],
            'selection_labels': ['Protein: Turkey'],
            'notes': 'Less pepper',
          },
          {'item_id': 'dodo', 'name': 'Dodo', 'quantity': 1, 'line_total_kobo': 150000},
        ],
        'missing': ['Chapman'],
        'breakdown': {'subtotal_kobo': 650000, 'total_kobo': 770938},
        'fulfillment': 'delivery',
        'eta_minutes': 40,
        'estimated_delivery_at': '2026-12-24T14:00:00Z',
        'expires_at': '2026-12-24T13:30:00Z',
      });
      final quote = await _api(server).reorder('o1');
      expect((quote.id, quote.breakdown.totalKobo), ('q9', 770938));
      expect(quote.restaurantId, 'r-jollof');
      expect(quote.missing, ['Chapman']);
      final [jollof, dodo] = quote.lines;
      expect((jollof.unitPriceKobo, jollof.optionsUnitPriceKobo, jollof.notes), (550000, 50000, 'Less pepper'));
      expect(jollof.selections, const [
        OptionSelection(groupId: 'protein', choiceIds: ['turkey']),
      ]);
      expect((dodo.unitPriceKobo, dodo.selections.length, dodo.notes), (0, 0, null)); // an answer without them
      expect(server.requests.single.path, '/v1/orders/o1/reorder');
      expect(server.requests.single.data, <String, dynamic>{});
    });
  });

  group('the rider', () {
    test('says no to a job, or gives one back, with a reason', () async {
      final server = _Server({'order_id': 'o1', 'status': 'preparing'}); // not a whole order
      final api = _api(server);
      await api.declineOffer('a1', null, code: 'too_far');
      await api.declineOffer('a1', 'Declined in app'); // as the app did before
      await api.handBack('o1', code: 'bike_problem', reason: 'Flat tyre');
      await api.handBack('o1');
      expect(server.requests.map((r) => (r.method, r.path)), [
        ('POST', '/v1/rider/offers/a1/decline'),
        ('POST', '/v1/rider/offers/a1/decline'),
        ('POST', '/v1/rider/deliveries/o1/unassign'),
        ('POST', '/v1/rider/deliveries/o1/unassign'),
      ]);
      expect(server.requests.map((r) => r.data), [
        {'reason_code': 'too_far'},
        {'reason': 'Declined in app'},
        {'reason_code': 'bike_problem', 'reason': 'Flat tyre'},
        <String, dynamic>{},
      ]);
    });

    test('arrives, collects with the code and delivers, with the time of each tap', () async {
      final server = _Server(_riders);
      final api = _api(server);
      final tapped = DateTime.utc(2026, 12, 24, 12, 50).toLocal(); // a phone's own clock: the server wants the zone
      expect((await api.arrived('o1', 'shop')).arrivedAtShopAt, isNotNull);
      await api.pickup('o1');
      await api.pickup('o1', code: '4821', at: tapped);
      await api.deliver('o1', '7315', at: tapped);
      expect(server.requests.map((r) => r.path.replaceFirst('/v1/rider/deliveries/o1/', '')), [
        'arrived',
        'pickup',
        'pickup',
        'deliver',
      ]);
      expect(server.requests.map((r) => r.data), [
        {'where': 'shop'},
        <String, dynamic>{},
        {'code': '4821', 'at': '2026-12-24T12:50:00.000Z'},
        {'code': '7315', 'at': '2026-12-24T12:50:00.000Z'},
      ]);
    });

    test('reports a problem and is told what to do next', () async {
      final server = _Server({'ticket_id': 't1', 'text': 'We sent the customer a message.'});
      final api = _api(server);
      expect(await api.reportProblem('o1', 'customer_unreachable'), 'We sent the customer a message.');
      await api.reportProblem('o1', 'wrong_address', note: 'It is a school');
      expect(server.requests.first.path, '/v1/rider/deliveries/o1/report');
      expect(server.requests.map((r) => r.data), [
        {'kind': 'customer_unreachable'},
        {'kind': 'wrong_address', 'note': 'It is a school'},
      ]);
    });

    test('sees earlier jobs', () async {
      final server = _Server([
        {..._riders, 'status': 'completed', 'picked_up_at': '2026-12-24T12:52:00Z', 'can_hand_back': false},
        // A package that was delivered: of the people and the doors only the areas are left.
        {
          ..._riders,
          'vertical': 'parcel',
          'status': 'completed',
          'restaurant_name': 'Package',
          'restaurant_phone': null,
          'customer_name': null,
          'delivery_address': {
            'label': '',
            'line1': 'Yaba',
            'area': 'Yaba',
            'city': 'Lagos',
            'location': {'lat': 6.51, 'lng': 3.38},
            'contact_phone': null,
          },
          'parcel': {
            'size': 'small',
            'category': 'documents',
            'description': '',
            for (final end in ['pickup', 'dropoff'])
              end: {
                'name': '',
                'phone': '',
                'line1': '',
                'area': null,
                'city': '',
                'location': {'lat': 6.51, 'lng': 3.38},
              },
          },
        },
      ]);
      final [order, package] = await _api(server).pastDeliveries();
      expect(server.requests.single.uri.toString(), 'http://api.test/v1/rider/deliveries?active=false');
      expect((order.canHandBack, order.pickedUpAt), (false, DateTime.utc(2026, 12, 24, 12, 52)));
      expect((package.deliveryAddress?.line1, package.parcel?.pickup.phone), ('Yaba', ''));
    });

    test('gets clear answers when a step is refused', () async {
      Future<ApiException> refused(int status, String code, String message) async {
        final server = _Server({
          'error': {'code': code, 'message': message},
        }, status);
        try {
          await _api(server).pickup('o1');
        } on ApiException catch (e) {
          return e;
        }
        fail('refused steps have to throw');
      }

      final waiting = await refused(
        409,
        'not_ready',
        'The shop has not marked this order ready yet. Ask them to press Ready.',
      );
      final code = await refused(422, 'incorrect_code', 'Ask the shop for the pickup code of this order.');
      final gone = await refused(409, 'not_your_delivery', 'This delivery is no longer yours.');
      expect(
        [
          for (final e in [waiting, code, gone]) (e.isNotReady, e.isWrongCode, e.isNotYourDelivery),
        ],
        [(true, false, false), (false, true, false), (false, false, true)],
      );
      expect(
        (waiting.code, '$waiting'),
        ('not_ready', 'The shop has not marked this order ready yet. Ask them to press Ready.'),
      );
      expect(ApiException(0, 'network_error', 'offline').isNotReady, isFalse);
    });

    test('chooses from the reasons that the server knows', () {
      final server = File('../../services/api/src/gudmeal_api/domain/rider_reasons.py').readAsStringSync();
      List<String> codes(String name) {
        final list = RegExp('^$name = Literal\\[([^\\]]*)\\]', multiLine: true).firstMatch(server)!.group(1)!;
        return [for (final m in RegExp('"([a-z_]+)"').allMatches(list)) m.group(1)!];
      }

      expect(declineReasons.keys, codes('DeclineCode'));
      expect(handBackReasons.keys, codes('HandBackCode'));
      expect(problemReports.keys, codes('ReportKind'));
      // The team reads the same words as the rider chose.
      final words = RegExp(r'^REASONS[^{]*\{([^}]*)\}', multiLine: true).firstMatch(server)!.group(1)!;
      final team = {for (final m in RegExp('"([a-z_]+)": "([^"]+)"').allMatches(words)) m.group(1)!: m.group(2)!};
      expect({...declineReasons, ...handBackReasons}, team);
    });
  });
}
