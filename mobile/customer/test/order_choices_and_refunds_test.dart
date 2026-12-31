import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/orders/orders_screen.dart';
import 'package:gud_meal_customer/features/support/request_screen.dart';
import 'package:gud_meal_customer/providers.dart';

/// The rest of an order's page: what is sold out and waits for the customer's choice (ADR-0046), what goes back to them
/// (ADR-0041), the rider's photo, their request to our team and why they cancel. The answers are shortened ones of the
/// server, with made-up people and numbers.

const _noConnection = "We couldn't reach Yummy Chops. Check your connection and try again.";

String _in(Duration time) => DateTime.now().toUtc().add(time).toIso8601String();

/// "Chapman is sold out": the shop offers Moi Moi, and waits for an answer.
Map<String, dynamic> _question({
  String id = 'c1',
  String text = '2 × Chapman is sold out at Jollof Junction. They offer 2 × Moi Moi instead.',
  Map<String, int> choices = const {'accept': 210750, 'remove': 526875, 'cancel_order': 1772000},
  Duration left = const Duration(minutes: 7, seconds: 30),
  Map<String, dynamic> more = const {},
}) => {
  'id': id,
  'item_id': 'drink-0',
  'name': 'Chapman',
  'options': <String>[],
  'quantity': 2,
  'replacement': {
    'item_id': 'moimoi',
    'name': 'Moi Moi',
    'quantity': 2,
    'line_total_kobo': 300000,
    'selection_labels': <String>[],
  },
  'allergies': <String>[],
  'note': null,
  'state': 'waiting',
  'asked_at': _in(left - const Duration(minutes: 8)),
  'answer_by': _in(left),
  'answered_at': null,
  'answered_by': null,
  'refund_kobo': 0,
  'text': text,
  'choices': [
    for (final MapEntry(key: answer, value: back) in choices.entries) {'answer': answer, 'refund_kobo': back},
  ],
  ...more,
};

Map<String, dynamic> _decided(String state, String text, {String id = 'c1', int back = 0}) => {
  ..._question(id: id, text: text, choices: const {}),
  'state': state,
  'refund_kobo': back,
};

const _chose = 'You chose 2 × Moi Moi instead of 2 × Chapman. ₦2,107.50 goes back to you.';
const _leftOut = '2 × Chapman was sold out and is off your order. ₦5,268.75 goes back to you.';

Map<String, dynamic> _order(
  String status, {
  int step = 2,
  String label = 'Restaurant accepted',
  Set<String> may = const {},
  Map<String, dynamic> more = const {},
}) => {
  'id': 'o1',
  'short_code': 'AP3YAH',
  'vertical': 'food',
  'status': status,
  'restaurant_name': 'Jollof Junction',
  'fulfillment': 'delivery',
  'lines': [
    {'item_id': 'jollof', 'name': 'Party Jollof Rice', 'quantity': 2, 'line_total_kobo': 1100000},
    {'item_id': 'drink-0', 'name': 'Chapman', 'quantity': 2, 'line_total_kobo': 500000},
  ],
  'breakdown': {'subtotal_kobo': 1600000, 'delivery_fee_kobo': 80000, 'total_kobo': 1772000},
  'payment': {'provider': 'local_sandbox', 'status': 'paid'},
  'progress': {'step': step, 'total_steps': 5, 'label': label},
  'actions': {for (final action in may) action: true},
  'changes': <Object>[],
  ...more,
};

Map<String, dynamic> _asking([List<Map<String, dynamic>>? questions]) => _order(
  'restaurant_accepted',
  may: {'report_problem'},
  more: {
    'changes': questions ?? [_question()],
    'cancel_note': 'You can still cancel it when you answer about Chapman.',
  },
);

final _accepted = _order(
  'preparing',
  label: 'Preparing your food',
  more: {
    'changes': [_decided('accepted', _chose, back: 210750)],
  },
);

final _calledOff = _order(
  'refund_pending',
  step: -1,
  label: 'Refund pending',
  may: {'reorder', 'report_problem'},
  more: {
    'changes': [_decided('order_cancelled', 'Chapman was sold out, and the order was cancelled.')],
    'cancellation': {'by': 'customer', 'text': 'You cancelled this order because Chapman was sold out.'},
  },
);

final _completed = _order('completed', step: 5, label: 'Completed', may: {'reorder', 'report_problem', 'not_received'});
final _unpaid = _order(
  'pending_payment',
  step: 0,
  label: 'Awaiting payment',
  may: {'pay', 'cancel'},
  more: {
    'payment': {'provider': 'local_sandbox', 'status': 'pending'},
  },
);

const _refundWords = {
  'reviewing': 'We are checking this refund, and tell you as soon as it is decided.',
  'on_the_way': 'Sent on 25 December. It goes back to the card you paid with. Your bank can take up to 10 working days to show it.',
  'needs_details': 'The bank could not tell which account you paid from. Add your bank account, and we send it there.',
  'paid_back':
      'Paid back on 25 December to the card you paid with. Your bank can take up to 10 working days to show it.',
  'declined': 'We looked into it and could not approve this refund. Message us from Help if you have questions.',
};

Map<String, dynamic> _refund(String status, {String id = 'f1', int amount = 550000, String? text}) => {
  'id': id,
  'amount_kobo': amount,
  'status': status,
  'text': text ?? _refundWords[status] ?? 'Something new.',
  'destination': 'the card you paid with',
  'parts': {'food': amount},
  'requested_at': '2026-12-25T17:45:43Z',
  'completed_at': null,
};

