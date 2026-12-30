import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/support/report_screen.dart';
import 'package:gud_meal_customer/features/support/request_photos.dart';
import 'package:gud_meal_customer/features/support/request_screen.dart';
import 'package:gud_meal_customer/features/support/support_screen.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart' show namesCutOff;

/// Help (ADR-0042): a request to our team is made one question at a time, "Your requests" lists them, and the page of one
/// shows what was written and what the server lets the customer do now. The answers are shortened ones of the server, with
/// made-up people and numbers.

const _noConnection = "We couldn't reach Yummy Chops. Check your connection and try again.";

/// One white dot.
final _dot = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==',
);

Map<String, dynamic> _order({
  String id = 'o1',
  String status = 'completed',
  int step = 5,
  String vertical = 'food',
  bool came = true,
  Set<String> may = const {'report_problem', 'not_received'},
  Map<String, dynamic> more = const {},
}) => {
  'id': id,
  'short_code': 'AP3YAH',
  'vertical': vertical,
  'status': status,
  'restaurant_name': 'Jollof Junction',
  'fulfillment': 'delivery',
  'lines': [
    {
      'item_id': 'jollof',
      'name': 'Party Jollof Rice',
      'quantity': 1,
      'line_total_kobo': 550000,
      'selection_labels': ['Beef'],
    },
    {'item_id': 'drink-0', 'name': 'Chapman', 'quantity': 3, 'line_total_kobo': 750000},
  ],
  'rider': {'name': 'Musa', 'phone': null, 'vehicle': 'bike'},
  'breakdown': {'subtotal_kobo': 1300000, 'delivery_fee_kobo': 80000, 'total_kobo': 1472000},
  'payment': {'provider': 'local_sandbox', 'status': 'paid'},
  'progress': {'step': step, 'total_steps': 5, 'label': 'Completed'},
  'actions': {for (final action in may) action: true},
  'delivered_at': came ? '2026-12-25T17:45:43Z' : null,
  'created_at': '2026-12-25T16:45:43Z',
  ...more,
};

final _onItsWay = _order(status: 'in_transit', step: 4, came: false, may: {'report_problem'});
final _calledOff = _order(
  status: 'refund_pending',
  step: -1,
  came: false,
  may: {'report_problem'},
  more: {'rider': null},
);
final _package = _order(
  vertical: 'parcel',
  more: {
    'lines': <Object>[],
    'restaurant_name': 'Package delivery',
    'parcel': {
      'size': 'small',
      'category': 'documents',
      'description': '',
      for (final (stop, name) in [('pickup', 'Ada'), ('dropoff', 'Bola')])
        stop: {
          'name': name,
          'phone': '08012345678',
          'line1': '1 Test Street',
          'location': {'lat': 6.5, 'lng': 3.37},
        },
    },
  },
);

Map<String, dynamic> _request({
  String id = 't1',
  String reference = 'HELP-6XMF9A',
  Map<String, dynamic> more = const {},
}) => {
  'id': id,
  'reference': reference,
  'order_id': 'o1',
  'order_code': 'AP3YAH',
  'restaurant_name': 'Jollof Junction',
  'category': 'missing_item',
  'category_label': 'Something is missing',
  'description': 'The drink was not in the bag.',
  'lines': [
    {'line': 1, 'name': 'Chapman', 'quantity': 1},
  ],
  'photos': 0,
  'status': 'open',
  'status_label': 'Waiting for our team',
  'resolution': null,
  'messages': <Object>[],
  'created_at': '2099-01-08T17:45:53Z',
  'updated_at': '2099-01-08T17:45:53Z',
  'refund': null,
  'rating': null,
  'answer_text': 'We aim to answer within 2 hours.',
  'can': {'reply': true, 'photo': true, 'escalate': false, 'reopen': false, 'rate': false},
  ...more,
};

Map<String, dynamic> _solved({int? rating}) => _request(
  more: {
    'status': 'resolved',
    'status_label': 'Solved',
    'answer_text': null,
    'rating': rating,
    'updated_at': rating == null ? '2099-01-08T18:00:00Z' : '2099-01-08T18:05:00Z',
    'messages': [
      {'at': '2099-01-08T18:00:00Z', 'from': 'team', 'text': 'We sent your money back.'},
    ],
    'can': {'reply': false, 'photo': false, 'escalate': false, 'reopen': true, 'rate': rating == null},
  },
);

class _Api extends GudMealApi {
  _Api({Map<String, dynamic>? order, this.requests = const []})
    : orders = [order ?? _order()],
      super(baseUrl: 'http://fake', token: () async => 't');

  List<Map<String, dynamic>> orders;
  List<Map<String, dynamic>> requests;
  List<Map<String, dynamic>> news = const [];

  /// What a call that changes something answers, and how the request is from then on.
  Map<String, dynamic>? then;
  ApiException? refusal;
  bool offline = false;

  /// The connection goes after the server has done it: nobody hears the answer.
  bool answerLost = false;

  /// How many photos fail before one goes through.
  int photosFail = 0;

  final sent = <Object>[];
  final reads = <String>[];

  Future<T> _read<T>(String what, T Function() answer) async {
    reads.add(what);
    await Future<void>.delayed(const Duration(milliseconds: 20));
    if (offline) throw ApiException(0, 'network_error', _noConnection);
    return answer();
  }

  Future<MyTicket> _do(Object what) async {
    sent.add(what);
    await Future<void>.delayed(const Duration(milliseconds: 20));
    if (offline) throw ApiException(0, 'network_error', _noConnection);
    if (refusal != null) throw refusal!;
    if (then != null) requests = [then!, ...requests.where((r) => r['id'] != then!['id'])];
    if (answerLost) throw ApiException(0, 'network_error', _noConnection);
    return MyTicket.fromJson(requests.first);
  }

