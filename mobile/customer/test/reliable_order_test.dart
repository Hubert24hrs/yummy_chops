import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/cart/cart_controller.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart' show invalidPhoneMessage;
import 'package:gud_meal_customer/features/group/group_screens.dart';
import 'package:gud_meal_customer/features/orders/order_parts.dart' show reachedStep;
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/orders/orders_screen.dart';
import 'package:gud_meal_customer/features/orders/payment_watch.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart' show namesCutOff;

/// Reliable orders (docs/adr/0040-reliable-orders.md): what the pages of the customer's orders show, and what they send.
/// The orders are shortened answers of the server, with made-up people and numbers.

const _noConnection = "We couldn't reach Yummy Chops. Check your connection and try again.";
const _stillLooking = 'We are still looking for a rider. You can keep waiting, or cancel and get all your money back.';
const _startedOnIt = 'The restaurant has started on it. Write to us if something is wrong.';

/// Never today, so a time always comes with its day, whatever the day and the zone of this computer.
String _at(String time) => '2099-01-08T$time:00Z';
String _shown(String time) => formatLocalWhen(DateTime.parse(_at(time)));

const _place = {'lat': 6.4478, 'lng': 3.4723};

Map<String, dynamic> _address({
  String? instructions = 'Black gate',
  String phone = '+2348000000001',
  Map<String, String> door = const {},
}) => {
  'label': 'Home',
  'line1': '1 Test Close',
  'area': 'Lekki Phase 1',
  'city': 'Lagos',
  'location': _place,
  'instructions': instructions,
  'contact_phone': phone,
  ...door,
};

Map<String, dynamic> _order(
  String status,
  int step,
  String label, {
  Set<String> may = const {},
  Map<String, dynamic> more = const {},
}) => {
  'id': 'o1',
  'short_code': 'AP3YAH',
  'vertical': 'food',
  'status': status,
  'restaurant_name': 'Jollof Junction',
  'restaurant_address': '12 Admiralty Way, Lekki Phase 1',
  'restaurant_location': _place,
  'fulfillment': 'delivery',
  'lines': [
    {'item_id': 'dodo', 'name': 'Dodo (fried plantain)', 'quantity': 1, 'line_total_kobo': 150000},
  ],
  'breakdown': {'subtotal_kobo': 150000, 'delivery_fee_kobo': 80000, 'total_kobo': 230000},
  'delivery_address': _address(),
  'payment': {'provider': 'local_sandbox', 'status': 'paid'},
  'estimated_delivery_at': _at('13:37'),
  'promised_delivery_at': _at('13:37'),
  'created_at': _at('13:01'),
  'progress': {'step': step, 'total_steps': 5, 'label': label},
  'actions': {
    for (final action in ['pay', 'cancel', 'edit_instructions', 'reorder', 'review', 'report_problem', 'not_received'])
      action: may.contains(action),
  },
  'cancel_note': null,
  'cancellation': null,
  'rider': null,
  'waiting': null,
  'late': false,
  'refund_total_kobo': 0,
  ...more,
};

final _preparing = _order(
  'preparing',
  2,
  'Preparing your food',
  may: {'edit_instructions', 'report_problem'},
  more: {'cancel_note': _startedOnIt},
);

final _late = _order(
  'rider_assigned',
  2,
  'Preparing your food, rider on the way',
  may: {'edit_instructions', 'report_problem'},
  more: {
    'estimated_delivery_at': _at('13:46'),
    'late': true,
    'cancel_note': _startedOnIt,
    'rider': {'name': 'Musa', 'phone': '+2348000000200', 'vehicle': 'motorcycle'},
  },
);

final _noRider = _order(
  'restaurant_accepted',
  2,
  'Finding a rider',
  may: {'cancel', 'edit_instructions', 'report_problem'},
  more: {
    'cancel_note': 'You get all your money back.',
    'waiting': {'kind': 'rider', 'since': _at('12:30'), 'text': _stillLooking},
  },
);

final _refused = _order(
  'refunded',
  -1,
  'Refunded',
  may: {'reorder', 'report_problem'},
  more: {
    'payment': {'provider': 'local_sandbox', 'status': 'refunded'},
    'refund_total_kobo': 230000,
    'estimated_delivery_at': null,
    'cancellation': {'by': 'shop', 'text': 'Jollof Junction could not take your order: the kitchen is closed.'},
  },
);

final _cancelled = {
  ..._refused,
  'cancellation': {'by': 'customer', 'text': 'You cancelled this order.'},
};

final _underReview = _order(
  'disputed',
  -1,
  'Under review',
  may: {'report_problem'},
  more: {'estimated_delivery_at': null},
);

final _completed = _order(
  'completed',
  5,
  'Completed',
  may: {'reorder', 'review', 'report_problem', 'not_received'},
  more: {
    'estimated_delivery_at': null,
    'dispute_until': _at('15:00'),
    'rider': {'name': 'Musa', 'phone': null, 'vehicle': 'motorcycle'},
  },
);

final _unpaid = _order(
  'pending_payment',
  0,
  'Awaiting payment',
  may: {'pay', 'cancel'},
  more: {
    'payment': {'provider': 'local_sandbox', 'status': 'pending'},
    'cancel_note': 'You have not paid yet.',
  },
);

Map<String, dynamic> _stop(String name, String line1) => {
  'name': name,
  'phone': '+2348000000003',
  'line1': line1,
  'area': 'Yaba',
  'city': 'Lagos',
  'location': _place,
};

final _package = _order(
  'delivered',
  5,
  'Delivered',
  may: {'review', 'report_problem', 'not_received'},
  more: {
    'vertical': 'parcel',
    'restaurant_name': 'Yummy Chops Packages',
    'lines': <Object>[],
    'parcel': {
      'size': 'small',
      'category': 'documents',
      'pickup': _stop('Ada', '2 Test Close'),
      'dropoff': _stop('Chidi', '3 Test Close'),
    },
  },
);

final _waybill = _order(
  'in_transit',
  2,
  'On the way',
  may: {'report_problem'},
  more: {
    'vertical': 'waybill',
    'restaurant_name': 'Waybill to Enugu',
    'restaurant_address': '5 Test Road, Lagos', // the hub where it was handed in
    'fulfillment': 'pickup',
    'delivery_address': null,
    'lines': <Object>[],
    'waybill': {
      'tracking_code': 'YCW-7K2M9P',
      'origin_city_name': 'Lagos',
      'destination_city_name': 'Enugu',
      'destination_hub_name': 'Enugu hub',
      'destination_hub_address': '4 Test Road',
      'last_mile': 'collect',
      'sender': {'name': 'Ada', 'phone': '+2348000000001'},
      'recipient': {'name': 'Chidi', 'phone': '+2348000000003'},
    },
  },
);

Map<String, dynamic> _event(String time, String text, {String kind = 'step'}) => {
  'id': text,
  'to_status': 'preparing',
  'at': _at(time),
  'kind': kind,
  'text': text,
};

/// The live map: without [minutes], the rider's phone has not sent a position yet.
Map<String, dynamic> _live(String phase, {int? minutes, String source = 'estimate'}) => {
  'order_id': 'o1',
  'status': phase == 'to_you' ? 'in_transit' : 'rider_assigned',
  'rider_name': 'Musa',
  'rider': {'name': 'Musa', 'phone': '+2348000000200', 'vehicle': 'motorcycle'},
  'phase': minutes == null ? null : phase,
  'rider_location': minutes == null ? null : {'lat': 6.4431, 'lng': 3.4655},
  'eta_minutes': minutes,
  'eta_source': minutes == null ? null : source,
  'route_polyline': null,
  'updated_at': minutes == null ? null : _at('13:20'),
  'estimated_delivery_at': _at('13:46'),
  'pickup_location': _place,
  'dropoff_location': {'lat': 6.441, 'lng': 3.46},
};

/// A group order, as the customer (Chika) reads it: Ada is the host.
Map<String, dynamic> _group(
  String status,
  int step,
  String label, {
  String? arrives,
  Map<String, dynamic> more = const {},
}) => {
  'id': 'g1',
  'code': 'D8ATRW',
  'status': 'ordered',
  'split_mode': 'each',
  'is_host': false,
  'host_name': 'Ada',
  'restaurant': {'id': 'r1', 'name': 'Jollof Junction'},
  'vertical': 'food',
  'fulfillment': 'delivery',
  'delivery_area': 'Lekki Phase 1',
  'members': [
    {'uid': 'u2', 'name': 'Ada', 'is_host': true, 'me': false, 'items': 1, 'items_kobo': 550000},
    {'uid': 'u1', 'name': 'Chika', 'is_host': false, 'me': true, 'items': 0, 'items_kobo': 0},
  ],
  'lines': [
    {
      'id': 'l1',
      'member_uid': 'u2',
      'member': 'Ada',
      'item_id': 'jollof',
      'name': 'Party Jollof Rice',
      'quantity': 1,
      'options': ['Protein: Fried chicken'],
      'line_total_kobo': 550000,
    },
  ],
  'order': {
    'id': 'o1',
    'short_code': 'VAATMM',
    'status': status,
    'total_kobo': 750000,
    'progress': {'step': step, 'total_steps': 5, 'label': label},
    'estimated_delivery_at': arrives == null ? null : _at(arrives),
  },
  'total_kobo': 750000,
  'shares': [
    {'uid': 'u2', 'name': 'Ada', 'items_kobo': 550000, 'amount_kobo': 750000, 'status': 'paid'},
  ],
  'paid_kobo': 750000,
  ...more,
};

/// The server: the order as it is now, and what becomes of it when it does what the customer asks.
class _Api extends GudMealApi {
  _Api(this.now) : super(baseUrl: 'http://fake', token: () async => 't');
  Map<String, dynamic> now;
  Map<String, dynamic>? then;
  List<Map<String, dynamic>> events = const [];
  Map<String, dynamic> map = _live('to_you');

  /// Null: the customer is not in this group (any more).
  Map<String, dynamic>? group1;

  /// What the shop still sells of the order.
  Map<String, dynamic> again = const {};

  /// What goes back to the customer, and their requests to our team (test/order_choices_and_refunds_test.dart has more).
  List<Map<String, dynamic>> money = const [], requests = const [];

  /// No connection at all, only for some of the requests, or a clear no to what the customer asks for.
  bool offline = false;
  final down = <String>{};

  /// The connection goes after the server has done it: nobody hears the answer.
  bool answerLost = false;
  ApiException? refusal;

  /// What was read, and what the customer has asked for, one after another.
  final reads = <String>[];
  final sent = <Object>[];

  /// Every answer takes a moment: a second press comes before it.
  static const _moment = Duration(milliseconds: 50);

  Future<T> _read<T>(String what, T Function() answer) async {
    reads.add(what);
    await Future<void>.delayed(_moment);
    if (offline || down.contains(what)) throw ApiException(0, 'network_error', _noConnection);
    return answer();
  }