Map<String, dynamic> _request({
  String id = 't1',
  String reference = 'HELP-6XMF9A',
  String orderId = 'o1',
  Map<String, dynamic> more = const {},
}) => {
  'id': id,
  'reference': reference,
  'order_id': orderId,
  'order_code': 'AP3YAH',
  'restaurant_name': 'Jollof Junction',
  'category': 'missing_item',
  'category_label': 'Something is missing',
  'description': 'The drink was not in the bag.',
  'lines': [
    {'line': 0, 'name': 'Chapman', 'quantity': 1},
  ],
  'photos': 0,
  'status': 'open',
  'status_label': 'Waiting for our team',
  'resolution': null,
  'messages': <Object>[],
  'created_at': '2099-01-08T17:45:53Z',
  'refund': null,
  'answer_text': 'We aim to answer within 24 hours.',
  'can': {'reply': true, 'photo': true, 'escalate': false, 'reopen': false, 'rate': false},
  ...more,
};

/// One white dot.
final _dot = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==',
);

class _Api extends GudMealApi {
  _Api(this.now) : super(baseUrl: 'http://fake', token: () async => 't');

  /// The order as it is, and what becomes of it when the server does what they ask.
  Map<String, dynamic> now;
  Map<String, dynamic>? then;
  List<Map<String, dynamic>> money = const [];
  List<Map<String, dynamic>>? moneyThen;
  List<Map<String, dynamic>> requests = const [];

  bool offline = false;
  final down = <String>{};

  /// The connection goes after the server has done it: nobody hears the answer.
  bool answerLost = false;
  ApiException? refusal;

  final reads = <String>[];
  final sent = <Object>[];

  Future<T> _read<T>(String what, T Function() answer) async {
    reads.add(what);
    await Future<void>.delayed(const Duration(milliseconds: 50));
    if (offline || down.contains(what)) throw ApiException(0, 'network_error', _noConnection);
    return answer();
  }

  Future<T> _do<T>(Object what, T Function() answer) async {
    sent.add(what);
    await Future<void>.delayed(const Duration(milliseconds: 50));
    if (offline) throw ApiException(0, 'network_error', _noConnection);
    if (refusal != null) throw refusal!;
    now = then ?? now;
    money = moneyThen ?? money;
    if (answerLost) throw ApiException(0, 'network_error', _noConnection);
    return answer();
  }

  @override
  Future<Order> order(String id) => _read('order', () => Order.fromJson(now));
  @override
  Future<List<Order>> myOrders() => _read('list', () => [Order.fromJson(now)]);
  @override
  Future<OrderSummary> orderSummary() async => const OrderSummary();
  @override
  Future<List<OrderEvent>> orderEvents(String id) async => const [];
  @override
  Future<String?> deliveryCode(String id) async => null;
  @override
  Future<List<PersonalNotice>> notices(String app) async => const [];
  @override
  Future<List<CustomerRefund>> refunds(String orderId) =>
      _read('refunds', () => money.map(CustomerRefund.fromJson).toList());
  @override
  Future<List<MyTicket>> myTickets({String? role}) => _read('requests', () => requests.map(MyTicket.fromJson).toList());
  @override
  Future<MyTicket> ticket(String id) =>
      _read('request $id', () => MyTicket.fromJson(requests.firstWhere((r) => r['id'] == id)));
  @override
  Future<Uint8List> orderPhoto(String orderId) => _read('photo', () => _dot);
  @override
  Future<List<BankOption>> banks() => _read(
    'banks',
    () => const [
      BankOption(code: '044', name: 'Access Bank'),
      BankOption(code: '058', name: 'Guaranty Trust Bank', also: ['GTB', 'GTBank']),
      BankOption(code: '50211', name: 'Kuda Bank'),
    ],
  );

  @override
  Future<Order> answerChange(String orderId, String changeId, String answer) =>
      _do('$changeId $answer', () => Order.fromJson(now));
  @override
  Future<Order> cancel(String id, {String? reason}) => _do('cancel: $reason', () => Order.fromJson(now));
  @override
  Future<Order> dispute(String id, {String? reason}) => _do('not received: $reason', () => Order.fromJson(now));
  @override
  Future<RefundAccount> refundBankDetails(
    String orderId,
    String refundId, {
    required String bankCode,
    required String accountNumber,
    bool confirm = false,
  }) {
    RefundAccount answer() => RefundAccount(
      bankName: 'Kuda Bank',
      accountName: 'ADA TEST',
      sent: confirm,
      refund: confirm ? CustomerRefund.fromJson((moneyThen ?? money).first) : null,
    );
    final what = (refundId, bankCode, accountNumber, confirm);
    if (confirm) return _do(what, answer);
    sent.add(what);
    return _read('account', () => refusal == null ? answer() : throw refusal!);
  }
}