  @override
  Future<Order> order(String id) => _read('order', () => Order.fromJson(orders.firstWhere((o) => o['id'] == id)));
  @override
  Future<List<Order>> myOrders() => _read('orders', () => orders.map(Order.fromJson).toList());
  @override
  Future<List<MyTicket>> myTickets({String? role}) =>
      _read('requests as $role', () => requests.map(MyTicket.fromJson).toList());
  @override
  Future<MyTicket> ticket(String id) =>
      _read('request $id', () => MyTicket.fromJson(requests.firstWhere((r) => r['id'] == id)));
  @override
  Future<Uint8List> ticketPhoto(String id, int number) => _read('photo $id/$number', () => _dot);
  @override
  Future<List<PersonalNotice>> notices(String app) => _read('news', () => news.map(PersonalNotice.fromJson).toList());
  @override
  Future<int> unreadNotices(String app) => _read('unread', () => news.where((n) => n['read_at'] == null).length);
  @override
  Future<int> readNotices(String app, {List<String>? ids}) async {
    sent.add('read $app $ids');
    news = [
      for (final n in news) ids!.contains(n['id']) ? {...n, 'read_at': '2099-01-08T18:10:00Z'} : n,
    ];
    return news.where((n) => n['read_at'] == null).length;
  }

  @override
  Future<MyTicket> openSupportTicket({
    required String category,
    required String description,
    String? orderId,
    Map<int, int> lines = const {},
    String? paymentReference,
    String? role,
  }) => _do((category, description, orderId, '$lines', paymentReference, role));
  @override
  Future<MyTicket> addTicketPhoto(String id, Uint8List photo) async {
    if (photosFail == 0) return _do('photo for $id');
    photosFail--;
    sent.add('photo failed');
    await Future<void>.delayed(const Duration(milliseconds: 20));
    throw ApiException(0, 'network_error', _noConnection);
  }

  @override
  Future<MyTicket> replyToTicket(String id, String text) => _do('reply: $text');
  @override
  Future<MyTicket> escalateTicket(String id, String reason) => _do('manager: $reason');
  @override
  Future<MyTicket> reopenTicket(String id, String text) => _do('not solved: $text');
  @override
  Future<MyTicket> rateTicket(String id, int stars, {String? comment}) => _do('$stars stars: $comment');
  @override
  Future<Order> dispute(String id, {String? reason}) async {
    sent.add('not received: $reason');
    if (then != null) requests = [then!];
    return Order.fromJson(orders.first);
  }

  @override
  Future<SupportContacts> supportContacts() async => const SupportContacts(email: 'customercare@yummy247.com');
}

/// The phone's camera and photos.
class _Photos implements PhotoSource {
  Object? refuses;

  /// They take their time.
  Completer<void>? busy;
  final asked = <PhotoFrom>[];

  @override
  Future<Uint8List?> pick(PhotoFrom from) async {
    asked.add(from);
    await busy?.future;
    if (from == PhotoFrom.camera && refuses != null) throw refuses!;
    return _dot;
  }
}

final _photos = _Photos();

/// The page on a phone that is high enough to see all of it, unless [phone] says how big it is.
Future<void> _open(
  WidgetTester tester,
  _Api api,
  String page, {
  Size phone = const Size(400, 2400),
  double letters = 1,
  Brightness brightness = Brightness.light,
}) async {
  _photos
    ..refuses = null
    ..busy = null
    ..asked.clear();
  tester.view
    ..physicalSize = phone
    ..devicePixelRatio = 1;
  tester.platformDispatcher
    ..textScaleFactorTestValue = letters
    ..accessibilityFeaturesTestValue = const FakeAccessibilityFeatures(
      disableAnimations: true,
    ); // Yummy blinks for ever
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
        apiProvider.overrideWithValue(api),
        photoSourceProvider.overrideWithValue(_photos),
      ],
      child: MaterialApp.router(
        theme: buildGudMealTheme(brightness),
        routerConfig: GoRouter(
          routes: [
            GoRoute(
              path: '/',
              builder: (_, _) => const Scaffold(body: Text('BEFORE')),
            ),
            GoRoute(path: '/support', builder: (_, _) => const SupportScreen()),
            GoRoute(
              path: '/support/new',
              builder: (_, s) => ReportScreen(orderId: s.uri.queryParameters['order']),
            ),
            GoRoute(
              path: '/support/:id',
              builder: (_, s) => RequestScreen(id: s.pathParameters['id']!),
            ),
            GoRoute(
              path: '/orders/:id',
              builder: (_, s) => Scaffold(body: Text('ORDER ${s.pathParameters['id']}')),
            ),
          ],
        ),
      ),
    ),
  );
  unawaited(GoRouter.of(tester.element(find.text('BEFORE'))).push(page)); // on top of another page, as in the app
  await tester.pumpAndSettle();
}

Future<void> _wait(WidgetTester tester, [Duration time = const Duration(milliseconds: 100)]) async {
  await tester.pump(time);
  await tester.pumpAndSettle();
}

/// Pressed twice, as an impatient thumb does.
Future<void> _press(WidgetTester tester, String words) async {
  await tester.ensureVisible(find.text(words));
  await tester.pumpAndSettle();
  await tester.tap(find.text(words));
  await tester.tap(find.text(words), warnIfMissed: false);
  await _wait(tester);
}

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await _wait(tester);
}

Future<void> _back(WidgetTester tester) async {
  await tester.binding.handlePopRoute();
  await _wait(tester);
}

/// The page goes, and its timers with it, before the test ends.
Future<void> _close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

List<String> _wrong(Map<String, dynamic>? order) => [
  for (final c in whatCanBeWrong(order == null ? null : Order.fromJson(order))) c.id,
];