  Future<T> _do<T>(Object what, T Function() answer) async {
    sent.add(what);
    await Future<void>.delayed(_moment);
    if (offline) throw ApiException(0, 'network_error', _noConnection);
    if (refusal != null) throw refusal!;
    now = then ?? now;
    if (answerLost) throw ApiException(0, 'network_error', _noConnection);
    return answer();
  }

  Order _now() => Order.fromJson(now);

  @override
  Future<Order> order(String id) => _read('order', _now);
  @override
  Future<List<Order>> myOrders() => _read('list', () => [_now()]);
  @override
  Future<OrderSummary> orderSummary() async => const OrderSummary();
  @override
  Future<List<OrderEvent>> orderEvents(String id) =>
      _read('events', () => [for (final e in events) OrderEvent.fromJson(e)]);
  @override
  Future<LiveTracking> liveTracking(String orderId) => _read('map', () => LiveTracking.fromJson(map));
  @override
  Future<GroupOrder> group(String id) => _read(
    'group',
    () => GroupOrder.fromJson(group1 ?? (throw ApiException(404, 'not_found', 'Group order not found'))),
  );
  @override
  Future<WaybillTracking> trackWaybill(String code) => _read(
    'waybill',
    () => WaybillTracking(
      trackingCode: code,
      etaText: 'by 10 Jan',
      milestones: [
        WaybillScan(stage: 'in_transit', label: 'Left the Lagos hub', at: DateTime.parse(_at('13:05')), place: 'Lagos'),
      ],
    ),
  );
  @override
  Future<String?> deliveryCode(String id) => _read('delivery code', () => '4821');
  @override
  Future<String?> pickupCode(String id) => _read('pickup code', () => '7315');

  @override
  Future<GroupOrder> lockGroup(String id, bool locked) => _do('lock $id', () => GroupOrder.fromJson(group1!));
  @override
  Future<List<PersonalNotice>> notices(String app) async => const [];
  @override
  Future<List<CustomerRefund>> refunds(String orderId) =>
      _read('refunds', () => money.map(CustomerRefund.fromJson).toList());
  @override
  Future<List<MyTicket>> myTickets({String? role}) =>
      _read('requests', () => requests.map(MyTicket.fromJson).toList());
  @override
  Future<Order> cancel(String id, {String? reason}) => _do(reason == null ? 'cancel' : 'cancel: $reason', _now);
  @override
  Future<Order> updateInstructions(
    String id, {
    String? instructions,
    String? contactPhone,
    String? estate,
    String? building,
    String? gate,
  }) =>
      _do({
        'instructions': ?instructions,
        'phone': ?contactPhone,
        'estate': ?estate,
        'building': ?building,
        'gate': ?gate,
      }, _now);
  @override
  Future<Order> dispute(String id, {String? reason}) => _do('not received: $reason', _now);
  @override
  Future<ReorderLines> reorderLines(String id) => _do('order again $id', () => ReorderLines.fromJson(again));

  /// The shop's menu as it is today.
  @override
  Future<RestaurantDetail> restaurant(String id, {GeoPoint? near}) => _read(
    'menu',
    () => RestaurantDetail(
      restaurant: RestaurantCard(id: id, name: 'Jollof Junction', isOpen: true),
      sections: const [
        MenuSection(
          category: MenuCategory(id: 'mains', name: 'Mains'),
          items: [
            MenuItem(
              id: 'jollof',
              restaurantId: 'r-jollof',
              name: 'Party Jollof Rice',
              priceKobo: 570000,
              optionGroupIds: ['protein'],
            ),
          ],
        ),
      ],
      optionGroups: const {
        'protein': OptionGroup(
          id: 'protein',
          name: 'Protein',
          choices: [OptionChoice(id: 'turkey', name: 'Turkey', priceDeltaKobo: 50000)],
        ),
      },
    ),
  );
  @override
  Future<void> reviewOrder(String id, {required int foodRating, int? deliveryRating, String? comment}) =>
      _do((foodRating, deliveryRating, comment), () {});
  @override
  Future<CheckoutResult> checkout(String orderId, String idempotencyKey) => _do(
    'pay',
    () => CheckoutResult(
      orderId: orderId,
      reference: 'YC-1',
      amountKobo: 230000,
      provider: 'local_sandbox',
      authorizationUrl: 'https://pay.example.com/1',
    ),
  );
  @override
  Future<String> verifyPayment(String reference) async => 'pending';
}

class _PaymentPage extends PaymentPage {
  final opened = <Uri>[];
  @override
  Future<void> open(Uri url) async => opened.add(url);
  @override
  Future<void> close() async {}
}

/// Opens a page of the app, tall enough to see all of it unless [phone] says how big the phone is. [letters]: how large
/// its owner has set them.
Future<ProviderContainer> _open(
  WidgetTester tester,
  _Api api, {
  Widget page = const OrderScreen(id: 'o1'),
  Size phone = const Size(800, 2600),
  double letters = 1,
  Brightness brightness = Brightness.light,
  PaymentPage? paymentPage,
  UrlOpener? opener,
}) async {
  tester.view
    ..physicalSize = phone
    ..devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = letters;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
        apiProvider.overrideWithValue(api),
        if (paymentPage != null) paymentPageProvider.overrideWithValue(paymentPage),
        if (opener != null) urlOpenerProvider.overrideWithValue(opener),
      ],
      child: MaterialApp.router(
        theme: buildGudMealTheme(brightness),
        routerConfig: GoRouter(
          routes: [
            GoRoute(
              path: '/',
              builder: (_, _) => const Scaffold(body: Text('BEFORE')),
            ),
            GoRoute(path: '/page', builder: (_, _) => page),
            GoRoute(
              path: '/cart',
              builder: (_, _) => const Scaffold(body: Text('CART')),
            ),
            GoRoute(
              path: '/orders/:id',
              builder: (_, s) => Scaffold(body: Text('ORDER ${s.pathParameters['id']}')),
            ),
            GoRoute(
              path: '/restaurants/:id',
              builder: (_, s) => Scaffold(body: Text('SHOP ${s.pathParameters['id']}')),
            ),
            GoRoute(
              path: '/support',
              builder: (_, _) => const Scaffold(body: Text('SUPPORT')),
            ),
            GoRoute(
              path: '/support/new',
              builder: (_, s) => Scaffold(body: Text('ASK ${s.uri}')),
            ),
          ],
        ),
      ),
    ),
  );
  final under = tester.element(find.text('BEFORE'));
  unawaited(GoRouter.of(under).push('/page')); // on top of another page, as in the app
  await tester.pumpAndSettle();
  return ProviderScope.containerOf(under, listen: false);
}

/// Time passes: timers fire, and what they asked for is answered and drawn.
Future<void> _wait(WidgetTester tester, [Duration time = const Duration(milliseconds: 100)]) async {
  await tester.pump(time);
  await tester.pumpAndSettle();
}

/// Longer than the pages wait before they read an order again.
const _nextRead = Duration(seconds: 6);

/// Pressed again before the screen has changed.
Future<void> _tapTwice(WidgetTester tester, Finder button) async {
  await tester.tap(button);
  await tester.tap(button, warnIfMissed: false);
  await _wait(tester);
}

/// The page goes, and its timers with it, before the test ends.
Future<void> _close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