/// The page on a phone that is high enough to see all of it, unless [phone] says how big it is. [letters]: how large its
/// owner has set them.
Future<ProviderContainer> _open(
  WidgetTester tester,
  _Api api, {
  Widget page = const OrderScreen(id: 'o1'),
  Size phone = const Size(400, 3000),
  double letters = 1,
  Brightness brightness = Brightness.light,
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
              path: '/support/:id',
              builder: (_, s) => Scaffold(body: Text('REQUEST ${s.pathParameters['id']}')),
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

/// Longer than the page waits before it reads the order again.
const _nextRead = Duration(seconds: 6);

/// Pressed again before the screen has changed.
Future<void> _tapTwice(WidgetTester tester, Finder button) async {
  await tester.tap(button);
  await tester.tap(button, warnIfMissed: false);
  await _wait(tester);
}

/// The page goes, and its timers with it, before the test ends.
Future<void> _close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

Finder _button(String text) => find.ancestor(of: find.text(text), matching: find.bySubtype<ButtonStyleButton>());
bool _works(WidgetTester tester, String text) => tester.widget<ButtonStyleButton>(_button(text)).enabled;

void main() {
  group('something is sold out', () {
    testWidgets('the question comes first, with what the shop says, what they can’t eat and what comes back', (
      tester,
    ) async {
      final question = _question(
        more: {
          'note': 'The Chapman mix is finished',
          'allergies': ['egg', 'fish'],
          'replacement': {
            'item_id': 'moimoi',
            'name': 'Moi Moi',
            'quantity': 2,
            'line_total_kobo': 300000,
            'selection_labels': ['Size: Large', 'With fish'],
          },
        },
      );
      final api = _Api(_asking([question]));
      await _open(tester, api);
      for (final text in [
        'Please choose',
        '2 × Chapman is sold out at Jollof Junction. They offer 2 × Moi Moi instead.',
        'Moi Moi: Size: Large · With fish',
        'The shop says: The Chapman mix is finished',
        'Contains or may contain: egg, fish',
        'Please choose until ${formatLocalWhen(DateTime.parse(question['answer_by'] as String))} · 8 minutes left',
        'Take the Moi Moi',
        '₦2,107.50 back',
        'Leave it out',
        '₦5,268.75 back',
        'Cancel the order',
        '₦17,720 back',
      ]) {
        expect(find.text(text), findsOneWidget, reason: text);
      }
      expect(
        tester.getTopLeft(find.text('Please choose')).dy,
        lessThan(tester.getTopLeft(find.text('Restaurant accepted')).dy),
      );
      final allergy = tester.widget<Text>(find.text('Contains or may contain: egg, fish'));
      expect(allergy.style?.color, buildGudMealTheme(Brightness.light).colorScheme.error);
      expect(find.text('You can still cancel it when you answer about Chapman.'), findsOneWidget);
      expect(find.text('It is the only thing left in your order.'), findsNothing);

      await tester.pump(const Duration(seconds: 90)); // the minutes go by the clock of the phone, not by this one
      expect(find.textContaining('minutes left'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('one press is one answer, and what became of it is said in the same place and under the things', (
      tester,
    ) async {
      final api = _Api(_asking())..then = _accepted;
      await _open(tester, api);
      await tester.tap(find.text('Take the Moi Moi'));
      await tester.tap(find.text('Take the Moi Moi'), warnIfMissed: false);
      await tester.tap(find.text('Leave it out'), warnIfMissed: false);
      await tester.pump(const Duration(milliseconds: 10));
      expect(find.text('Sending…'), findsOneWidget);
      expect(_works(tester, 'Leave it out'), isFalse);
      await _wait(tester);
      expect(api.sent, ['c1 accept']);
      expect(find.text('Please choose'), findsNothing);
      expect(find.text('Take the Moi Moi'), findsNothing);
      expect(find.text(_chose), findsNWidgets(2));
      expect(
        tester.getTopLeft(find.text(_chose).first).dy,
        lessThan(tester.getTopLeft(find.text('Preparing your food')).dy),
      );
      expect(tester.getTopLeft(find.text(_chose).last).dy, greaterThan(tester.getTopLeft(find.text('2 × Chapman')).dy));
      await _close(tester);

      // Opened later: it is no news any more, and stays with the things of the order.
      await _open(tester, _Api(_accepted));
      expect(find.text(_chose), findsOneWidget);
      await _close(tester);
    });

    testWidgets('cancelling everything is asked once more', (tester) async {
      final api = _Api(_asking())..then = _calledOff;
      await _open(tester, api);
      await _tapTwice(tester, find.text('Cancel the order'));
      expect(find.text('Cancel the whole order?'), findsOneWidget);
      expect(
        find.text('Everything in order #AP3YAH will be cancelled, and ₦17,720 is paid back. This cannot be undone.'),
        findsOneWidget,
      );
      expect(find.text('Sending…'), findsNothing, reason: 'nothing is sent before they say yes');
      await tester.tap(find.text('Go back'));
      await _wait(tester);
      expect(api.sent, isEmpty);
      expect(_works(tester, 'Leave it out'), isTrue);

      await tester.tap(find.text('Cancel the order'));
      await _wait(tester);
      // Nothing holds up the second press of a screen reader: only the question closes, not the order under it.
      final yes = tester.widget<FilledButton>(find.byKey(const ValueKey('confirm-cancel-all'))).onPressed!;
      yes();
      yes();
      await _wait(tester);
      expect(api.sent, ['c1 cancel_order']);
      expect(find.byType(OrderScreen), findsOneWidget);
      expect(find.text('Refund pending'), findsOneWidget);
      expect(find.text('You cancelled this order because Chapman was sold out.'), findsOneWidget);
      expect(find.text('Chapman was sold out, and the order was cancelled.'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('two questions: one answer at a time, and the other one stays', (tester) async {
      final malt = _question(
        id: 'c2',
        text: 'Malt drink is sold out at Jollof Junction.',
        choices: {'remove': 105375, 'cancel_order': 1772000},
        more: {'name': 'Malt drink', 'replacement': null},
      );
      final api = _Api(_asking([_question(), malt]))
        ..then = _asking([
          _decided('removed', _leftOut, back: 526875),
          {
            ...malt,
            'choices': [
              {'answer': 'cancel_order', 'refund_kobo': 1245125},
            ],
          },
        ]);
      await _open(tester, api);
      expect(find.text('Please choose'), findsNWidgets(2));
      expect(find.text('Take the Moi Moi'), findsOneWidget);
      await tester.tap(find.text('Leave it out').first);
      await tester.tap(find.text('Leave it out').last, warnIfMissed: false);
      await _wait(tester);
      expect(api.sent, ['c1 remove']);
      expect(find.text(_leftOut), findsNWidgets(2));
      expect(find.text('Please choose'), findsOneWidget);
      expect(find.text('Leave it out'), findsNothing);
      expect(find.text('₦12,451.25 back'), findsOneWidget, reason: 'what the server says since the first answer');
      expect(find.text('It is the only thing left in your order.'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('somebody else was faster: it says so, and what became of it', (tester) async {
      final api = _Api(_asking())
        ..refusal = ApiException(409, 'already_decided', 'This is decided already: Chapman is replaced', const {
          'state': 'accepted',
        });
      await _open(tester, api);
      api.down.add('order');
      await tester.tap(find.text('Leave it out'));
      await _wait(tester);
      expect(find.text('This is decided already: Chapman is replaced'), findsOneWidget);
      api
        ..down.clear()
        ..now = _accepted;
      await _wait(tester, _nextRead);
      expect(find.text('This is decided already: Chapman is replaced'), findsNothing);
      expect(find.text('Please choose'), findsNothing);
      expect(find.text(_chose), findsNWidgets(2));
      await _close(tester);
    });

    testWidgets('without a connection the question stays and can be answered again', (tester) async {
      final api = _Api(_asking());
      await _open(tester, api);
      api.offline = true;
      await tester.tap(find.text('Leave it out'));
      await _wait(tester);
      // Under the question, and with the note that the page could not be read again.
      expect(find.text(_noConnection), findsNWidgets(2));
      expect(_works(tester, 'Take the Moi Moi'), isTrue);
      expect(find.text('Leave it out'), findsOneWidget);

      api
        ..offline = false
        ..then = _asking([_decided('removed', _leftOut, back: 526875)]);
      await tester.tap(find.text('Leave it out'));
      await _wait(tester);
      expect(api.sent, ['c1 remove', 'c1 remove']);
      expect(find.text(_noConnection), findsNothing);
      expect(find.text(_leftOut), findsNWidgets(2));
      await _close(tester);
    });

    testWidgets('the answer got lost: the page finds out by itself what became of it', (tester) async {
      final api = _Api(_asking())
        ..then = _accepted
        ..answerLost = true;
      await _open(tester, api);
      await tester.tap(find.text('Take the Moi Moi'));
      await _wait(tester);
      expect(api.sent, ['c1 accept']);
      expect(find.text(_chose), findsNWidgets(2));
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });

    testWidgets('a phone with a wrong clock can answer all the same: only the server knows when it is over', (
      tester,
    ) async {
      for (final left in const [Duration(minutes: -20), Duration(hours: 5)]) {
        final question = _question(left: left);
        if (!left.isNegative) question['asked_at'] = _in(left - const Duration(minutes: 8));
        final api = _Api(_asking([question]))..then = _accepted;
        await _open(tester, api);
        final until = formatLocalWhen(DateTime.parse(question['answer_by'] as String));
        expect(find.text('Please choose until $until'), findsOneWidget, reason: 'no minutes that can’t be true');
        await tester.tap(find.text('Take the Moi Moi'));
        await _wait(tester);
        expect(api.sent, ['c1 accept']);
        await _close(tester);
      }
    });

    testWidgets('an answer that this app does not know, and one without a time or words, break nothing', (
      tester,
    ) async {
      final api = _Api(
        _asking([
          {
            'id': 'c1',
            'state': 'waiting',
            'text': 'Chapman is sold out.',
            'choices': [
              {'answer': 'call_me'},
              {'answer': 'accept', 'refund_kobo': 0}, // nothing is offered
              {'answer': 'remove'},
            ],
          },
          {'id': 'c2', 'state': 'something new'},
        ]),
      );
      await _open(tester, api);
      expect(find.text('Chapman is sold out.'), findsOneWidget);
      expect(find.text('Leave it out'), findsOneWidget);
      expect(find.textContaining('Take the'), findsNothing);
      expect(find.textContaining('until'), findsNothing);
      expect(find.textContaining(' back'), findsNothing);
      await _close(tester);
    });

    testWidgets('a question that comes while they read further down brings them to it', (tester) async {
      final api = _Api({..._asking([]), 'cancel_note': null});
      await _open(tester, api, phone: const Size(360, 320));
      await tester.drag(find.byType(SingleChildScrollView), const Offset(0, -2000));
      await tester.pumpAndSettle();
      expect(tester.getTopLeft(find.text('Restaurant accepted')).dy, isNegative);
      api.now = _asking();
      await _wait(tester, _nextRead);
      expect(tester.getTopLeft(find.text('Please choose')).dy, inInclusiveRange(0, 200));
      await _close(tester);
    });

    testWidgets('the list of orders marks it', (tester) async {
      final api = _Api(_asking());
      await _open(tester, api, page: const OrdersScreen());
      expect(find.text('Please choose'), findsOneWidget);
      api.now = _accepted;
      await _wait(tester, ordersRefreshInterval);
      expect(find.text('Please choose'), findsNothing);
      await _close(tester);
    });
  });

  group('refunds', () {
    testWidgets("each has the server's words, and a mark that says how far it is", (tester) async {
      const marks = {
        'reviewing': 'Being checked',
        'on_the_way': 'On its way',
        'needs_details': 'Waiting for you',
        'paid_back': 'Paid back',
        'declined': 'Not approved',
      };
      final api = _Api(_calledOff)
        ..money = [
          for (final (i, status) in marks.keys.indexed) _refund(status, id: 'f$i', amount: 100000 * (i + 1)),
          _refund('from_the_future', id: 'f9', amount: 990000),
        ];
      await _open(tester, api);
      for (final MapEntry(key: status, value: mark) in marks.entries) {
        expect(find.text(_refundWords[status]!), findsOneWidget);
        expect(find.text(mark), findsOneWidget);
      }
      expect(find.text('Refund of ₦1,000'), findsOneWidget);
      expect(find.text('Refund of ₦9,900'), findsOneWidget);
      expect(find.text('Something new.'), findsOneWidget);
      expect(find.text('Add bank details'), findsOneWidget);
      // Right under the state of the order.
      expect(
        tester.getTopLeft(find.text('Refund of ₦1,000')).dy,
        lessThan(tester.getTopLeft(find.text('2 × Party Jollof Rice')).dy),
      );
      await _close(tester);
    });

    testWidgets('the bank account: whose it is comes first, and only after a yes it is sent', (tester) async {
      final api = _Api(_calledOff)..money = [_refund('needs_details')];
      await _open(tester, api);
      await tester.tap(find.text('Add bank details'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Check the account'));
      await tester.pumpAndSettle();
      expect(find.text('Choose your bank'), findsOneWidget);
      expect(find.text('Enter the 10 digits of your account number'), findsOneWidget);

      await tester.tap(find.text('Bank'));
      await _wait(tester);
      expect(find.text('Access Bank'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Search for your bank'), 'zenth');
      await tester.pump();
      expect(find.text('No bank with this name. Try its full name.'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Search for your bank'), 'gtb');
      await tester.pump();
      expect(find.text('Guaranty Trust Bank'), findsOneWidget, reason: 'nobody calls it by its full name');
      expect(find.text('Access Bank'), findsNothing);
      await tester.enterText(find.widgetWithText(TextField, 'Search for your bank'), ' bank KUDA');
      await tester.pump();
      expect(find.text('Access Bank'), findsNothing);
      await _tapTwice(tester, find.text('Kuda Bank'));
      expect(find.text('Where should we send it?'), findsOneWidget, reason: 'only the list of banks is closed');
      expect(find.text('Kuda Bank'), findsOneWidget);
      expect(find.text('Choose your bank'), findsNothing);

      await tester.enterText(find.widgetWithText(TextField, 'Account number'), '012345678');
      await tester.tap(find.text('Check the account'));
      await _wait(tester);
      expect(api.sent, isEmpty, reason: 'nine digits');
      await tester.enterText(find.widgetWithText(TextField, 'Account number'), '01 2345-6789 123');
      await _tapTwice(tester, find.text('Check the account'));
      expect(api.sent, [('f1', '50211', '0123456789', false)]);
      expect(find.text('Is this your account?'), findsOneWidget);
      expect(find.text('ADA TEST'), findsOneWidget);
      expect(find.text('Kuda Bank'), findsOneWidget);
      expect(find.text('0123456789'), findsOneWidget);
      expect(find.text('We send ₦5,500 to this account.'), findsOneWidget);

      // Not theirs: what they typed is still there, and another account needs another check.
      await tester.tap(find.text('No, change it'));
      await _wait(tester);
      expect(find.text('Is this your account?'), findsNothing);
      await tester.enterText(find.widgetWithText(TextField, '0123456789'), '0123456780');
      await tester.tap(find.text('Check the account'));
      await _wait(tester);
      expect(api.sent.last, ('f1', '50211', '0123456780', false));

      const words = 'Paid back on 25 December to your account at Kuda Bank ••••6780.';
      api.moneyThen = [_refund('paid_back', text: words)];
      await _tapTwice(tester, find.text('Yes, send it there'));
      expect(api.sent.last, ('f1', '50211', '0123456780', true));
      expect(api.sent, hasLength(3));
      expect(find.text('Is this your account?'), findsNothing);
      expect(find.text('Sent'), findsOneWidget);
      expect(find.text(words), findsOneWidget);
      expect(find.text('Add bank details'), findsNothing);
      await _close(tester);
    });

    testWidgets('sent, but the list can’t be read again: the card has the news all the same', (tester) async {
      final api = _Api(_calledOff)..money = [_refund('needs_details')];
      await _open(tester, api);
      await _toTheQuestion(tester);
      api
        ..moneyThen = [_refund('on_the_way')]
        ..down.add('refunds');
      await tester.tap(find.text('Yes, send it there'));
      await _wait(tester);
      expect(find.text(_refundWords['on_the_way']!), findsOneWidget);
      expect(find.text('Add bank details'), findsNothing);
      await _close(tester);
    });

    testWidgets('what the bank says stays with what they typed', (tester) async {
      final api = _Api(_calledOff)
        ..money = [_refund('needs_details')]
        ..refusal = ApiException(
          422,
          'validation_failed',
          'We could not find this account. Check the bank and number.',
        );
      await _open(tester, api);
      await _fillIn(tester);
      await tester.tap(find.text('Check the account'));
      await _wait(tester);
      expect(find.text('We could not find this account. Check the bank and number.'), findsOneWidget);
      expect(find.widgetWithText(TextField, '0123456789'), findsOneWidget);
      expect(find.text('Kuda Bank'), findsOneWidget);
      api.refusal = null;
      await tester.tap(find.text('Check the account'));
      await _wait(tester);
      expect(find.text('Is this your account?'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('no answer after their yes: the list says that it was sent, or the question stays', (tester) async {
      final api = _Api(_calledOff)
        ..money = [_refund('needs_details')]
        ..answerLost = true;
      await _open(tester, api);
      await _toTheQuestion(tester);
      await tester.tap(find.text('Yes, send it there')); // it never arrived
      await _wait(tester);
      expect(find.text('Is this your account?'), findsOneWidget);
      expect(find.text(_noConnection), findsOneWidget);
      api.moneyThen = [_refund('on_the_way')];
      await tester.tap(find.text('Yes, send it there')); // it arrived, but the answer did not
      await _wait(tester);
      expect(find.text('Is this your account?'), findsNothing);
      expect(find.text('Sent'), findsOneWidget);
      expect(find.text(_refundWords['on_the_way']!), findsOneWidget);
      await _close(tester);
    });

    testWidgets('they move on after the order is over, until the money is back', (tester) async {
      final api = _Api(_completed)..money = [_refund('on_the_way')];
      await _open(tester, api);
      final orders = api.reads.where((r) => r == 'order').length;
      api.money = [_refund('paid_back')];
      await _wait(tester, const Duration(seconds: 31));
      expect(find.text(_refundWords['paid_back']!), findsOneWidget);
      final reads = api.reads.where((r) => r == 'refunds').length;
      await _wait(tester, const Duration(minutes: 3));
      expect(api.reads.where((r) => r == 'refunds'), hasLength(reads));
      expect(api.reads.where((r) => r == 'order'), hasLength(orders));

      // Back in the app after a while: there may be another one.
      api.money = [...api.money, _refund('reviewing', id: 'f2', amount: 20000)];
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _wait(tester);
      expect(find.text('Refund of ₦200'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a list that can’t be read is only missed when money goes back', (tester) async {
      final api = _Api(_completed)..down.add('refunds');
      await _open(tester, api);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);

      final other = _Api(_calledOff)
        ..down.add('refunds')
        ..money = [_refund('reviewing')];
      await _open(tester, other);
      expect(find.text('Your refund'), findsOneWidget);
      expect(find.text(_noConnection), findsOneWidget);
      other.down.clear();
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text(_refundWords['reviewing']!), findsOneWidget);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });

    testWidgets('an order that is not paid yet, and an older server, have none', (tester) async {
      final api = _Api(_unpaid);
      await _open(tester, api);
      expect(api.reads, isNot(contains('refunds')));
      await _close(tester);
      await _open(tester, _OldServer(_completed));
      expect(find.text('Completed'), findsOneWidget);
      expect(find.textContaining('Refund'), findsNothing);
      await _close(tester);
    });

    testWidgets('the list of banks says what is wrong, and tries again', (tester) async {
      final api = _Api(_calledOff)
        ..money = [_refund('needs_details')]
        ..down.add('banks');
      await _open(tester, api);
      await tester.tap(find.text('Add bank details'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bank'));
      await _wait(tester);
      expect(find.text(_noConnection), findsOneWidget);
      api.down.clear();
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text('Access Bank'), findsOneWidget);
      await _close(tester);
    });
  });

  group('the photo at the door', () {
    final withPhoto = {..._completed, 'photo_at': '2099-01-08T13:38:00Z'};

    testWidgets('is only loaded when they want to see it', (tester) async {
      final semantics = tester.ensureSemantics();
      final api = _Api(withPhoto);
      await _open(tester, api);
      expect(find.text('The rider took a photo'), findsOneWidget);
      expect(find.text(formatLocalWhen(DateTime.utc(2099, 1, 8, 13, 38))), findsOneWidget);
      expect(api.reads, isNot(contains('photo')));
      await tester.tap(find.text('Show the photo'));
      await _wait(tester);
      expect(find.bySemanticsLabel('What the rider handed over'), findsOneWidget);
      await tester.tap(find.text('Hide the photo'));
      await _wait(tester);
      expect(find.bySemanticsLabel('What the rider handed over'), findsNothing);
      await tester.tap(find.text('Show the photo'));
      await _wait(tester);
      expect(api.reads.where((r) => r == 'photo'), hasLength(1), reason: 'it has it already');
      await _close(tester);
      semantics.dispose();
    });

    testWidgets('says what is wrong, and tries again', (tester) async {
      final api = _Api(withPhoto)..down.add('photo');
      await _open(tester, api);
      await tester.tap(find.text('Show the photo'));
      await _wait(tester);
      expect(find.text(_noConnection), findsOneWidget);
      api.down.clear();
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.byType(Image), findsOneWidget);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });

    testWidgets('there is nothing about it without one', (tester) async {
      await _open(tester, _Api(_completed));
      expect(find.text('The rider took a photo'), findsNothing);
      await _close(tester);
    });
  });

  group('their request to our team', () {
    testWidgets('the newest one about this order is named, and a tap opens it', (tester) async {
      final api = _Api(_completed)
        ..requests = [
          _request(id: 't3', reference: 'HELP-OTHER1', orderId: 'o2'),
          _request(id: 't2', reference: 'HELP-NEWEST'),
          _request(),
        ];
      await _open(tester, api);
      expect(find.text('Your request HELP-NEWEST'), findsOneWidget);
      expect(find.text('Waiting for our team'), findsOneWidget);
      expect(find.text('We aim to answer within 24 hours.'), findsOneWidget);
      expect(find.textContaining('HELP-OTHER1'), findsNothing);
      expect(find.textContaining('HELP-6XMF9A'), findsNothing);
      await tester.tap(find.text('Your request HELP-NEWEST'));
      await tester.pumpAndSettle();
      expect(find.text('REQUEST t2'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('also the one that the server opens after "I did not receive this order"', (tester) async {
      final api = _Api(_completed)..then = _order('disputed', step: -1, label: 'Under review', may: {'report_problem'});
      await _open(tester, api);
      expect(find.textContaining('Your request'), findsNothing);
      await tester.tap(find.text('I did not receive this order'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'Nobody came');
      api.requests = [_request()];
      await tester.tap(find.text('Yes, it did not arrive'));
      await _wait(tester);
      expect(api.sent, ['not received: Nobody came']);
      expect(find.text('Under review'), findsOneWidget);
      expect(find.text('Your request HELP-6XMF9A'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('its page has the number, how far it is, and what was written', (tester) async {
      final api = _Api(_completed)
        ..requests = [
          _request(
            more: {
              'status': 'in_progress',
              'status_label': 'Our team is on it',
              'answer_text': null,
              'messages': [
                {'at': '2099-01-08T17:50:00Z', 'from': 'team', 'text': 'Sorry! We asked for your money back.'},
                {'at': '2099-01-08T17:52:00Z', 'from': 'customer', 'text': 'Thank you.'},
              ],
              'refund': {'id': 'f1', 'amount_kobo': 550000, 'status': 'reviewing', 'text': _refundWords['reviewing']},
            },
          ),
        ];
      await _open(tester, api, page: const RequestScreen(id: 't1'));
      for (final text in [
        'Something is missing',
        'HELP-6XMF9A',
        'Order #AP3YAH · Jollof Junction',
        'Our team is on it',
        '1 × Chapman\nThe drink was not in the bag.',
        'Sorry! We asked for your money back.',
        'Thank you.',
        'Refund of ₦5,500',
        _refundWords['reviewing']!,
      ]) {
        expect(find.text(text), findsOneWidget, reason: text);
      }
      expect(find.text('You'), findsNWidgets(2));
      expect(find.text('Our team'), findsOneWidget);
      await tester.tap(find.byTooltip('Copy the number of your request'));
      await tester.pump();
      expect(find.text('Copied'), findsOneWidget);

      // It stays when it can't be read again.
      api.offline = true;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _wait(tester);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('HELP-6XMF9A'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('its page says what is wrong, and tries again', (tester) async {
      final api = _Api(_completed)
        ..requests = [
          {'id': 't1', 'category': 'payment', 'description': 'I paid twice', 'status': 'open'}, // from an older server
        ]
        ..offline = true;
      await _open(tester, api, page: const RequestScreen(id: 't1'));
      expect(find.text(_noConnection), findsOneWidget);
      api.offline = false;
      await tester.tap(find.text('Try again'));
      await _wait(tester);
      expect(find.text('I paid twice'), findsOneWidget);
      expect(find.text('Waiting for our team'), findsOneWidget);
      await _close(tester);
    });
  });

  group('cancelling asks why', () {
    Future<_Api> ask(WidgetTester tester) async {
      final api = _Api(_unpaid);
      await _open(tester, api);
      await tester.tap(find.text('Cancel order'));
      await tester.pumpAndSettle();
      expect(find.text('Order #AP3YAH will be cancelled. This cannot be undone.'), findsOneWidget);
      expect(find.text("Why? You don't have to say."), findsOneWidget);
      return api;
    }

    Future<void> confirm(WidgetTester tester) => _tapTwice(tester, find.byKey(const ValueKey('confirm-cancel-order')));

    testWidgets('one of the reasons goes to our team', (tester) async {
      final api = await ask(tester);
      await tester.tap(find.text('It takes too long'));
      await tester.pump();
      expect(find.byType(TextField), findsNothing);
      await confirm(tester);
      expect(api.sent, ['cancel: It takes too long']);
      expect(find.byType(OrderScreen), findsOneWidget, reason: 'pressed twice, only the question is closed');
      await _close(tester);
    });

    testWidgets('or their own words', (tester) async {
      final api = await ask(tester);
      await tester.tap(find.text('Something else'));
      await tester.pump();
      await tester.enterText(find.widgetWithText(TextField, 'Tell us in a few words'), ' The visitors are not coming ');
      await confirm(tester);
      expect(api.sent, ['cancel: The visitors are not coming']);
      await _close(tester);
    });

    testWidgets('or nothing: also when they take it back, or write nothing', (tester) async {
      final api = await ask(tester);
      await tester.tap(find.text('Something else'));
      await tester.pump();
      await confirm(tester);
      await tester.tap(find.text('Cancel order'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Ordered by mistake'));
      await tester.pump();
      await tester.tap(find.text('Ordered by mistake'));
      await tester.pump();
      await confirm(tester);
      expect(api.sent, ['cancel: null', 'cancel: null']);
      await _close(tester);
    });
  });

  group('on a small phone', () {
    final pages = <String, (Map<String, dynamic>, List<Map<String, dynamic>>, List<Map<String, dynamic>>)>{
      'a question': (
        _asking([
          _question(
            more: {
              'note': 'The Chapman mix is finished until tomorrow morning',
              'allergies': ['egg', 'crayfish'],
            },
          ),
        ]),
        const [],
        const [],
      ),
      'refunds and a request': (
        {..._calledOff, 'photo_at': '2099-01-08T13:38:00Z'},
        [_refund('needs_details', amount: 177200000), _refund('on_the_way', id: 'f2'), _refund('declined', id: 'f3')],
        [_request()],
      ),
    };
    for (final MapEntry(key: name, value: (order, money, requests)) in pages.entries) {
      _Api api() => _Api(order)
        ..money = money
        ..requests = requests;

      // An overflow anywhere on the page fails the test by itself.
      testWidgets('$name fits with large letters', (tester) async {
        for (final letters in [1.6, 2.0]) {
          await _open(tester, api(), phone: const Size(360, 640), letters: letters);
          await _close(tester);
          await _open(tester, api(), page: const OrdersScreen(), phone: const Size(360, 640), letters: letters);
          await _close(tester);
        }
      });

      testWidgets('$name can be used with fingers and with a screen reader', (tester) async {
        final semantics = tester.ensureSemantics();
        for (final brightness in Brightness.values) {
          for (final page in const [OrderScreen(id: 'o1'), OrdersScreen()]) {
            await _open(tester, api(), page: page, phone: const Size(360, 4000), brightness: brightness);
            for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
              await expectLater(tester, meetsGuideline(rule), reason: '$page, $brightness');
            }
            await _close(tester);
          }
        }
        semantics.dispose();
      });
    }

    testWidgets('its sheets fit with large letters, and can be used with fingers and with a screen reader', (
      tester,
    ) async {
      final semantics = tester.ensureSemantics();
      for (final (letters, brightness) in [(1.0, Brightness.light), (1.0, Brightness.dark), (2.0, Brightness.light)]) {
        Future<void> check(String what) async {
          if (letters > 1) return; // it did not overflow
          for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
            await expectLater(tester, meetsGuideline(rule), reason: '$what, $brightness');
          }
        }

        Future<void> press(Finder button) async {
          await tester.ensureVisible(button);
          await tester.pumpAndSettle();
          await tester.tap(button);
          await _wait(tester);
        }

        const phone = Size(360, 640);
        await _open(
          tester,
          _Api(_calledOff)..money = [_refund('needs_details')],
          phone: phone,
          letters: letters,
          brightness: brightness,
        );
        await press(find.text('Add bank details'));
        await check('the bank account');
        await press(find.text('Bank'));
        await check('the banks');
        await press(find.text('Kuda Bank'));
        await tester.enterText(find.widgetWithText(TextField, 'Account number'), '0123456789');
        await press(find.text('Check the account'));
        await check('whose account it is');
        await _close(tester);

        await _open(tester, _Api(_unpaid), phone: phone, letters: letters, brightness: brightness);
        await press(find.text('Cancel order'));
        await press(find.text('Something else'));
        await check('why they cancel');
        await _close(tester);

        await _open(tester, _Api(_asking()), phone: phone, letters: letters, brightness: brightness);
        await press(find.text('Cancel the order'));
        await check('cancelling everything');
        await _close(tester);

        await _open(
          tester,
          _Api(_completed)
            ..requests = [
              _request(
                more: {
                  'messages': [
                    {'at': '2099-01-08T17:50:00Z', 'from': 'team', 'text': 'Sorry! We asked for your money back.'},
                  ],
                },
              ),
            ],
          page: const RequestScreen(id: 't1'),
          phone: phone,
          letters: letters,
          brightness: brightness,
        );
        await check('a request');
        await _close(tester);
      }
      semantics.dispose();
    });
  });
}

/// The form for a bank account, ready to be checked.
Future<void> _fillIn(WidgetTester tester) async {
  await tester.tap(find.text('Add bank details'));
  await tester.pumpAndSettle();
  await tester.tap(find.text('Bank'));
  await _wait(tester);
  await tester.tap(find.text('Kuda Bank'));
  await _wait(tester);
  await tester.enterText(find.widgetWithText(TextField, 'Account number'), '0123456789');
}

Future<void> _toTheQuestion(WidgetTester tester) async {
  await _fillIn(tester);
  await tester.tap(find.text('Check the account'));
  await _wait(tester);
  expect(find.text('Is this your account?'), findsOneWidget);
}

/// It knows nothing about refunds.
class _OldServer extends _Api {
  _OldServer(super.now);

  @override
  Future<List<CustomerRefund>> refunds(String orderId) async => throw ApiException(404, 'not_found', 'Not Found');
}