void main() {
  group('what can be wrong', () {
    test('fits how far the order is', () {
      expect(_wrong(_order()), [
        ...['missing_item', 'wrong_order', 'damaged', 'quality', 'substitution', 'late_delivery', 'not_received'],
        ...['payment', 'rider', 'shop', 'other'],
      ]);
      expect(_wrong(_onItsWay), ['late_delivery', 'payment', 'rider', 'shop', 'other']);
      expect(
        _wrong(_order(status: 'preparing', step: 2, came: false, may: {'report_problem'}, more: {'rider': null})),
        ['late_delivery', 'payment', 'shop', 'other'],
      );
      expect(_wrong(_calledOff), ['payment', 'shop', 'other']);
      expect(
        _wrong(_order(status: 'pending_payment', step: 0, came: false, may: {}, more: {'rider': null})),
        ['payment', 'other'],
        reason: 'a payment that did not arrive',
      );
    });

    test('what was ordered for later is not late before its time', () {
      Map<String, dynamic> at(DateTime time) => _order(
        status: 'paid',
        step: 1,
        came: false,
        may: {'report_problem'},
        more: {'rider': null, 'scheduled_for': time.toIso8601String()},
      );
      final now = DateTime.now();
      expect(_wrong(at(now.add(const Duration(hours: 1)))), ['payment', 'shop', 'other']);
      expect(_wrong(at(now.subtract(const Duration(hours: 1)))), contains('late_delivery'));
    });

    test('a package has no shop and no things; nobody brings what the customer collects', () {
      expect(_wrong(_package), ['damaged', 'late_delivery', 'not_received', 'payment', 'rider', 'other']);
      expect(_wrong(_order(may: {'report_problem'}, more: {'fulfillment': 'pickup', 'rider': null})), [
        ...['missing_item', 'wrong_order', 'damaged', 'quality', 'substitution'],
        ...['payment', 'shop', 'other'],
      ]);
    });

    test('a waybill travels, also when it is collected at the end, and has arrived at step 4 of its own', () {
      Map<String, dynamic> waybill(String status, int step, {bool came = false}) => _order(
        vertical: 'waybill',
        status: status,
        step: step,
        came: came,
        may: {'report_problem'},
        more: {
          'fulfillment': 'pickup',
          'rider': null,
          'lines': <Object>[],
          'waybill': {
            'sender': {'name': 'Ada', 'phone': '+2348000000001'},
            'recipient': {'name': 'Bola', 'phone': '+2348000000002'},
          },
        },
      );
      expect(_wrong(waybill('in_transit', 2)), ['late_delivery', 'payment', 'rider', 'other']);
      expect(
        _wrong(waybill('delivered', 4, came: true)),
        ['damaged', 'late_delivery', 'payment', 'rider', 'other'],
      );
    });

    test('without an order: only what needs none', () {
      expect(_wrong(null), ['payment', 'rider', 'shop', 'account', 'other']);
    });
  });

  group('reporting a problem', () {
    testWidgets('something is missing: which things and how many, a photo, and it is sent with its number', (
      tester,
    ) async {
      final api = _Api()..then = _request();
      await _open(tester, api, '/support/new?order=o1');
      expect(find.text('What is wrong?'), findsOneWidget);
      expect(find.text('#AP3YAH · Jollof Junction'), findsOneWidget);
      expect(find.text('My account'), findsNothing);

      await _tap(tester, find.text('Something is missing'));
      expect(find.text('What is missing?'), findsOneWidget);
      expect(find.text('Beef'), findsOneWidget);
      await _tap(tester, find.text('3 × Chapman'));
      expect(find.text('How many of the 3?'), findsOneWidget);
      await _tap(tester, find.byTooltip('Add one'));
      await _tap(tester, find.byTooltip('Add one'));
      expect(
        tester.widget<IconButton>(find.widgetWithIcon(IconButton, Icons.add_rounded)).onPressed,
        isNull,
        reason: 'they had three',
      );
      await _tap(tester, find.byTooltip('Remove one'));
      await _tap(tester, find.text('Next'));

      expect(find.text('Add photos'), findsOneWidget);
      await _tap(tester, find.text('Take a photo'));
      expect(_photos.asked, [PhotoFrom.camera]);
      expect(find.byType(PhotoThumb), findsOneWidget);
      await _tap(tester, find.text('Next'));

      expect(find.text('Tell us what happened'), findsOneWidget);
      expect(find.text('What should we know? (optional)'), findsOneWidget); // the things say it already
      await _press(tester, 'Send to our team');
      expect(api.sent, [('missing_item', '', 'o1', '{1: 2}', null, 'customer'), 'photo for t1']);
      expect(find.text('Sent. Your number is HELP-6XMF9A'), findsOneWidget);
      expect(find.text('We aim to answer within 2 hours.'), findsOneWidget);
      expect(find.text('Photo 1 of 1 is sent'), findsOneWidget);

      await _tap(tester, find.text('Copy the number'));
      expect(find.text('Copied'), findsOneWidget);
      await _tap(tester, find.text('See my request'));
      expect(find.byType(RequestScreen), findsOneWidget);
      await _back(tester);
      expect(find.text('BEFORE'), findsOneWidget, reason: 'not the form once more');
      await _close(tester);
    });

    testWidgets('a package went to somebody else: "It did not arrive"', (tester) async {
      await _open(tester, _Api(order: _package), '/support/new?order=o1');
      expect(find.text('It did not arrive'), findsOneWidget);
      expect(find.text('I did not receive it'), findsNothing);
      await _close(tester);
    });

    testWidgets('without the things it asks for a few words', (tester) async {
      final api = _Api()..then = _request();
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('Damaged or spilled'));
      expect(find.text('Which things is it about?'), findsOneWidget);
      await _tap(tester, find.text('Skip this'));
      await _tap(tester, find.text('Go on without a photo'));
      await _press(tester, 'Send to our team');
      expect(find.text('Tell us in a few words what happened'), findsOneWidget);
      expect(api.sent, isEmpty);
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), ' The bag was wet ');
      await _press(tester, 'Send to our team');
      expect(api.sent, [('damaged', 'The bag was wet', 'o1', '{}', null, 'customer')]);
      await _close(tester);
    });

    testWidgets('the wrong thing came: that is what our team reads, not that something is missing', (tester) async {
      final api = _Api()..then = _request();
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('I got the wrong thing'));
      expect(find.text('Which things is it about?'), findsOneWidget);
      await _tap(tester, find.text('3 × Chapman'));
      await _tap(tester, find.text('Next'));
      await _tap(tester, find.text('Go on without a photo'));
      await tester.enterText(find.byType(TextField), 'One of them is a Fanta');
      await _press(tester, 'Send to our team');
      expect(api.sent, [('wrong_order', 'One of them is a Fanta', 'o1', '{1: 1}', null, 'customer')]);
      await _close(tester);
    });

    testWidgets('an answer that is pressed twice does not skip the next question', (tester) async {
      final api = _Api()..then = _request();
      await _open(tester, api, '/support/new');
      await _press(tester, 'Jollof Junction');
      expect(find.text('What is wrong?'), findsOneWidget);
      await _press(tester, 'Something is missing');
      expect(find.text('What is missing?'), findsOneWidget);
      await _press(tester, 'Skip this');
      expect(find.text('Add photos'), findsOneWidget);
      await _press(tester, 'Go on without a photo');
      expect(find.text('Tell us what happened'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('they collected it, and some of the money went back: something can still be wrong with it', (tester) async {
      Map<String, dynamic> collected(String? at) => _order(
        status: 'partially_refunded',
        came: false,
        more: {'fulfillment': 'pickup', 'rider': null, 'picked_up_at': at},
      );
      await _open(tester, _Api(order: collected('2026-12-25T17:45:43Z')), '/support/new?order=o1');
      expect(find.text('Something is missing'), findsOneWidget);
      expect(find.text('Damaged or spilled'), findsOneWidget);
      await _close(tester);
      await _open(tester, _Api(order: collected(null)), '/support/new?order=o1');
      expect(find.text('Something is missing'), findsNothing);
      await _close(tester);
    });

    testWidgets('an order on its way is late; there are no things to choose yet', (tester) async {
      final api = _Api(order: _onItsWay)..then = _request();
      await _open(tester, api, '/support/new?order=o1');
      expect(find.text('Something is missing'), findsNothing);
      await _tap(tester, find.text('It is late'));
      expect(find.text('Add photos'), findsOneWidget);
      await _tap(tester, find.text('Go on without a photo'));
      await tester.enterText(find.byType(TextField), 'An hour now');
      await _tap(tester, find.text('Send to our team'));
      expect(api.sent, [('late_delivery', 'An hour now', 'o1', '{}', null, 'customer')]);
      await _close(tester);
    });

    testWidgets('going back keeps what was chosen and written, and changes it', (tester) async {
      final api = _Api()..then = _request();
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('Something is missing'));
      await _tap(tester, find.text('3 × Chapman'));
      await _tap(tester, find.text('Next'));
      await _tap(tester, find.text('Choose from my phone'));
      await _tap(tester, find.text('Next'));
      await tester.enterText(find.byType(TextField), 'No drinks');
      await _back(tester);
      expect(find.byType(PhotoThumb), findsOneWidget);
      await _back(tester);
      expect(find.text('How many of the 3?'), findsOneWidget);
      await _back(tester);
      expect(find.byIcon(Icons.check_rounded), findsOneWidget); // what they chose before
      await _tap(tester, find.text('Something else'));
      await _tap(tester, find.byTooltip('Remove photo 1'));
      await _tap(tester, find.text('Go on without a photo'));
      expect(find.text('No drinks'), findsOneWidget);
      await _tap(tester, find.text('Send to our team'));
      expect(api.sent, [
        ('other', 'No drinks', 'o1', '{}', null, 'customer'),
      ], reason: 'things belong to the other question');
      await _close(tester);
    });

    testWidgets('one failed photo does not lose the request, and only the photo is sent again', (tester) async {
      final api = _Api()
        ..then = _request()
        ..photosFail = 1;
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('Something else'));
      await _tap(tester, find.text('Take a photo'));
      await _tap(tester, find.text('Choose from my phone'));
      await _tap(tester, find.text('Next'));
      await tester.enterText(find.byType(TextField), 'See the photos');
      await _tap(tester, find.text('Send to our team'));
      expect(find.text('Sent. Your number is HELP-6XMF9A'), findsOneWidget);
      expect(find.text('Photo 1 of 2 was not sent'), findsOneWidget);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Photo 2 of 2 is sent'), findsOneWidget);
      await _press(tester, 'Try again');
      expect(find.text('Photo 1 of 2 is sent'), findsOneWidget);
      expect(api.sent, [
        ('other', 'See the photos', 'o1', '{}', null, 'customer'),
        'photo failed',
        'photo for t1',
        'photo for t1',
      ]);
      await _close(tester);
    });

    testWidgets('a refused camera says what to do, and the photos of the phone stay', (tester) async {
      final api = _Api()..then = _request();
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('Something else'));
      _photos.refuses = PlatformException(code: 'camera_access_denied');
      await _tap(tester, find.text('Take a photo'));
      expect(find.textContaining('Yummy Chops may not use the camera.'), findsOneWidget);
      _photos.refuses = PlatformException(code: 'no_available_camera');
      await _tap(tester, find.text('Take a photo'));
      expect(find.textContaining('has no camera that we can open'), findsOneWidget);
      _photos.refuses = StateError('something new');
      await _tap(tester, find.text('Take a photo'));
      expect(find.textContaining('The camera did not open.'), findsOneWidget);
      await _tap(tester, find.text('Choose from my phone'));
      expect(find.byType(PhotoThumb), findsOneWidget);
      expect(find.textContaining('The camera did not open.'), findsNothing);
      for (var n = 0; n < 3; n++) {
        await _tap(tester, find.text('Choose from my phone'));
      }
      expect(find.text('That is the most you can send.'), findsOneWidget);
      expect(find.text('Choose from my phone'), findsNothing);
      await _close(tester);
    });

    testWidgets('without a connection everything stays, and is sent once it is back', (tester) async {
      final api = _Api()..then = _request();
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('Something else'));
      await _tap(tester, find.text('Take a photo'));
      await _tap(tester, find.text('Next'));
      await tester.enterText(find.byType(TextField), 'The rider was rude');
      api.offline = true;
      await _press(tester, 'Send to our team');
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('The rider was rude'), findsOneWidget);
      expect(api.sent, hasLength(1), reason: 'pressed twice, sent once');
      api
        ..offline = false
        ..refusal = ApiException(429, 'rate_limited', 'Too many tries. Please wait a moment.');
      await _press(tester, 'Send to our team');
      expect(find.text('Too many tries. Please wait a moment.'), findsOneWidget);
      api.refusal = null;
      await _press(tester, 'Send to our team');
      expect(find.text('Sent. Your number is HELP-6XMF9A'), findsOneWidget);
      expect(api.sent.last, 'photo for t1');
      await _close(tester);
    });

    testWidgets('"I did not receive it" is told once, by the order itself, and shows the number the server gave it', (
      tester,
    ) async {
      final api = _Api()..then = _request(reference: 'HELP-NEVER1', more: {'category': 'not_received'});
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('I did not receive it'));
      expect(find.text('You did not receive this order?'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Nobody came');
      await _press(tester, 'Yes, it did not arrive');
      expect(api.sent, ['not received: Nobody came'], reason: 'no request of our own as well');
      expect(find.text('Sent. Your number is HELP-NEVER1'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('"I did not receive it" is sent also when its number cannot be read', (tester) async {
      final api = _Api();
      await _open(tester, api, '/support/new?order=o1');
      await _tap(tester, find.text('I did not receive it'));
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Nobody came');
      await _press(tester, 'Yes, it did not arrive');
      expect(find.text('Sent to our team'), findsOneWidget);
      expect(find.text('You will see their answer in Support, under Your requests.'), findsOneWidget);
      expect(find.text('See my request'), findsNothing);
      final done = tester.widget<OutlinedButton>(find.widgetWithText(OutlinedButton, 'Done')).onPressed!;
      done();
      done(); // as a screen reader can do it
      await _wait(tester);
      expect(find.text('BEFORE'), findsOneWidget, reason: 'the page they came from');
      await _close(tester);
    });

    testWidgets('an order that cannot be read says so and tries again', (tester) async {
      final api = _Api()..offline = true;
      await _open(tester, api, '/support/new?order=o1');
      expect(find.text(_noConnection), findsOneWidget);
      api.offline = false;
      await _tap(tester, find.text('Try again'));
      expect(find.text('What is wrong?'), findsOneWidget);
      await _close(tester);
    });
  });

  group('from Support', () {
    testWidgets('a payment without an order, with its reference', (tester) async {
      final api = _Api()
        ..then = _request(more: {'order_id': null, 'order_code': null, 'category_label': 'Payment or refund'});
      await _open(tester, api, '/support');
      await _tap(tester, find.text('Talk to a person'));
      expect(find.text('Which order is it about?'), findsOneWidget);
      await _tap(tester, find.text('It is not about an order'));
      expect(find.text('What is it about?'), findsOneWidget);
      expect(find.text('Something is missing'), findsNothing);
      await _tap(tester, find.text('Payment or refund'));
      expect(find.textContaining('message from your bank'), findsOneWidget);
      await _tap(tester, find.text('Go on without a photo'));
      await tester.enterText(find.widgetWithText(TextField, 'Payment reference (optional)'), ' gm-404 ');
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'I paid twice');
      api.refusal = ApiException(404, 'not_found', "We can't find that payment on your account");
      await _press(tester, 'Send to our team');
      final field = tester.widget<TextField>(find.widgetWithText(TextField, 'Payment reference (optional)'));
      expect(field.decoration!.errorText, "We can't find that payment on your account");
      expect(find.text('I paid twice'), findsOneWidget);
      api.refusal = null;
      await tester.enterText(find.widgetWithText(TextField, 'Payment reference (optional)'), 'gm-1');
      await _press(tester, 'Send to our team');
      expect(api.sent, [
        ('payment', 'I paid twice', null, '{}', 'gm-404', 'customer'),
        ('payment', 'I paid twice', null, '{}', 'gm-1', 'customer'),
      ]);
      expect(find.text('Sent. Your number is HELP-6XMF9A'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('an order can be chosen; one that is not paid for yet is not among them', (tester) async {
      final api = _Api()..then = _request();
      api.orders = [
        _order(id: 'o2', status: 'pending_payment', may: {'pay'}, more: {'restaurant_name': 'Not Paid Yet'}),
        _order(),
      ];
      await _open(tester, api, '/support/new');
      expect(find.text('Not Paid Yet'), findsNothing);
      await _tap(tester, find.text('Jollof Junction'));
      expect(find.text('What is wrong?'), findsOneWidget);
      await _tap(tester, find.text('Something is missing'));
      await _tap(tester, find.text('1 × Party Jollof Rice'));
      expect(find.textContaining('How many of'), findsNothing); // there was only one
      await _back(tester);
      await _back(tester);
      expect(find.text('Which order is it about?'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('orders that cannot be read are no reason not to write', (tester) async {
      final api = _Api()..offline = true;
      await _open(tester, api, '/support/new');
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('It is not about an order'), findsOneWidget);
      api.offline = false;
      await _tap(tester, find.text('Try again'));
      expect(find.text('Jollof Junction'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('"Your requests" has their numbers, and new answers stand out', (tester) async {
      final api =
          _Api(
              requests: [
                _request(
                  id: 't2',
                  reference: 'HELP-NEW222',
                  more: {'status': 'in_progress', 'category_label': 'Payment or refund', 'status_label': 'Our team is on it'},
                ),
                _request(),
                _request(id: 't3', reference: 'HELP-SENT33', more: {'category_label': 'Something else'}),
              ],
            )
            ..news = [
              {
                'id': 'n1',
                'kind': 'support',
                'title': 'We answered',
                'data': {'ticket_id': 't2', 'role': 'customer'},
                'read_at': null,
              },
              {
                'id': 'n2',
                'kind': 'support',
                'title': 'We answered',
                'data': {'ticket_id': 't1'},
                'read_at': '2026-12-25T10:00:00Z',
              },
              // Sent a moment ago: this news is not an answer.
              {
                'id': 'n3',
                'kind': 'support',
                'title': 'We have your request',
                'data': {'ticket_id': 't3', 'role': 'customer'},
                'read_at': null,
              },
            ];
      await _open(tester, api, '/support');
      expect(api.reads, contains('requests as customer')); // not what they ask as a rider or for a shop
      expect(find.text('Your requests'), findsOneWidget);
      expect(find.textContaining('HELP-NEW222 · Order #AP3YAH'), findsOneWidget);
      expect(find.textContaining('HELP-6XMF9A · Order #AP3YAH'), findsOneWidget);
      expect(find.text('New answer'), findsOneWidget);
      expect(tester.widget<Text>(find.text('Payment or refund')).style!.fontWeight, FontWeight.w900);
      expect(tester.widget<Text>(find.text('Something is missing')).style!.fontWeight, FontWeight.w600);

      await _tap(tester, find.text('Payment or refund'));
      expect(find.byType(RequestScreen), findsOneWidget);
      expect(api.sent, ['read customer [n1]']);
      await _back(tester);
      expect(find.text('New answer'), findsNothing);
      await _close(tester);
    });

    testWidgets('a new answer to an older request is not behind "Show all"', (tester) async {
      final answered = {
        'category_label': 'Payment or refund',
        'messages': [
          {'at': '2099-01-08T18:00:00Z', 'from': 'team', 'text': 'Your refund is on its way.'},
        ],
      };
      final api = _Api(requests: [for (final id in ['t5', 't4', 't3', 't2', 't1']) _request(id: id, more: id == 't2' ? answered : const {})]);
      await _open(tester, api, '/support');
      expect(find.text('Show all 5'), findsOneWidget);
      expect(find.text('Payment or refund'), findsNothing);
      await _close(tester);

      api.news = [
        {'id': 'n1', 'kind': 'support', 'title': 'We answered your request', 'data': {'ticket_id': 't2'}, 'read_at': null},
      ];
      await _open(tester, api, '/support');
      expect(find.text('New answer'), findsOneWidget);
      expect(find.textContaining('Show all'), findsNothing);
      await _tap(tester, find.text('Payment or refund'));
      expect(api.sent, ['read customer [n1]']);
      await _back(tester);
      expect(find.text('New answer'), findsNothing);
      expect(find.text('Payment or refund'), findsOneWidget, reason: 'read, and still where it was');
      await _close(tester);
    });

    testWidgets('"Your requests" says when there are none, and when they cannot be read', (tester) async {
      final api = _Api();
      await _open(tester, api, '/support');
      expect(find.text('Nothing yet. When you write to our team, you can follow their answer here.'), findsOneWidget);
      api
        ..offline = true
        ..requests = [for (var n = 1; n <= 5; n++) _request(id: 't$n', reference: 'HELP-AAAAA$n')];
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _wait(tester);
      expect(find.text(_noConnection), findsOneWidget);
      api.offline = false;
      await _tap(tester, find.text('Try again'));
      expect(find.text('Something is missing'), findsNWidgets(3));
      await _tap(tester, find.text('Show all 5'));
      expect(find.text('Something is missing'), findsNWidgets(5));
      await _close(tester);
    });

    testWidgets('requests of a server from before still read', (tester) async {
      final api = _Api(
        requests: [
          {'id': 't1', 'category': 'late_delivery', 'description': 'Where is it?', 'status': 'in_progress'},
          {'id': 't2', 'category': 'something_new', 'description': 'Hello', 'status': 'open'},
        ],
      );
      await _open(tester, api, '/support');
      expect(find.text('It came late'), findsOneWidget);
      expect(find.text('Your question'), findsOneWidget);
      await _tap(tester, find.text('It came late'));
      expect(find.text('Where is it?'), findsOneWidget);
      expect(find.text('Send'), findsNothing); // nothing says that they may
      expect(find.byType(OutlinedButton), findsNothing);
      await _close(tester);
    });
  });

  group('the page of a request', () {
    testWidgets('has its photos, which only the customer can load', (tester) async {
      final api = _Api(
        requests: [
          _request(more: {'photos': 2}),
        ],
      );
      await _open(tester, api, '/support/t1');
      expect(api.reads, containsAll(['photo t1/0', 'photo t1/1']));
      expect(find.byType(PhotoThumb), findsNWidgets(2));
      await _tap(tester, find.byType(PhotoThumb).first);
      expect(find.byType(InteractiveViewer), findsOneWidget);
      expect(find.text('Photo 1 of 2'), findsOneWidget);
      final close = tester.widget<IconButton>(find.widgetWithIcon(IconButton, Icons.close_rounded)).onPressed!;
      close();
      close();
      await _wait(tester);
      expect(find.byType(InteractiveViewer), findsNothing);
      expect(find.byType(RequestScreen), findsOneWidget, reason: 'the second press closes nothing else');

      final semantics = tester.ensureSemantics();
      await tester.pump();
      tester.semantics.tap(find.semantics.byLabel('Photo 2 of 2'));
      await _wait(tester);
      expect(find.byType(InteractiveViewer), findsOneWidget, reason: 'with a screen reader too');
      semantics.dispose();
      await _close(tester);
    });

    testWidgets('leads to its order, or says which payment it is about', (tester) async {
      final api = _Api(requests: [_request()]);
      await _open(tester, api, '/support/t1');
      expect(find.textContaining('Payment'), findsNothing);
      await _tap(tester, find.text('Order #AP3YAH · Jollof Junction'));
      expect(find.text('ORDER o1'), findsOneWidget);
      await _close(tester);

      api.requests = [
        _request(
          more: {
            'order_id': null,
            'order_code': null,
            'restaurant_name': null,
            'lines': <Object>[],
            'category': 'payment',
            'category_label': 'Payment or refund',
            'payment_reference': 'YC-ABC123',
          },
        ),
      ];
      await _open(tester, api, '/support/t1');
      expect(find.text('Payment YC-ABC123'), findsOneWidget);
      expect(find.textContaining('Order #'), findsNothing);
      await _close(tester);
    });

    testWidgets('a photo that did not load can be tried again', (tester) async {
      final api = _FirstPhotoFails(
        requests: [
          _request(more: {'photos': 1}),
        ],
      );
      await _open(tester, api, '/support/t1');
      expect(find.byType(PhotoThumb), findsNothing);
      await _tap(tester, find.byTooltip('Photo 1 of 1 did not load. Try again'));
      expect(find.byType(PhotoThumb), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a reply is sent once, and is there', (tester) async {
      final api = _Api(requests: [_request()])
        ..then = _request(
          more: {
            'updated_at': '2099-01-08T18:00:00Z',
            'messages': [
              {'at': '2099-01-08T18:00:00Z', 'from': 'customer', 'text': 'It was two drinks'},
            ],
          },
        );
      await _open(tester, api, '/support/t1');
      await _press(tester, 'Send');
      expect(find.text('Write a few words first'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Write to our team'), 'It was two drinks');
      await _press(tester, 'Send');
      expect(api.sent, ['reply: It was two drinks']);
      expect(find.text('It was two drinks'), findsOneWidget); // in the conversation, not in the box any more
      expect(tester.widget<TextField>(find.byType(TextField)).controller!.text, isEmpty);
      await _close(tester);
    });

    testWidgets('a reply that is refused stays, with the reason', (tester) async {
      final api = _Api(requests: [_request()]);
      await _open(tester, api, '/support/t1');
      await tester.enterText(find.widgetWithText(TextField, 'Write to our team'), 'Hello?');
      api
        ..refusal = ApiException(409, 'invalid_transition', 'This ticket is full. Please open a new one')
        ..requests = [
          _request(more: {'can': <String, bool>{}, 'updated_at': '2099-01-08T19:00:00Z'}),
        ];
      await _press(tester, 'Send');
      expect(find.text('This ticket is full. Please open a new one'), findsOneWidget);
      expect(find.byType(TextField), findsNothing); // the server does not take one any more
      expect(find.text('Hello?'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a reply whose answer got lost is not asked for again', (tester) async {
      final api = _Api(requests: [_request()])
        ..answerLost = true
        ..then = _request(
          more: {
            'updated_at': '2099-01-08T18:00:00Z',
            'messages': [
              {'at': '2099-01-08T18:00:00Z', 'from': 'customer', 'text': 'Are you there?'},
            ],
          },
        );
      await _open(tester, api, '/support/t1');
      await tester.enterText(find.widgetWithText(TextField, 'Write to our team'), 'Are you there?');
      await _press(tester, 'Send');
      expect(find.text('Are you there?'), findsOneWidget);
      expect(tester.widget<TextField>(find.byType(TextField)).controller!.text, isEmpty);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });

    testWidgets('a photo can be added; one that fails is tried again or left out', (tester) async {
      final api = _Api(requests: [_request()])
        ..photosFail = 2
        ..then = _request(more: {'photos': 1, 'updated_at': '2099-01-08T18:00:00Z'});
      await _open(tester, api, '/support/t1');
      await _tap(tester, find.text('Add a photo'));
      await _tap(tester, find.text('Take a photo'));
      expect(find.text('Take a photo'), findsNothing, reason: 'the question is closed');
      expect(find.text(_noConnection), findsOneWidget);
      await _press(tester, 'Try again');
      expect(find.text(_noConnection), findsOneWidget);
      await _press(tester, 'Try again');
      expect(api.sent.last, 'photo for t1');
      expect(find.byType(PhotoThumb), findsOneWidget);
      expect(find.text('Try again'), findsNothing);

      api.photosFail = 1;
      await _tap(tester, find.text('Add a photo'));
      await _tap(tester, find.text('Choose from my phone'));
      await _tap(tester, find.text('Leave it out'));
      expect(find.text(_noConnection), findsNothing);
      expect(find.text('Add a photo'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a photo that comes when its question is closing leaves the page where it is', (tester) async {
      final api = _Api(requests: [_request()]);
      await _open(tester, api, '/support/t1');
      await _tap(tester, find.text('Add a photo'));
      _photos.busy = Completer();
      await _tap(tester, find.text('Take a photo'));
      await tester.tapAt(const Offset(200, 20)); // beside the sheet: it goes
      await tester.pump(const Duration(milliseconds: 50));
      _photos.busy!.complete();
      await _wait(tester);
      expect(find.byType(RequestScreen), findsOneWidget);
      expect(find.text('Take a photo'), findsNothing);
      expect(api.sent, ['photo for t1'], reason: 'they took it');
      await _close(tester);
    });

    testWidgets('"This is not solved: ask a manager", with or without words', (tester) async {
      final can = {'reply': true, 'photo': true, 'escalate': true, 'reopen': false, 'rate': false};
      final api = _Api(
        requests: [
          _request(more: {'can': can}),
        ],
      );
      await _open(tester, api, '/support/t1');
      await _tap(tester, find.text('This is not solved: ask a manager'));
      api.refusal = ApiException(409, 'invalid_transition', 'A senior member of our team has your request already');
      await tester.enterText(find.widgetWithText(TextField, 'What is still wrong? (optional)'), 'Nobody answers');
      await _tap(tester, find.widgetWithText(FilledButton, 'Ask a manager'));
      expect(find.text('A senior member of our team has your request already'), findsOneWidget);
      expect(find.text('Nobody answers'), findsOneWidget);
      api
        ..refusal = null
        ..then = _request(
          more: {'status_label': 'Passed on to a senior member of our team', 'updated_at': '2099-01-08T18:00:00Z'},
        );
      final yes = find.widgetWithText(FilledButton, 'Ask a manager');
      await tester.tap(yes);
      await tester.tap(yes, warnIfMissed: false);
      await _wait(tester);
      expect(api.sent, ['manager: Nobody answers', 'manager: Nobody answers']); // the refused one, and one more
      expect(find.text('Passed on to a senior member of our team'), findsOneWidget);
      expect(find.text('This is not solved: ask a manager'), findsNothing);
      await _close(tester);
    });

    testWidgets('"It is not solved" opens it again, and needs words', (tester) async {
      final api = _Api(requests: [_solved()])..then = _request(more: {'updated_at': '2099-01-08T19:00:00Z'});
      await _open(tester, api, '/support/t1');
      expect(find.text('Solved'), findsOneWidget);
      expect(find.widgetWithText(TextField, 'Write to our team'), findsNothing);
      await _tap(tester, find.text('It is not solved'));
      await _tap(tester, find.text('Open it again'));
      expect(find.text('Tell us in a few words what is still wrong'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'What is still wrong?'), 'No money came');
      await _press(tester, 'Open it again');
      expect(api.sent, ['not solved: No money came']);
      expect(find.text('Waiting for our team'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('stars for our help, once', (tester) async {
      final api = _Api(requests: [_solved()])..then = _solved(rating: 4);
      await _open(tester, api, '/support/t1');
      expect(find.text('Send rating'), findsNothing);
      await _tap(tester, find.byTooltip('4 stars'));
      await tester.enterText(find.widgetWithText(TextField, 'What can we do better? (optional)'), 'Answer sooner');
      await _press(tester, 'Send rating');
      expect(api.sent, ['4 stars: Answer sooner']);
      expect(find.text('You gave our help 4 of 5 stars. Thank you.'), findsOneWidget);
      expect(find.byTooltip('4 stars'), findsNothing);
      await _close(tester);
    });

    testWidgets('the refund says how far it is, and where the bank account goes', (tester) async {
      final api = _Api(
        requests: [
          _request(
            more: {
              'refund': {
                'id': 'f1',
                'amount_kobo': 550000,
                'status': 'needs_details',
                'text':
                    'The bank could not tell which account you paid from. Add your bank account, and we send it there.',
              },
            },
          ),
        ],
      );
      await _open(tester, api, '/support/t1');
      expect(find.text('Refund of ₦5,500'), findsOneWidget);
      expect(find.text('Waiting for you'), findsOneWidget);
      await _tap(tester, find.text('Add bank details'));
      expect(find.text('ORDER o1'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('looks again by itself until it is solved', (tester) async {
      final api = _Api(requests: [_request()]);
      await _open(tester, api, '/support/t1');
      int reads() => api.reads.where((r) => r == 'request t1').length;
      expect(reads(), 1);
      api.requests = [_solved()];
      await _wait(tester, const Duration(seconds: 31));
      expect(reads(), 2);
      expect(find.text('We sent your money back.'), findsOneWidget);
      await _wait(tester, const Duration(minutes: 2));
      expect(reads(), 2, reason: 'it is over');
      await _close(tester);
    });
  });

  testWidgets('a photo is made smaller on the phone before it is sent', (tester) async {
    const picker = MethodChannel('plugins.flutter.io/image_picker');
    final asked = <Map<Object?, Object?>>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(picker, (call) async {
      asked.add(call.arguments as Map<Object?, Object?>);
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(picker, null));
    for (final from in PhotoFrom.values) {
      expect(await PhonePhotos().pick(from), isNull);
    }
    expect(asked.map((a) => a['source']), [0, 1]); // the camera, the gallery
    for (final a in asked) {
      expect([a['maxWidth'], a['maxHeight'], a['imageQuality']], [1600, 1600, 75]);
    }
  });

  testWidgets('everything fits on a small phone with large letters, and can be pressed', (tester) async {
    final semantics = tester.ensureSemantics();
    const phone = Size(360, 640);
    Future<void> check(String what) async {
      expect(tester.takeException(), isNull, reason: what);
      expect(namesCutOff(tester), isEmpty, reason: what);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline), reason: what);
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline), reason: what);
    }

    for (final brightness in Brightness.values) {
      var api = _Api()
        ..then = _request()
        ..photosFail = 1;
      await _open(tester, api, '/support/new?order=o1', phone: phone, letters: 1.6, brightness: brightness);
      await check('what is wrong');
      await _tap(tester, find.text('Something is missing'));
      await _tap(tester, find.text('3 × Chapman'));
      await _tap(tester, find.byTooltip('Add one'));
      await check('which things');
      await _tap(tester, find.text('Next'));
      for (var n = 0; n < 3; n++) {
        await _tap(tester, find.text('Take a photo'));
      }
      await check('photos');
      await _tap(tester, find.text('Next'));
      await check('words');
      await _tap(tester, find.text('Send to our team'));
      await check('sent');
      await _close(tester);

      await _open(tester, _Api(), '/support/new', phone: phone, letters: 1.6, brightness: brightness);
      await check('which order');
      await _tap(tester, find.text('It is not about an order'));
      await _tap(tester, find.text('Payment or refund'));
      await _tap(tester, find.text('Go on without a photo'));
      await check('the reference of a payment');
      await _close(tester);

      final can = {'reply': true, 'photo': true, 'escalate': true, 'reopen': true, 'rate': true};
      api =
          _Api(
              requests: [
                _request(
                  more: {
                    'photos': 4,
                    'can': can,
                    'status': 'in_progress',
                    'refund': {
                      'id': 'f1',
                      'amount_kobo': 1234567,
                      'status': 'needs_details',
                      'text': 'Add your bank account.',
                    },
                  },
                ),
              ],
            )
            ..news = [
              {
                'id': 'n1',
                'kind': 'support',
                'data': {'ticket_id': 't1'},
                'read_at': null,
              },
            ];
      await _open(tester, api, '/support', phone: phone, letters: 1.6, brightness: brightness);
      await check('Support');
      await tester.scrollUntilVisible(find.text('New answer'), 100, scrollable: find.byType(Scrollable).first);
      await check('your requests');
      await _close(tester);

      await _open(tester, api, '/support/t1', phone: phone, letters: 1.6, brightness: brightness);
      await check('a request');
      await _tap(tester, find.byTooltip('5 stars'));
      await check('stars');
      await _tap(tester, find.text('This is not solved: ask a manager'));
      await check('a manager');
      await _close(tester);
    }
    semantics.dispose();
  });
}

class _FirstPhotoFails extends _Api {
  _FirstPhotoFails({super.requests});
  bool _failed = false;

  @override
  Future<Uint8List> ticketPhoto(String id, int number) {
    if (_failed) return super.ticketPhoto(id, number);
    _failed = true;
    throw ApiException(0, 'network_error', _noConnection);
  }
}