void main() {
  test('the bar marks the last thing that has happened, as the words above it say', () {
    double at(String status, int step, [Map<String, dynamic> more = const {}]) =>
        reachedStep(Order.fromJson(_order(status, step, '', more: more)));
    expect(at('pending_payment', 0), isNegative, reason: 'nobody has paid');
    expect(at('paid', 1), 0);
    expect(at('restaurant_accepted', 2), 1);
    expect(at('preparing', 2), 2);
    expect(at('rider_assigned', 2), 2, reason: 'a rider is on the way, and it still cooks');
    expect(at('ready_for_pickup', 3), 2.5, reason: 'it is packed, and no rider has it');
    expect(at('rider_assigned', 3), 2.5);
    expect(at('in_transit', 3), 3);
    expect(at('completed', 5), 5);

    const toCollect = {'fulfillment': 'pickup'};
    expect(at('preparing', 2, toCollect), 2);
    expect(at('ready_for_pickup', 3, toCollect), 3);

    const package = {'vertical': 'parcel'};
    expect(at('paid', 1, package), 0, reason: 'booked, and a rider is looked for');
    expect(at('rider_assigned', 2, package), 2);
    expect(at('rider_assigned', 2, {...package, 'arrived_at_shop_at': _at('13:10')}), 2.5);
    expect(at('in_transit', 3, package), 3);

    // It counts by itself, and says 0 for "Booked" and for "not paid yet".
    const waybill = {'vertical': 'waybill'};
    expect(at('pending_payment', 0, waybill), isNegative);
    expect(at('paid', 0, waybill), 0);
    expect(at('in_transit', 2, waybill), 2);
    expect(at('delivered', 4, waybill), 5);
  });

  group('the state of an order', () {
    testWidgets('says when it arrives, and what was promised before once it is late', (tester) async {
      final api = _Api(_late);
      await _open(tester, api);
      expect(find.text('Preparing your food, rider on the way'), findsOneWidget);
      expect(find.text('Arrives about ${_shown('13:46')} (was ${_shown('13:37')})'), findsOneWidget);
      expect(find.text(_startedOnIt), findsOneWidget);
      expect(find.text('Cancel order'), findsNothing);

      api.now = _preparing;
      await _wait(tester, _nextRead);
      expect(find.text('Preparing your food'), findsOneWidget);
      expect(find.text('Arrives about ${_shown('13:37')}'), findsOneWidget);

      // Outside already, or over: the time would only confuse.
      api.now = {
        ..._late,
        'status': 'in_transit',
        'progress': {'step': 3, 'total_steps': 5, 'label': 'On the way'},
        'arrived_at_door_at': _at('13:40'),
      };
      await _wait(tester, _nextRead);
      expect(find.text('On the way'), findsWidgets);
      expect(find.text('Musa is outside'), findsOneWidget);
      expect(find.textContaining('Arrives'), findsNothing);
      api.now = _completed;
      await _wait(tester, _nextRead);
      expect(find.text('Completed'), findsOneWidget);
      expect(find.textContaining('Arrives'), findsNothing);
      await _close(tester);
    });

    testWidgets('says who has it, with a Call button while the server gives the number', (tester) async {
      final api = _Api({
        ..._late,
        'rider': {'name': 'Musa', 'phone': null, 'vehicle': 'bicycle'},
      })..map = (_live('to_shop')..remove('rider'));
      await _open(tester, api);
      expect(find.text('Musa is on the way to Jollof Junction'), findsOneWidget);
      expect(find.text('Bicycle'), findsOneWidget);
      expect(find.text('Call Musa'), findsNothing);
      // Their number is in the live map's answer too: a new rider's comes with whichever is read first.
      api.map = _live('to_shop', minutes: 20);
      await _wait(tester, const Duration(seconds: 10));
      expect(find.text('Call Musa'), findsOneWidget);
      api.now = _late;
      await _wait(tester, _nextRead);
      expect(find.textContaining('Motorcycle · +2348000000200'), findsOneWidget);
      expect(find.text('Call Musa'), findsOneWidget);
      await _close(tester);
    });

    testWidgets("counts the minutes to the door from the rider's first position on", (tester) async {
      const notYet = 'Musa will show on the map as soon as their phone shares its location.';
      final byTheClock = find.textContaining('Arrives about ');
      final api = _Api(_late)..map = _live('to_shop');
      await _open(tester, api);
      expect(find.text(notYet), findsOneWidget);
      expect(byTheClock, findsOneWidget, reason: 'the time is known also without a position');

      api.map = _live('at_shop', minutes: 45);
      await _wait(tester, const Duration(seconds: 3)); // the first position is looked for more often
      expect(find.text('Arrives in about 45 min (estimate)'), findsOneWidget);
      expect(byTheClock, findsNothing, reason: 'one time, not two that say something else');
      expect(find.text(notYet), findsNothing);
      // A rider's phone can go silent: the minutes say from when they are.
      expect(find.text('Motorcycle · +2348000000200 · updated ${_shown('13:20')}'), findsOneWidget);

      // Nothing was heard of the rider for some minutes: then only the time counts.
      api.map = _live('at_shop', minutes: 45)..['eta_minutes'] = null;
      await _wait(tester, const Duration(seconds: 10));
      expect(find.textContaining('Arrives in'), findsNothing);
      expect(byTheClock, findsOneWidget);

      api
        ..now = {
          ..._late,
          'status': 'in_transit',
          'progress': {'step': 3, 'total_steps': 5, 'label': 'On the way to you'},
        }
        ..map = _live('to_you', minutes: 9, source: 'google');
      await _wait(tester, const Duration(seconds: 10));
      expect(find.text('Musa is on the way to you'), findsOneWidget);
      expect(find.text('Arrives in about 9 min (live traffic)'), findsOneWidget);
      expect(byTheClock, findsNothing);

      // The map can't be read any more: the minutes would be wrong soon, so the time is back.
      api.down.add('map');
      await _wait(tester, const Duration(seconds: 10));
      expect(find.textContaining('Arrives in'), findsNothing);
      expect(byTheClock, findsOneWidget);
      await _close(tester);
    });

    testWidgets('says why it was called off and what was paid back', (tester) async {
      await _open(tester, _Api(_refused));
      expect(find.text('Jollof Junction could not take your order: the kitchen is closed.'), findsOneWidget);
      expect(find.text('Refunded ₦2,300'), findsOneWidget);
      expect(find.textContaining('Arrives'), findsNothing);
      expect(find.text('Cancel order'), findsNothing);
      expect(find.textContaining('code:'), findsNothing);
      expect(find.text('Order again'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a package is a booking for somebody else', (tester) async {
      final api = _Api({
        ..._package,
        'status': 'in_transit',
        'progress': {'step': 3, 'total_steps': 5, 'label': 'On the way'},
        'actions': {'cancel': true, 'edit_instructions': true},
        'rider': {'name': 'Musa', 'phone': '+2348000000200', 'vehicle': 'car'},
      });
      await _open(tester, api);
      expect(find.text('Musa is on the way to Chidi'), findsOneWidget);
      expect(find.textContaining('Send it to Chidi: the rider needs it'), findsOneWidget);
      expect(find.text('Cancel booking'), findsOneWidget);
      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      expect(find.text("Recipient's phone number"), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a waybill shows its own scans, by the clock of the phone, and the code of the hub', (tester) async {
      final api = _Api(_waybill);
      await _open(tester, api);
      expect(find.text('Lagos → Enugu'), findsOneWidget);
      expect(find.text('Expected by 10 Jan'), findsOneWidget);
      expect(find.text('Left the Lagos hub · ${_shown('13:05')} · Lagos'), findsOneWidget);
      expect(find.text('Collection code: 7315'), findsOneWidget);
      expect(find.text('Collection point: Enugu hub, 4 Test Road. Bring the collection code.'), findsOneWidget);
      expect(find.textContaining('5 Test Road'), findsNothing, reason: 'nobody can collect it where it was handed in');
      expect(find.text('What happened'), findsNothing);
      expect(find.textContaining('Arrives'), findsNothing, reason: 'it takes days: the card has the dates');
      expect(api.reads, isNot(contains('events')));

      // It has moved on: the scans are read again.
      final reads = api.reads.where((r) => r == 'waybill').length;
      api.now = {
        ..._waybill,
        'progress': {'step': 3, 'total_steps': 5, 'label': 'Arrived in Enugu'},
      };
      await _wait(tester, _nextRead);
      expect(find.text('Arrived in Enugu'), findsOneWidget);
      expect(api.reads.where((r) => r == 'waybill'), hasLength(reads + 1));
      await _close(tester);
    });

    testWidgets('the scans of a waybill: what is wrong and "Try again", and no date once it is called off', (tester) async {
      final api = _Api(_waybill)..down.add('waybill');
      await _open(tester, api);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Lagos → Enugu'), findsOneWidget);
      api.down.clear();
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text('Expected by 10 Jan'), findsOneWidget);
      expect(find.text(_noConnection), findsNothing);

      // Back in the app: there may be a new one.
      final reads = api.reads.where((r) => r == 'waybill').length;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _wait(tester);
      expect(api.reads.where((r) => r == 'waybill'), hasLength(reads + 1));

      api.now = {
        ..._waybill,
        'status': 'refund_pending',
        'progress': {'step': -1, 'total_steps': 5, 'label': 'Cancelled'},
      };
      await _wait(tester, _nextRead);
      expect(find.textContaining('Left the Lagos hub'), findsOneWidget);
      expect(find.textContaining('Expected'), findsNothing);
      await _close(tester);
    });

    testWidgets('a waybill says where its hubs are and when somebody is there, and what is there is not expected', (
      tester,
    ) async {
      Map<String, dynamic> at(String stage, String status, int step, [Map<String, dynamic> more = const {}]) => {
        ..._waybill,
        'status': status,
        'progress': {'step': step, 'total_steps': 5, 'label': 'Something'},
        'waybill': {..._waybill['waybill'] as Map<String, dynamic>, 'stage': stage, ...more},
      };
      final api = _Api(
        at('awaiting_dropoff', 'paid', 0, {
          'origin_hub_name': 'Ikeja hub',
          'origin_hub_address': '5 Test Road',
          'origin_hub_hours': 'Mon–Sat, 8am–7pm',
          'destination_hub_hours': 'Mon–Fri, 9am–5pm',
        }),
      );
      await _open(tester, api);
      expect(find.text('Bring it to: Ikeja hub, 5 Test Road (Mon–Sat, 8am–7pm)'), findsOneWidget);
      expect(
        find.text('Collection point: Enugu hub, 4 Test Road (Mon–Fri, 9am–5pm). Bring the collection code.'),
        findsOneWidget,
      );
      expect(find.text('Expected by 10 Jan'), findsOneWidget);

      api.now = at('awaiting_dropoff', 'paid', 0, {'origin_hub_name': 'Ikeja hub'}); // from an older server
      await _wait(tester, _nextRead);
      expect(find.text('Bring it to: Ikeja hub'), findsOneWidget);

      api.now = at('ready_for_collection', 'in_transit', 3);
      await _wait(tester, _nextRead);
      expect(find.textContaining('Bring it to'), findsNothing);
      expect(find.textContaining('Expected'), findsNothing);
      expect(find.textContaining('Collection point: Enugu hub'), findsOneWidget);
      api.now = at('delivered', 'delivered', 4);
      await _wait(tester, _nextRead);
      expect(find.textContaining('Expected'), findsNothing);
      expect(find.textContaining('Collection point'), findsNothing);
      await _close(tester);
    });

    testWidgets('an order for later says for when before it is paid, too', (tester) async {
      final api = _Api({..._unpaid, 'scheduled_for': _at('12:00')});
      await _open(tester, api);
      expect(find.text('For ${_shown('12:00')}'), findsOneWidget);
      api.now = _order('paid', 1, 'Scheduled', more: {'scheduled_for': _at('12:00')});
      await _wait(tester, _nextRead);
      expect(find.text('Scheduled for ${_shown('12:00')}'), findsOneWidget);
      expect(find.text('For ${_shown('12:00')}'), findsNothing, reason: 'once is enough');
      await _close(tester);

      await _open(tester, _Api({..._unpaid, 'scheduled_for': _at('12:00')}), page: const OrdersScreen());
      expect(find.text('For ${_shown('12:00')}'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('it says what the kitchen was told, what happens when something is sold out, and what the total is made of', (
      tester,
    ) async {
      const things = {
        'lines': [
          {
            'item_id': 'jollof',
            'name': 'Jollof Rice',
            'quantity': 1,
            'notes': 'Allergies: groundnuts. No pepper',
            'line_total_kobo': 150000,
          },
        ],
        'if_unavailable': 'remove',
        'breakdown': {
          'subtotal_kobo': 150000,
          'delivery_fee_kobo': 80000,
          'service_fee_kobo': 12000,
          'small_order_fee_kobo': 30000,
          'vat_kobo': 9150,
          'discount_kobo': 20000,
          'voucher_code': 'JOLLOF20',
          'total_kobo': 261150,
        },
      };
      const soldOut = 'If something is sold out: Take it off and refund me';
      final api = _Api({..._preparing, ...things});
      await _open(tester, api);
      expect(find.text('“Allergies: groundnuts. No pepper”'), findsOneWidget);
      expect(find.text(soldOut), findsOneWidget);
      for (final MapEntry(key: row, value: amount) in const {
        'Products': '₦1,500',
        'Delivery': '₦800',
        'Service fee': '₦120',
        'Small order fee': '₦300',
        'VAT on fees': '₦91.50',
        'Discount (JOLLOF20)': '-₦200',
        'Total': '₦2,611.50',
      }.entries) {
        final line = find.ancestor(of: find.text(row), matching: find.byType(Row)).first;
        expect(find.descendant(of: line, matching: find.text(amount)), findsOneWidget, reason: row);
      }

      api.now = {..._completed, ...things};
      await _wait(tester, _nextRead);
      expect(find.text('Products'), findsOneWidget);
      expect(find.text(soldOut), findsNothing, reason: 'it is over');
      await _close(tester);

      // A package has no products, and nothing that can be sold out.
      await _open(tester, _Api({..._package, 'status': 'in_transit', 'if_unavailable': 'ask'}));
      expect(find.text('Products'), findsNothing);
      expect(find.textContaining('sold out'), findsNothing);
      await _close(tester);
    });

    testWidgets('a package for later says when it is collected, until a rider has it', (tester) async {
      Map<String, dynamic> at(String status, int step, {String? time = '09:00'}) => {
        ..._package,
        'status': status,
        'progress': {'step': step, 'total_steps': 5, 'label': 'Something'},
        'scheduled_for': time == null ? null : _at(time),
      };
      final api = _Api(at('paid', 1));
      await _open(tester, api);
      expect(find.text('Pickup: ${_shown('09:00')}'), findsOneWidget);
      api.now = at('rider_assigned', 2);
      await _wait(tester, _nextRead);
      expect(find.text('Pickup: ${_shown('09:00')}'), findsOneWidget);
      for (final other in [at('in_transit', 3), at('paid', 1, time: null)]) {
        api.now = other;
        await _wait(tester, _nextRead);
        expect(find.textContaining('Pickup: '), findsNothing);
      }
      await _close(tester);
    });

    testWidgets('not paid yet: there is a way to our team, and the request that they sent', (tester) async {
      final api = _Api(_unpaid)
        ..requests = [
          {'id': 't1', 'number': 'YR-1', 'order_id': 'o1', 'status': 'open', 'status_label': 'Waiting for our team'},
        ];
      await _open(tester, api);
      expect(find.textContaining('Your request'), findsOneWidget);
      expect(find.text('Report a problem'), findsNothing, reason: 'the server does not allow it yet');
      expect(api.reads, isNot(contains('refunds')));
      await tester.tap(find.text('Need help with this order?'));
      await tester.pumpAndSettle();
      expect(find.text('ASK /support/new?order=o1'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('its things have what was chosen for them, and where it went is only said until it is there', (
      tester,
    ) async {
      final api = _Api({
        ..._preparing,
        'lines': [
          for (final size in ['Large', 'Small'])
            {
              'item_id': 'jollof',
              'name': 'Jollof Rice',
              'quantity': 1,
              'selection_labels': ['Size: $size', 'Protein: Turkey'],
              'line_total_kobo': 100000,
            },
        ],
      });
      await _open(tester, api);
      expect(find.text('1 × Jollof Rice'), findsNWidgets(2));
      expect(find.text('Size: Large · Protein: Turkey'), findsOneWidget);
      expect(find.text('Size: Small · Protein: Turkey'), findsOneWidget);
      expect(find.textContaining('Delivering to'), findsOneWidget);

      // A waybill to somebody's door ends at step 4.
      api.now = {
        ..._waybill,
        'status': 'delivered',
        'progress': {'step': 4, 'total_steps': 5, 'label': 'Delivered'},
        'delivery_address': _address(),
        'delivered_at': _at('14:00'),
      };
      await _wait(tester, _nextRead);
      expect(find.text('Lagos → Enugu'), findsOneWidget);
      expect(find.textContaining('Delivering to'), findsNothing);
      await _close(tester);
    });

    testWidgets('an answer from before all this still shows the order, without buttons that nobody has allowed', (
      tester,
    ) async {
      final api = _Api({
        'id': 'o1',
        'short_code': 'AP3YAH',
        'status': 'in_transit',
        'restaurant_name': 'Jollof Junction',
        'rider_name': 'Musa',
        'delivery_address': _address(),
        'estimated_delivery_at': _at('13:37'),
        'progress': {'step': 4, 'total_steps': 5, 'label': 'On the way'},
        'payment': {'provider': 'paystack', 'status': 'paid'},
      })..events = [_event('13:01', '')];
      await _open(tester, api);
      expect(find.text('Arrives about ${_shown('13:37')}'), findsOneWidget);
      expect(find.text('Musa is on the way to you'), findsOneWidget);
      expect(find.text('Delivery code: 4821'), findsOneWidget);
      expect(find.text('There is nothing to show yet.'), findsOneWidget);
      for (final button in [
        'Cancel order',
        'Change',
        'Order again',
        'Report a problem',
        'I did not receive this order',
      ]) {
        expect(find.text(button), findsNothing, reason: button);
      }
      // Not even paid for: it can't be paid from here without the server's yes.
      api.now = {
        ...api.now,
        'status': 'pending_payment',
        'group_order_id': 'g1',
        'payment': {'provider': 'paystack', 'status': 'pending'},
      };
      await _wait(tester, _nextRead);
      expect(find.byType(FilledButton), findsNothing);
      await _close(tester);
    });
  });

  group('no rider yet', () {
    testWidgets('they keep waiting, and are asked again when the search starts again', (tester) async {
      final api = _Api(_noRider);
      await _open(tester, api);
      expect(find.text(_stillLooking), findsOneWidget);
      expect(find.text('Cancel order'), findsNothing, reason: 'cancelling is offered once');
      await tester.tap(find.text('Keep waiting'));
      await tester.pumpAndSettle();
      expect(find.text(_stillLooking), findsNothing);
      expect(find.text('Cancel order'), findsOneWidget, reason: 'they can still change their mind');
      expect(find.text('You get all your money back.'), findsOneWidget);
      expect(api.sent, isEmpty);

      await _wait(tester, _nextRead);
      expect(find.text(_stillLooking), findsNothing, reason: 'the same wait: they have answered');
      api.now = {
        ..._noRider,
        'waiting': {'kind': 'rider', 'since': _at('12:55'), 'text': _stillLooking},
      };
      await _wait(tester, _nextRead);
      expect(find.text(_stillLooking), findsOneWidget);
      await _close(tester);
    });

    testWidgets('they cancel and get their money back', (tester) async {
      final api = _Api(_noRider)..then = _cancelled;
      await _open(tester, api);
      await _tapTwice(tester, find.text('Cancel and refund'));
      expect(find.text('Cancel this order?'), findsOneWidget, reason: 'one question, however often it is pressed');
      expect(
        find.text('Order #AP3YAH will be cancelled, and ₦2,300 is paid back to you. This cannot be undone.'),
        findsOneWidget,
      );
      await tester.tap(find.byKey(const ValueKey('confirm-cancel-order')));
      await _wait(tester);
      expect(api.sent, ['cancel']);
      expect(find.text('You cancelled this order.'), findsOneWidget);
      expect(find.text('Refunded ₦2,300'), findsOneWidget);
      expect(find.text(_stillLooking), findsNothing);
      await _close(tester);
    });

    testWidgets('a group order: the money goes back to everybody who paid', (tester) async {
      await _open(
        tester,
        _Api({
          ..._noRider,
          'payment': {'provider': 'group', 'status': 'paid'},
        }),
      );
      await tester.tap(find.text('Cancel and refund'));
      await tester.pumpAndSettle();
      expect(
        find.text('Order #AP3YAH will be cancelled, and everyone gets back what they paid. This cannot be undone.'),
        findsOneWidget,
      );
      await _close(tester);
    });

    testWidgets('the answer got lost: the page finds out by itself that it was cancelled', (tester) async {
      final api = _Api(_noRider)
        ..then = _cancelled
        ..answerLost = true;
      await _open(tester, api);
      await tester.tap(find.text('Cancel and refund'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('confirm-cancel-order')));
      await _wait(tester);
      expect(api.sent, ['cancel']);
      expect(find.text('You cancelled this order.'), findsOneWidget);
      expect(find.text(_noConnection), findsNothing, reason: 'there is nothing left to try again');
      await _close(tester);
    });

    testWidgets('too late: the reason is where they pressed, also when a rider has it now', (tester) async {
      final api = _Api(_noRider)
        ..refusal = ApiException(409, 'invalid_transition', 'This order can no longer be cancelled in the app');
      await _open(tester, api);
      Future<void> cancel() async {
        await tester.tap(find.text('Cancel and refund'));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('confirm-cancel-order')));
        await _wait(tester);
      }

      await cancel();
      expect(find.text('This order can no longer be cancelled in the app'), findsOneWidget);
      api.now = _late;
      await cancel(); // the button works again
      expect(api.sent, ['cancel', 'cancel']);
      expect(find.text('Musa is on the way to Jollof Junction'), findsOneWidget, reason: 'read again: it has moved on');
      expect(find.text('This order can no longer be cancelled in the app'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('before the server lets them cancel there is only the news', (tester) async {
      await _open(
        tester,
        _Api({
          ..._preparing,
          'waiting': {'kind': 'rider', 'since': _at('12:30'), 'text': 'We are still looking for a rider.'},
        }),
      );
      expect(find.text('We are still looking for a rider.'), findsOneWidget);
      expect(find.text('Keep waiting'), findsNothing);
      expect(find.text('Cancel and refund'), findsNothing);
      await _close(tester);
    });
  });

  group('what happened', () {
    testWidgets('the newest comes first, with its time; notes are quieter than steps', (tester) async {
      final api = _Api(_preparing)
        ..events = [
          _event('13:01', 'You placed the order'),
          _event('13:02', ''),
          _event('13:05', 'Jollof Junction needs 15 more minutes', kind: 'note'),
        ];
      await _open(tester, api);
      final placed = find.text('You placed the order');
      final note = find.text('Jollof Junction needs 15 more minutes');
      expect(tester.getTopLeft(note).dy, lessThan(tester.getTopLeft(placed).dy));
      expect(find.text(_shown('13:01')), findsOneWidget);
      expect(find.text(_shown('13:05')), findsOneWidget);
      expect(find.text(_shown('13:02')), findsNothing, reason: 'the server has no words for it');
      expect(tester.widget<Text>(placed).style?.fontWeight, FontWeight.w700);
      expect(tester.widget<Text>(note).style?.fontWeight, isNull);

      // The rider at the shop does not always change the order: the list is read again by itself, as long as there is
      // something to come.
      api.events = [...api.events, _event('13:20', 'Musa arrived at Jollof Junction', kind: 'note')];
      await _wait(tester, const Duration(seconds: 15));
      expect(find.text('Musa arrived at Jollof Junction'), findsOneWidget);
      api.now = _completed;
      await _wait(tester, _nextRead);
      final reads = api.reads.where((r) => r == 'events').length;
      await _wait(tester, const Duration(minutes: 1));
      expect(api.reads.where((r) => r == 'events'), hasLength(reads));
      await _close(tester);
    });

    testWidgets('it says so when it could not be read, and tries again', (tester) async {
      final api = _Api(_completed)
        ..down.add('events')
        ..events = [_event('13:40', 'Musa brought your order')];
      await _open(tester, api);
      expect(find.text(_noConnection), findsOneWidget);
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text(_noConnection), findsOneWidget);
      api.down.clear();
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text('Musa brought your order'), findsOneWidget);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });
  });

  group('delivery instructions', () {
    testWidgets('only what they change is sent', (tester) async {
      final api = _Api(_late)..then = {..._late, 'delivery_address': _address(instructions: 'Blue gate')};
      await _open(tester, api);
      expect(find.text('Black gate'), findsOneWidget);
      expect(find.text('The rider calls +2348000000001'), findsOneWidget);
      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Black gate'), ' Blue gate ');
      await _tapTwice(tester, find.text('Save'));
      expect(api.sent, [
        {'instructions': 'Blue gate'},
      ]);
      expect(find.text('Saved'), findsOneWidget);
      expect(find.text('Save'), findsNothing);
      expect(find.text('Blue gate'), findsOneWidget);

      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, '+2348000000001'), '0800 000 0002');
      await tester.enterText(find.widgetWithText(TextField, 'Blue gate'), '');
      await tester.tap(find.text('Save'));
      await _wait(tester);
      expect(api.sent.last, {'instructions': '', 'phone': '+2348000000002'});

      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save')); // nothing is new
      await _wait(tester);
      expect(find.text('Save'), findsNothing);
      expect(api.sent, hasLength(2));
      await _close(tester);
    });

    testWidgets('the estate, the house and the gate can be added, changed and taken away', (tester) async {
      final api = _Api(_late)
        ..then = {
          ..._late,
          'delivery_address': _address(door: {'estate': 'Test Estate', 'gate': 'Second gate'}),
        };
      await _open(tester, api);
      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Estate (optional)'), 'Test Estate ');
      await tester.enterText(find.widgetWithText(TextField, 'Gate or entrance (optional)'), 'Second gate');
      await tester.tap(find.text('Save'));
      await _wait(tester);
      expect(api.sent, [
        {'estate': 'Test Estate', 'gate': 'Second gate'},
      ]);
      expect(find.text('Test Estate'), findsOneWidget);
      expect(find.text('Gate: Second gate'), findsOneWidget);

      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Test Estate'), '');
      await tester.enterText(
        find.widgetWithText(TextField, 'House, block, floor or flat (optional)'),
        'Block C, flat 4',
      );
      await tester.tap(find.text('Save'));
      await _wait(tester);
      expect(api.sent.last, {'estate': '', 'building': 'Block C, flat 4'});
      await _close(tester);
    });

    testWidgets('a wrong number and a refusal are said in the form, and nothing that was typed is lost', (
      tester,
    ) async {
      final api = _Api(_late)
        ..refusal = ApiException(409, 'conflict', 'The delivery instructions of this order can no longer be changed');
      await _open(tester, api);
      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, '+2348000000001'), '0801');
      await tester.tap(find.text('Save'));
      await _wait(tester);
      expect(find.text(invalidPhoneMessage), findsOneWidget);
      expect(api.sent, isEmpty);
      await tester.enterText(find.widgetWithText(TextField, '0801'), '08000000002');
      expect(api.sent, isEmpty);
      await tester.tap(find.text('Save'));
      await _wait(tester);
      expect(find.text(invalidPhoneMessage), findsNothing);
      expect(find.text('The delivery instructions of this order can no longer be changed'), findsOneWidget);
      expect(find.widgetWithText(TextField, '08000000002'), findsOneWidget);
      expect(find.text('Saved'), findsNothing);
      await _close(tester);
    });

    testWidgets('a touch beside the form, a swipe and the Back button ask before what was typed is lost', (tester) async {
      final semantics = tester.ensureSemantics();
      final api = _Api(_late);
      await _open(tester, api);
      final form = find.text('Instructions for the rider'), question = find.text('Leave without saving?');
      Future<void> open() async {
        await tester.tap(find.text('Change'));
        await tester.pumpAndSettle();
        expect(form, findsOneWidget);
      }

      for (final MapEntry(key: way, value: close) in <String, Future<void> Function()>{
        'a touch beside it': () => tester.tapAt(const Offset(20, 20)),
        'a swipe down': () => tester.fling(form, const Offset(0, 300), 1500),
        'the Back button': () => tester.binding.handlePopRoute(),
        'the handle, with a screen reader': () async => tester.semantics.tap(find.semantics.byLabel('Dismiss')),
      }.entries) {
        await open();
        await close();
        await tester.pumpAndSettle();
        expect(question, findsNothing, reason: '$way: there is nothing to lose');
        expect(form, findsNothing, reason: way);

        await open();
        await tester.enterText(find.widgetWithText(TextField, 'Black gate'), 'Blue gate');
        await close();
        await tester.pumpAndSettle();
        expect(question, findsOneWidget, reason: way);
        await tester.tap(find.text('Stay here'));
        await tester.pumpAndSettle();
        expect(find.widgetWithText(TextField, 'Blue gate'), findsOneWidget, reason: way);
        await close();
        await tester.pumpAndSettle();
        await tester.tap(find.text('Leave'));
        await tester.pumpAndSettle();
        expect(form, findsNothing, reason: way);
        expect(find.byType(OrderScreen), findsOneWidget, reason: way);
      }
      expect(api.sent, isEmpty);
      await _close(tester);
      semantics.dispose();
    });

    testWidgets('the Back button while the server is busy: the form goes by itself, and takes nothing else with it', (
      tester,
    ) async {
      final api = _Api(_late);
      await _open(tester, api);
      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Black gate'), 'Blue gate');
      await tester.tap(find.text('Save'));
      await tester.pump(const Duration(milliseconds: 10));
      await tester.binding.handlePopRoute(); // the phone's Back button
      await tester.pump(const Duration(milliseconds: 10));
      expect(find.text('Leave without saving?'), findsNothing);
      await _wait(tester);
      expect(api.sent, hasLength(1));
      expect(find.byType(OrderScreen), findsOneWidget);
      expect(find.text('Instructions for the rider'), findsNothing);
      await _close(tester);
    });

    testWidgets('there is no button once the server says no', (tester) async {
      await _open(tester, _Api(_completed));
      expect(find.text('Change'), findsNothing);
      await _close(tester);
    });
  });

  group('it never arrived', () {
    testWidgets('they are asked first, say what happened, and it is sent once', (tester) async {
      final api = _Api(_completed)..then = _underReview;
      await _open(tester, api);
      expect(find.text('You can tell us until ${_shown('15:00')}'), findsOneWidget);
      await _tapTwice(tester, find.text('I did not receive this order'));
      expect(find.text('You did not receive this order?'), findsOneWidget);
      await tester.tap(find.text('Go back'));
      await _wait(tester);
      expect(find.text('You did not receive this order?'), findsNothing);
      expect(api.sent, isEmpty);

      await tester.tap(find.text('I did not receive this order'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Yes, it did not arrive'));
      await tester.pumpAndSettle();
      expect(find.text('Tell us in a few words what happened'), findsOneWidget);
      expect(api.sent, isEmpty);
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Nobody came');
      await _tapTwice(tester, find.text('Yes, it did not arrive'));
      expect(api.sent, ['not received: Nobody came']);
      expect(find.text('Sent to our team. You will see their answer in Support, under Your requests.'), findsOneWidget);
      expect(find.text('Under review'), findsOneWidget);
      expect(find.text('I did not receive this order'), findsNothing);
      await _close(tester);
    });

    testWidgets('the answer got lost: the page finds out by itself that our team has it', (tester) async {
      final api = _Api(_completed)
        ..then = _underReview
        ..answerLost = true;
      await _open(tester, api);
      await tester.tap(find.text('I did not receive this order'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Nobody came');
      await tester.tap(find.text('Yes, it did not arrive'));
      await _wait(tester);
      expect(find.text('You did not receive this order?'), findsNothing);
      expect(find.text('Sent to our team. You will see their answer in Support, under Your requests.'), findsOneWidget);
      expect(find.text('Under review'), findsOneWidget);
      expect(api.sent, ['not received: Nobody came']);
      await _close(tester);
    });

    testWidgets('no answer, and a second try is refused: our team has it from the first one', (tester) async {
      final api = _Api(_completed)
        ..then = _underReview
        ..answerLost = true;
      await _open(tester, api);
      await tester.tap(find.text('I did not receive this order'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Nobody came');
      api.down.add('order');
      await tester.tap(find.text('Yes, it did not arrive'));
      await _wait(tester);
      expect(find.textContaining('Sent to our team'), findsNothing);
      expect(find.widgetWithText(TextField, 'Nobody came'), findsOneWidget);

      api
        ..down.clear()
        ..refusal = ApiException(409, 'invalid_transition', 'Cannot move order from disputed to disputed');
      await tester.tap(find.text('Yes, it did not arrive'));
      await _wait(tester);
      expect(api.sent, ['not received: Nobody came', 'not received: Nobody came']);
      expect(find.text('You did not receive this order?'), findsNothing);
      expect(find.text('Sent to our team. You will see their answer in Support, under Your requests.'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('our team looks at it for another reason: nothing was sent, and their words stay', (tester) async {
      final api = _Api(
        _order(
          'delivered',
          5,
          'Delivered',
          may: {'report_problem', 'not_received'},
          more: {'estimated_delivery_at': null},
        ),
      );
      await _open(tester, api);
      await tester.tap(find.text('I did not receive this order'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Nobody came');
      api.now = _underReview;
      await _wait(tester, _nextRead);
      expect(find.text('Under review'), findsOneWidget);
      expect(find.textContaining('Sent to our team'), findsNothing);
      expect(find.widgetWithText(TextField, 'Nobody came'), findsOneWidget);
      expect(api.sent, isEmpty);
      await _close(tester);
    });

    testWidgets('too late: the server says so and their words stay', (tester) async {
      final api = _Api(_package)
        ..refusal = ApiException(409, 'conflict', 'Disputes must be raised within 48 hours of delivery');
      await _open(tester, api);
      await tester.tap(find.text('My package did not arrive'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Chidi has nothing');
      await tester.tap(find.text('Yes, it did not arrive'));
      await _wait(tester);
      expect(find.text('Disputes must be raised within 48 hours of delivery'), findsOneWidget);
      expect(find.widgetWithText(TextField, 'Chidi has nothing'), findsOneWidget);
      await _close(tester);
    });
  });

  group('order again', () {
    const jollof = {
      'item_id': 'jollof',
      'quantity': 2,
      'selections': [
        {
          'group_id': 'protein',
          'choice_ids': ['turkey'],
        },
      ],
      'notes': 'Less pepper',
    };
    Map<String, dynamic> found(List<Object> lines, {List<String> missing = const []}) => {
      'restaurant_id': 'r-jollof',
      'restaurant_name': 'Jollof Junction',
      'vertical': 'food',
      'lines': lines,
      'missing': missing,
    };
    const suya = CartItem(itemId: 'suya', name: 'Beef Suya', unitPriceKobo: 450000, quantity: 1);

    testWidgets("the same things go into the cart once, at today's price, and it opens", (tester) async {
      final api = _Api(_completed)..again = found([jollof]);
      final app = await _open(tester, api);
      await _tapTwice(tester, find.text('Order again'));
      expect(api.sent, ['order again o1']);
      expect(find.text('CART'), findsOneWidget);
      final item = app.read(cartProvider).items.single;
      expect((item.restaurantId, item.restaurantName, item.itemId), ('r-jollof', 'Jollof Junction', 'jollof'));
      expect((item.quantity, item.unitPriceKobo, item.notes), (2, 620000, 'Less pepper'));
      expect(item.selections, const [
        OptionSelection(groupId: 'protein', choiceIds: ['turkey']),
      ]);
      expect(item.selectionLabels, ['Protein: Turkey']);
      expect(app.read(cartProvider).notice, isNull);
      await _close(tester);
    });

    testWidgets('from the list too, next to what is in the cart already', (tester) async {
      final api = _Api(_completed)..again = found([jollof]);
      final app = await _open(tester, api, page: const OrdersScreen());
      app.read(cartProvider.notifier).add('r-suya', 'Suya Lane', suya);
      await tester.tap(find.text('History'));
      await tester.pumpAndSettle();
      await _tapTwice(tester, find.text('Order again'));
      expect(find.text('CART'), findsOneWidget);
      expect(app.read(cartProvider).items.map((i) => (i.itemId, i.quantity)), [('suya', 1), ('jollof', 2)]);
      await _close(tester);
    });

    testWidgets('pressed once more later: what is in the cart already does not go in twice', (tester) async {
      final api = _Api(_completed)..again = found([jollof]);
      final app = await _open(tester, api);
      Future<int> again() async {
        await tester.tap(find.text('Order again'));
        await _wait(tester);
        expect(find.text('CART'), findsOneWidget);
        Navigator.of(tester.element(find.text('CART'))).pop();
        await _wait(tester);
        return app.read(cartProvider).items.single.quantity;
      }

      expect(await again(), 2);
      expect(await again(), 2);
      app.read(cartProvider.notifier).setQuantity(app.read(cartProvider).items.single.key, 1);
      expect(await again(), 2, reason: 'one was missing');
      await _close(tester);
    });

    testWidgets('the cart says what the shop no longer sells', (tester) async {
      // The server knows two of them. The third has gone from the menu since it answered.
      final api = _Api(_completed)
        ..again = found([
          jollof,
          {'item_id': 'dodo', 'quantity': 1, 'selections': <Object>[], 'notes': null},
        ], missing: ['Chapman', 'Chapman', 'Moi moi as you had it']);
      final app = await _open(tester, api);
      await tester.tap(find.text('Order again'));
      await _wait(tester);
      expect(find.text('CART'), findsOneWidget);
      expect(app.read(cartProvider).items.map((i) => i.itemId), ['jollof']);
      expect(
        app.read(cartProvider).notice!.text,
        'Not sold any more: Chapman, Moi moi as you had it, Dodo (fried plantain)',
      );
      await _close(tester);
    });

    testWidgets('nothing left: it says so, the cart stays as it was, and the shop is one tap away', (tester) async {
      final api = _Api(_completed)..again = found([], missing: ['Dodo (fried plantain)']);
      final app = await _open(tester, api);
      app.read(cartProvider.notifier).add('r-suya', 'Suya Lane', suya);
      await tester.tap(find.text('Order again'));
      await _wait(tester);
      expect(find.text('Nothing of this order is sold any more. Your cart is as it was.'), findsOneWidget);
      expect(find.text('CART'), findsNothing);
      expect(app.read(cartProvider).items.map((i) => i.itemId), ['suya']);
      expect(app.read(cartProvider).notice, isNull);
      await tester.tap(find.text('See what Jollof Junction has'));
      await _wait(tester);
      expect(find.text('SHOP r-jollof'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('no connection, or no menu: nothing goes into the cart, and it can be tried again', (tester) async {
      final api = _Api(_completed)..again = found([jollof]);
      final app = await _open(tester, api);
      for (final broken in ['connection', 'menu']) {
        api
          ..offline = broken == 'connection'
          ..down.addAll([if (broken == 'menu') 'menu']);
        await tester.tap(find.text('Order again'));
        await _wait(tester);
        expect(find.text(_noConnection), findsWidgets, reason: broken);
        expect(app.read(cartProvider).isEmpty, isTrue, reason: broken);
      }
      api.down.clear();
      await tester.tap(find.text('Order again'));
      await _wait(tester);
      expect(find.text('CART'), findsOneWidget);
      expect(app.read(cartProvider).count, 2);
      await _close(tester);
    });

    testWidgets('they have left the page: nothing goes into the cart behind their back', (tester) async {
      final api = _Api(_completed)..again = found([jollof]);
      final app = await _open(tester, api);
      await tester.tap(find.text('Order again'));
      await tester.pump();
      GoRouter.of(tester.element(find.byType(OrderScreen))).pop();
      await _wait(tester, const Duration(seconds: 1));
      expect(find.text('BEFORE'), findsOneWidget);
      expect(find.text('CART'), findsNothing);
      expect(app.read(cartProvider).isEmpty, isTrue);
      await _close(tester);
    });
  });

  group('an order that can’t be paid', () {
    final soldOut = ApiException(
      409,
      'no_longer_available',
      'Party Jollof Rice is sold out. Please take it out of your cart and order again.',
      {
        'items': ['Party Jollof Rice'],
      },
    );
    final again = {
      'restaurant_id': 'r-jollof',
      'restaurant_name': 'Jollof Junction',
      'vertical': 'food',
      'lines': [
        {'item_id': 'jollof', 'quantity': 2, 'selections': <Object>[], 'notes': null},
      ],
      'missing': <String>[],
    };
    final pay = find.text('Pay by card, transfer or USSD');

    /// The server says no to the payment, and yes to everything after it.
    Future<void> refused(WidgetTester tester, _Api api, ApiException why) async {
      api.refusal = why;
      await _tapTwice(tester, pay);
      expect(api.sent, ['pay']);
      expect(find.text(why.message), findsOneWidget);
      api.refusal = null;
    }

    testWidgets('sold out meanwhile: what the server says, and its things are in the cart again, marked', (tester) async {
      final api = _Api(_unpaid)..again = again;
      final app = await _open(tester, api);
      await refused(tester, api, soldOut);
      await _tapTwice(tester, find.text('Back to the cart'));
      expect(api.sent, ['pay', 'order again o1']);
      expect(find.text('CART'), findsOneWidget);
      final cart = app.read(cartProvider);
      expect(cart.items.map((i) => (i.itemId, i.quantity)), [('jollof', 2)]);
      expect(cart.notice!.text, soldOut.message);
      expect(cart.notice!.lines, {cart.items.single.key});
      await _close(tester);
    });

    testWidgets('they have things of that shop in the cart: it opens as it is', (tester) async {
      final api = _Api(_unpaid)..again = again;
      final app = await _open(tester, api);
      const mine = CartItem(itemId: 'jollof', name: 'Party Jollof Rice', unitPriceKobo: 570000, quantity: 1);
      app.read(cartProvider.notifier).add('r-jollof', 'Jollof Junction', mine);
      await refused(tester, api, soldOut);
      await tester.tap(find.text('Back to the cart'));
      await _wait(tester);
      expect(find.text('CART'), findsOneWidget);
      expect(app.read(cartProvider).count, 1);
      expect(app.read(cartProvider).notice!.lines, hasLength(1));
      await _close(tester);
    });

    testWidgets('nothing of it is sold any more, or no connection: it says so here, and the cart stays', (tester) async {
      final api = _Api(_unpaid)..again = {...again, 'lines': <Object>[], 'missing': ['Party Jollof Rice']};
      final app = await _open(tester, api);
      await refused(tester, api, soldOut);
      await tester.tap(find.text('Back to the cart'));
      await _wait(tester);
      expect(find.text('Nothing of this order is sold any more.'), findsOneWidget);
      expect(find.text('CART'), findsNothing);
      api
        ..again = again
        ..offline = true;
      await tester.tap(find.text('Back to the cart'));
      await _wait(tester);
      expect(find.text(_noConnection), findsWidgets);
      expect(app.read(cartProvider).isEmpty, isTrue);
      await _close(tester);
    });

    testWidgets('a blocked account: what the server says, and the way to our team', (tester) async {
      final api = _Api(_unpaid);
      await _open(tester, api);
      await refused(
        tester,
        api,
        ApiException(403, 'account_blocked', 'You can’t place orders at the moment. Please write to our support team.'),
      );
      expect(find.text('Back to the cart'), findsNothing);
      await tester.tap(find.text('Write to Support'));
      await _wait(tester);
      expect(find.text('SUPPORT'), findsOneWidget);
      await _close(tester);
    });
  });

  group('a review', () {
    testWidgets('is sent once and thanked for: the shop and the delivery each get their own stars', (tester) async {
      final api = _Api(_completed)..then = {..._completed, 'actions': const <String, bool>{}};
      await _open(tester, api);
      expect(find.text('Send rating'), findsNothing);
      await tester.tap(find.byTooltip('1 star for the delivery'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), 'Smoky jollof');
      await tester.tap(find.text('Send rating'));
      await tester.pumpAndSettle();
      expect(find.text('Choose stars for Jollof Junction too'), findsOneWidget);
      expect(api.sent, isEmpty);
      await tester.ensureVisible(find.byTooltip('4 stars for Jollof Junction'));
      await tester.tap(find.byTooltip('4 stars for Jollof Junction'));
      await tester.pumpAndSettle();
      expect(find.text('Choose stars for Jollof Junction too'), findsNothing);
      await tester.ensureVisible(find.text('Send rating'));
      await _tapTwice(tester, find.text('Send rating'));
      expect(api.sent, [(4, 1, 'Smoky jollof')]);
      expect(find.text('Thank you for your review.'), findsOneWidget);
      expect(find.text('How was it?'), findsNothing);
      await _close(tester);
    });

    for (final (what, order, stars, delivery) in [
      ('the delivery can be left out', _completed, '5 stars for Jollof Junction', null),
      ('an order they collected has only a shop', {..._completed, 'fulfillment': 'pickup'}, '5 stars', null),
      ('a package has only a delivery', _package, '5 stars', 5),
    ]) {
      testWidgets(what, (tester) async {
        final api = _Api(order);
        await _open(tester, api);
        await tester.ensureVisible(find.byTooltip(stars));
        await tester.tap(find.byTooltip(stars));
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.text('Send rating'));
        await tester.tap(find.text('Send rating'));
        await _wait(tester);
        expect(api.sent, [(5, delivery, null)]);
        await _close(tester);
      });
    }

    testWidgets('the answer got lost: once the server has it, it is thanked for', (tester) async {
      final api = _Api(_completed)
        ..then = _order('completed', 5, 'Completed', may: {'reorder', 'report_problem', 'not_received'})
        ..answerLost = true;
      await _open(tester, api);
      await tester.tap(find.byTooltip('4 stars for Jollof Junction'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Send rating'));
      await _wait(tester);
      expect(find.text('Thank you for your review.'), findsOneWidget);
      expect(find.text(_noConnection), findsNothing);
      expect(find.text('Send rating'), findsNothing);
      await _close(tester);
    });

    testWidgets('a refusal stays to read, and what they wrote too', (tester) async {
      final api = _Api(_completed)..refusal = ApiException(503, 'unavailable', 'Please try again in a moment');
      await _open(tester, api);
      await tester.tap(find.byTooltip('1 star for Jollof Junction'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), 'Cold');
      await tester.tap(find.text('Send rating'));
      await _wait(tester);
      expect(find.text('Please try again in a moment'), findsOneWidget);
      expect(find.widgetWithText(TextField, 'Cold'), findsOneWidget);
      expect(find.text('Thank you for your review.'), findsNothing);
      await _close(tester);
    });
  });

  group('the code', () {
    testWidgets('an order to collect shows the code that the shop asks for, and where the shop is', (tester) async {
      final opened = <Uri>[];
      final api = _Api(
        _order(
          'ready_for_pickup',
          3,
          'Ready to collect',
          may: {'report_problem'},
          more: {'fulfillment': 'pickup', 'delivery_address': null},
        ),
      );
      await _open(
        tester,
        api,
        opener: (uri) async {
          opened.add(uri);
          return true;
        },
      );
      expect(find.text('Pickup code: 7315'), findsOneWidget);
      expect(api.reads, isNot(contains('delivery code')));
      expect(find.text('Jollof Junction, 12 Admiralty Way, Lekki Phase 1'), findsOneWidget);
      await tester.tap(find.text('Open in Maps'));
      await _wait(tester);
      expect(opened, [navigationUri(const GeoPoint(lat: 6.4478, lng: 3.4723))]);

      // While it is being made it says when it can be collected; the code is there from the start.
      api.now = {..._preparing, 'fulfillment': 'pickup', 'delivery_address': null};
      await _wait(tester, _nextRead);
      expect(find.text('Ready about ${_shown('13:37')}'), findsOneWidget);
      expect(find.text('Pickup code: 7315'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a delivery shows the code for the rider', (tester) async {
      final api = _Api(_late);
      await _open(tester, api);
      expect(find.text('Delivery code: 4821'), findsOneWidget);
      expect(api.reads, isNot(contains('pickup code')));
      await _close(tester);
    });

    testWidgets('it says so when the code could not be read, and tries again', (tester) async {
      final api = _Api(_late)..down.add('delivery code');
      await _open(tester, api);
      expect(find.text('Delivery code'), findsOneWidget);
      expect(find.text(_noConnection), findsOneWidget);
      api.down.clear();
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text('Delivery code: 4821'), findsOneWidget);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });
  });

  group('without a connection', () {
    testWidgets('the page keeps what it knew, says from when it is, and is back by itself', (tester) async {
      final api = _Api(_late)..events = [_event('13:01', 'You placed the order')];
      await _open(tester, api);
      api.offline = true;
      final before = DateTime.now();
      await _wait(tester, _nextRead);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('What you see here is from ${formatLocalWhen(before)}.'), findsOneWidget);
      for (final known in [
        'Preparing your food, rider on the way',
        'Delivery code: 4821',
        'Call Musa',
        'You placed the order',
      ]) {
        expect(find.text(known), findsOneWidget, reason: known);
      }
      await _wait(tester, const Duration(minutes: 2));
      expect(find.text(_noConnection), findsOneWidget, reason: 'once, not again for every part of the page');

      api
        ..offline = false
        ..now = _completed;
      await _wait(tester, _nextRead);
      expect(find.text(_noConnection), findsNothing);
      expect(find.text('Completed'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('"Try again" asks at once, also after the order is over', (tester) async {
      final api = _Api(_completed);
      final app = await _open(tester, api);
      api.offline = true;
      app.invalidate(orderProvider('o1'));
      await _wait(tester);
      expect(find.text(_noConnection), findsOneWidget);
      api.offline = false;
      final reads = api.reads.where((r) => r == 'order').length;
      await _tapTwice(tester, find.text('Try again'));
      expect(api.reads.where((r) => r == 'order'), hasLength(reads + 1));
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });

    testWidgets('a page that has never been read says what is wrong at once, and comes by itself later', (
      tester,
    ) async {
      final api = _Api(_late)..offline = true;
      await _open(tester, api);
      expect(find.text(_noConnection), findsOneWidget);
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text(_noConnection), findsOneWidget);
      api.offline = false;
      await _wait(tester, _nextRead);
      expect(find.text('Preparing your food, rider on the way'), findsOneWidget);
      await _close(tester);
    });
  });

  group('pressed twice', () {
    testWidgets('paying opens one payment', (tester) async {
      final api = _Api(_unpaid);
      final page = _PaymentPage();
      await _open(tester, api, paymentPage: page);
      expect(find.text('Your order goes ahead as soon as it is paid.'), findsOneWidget);
      await _tapTwice(tester, find.text('Pay by card, transfer or USSD'));
      expect(api.sent, ['pay']);
      expect(page.opened, hasLength(1));
      await _close(tester);
    });

    testWidgets('cancelling asks once, and leaves the page where it is', (tester) async {
      final api = _Api(_unpaid)..then = _cancelled;
      await _open(tester, api);
      expect(find.text('You have not paid yet.'), findsOneWidget);
      await _tapTwice(tester, find.text('Cancel order'));
      expect(find.text('Cancel this order?'), findsOneWidget);
      await tester.tap(find.text('Keep my order'));
      await _wait(tester);
      expect(api.sent, isEmpty);
      await tester.tap(find.text('Cancel order'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('confirm-cancel-order')));
      await _wait(tester);
      expect(api.sent, ['cancel']);
      expect(find.text('You cancelled this order.'), findsOneWidget);
      await _close(tester);
    });
  });

  group('on a small phone', () {
    final events = [
      _event('13:01', 'You placed the order'),
      _event('13:05', 'It takes longer. New time: about 2:46 PM', kind: 'note'),
    ];
    final states = <String, Map<String, dynamic>>{
      'unpaid': _unpaid,
      'with a rider, and late': _late,
      'without a rider': _noRider,
      'called off': _refused,
      'completed': _completed,
      'with a long name and a large sum': {
        ..._late,
        'restaurant_name': 'Mama Nkechi Kitchen and Grill',
        'breakdown': {'subtotal_kobo': 12345600, 'delivery_fee_kobo': 80000, 'vat_kobo': 78, 'total_kobo': 12425678},
      },
      'to collect': _order(
        'ready_for_pickup',
        3,
        'Ready to collect',
        more: {'fulfillment': 'pickup', 'cancel_note': _startedOnIt},
      ),
      'a package': _package,
      'a waybill': _waybill,
    };
    for (final MapEntry(key: name, value: order) in states.entries) {
      // An overflow anywhere on the page fails the test by itself.
      testWidgets('an order $name fits with large letters', (tester) async {
        final api = _Api(order)..events = events;
        await _open(tester, api, phone: const Size(360, 640), letters: 2);
        expect(find.text(name == 'a waybill' ? 'Lagos → Enugu' : 'What happened'), findsOneWidget);
        api.offline = true;
        await _wait(tester, _nextRead);
        await _close(tester);
        await _open(tester, _Api(order), page: const OrdersScreen(), phone: const Size(360, 640), letters: 2);
        await _close(tester);
      });

      testWidgets('an order $name can be used with fingers and with a screen reader', (tester) async {
        final semantics = tester.ensureSemantics();
        for (final brightness in Brightness.values) {
          await _open(tester, _Api(order)..events = events, phone: const Size(360, 4000), brightness: brightness);
          await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
          await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
          await expectLater(tester, meetsGuideline(textContrastGuideline), reason: '$brightness');
          await _close(tester);
        }
        semantics.dispose();
      });
    }

    testWidgets('its forms can be used with fingers and with a screen reader', (tester) async {
      final semantics = tester.ensureSemantics();
      for (final brightness in Brightness.values) {
        Future<void> check(Map<String, dynamic> order, String button, String title) async {
          await _open(tester, _Api(order), phone: const Size(360, 4000), brightness: brightness);
          await tester.tap(find.text(button));
          await tester.pumpAndSettle();
          expect(find.text(title), findsOneWidget);
          await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
          await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
          await expectLater(tester, meetsGuideline(textContrastGuideline), reason: '$title, $brightness');
          await _close(tester);
        }

        await check(_noRider, 'Change', 'Instructions for the rider');
        await check(_noRider, 'Cancel and refund', 'Cancel this order?');
        await check(_completed, 'I did not receive this order', 'You did not receive this order?');
      }
      semantics.dispose();
    });

    testWidgets('nothing of its forms is behind the keyboard, and what is wrong is seen at once', (tester) async {
      const tooLate = 'The delivery instructions of this order can no longer be changed';
      final api = _Api(_preparing)..refusal = ApiException(409, 'conflict', tooLate);
      await _open(tester, api, phone: const Size(360, 640), letters: 1.6);
      await tester.ensureVisible(find.text('Change'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Change'));
      await tester.pumpAndSettle();
      tester.view.viewInsets = const FakeViewPadding(bottom: 300);
      await tester.pumpAndSettle();
      final all = find.descendant(of: find.byType(BottomSheet), matching: find.byType(TextField));
      expect(all, findsNWidgets(5));
      for (var i = 0; i < 5; i++) {
        await tester.ensureVisible(all.at(i));
        await tester.pumpAndSettle();
        expect(tester.getRect(all.at(i)).bottom, lessThanOrEqualTo(340), reason: 'field $i');
        await tester.enterText(all.at(i), i == 4 ? '0803 123 4567' : 'Something new $i');
        await tester.pumpAndSettle();
      }
      await tester.ensureVisible(find.text('Save'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save'));
      await _wait(tester);
      expect(tester.getRect(find.text(tooLate)).bottom, lessThanOrEqualTo(340));
      tester.view.viewInsets = FakeViewPadding.zero;
      await _wait(tester); // the order is read again
      await _close(tester);
    });

    testWidgets('its forms fit with large letters', (tester) async {
      Future<void> open(String button, String title) async {
        await tester.ensureVisible(find.text(button));
        await tester.pumpAndSettle();
        await tester.tap(find.text(button));
        await tester.pumpAndSettle();
        expect(find.text(title), findsOneWidget);
        expect(namesCutOff(tester), isEmpty, reason: title);
        await tester.binding.handlePopRoute();
        await tester.pumpAndSettle();
      }

      await _open(tester, _Api(_noRider), phone: const Size(360, 640), letters: 2);
      await open('Change', 'Instructions for the rider');
      await open('Cancel and refund', 'Cancel this order?');
      await _close(tester);
      await _open(tester, _Api(_completed), phone: const Size(360, 640), letters: 2);
      await open('I did not receive this order', 'You did not receive this order?');
      await tester.ensureVisible(find.byTooltip('4 stars for the delivery'));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('4 stars for the delivery'));
      await tester.pumpAndSettle();
      expect(find.text('Tell others what you loved (optional)'), findsOneWidget);
      expect(namesCutOff(tester), isEmpty);
      await _close(tester);
    });

    testWidgets('a screen reader hears the step, the code digit by digit and the state when it changes', (
      tester,
    ) async {
      final semantics = tester.ensureSemantics();
      final api = _Api(_late);
      await _open(tester, api, phone: const Size(360, 4000));
      expect(find.bySemanticsLabel('Step 3 of 5: Preparing'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('Delivery code: 4 8 2 1')), findsOneWidget);
      expect(find.bySemanticsLabel('Change the delivery instructions'), findsOneWidget);
      expect(
        tester.getSemantics(find.text('Preparing your food, rider on the way')),
        isSemantics(isHeader: true, isLiveRegion: true),
      );
      await _close(tester);
      semantics.dispose();
    });
  });

  group('a group order', () {
    const page = GroupScreen(id: 'g1');
    final preparing = _group('preparing', 2, 'Preparing your food', arrives: '13:46');

    testWidgets('everybody in it sees where it is and when it arrives', (tester) async {
      final semantics = tester.ensureSemantics();
      final api = _Api(_preparing)..group1 = preparing;
      await _open(tester, api, page: page);
      expect(find.text('Preparing your food'), findsOneWidget);
      expect(find.text('Arrives about ${_shown('13:46')}'), findsOneWidget);
      expect(find.bySemanticsLabel('Step 3 of 5: Preparing'), findsOneWidget);
      expect(find.text('Track the order'), findsNothing, reason: 'only the host can open the order');

      api.group1 = _group('in_transit', 3, 'On the way to you', arrives: '13:37');
      await _wait(tester, _nextRead);
      expect(find.text('On the way to you'), findsOneWidget);
      expect(find.text('Arrives about ${_shown('13:37')}'), findsOneWidget);
      expect(find.bySemanticsLabel('Step 4 of 5: On the way'), findsOneWidget);

      api.group1 = _group('completed', 5, 'Completed');
      await _wait(tester, _nextRead);
      expect(find.text('Completed'), findsOneWidget);
      expect(find.textContaining('Arrives'), findsNothing);

      api.group1 = _group('refunded', -1, 'Refunded');
      await _wait(tester, _nextRead);
      expect(find.text('Refunded'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('^Step')), findsNothing);
      await _close(tester);
      semantics.dispose();
    });

    testWidgets('one to collect says when it is ready, in the words of its shop', (tester) async {
      await _open(
        tester,
        _Api(_preparing)
          ..group1 = {
            ..._group('preparing', 2, 'Packing your order', arrives: '13:46'),
            'vertical': 'beauty',
            'fulfillment': 'pickup',
          },
        page: page,
      );
      expect(find.text('Ready about ${_shown('13:46')}'), findsOneWidget);
      for (final step in ['Packing', 'Ready', 'Collected']) {
        expect(find.text(step), findsOneWidget);
      }
      await _close(tester);
    });

    testWidgets('until it is paid it says who it waits for, and the host can still pay', (tester) async {
      final unpaid = _group(
        'pending_payment', // the host opened the payment page, and came back without paying
        0,
        'Awaiting payment',
        more: {'split_mode': 'host', 'is_host': true, 'paid_kobo': 0, 'remaining_kobo': 750000},
      );
      final api = _Api(_unpaid)..group1 = {...unpaid, 'split_mode': 'each', 'pay_by': _at('12:30')};
      await _open(tester, api, page: page);
      expect(find.text('Waiting for everyone to pay'), findsOneWidget);
      expect(find.textContaining('pay by ${_shown('12:30')}'), findsOneWidget);
      expect(find.textContaining('Arrives'), findsNothing);

      api.group1 = unpaid;
      await _wait(tester, _nextRead);
      expect(find.text('Waiting for the host to pay'), findsOneWidget);
      await tester.tap(find.text('Pay ₦7,500 on the order page'));
      await tester.pumpAndSettle();
      expect(find.text('ORDER o1'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('an answer from before all this still shows the group', (tester) async {
      final order = {...preparing['order'] as Map<String, dynamic>}
        ..remove('progress')
        ..remove('estimated_delivery_at');
      final old = {...preparing, 'order': order}..remove('vertical');
      await _open(tester, _Api(_preparing)..group1 = old, page: page);
      expect(find.text('preparing'), findsOneWidget);
      expect(find.textContaining('Arrives'), findsNothing);
      expect(find.text('Who pays what'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('without a connection the page stays, says from when it is, and is back by itself', (tester) async {
      final api = _Api(_preparing)..group1 = preparing;
      await _open(tester, api, page: page);
      api.offline = true;
      await _wait(tester, _nextRead);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.textContaining('What you see here is from '), findsOneWidget);
      expect(find.text('Preparing your food'), findsOneWidget);
      api
        ..offline = false
        ..group1 = _group('in_transit', 3, 'On the way to you', arrives: '13:37');
      await _wait(tester, _nextRead);
      expect(find.text(_noConnection), findsNothing);
      expect(find.text('On the way to you'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a page that was never read says what is wrong, and tries again', (tester) async {
      final api = _Api(_preparing)
        ..group1 = preparing
        ..offline = true;
      await _open(tester, api, page: page);
      expect(find.text(_noConnection), findsOneWidget);
      api.offline = false;
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text('Preparing your food'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('it closes for somebody who is no longer in the group', (tester) async {
      final api = _Api(_preparing)..group1 = preparing;
      await _open(tester, api, page: page);
      api.group1 = null;
      await _wait(tester, _nextRead);
      expect(find.textContaining("This group order isn't available"), findsOneWidget);
      expect(find.text('Preparing your food'), findsNothing);
      await _close(tester);
    });

    testWidgets('a button that is pressed twice asks once', (tester) async {
      final api = _Api(_preparing)..group1 = {...preparing, 'status': 'open', 'is_host': true, 'order': null};
      await _open(tester, api, page: page);
      await _tapTwice(tester, find.text('Lock the cart'));
      expect(api.sent, ['lock g1']);
      await _close(tester);
    });

    testWidgets('it fits on a small phone with large letters', (tester) async {
      final late = _group('rider_assigned', 2, 'Preparing your food, rider on the way', arrives: '13:46');
      final api = _Api(_preparing)..group1 = {...late, 'is_host': true};
      // Narrow, but so high that all of it is built. An overflow fails the test by itself.
      await _open(tester, api, page: page, phone: const Size(360, 6000), letters: 2);
      expect(find.text('Preparing your food, rider on the way'), findsOneWidget);
      expect(find.text('Track the order'), findsOneWidget);
      api.offline = true;
      await _wait(tester, _nextRead);
      expect(find.text(_noConnection), findsOneWidget);

      api
        ..offline = false
        ..group1 = {...late, 'status': 'open', 'is_host': true, 'order': null}; // still choosing
      await _wait(tester, _nextRead);
      expect(find.text('Add items'), findsOneWidget);
      expect(find.text('Lock the cart'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('it can be used with fingers and with a screen reader', (tester) async {
      final semantics = tester.ensureSemantics();
      for (final brightness in Brightness.values) {
        final api = _Api(_preparing)..group1 = {...preparing, 'is_host': true};
        await _open(tester, api, page: page, phone: const Size(360, 3000), brightness: brightness);
        expect(find.text('Track the order'), findsOneWidget);
        await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
        await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
        await expectLater(tester, meetsGuideline(textContrastGuideline), reason: '$brightness');
        await _close(tester);
      }
      semantics.dispose();
    });
  });

  group('the list of orders', () {
    testWidgets('shows the state, the time and why it was called off, and opens the order', (tester) async {
      final api = _Api(_late);
      await _open(tester, api, page: const OrdersScreen());
      expect(find.text('Jollof Junction'), findsOneWidget);
      expect(find.text('Preparing your food, rider on the way'), findsOneWidget);
      expect(find.text('Arrives about ${_shown('13:46')} (was ${_shown('13:37')})'), findsOneWidget);
      expect(find.text('#AP3YAH · ${_shown('13:01')}'), findsOneWidget);
      expect(find.text('Order again'), findsNothing);
      await tester.tap(find.text('Jollof Junction'));
      await tester.pumpAndSettle();
      expect(find.text('ORDER o1'), findsOneWidget);
      await _close(tester);

      await _open(tester, _Api(_refused), page: const OrdersScreen());
      await tester.tap(find.text('History'));
      await tester.pumpAndSettle();
      expect(find.text('Jollof Junction could not take your order: the kitchen is closed.'), findsOneWidget);
      expect(find.text('Refunded'), findsOneWidget);
      expect(find.text('Order again'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('without a connection the orders stay, with a note, and come back by themselves', (tester) async {
      final api = _Api(_preparing);
      await _open(tester, api, page: const OrdersScreen());
      api.offline = true;
      await _wait(tester, ordersRefreshInterval);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.textContaining('What you see here is from '), findsOneWidget);
      expect(find.text('Jollof Junction'), findsOneWidget);
      api
        ..offline = false
        ..now = _late;
      await _wait(tester, ordersRefreshInterval);
      expect(find.text(_noConnection), findsNothing);
      expect(find.text('Preparing your food, rider on the way'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('can be used with fingers and with a screen reader', (tester) async {
      final semantics = tester.ensureSemantics();
      for (final brightness in Brightness.values) {
        Future<void> check(String what) async {
          for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
            await expectLater(tester, meetsGuideline(rule), reason: '$what, $brightness');
          }
        }

        final api = _Api(_late);
        const page = OrdersScreen(), phone = Size(360, 1400);
        await _open(tester, api, page: page, phone: phone, brightness: brightness);
        await check('an order under way');
        api.offline = true;
        await _wait(tester, ordersRefreshInterval);
        expect(find.text(_noConnection), findsOneWidget);
        await check('without a connection');
        await _close(tester);
        await _open(tester, _Api(_refused), page: page, phone: phone, brightness: brightness);
        await tester.tap(find.text('History'));
        await tester.pumpAndSettle();
        expect(find.text('Order again'), findsOneWidget);
        await check('an order that was refused');
        await _close(tester);
      }
      semantics.dispose();
    });

    testWidgets('a list that was never read says what is wrong, and tries again', (tester) async {
      final api = _Api(_preparing)..offline = true;
      await _open(tester, api, page: const OrdersScreen());
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Track your orders'), findsNothing, reason: 'nobody knows whether there are none');
      api.offline = false;
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text('Jollof Junction'), findsOneWidget);
      await _close(tester);
    });
  });
}
