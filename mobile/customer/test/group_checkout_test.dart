import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart';
import 'package:gud_meal_customer/features/group/group_screens.dart';
import 'package:gud_meal_customer/features/restaurant/restaurant_screen.dart' show ItemSheet;
import 'package:gud_meal_customer/providers.dart';

/// One order for a group of friends: what happens when something is sold out, why it can't be placed or paid, what comes
/// back of what somebody has paid, and choosing their own things.

const _noConnection = "We couldn't reach Yummy Chops. Check your connection and try again.";
final _offline = ApiException(0, 'network_error', _noConnection);
final _blocked = ApiException(
  403,
  'account_blocked',
  "Your account can't place orders right now. Please write to us under Help, or to help@example.com.",
);

Map<String, dynamic> _line(String id, String who, String name, {String? notes, String? problem, List<String>? allergies}) => {
  'id': id,
  'member_uid': who,
  'member': who,
  'item_id': name.toLowerCase().replaceAll(' ', '-'),
  'name': name,
  'quantity': 1,
  'selections': <Object>[],
  'options': <String>[],
  'notes': notes,
  'line_total_kobo': 150000,
  'problem': problem,
  'allergies': ?allergies, // a server from before this does not send it
};

/// The group as Ada (u1) reads it. Bayo (u2) is the other one in it.
Map<String, dynamic> _group({bool host = true, String status = 'open', Map<String, dynamic> more = const {}}) => {
  'id': 'g1',
  'code': 'AB3K7P',
  'status': status,
  'split_mode': 'each',
  'is_host': host,
  'host_name': host ? 'Ada' : 'Bayo',
  'restaurant': {'id': 'r-jollof', 'name': 'Jollof Junction'},
  'vertical': 'food',
  'fulfillment': 'delivery',
  'delivery_area': 'Lekki Phase 1',
  'members': [
    {'uid': 'u1', 'name': 'Ada', 'is_host': host, 'me': true, 'items': 1, 'items_kobo': 150000},
    {'uid': 'u2', 'name': 'Bayo', 'is_host': !host, 'me': false, 'items': 1, 'items_kobo': 150000},
  ],
  'lines': [_line('l1', 'u1', 'Moi Moi', notes: 'No egg, please'), _line('l2', 'u2', 'Chapman')],
  'order': null,
  'total_kobo': 0,
  'shares': <Object>[],
  ...more,
};

/// The order is placed, and Ada's part of it is [mine].
Map<String, dynamic> _placed(
  String mine, {
  String status = 'ordered',
  String order = 'preparing',
  bool paidByHost = false,
}) => _group(
  host: false,
  status: status,
  more: {
    'order': {
      'id': 'o1',
      'short_code': 'GM12AB',
      'status': order,
      'total_kobo': 500000,
      'breakdown': {
        'subtotal_kobo': 300000,
        'delivery_fee_kobo': 120000,
        'service_fee_kobo': 15000,
        'small_order_fee_kobo': 50000,
        'vat_kobo': 15000,
        'total_kobo': 500000,
      },
      'progress': {'step': 2, 'total_steps': 5, 'label': 'Preparing your food'},
    },
    'total_kobo': 500000,
    'shares': [
      {
        'uid': 'u1',
        'name': 'Ada',
        'me': true,
        'items_kobo': 150000,
        'amount_kobo': 250000,
        'status': mine,
        'paid_by_host': paidByHost,
      },
      {'uid': 'u2', 'name': 'Bayo', 'items_kobo': 150000, 'amount_kobo': 250000, 'status': 'paid'},
    ],
    'my_share': {'amount_kobo': 250000, 'items_kobo': 150000, 'status': mine},
    'can_pay': mine == 'unpaid',
  },
);

const _needsDetails = {
  'id': 'rf1',
  'amount_kobo': 250000,
  'status': 'needs_details',
  'text': 'The bank could not tell which account you paid from. Add your bank account, and we send it there.',
  'destination': 'the bank account you paid from',
  'parts': {'food': 150000, 'delivery': 60000, 'service': 32500, 'vat': 7500},
  'requested_at': '2099-01-08T12:00:00Z',
  'completed_at': null,
};

class _Api extends GudMealApi {
  _Api(this.now) : super(baseUrl: 'http://fake', token: () async => 'tok');
  Map<String, dynamic> now;

  /// What becomes of the group once the server has done it, or has said no.
  Map<String, dynamic>? then;
  ApiException? refusal;

  /// The connection goes after the server has done it: nobody hears the answer.
  bool answerLost = false;

  /// What the host chose the last time. Null: it can't be read.
  String? lastTime = 'ask';
  int profileReads = 0;

  /// When the group can be read again. Null: at once.
  Future<void>? readComes;

  /// The menu can't be read. What is on it besides the usual.
  bool noMenu = false;
  List<MenuItem> alsoSells = const [];

  /// What goes back to the customer. Null: they have paid nothing of the order.
  List<Map<String, dynamic>>? money;
  int refundReads = 0;
  final started = <(String way, String? to)>[];

  final placed = <({String key, String? voucher, String? ifSoldOut, String? phone})>[];
  final chosen = <List<CartLine>>[];
  final shares = <String>[];

  Future<T> _do<T>(T Function() answer) async {
    await Future<void>.delayed(const Duration(milliseconds: 50)); // a second press comes before it
    if (refusal == null || answerLost) now = then ?? now;
    if (refusal != null) {
      if (!answerLost) now = then ?? now; // it says in the group what is wrong
      throw refusal!;
    }
    return answer();
  }

  GroupOrder _now() => GroupOrder.fromJson(now);

  @override
  Future<GroupOrder> createGroup({
    required String restaurantId,
    required String fulfillment,
    DeliveryAddress? address,
    String splitMode = 'each',
    String? name,
  }) {
    started.add((fulfillment, address?.line1));
    return _do(_now);
  }

  @override
  Future<GroupOrder> group(String id) async {
    await readComes;
    return _now();
  }

  @override
  Future<GroupOrder> checkoutGroup(
    String id,
    String idempotencyKey, {
    String? voucher,
    String? ifUnavailable,
    String? contactPhone,
  }) {
    placed.add((key: idempotencyKey, voucher: voucher, ifSoldOut: ifUnavailable, phone: contactPhone));
    return _do(_now);
  }

  @override
  Future<GroupOrder> setGroupLines(String id, List<CartLine> lines) {
    chosen.add(lines);
    return _do(_now);
  }

  @override
  Future<({StartedPayment payment, GroupOrder group})> payGroupShare(
    String id,
    String idempotencyKey, {
    bool coverRest = false,
  }) {
    shares.add(idempotencyKey);
    return _do(() => throw StateError('not needed here'));
  }

  @override
  Future<ProfileChoices> profileChoices() async {
    profileReads++;
    return lastTime == null ? throw _offline : ProfileChoices(ifUnavailable: lastTime!);
  }

  @override
  Future<List<CustomerRefund>> refunds(String orderId) async {
    refundReads++;
    final back = money ?? (throw ApiException(404, 'not_found', 'Order not found'));
    return back.map(CustomerRefund.fromJson).toList();
  }

  @override
  Future<List<DeliveryAddress>> addresses() async => const [];
  @override
  Future<RestaurantDetail> restaurant(String id, {GeoPoint? near}) async => noMenu
      ? throw _offline
      : RestaurantDetail(
          restaurant: RestaurantCard(id: id, name: 'Jollof Junction', isOpen: true),
          sections: [
            MenuSection(
              category: const MenuCategory(id: 'mains', name: 'Mains'),
              items: [
                const MenuItem(id: 'jollof', restaurantId: 'r-jollof', name: 'Party Jollof Rice', priceKobo: 550000),
                const MenuItem(
                  id: 'ofada',
                  restaurantId: 'r-jollof',
                  name: 'Ofada',
                  priceKobo: 420000,
                  isAvailable: false,
                ),
                ...alsoSells,
              ],
            ),
          ],
          optionGroups: const {},
        );
}

/// Keeps the items of Ada as she sends them. Like the server it gives all of them new numbers each time.
class _Keeps extends _Api {
  _Keeps(super.now);
  int _made = 0;

  @override
  Future<GroupOrder> setGroupLines(String id, List<CartLine> lines) {
    const names = {'moi-moi': 'Moi Moi', 'jollof': 'Party Jollof Rice', 'water': 'Table Water'};
    then = _group(
      more: {
        'lines': [
          for (final l in lines)
            {..._line('n${++_made}', 'u1', names[l.itemId]!, notes: l.notes), 'item_id': l.itemId},
          _line('l2', 'u2', 'Chapman'),
        ],
      },
    );
    return super.setGroupLines(id, lines);
  }
}

/// Opens [page], tall enough to see all of it unless [phone] says how big the phone is.
Future<void> _open(
  WidgetTester tester,
  _Api api, {
  Widget page = const GroupScreen(id: 'g1'),
  Size phone = const Size(420, 2600),
  double letters = 1,
  Brightness brightness = Brightness.light,
}) async {
  tester.view
    ..physicalSize = phone
    ..devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = letters;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  final router = GoRouter(
    routes: [
      for (final path in ['/', '/on-top']) GoRoute(path: path, builder: (_, _) => page),
      for (final path in ['/support', '/orders/:id', '/group/:id'])
        GoRoute(
          path: path,
          builder: (_, s) => Scaffold(body: Text('PAGE ${s.uri.path}')),
        ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
        apiProvider.overrideWithValue(api),
        contactPhoneStoreProvider.overrideWithValue(MemoryContactPhoneStore('08031234567')),
      ],
      child: MaterialApp.router(theme: buildGudMealTheme(brightness), routerConfig: router),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder what, {bool twice = false}) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  if (twice) await tester.tap(what, warnIfMissed: false);
  await tester.pump(const Duration(milliseconds: 100));
  await tester.pumpAndSettle();
}

/// The page goes, and its timers with it, before the test ends.
Future<void> _close(WidgetTester tester) => tester.pumpWidget(const SizedBox());

final _place = find.byKey(const ValueKey('place-group-order'));
String? _choice(WidgetTester tester) => tester.widget<RadioGroup<String>>(find.byType(RadioGroup<String>)).groupValue;

void main() {
  group('if something is sold out', () {
    testWidgets('the host decides for everybody: as the last time, or something else', (tester) async {
      final api = _Api(_group())..lastTime = 'remove';
      await _open(tester, api);
      expect(find.text('If something is sold out'), findsOneWidget);
      expect(find.text('This counts for everyone in the group.'), findsOneWidget);
      expect(_choice(tester), 'remove');
      await _tap(tester, _place, twice: true);
      expect(api.placed.map((p) => (p.voucher, p.ifSoldOut)), [(null, null)], reason: 'the server knows it');
      expect(api.placed.single.phone, isNull, reason: 'a delivery has its number with the address');
      expect(find.byKey(const ValueKey('group-phone')), findsNothing);
      expect(api.profileReads, 2, reason: 'it may have remembered another choice');

      await _tap(tester, find.text('Ask me'));
      expect(_choice(tester), 'ask');
      await tester.enterText(find.widgetWithText(TextField, 'Voucher (optional)'), ' welcome ');
      await _tap(tester, _place);
      expect((api.placed.last.voucher, api.placed.last.ifSoldOut), ('WELCOME', 'ask'));
      await _close(tester);
    });

    testWidgets('it can’t be read: the order can be placed all the same', (tester) async {
      final api = _Api(_group())..lastTime = null;
      await _open(tester, api);
      expect(find.text('If something is sold out'), findsNothing);
      await _tap(tester, _place);
      expect(api.placed.single.ifSoldOut, isNull);
      await _close(tester);
    });

    testWidgets('nobody else is asked', (tester) async {
      final api = _Api(_group(host: false));
      await _open(tester, api);
      expect(find.text('If something is sold out'), findsNothing);
      expect(_place, findsNothing);
      expect(api.profileReads, 0);
      await _close(tester);
    });
  });

  testWidgets('a group that collects its order gives the shop a number, which most vouchers need as well', (tester) async {
    final api = _Api(_group(more: {'fulfillment': 'pickup'}));
    await _open(tester, api);
    final number = find.byKey(const ValueKey('group-phone'));
    expect(tester.widget<TextField>(number).controller!.text, '08031234567', reason: 'the one of the last checkout');
    await tester.enterText(number, '0803 12');
    await _tap(tester, _place);
    expect(api.placed, isEmpty);
    expect(find.text(invalidPhoneMessage), findsOneWidget);

    await tester.enterText(number, '0803 000 0009');
    await tester.enterText(find.widgetWithText(TextField, 'Voucher (optional)'), 'hello');
    await _tap(tester, _place);
    expect(find.text(invalidPhoneMessage), findsNothing);
    expect(api.placed.map((p) => (p.voucher, p.phone)), [('HELLO', '+2348030000009')]);

    await tester.enterText(number, '');
    await _tap(tester, _place);
    expect(api.placed.last.phone, isNull, reason: 'the server asks for it when it needs one');
    expect(api.placed.last.key, isNot(api.placed.first.key));
    await _close(tester);
  });

  testWidgets('who told their account about an allergy is warned at their own item', (tester) async {
    final api = _Api(
      _group(
        more: {
          'lines': [
            _line('l1', 'u1', 'Moi Moi', allergies: ['egg', 'crayfish']),
            _line('l2', 'u2', 'Chapman', allergies: []),
          ],
        },
      ),
    );
    await _open(tester, api);
    expect(find.text('Contains or may contain: egg, crayfish'), findsOneWidget);
    expect(find.text('Your profile says you are allergic to this. Take it out unless you are sure you can have it.'), findsOneWidget);
    await _close(tester);
  });

  group('it can’t be placed or paid', () {
    testWidgets('sold out: the words of the server, and the line is marked at once', (tester) async {
      final soldOut = ApiException(409, 'item_unavailable', 'Chapman is sold out', {'item_id': 'chapman'});
      final api = _Api(_group())
        ..refusal = soldOut
        ..then = _group(
          more: {
            'lines': [
              _line('l1', 'u1', 'Moi Moi', notes: 'No egg, please'),
              _line('l2', 'u2', 'Chapman', problem: 'Sold out now'),
            ],
          },
        );
      await _open(tester, api);
      expect(find.text('Sold out now'), findsNothing);
      await _tap(tester, _place);
      expect(find.text('Chapman is sold out'), findsOneWidget);
      expect(find.text('Sold out now'), findsOneWidget);
      expect(find.text('Write to Support'), findsNothing);
      expect(find.text('Back to the cart'), findsNothing, reason: 'the cart of the group is this page');

      // The server has said no, so the next try is a new request. Without an answer it is the same one.
      api.refusal = _offline;
      await _tap(tester, _place);
      expect(find.text(_noConnection), findsOneWidget);
      api.refusal = null;
      await _tap(tester, _place);
      final keys = api.placed.map((p) => p.key).toList();
      expect(keys.toSet(), hasLength(2));
      expect(keys[1], keys[2]);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });

    testWidgets('a blocked account: the words of the server, and the way to our team', (tester) async {
      await _open(tester, _Api(_group())..refusal = _blocked);
      await _tap(tester, _place);
      expect(find.text(_blocked.message), findsOneWidget);
      await _tap(tester, find.text('Write to Support'));
      expect(find.text('PAGE /support'), findsOneWidget);
      await _close(tester);

      await _open(tester, _Api(_placed('unpaid', order: 'pending_payment'))..refusal = _blocked);
      await _tap(tester, find.byKey(const ValueKey('pay-share')));
      expect(find.text(_blocked.message), findsOneWidget);
      expect(find.text('Write to Support'), findsOneWidget);
      await _close(tester);
    });
  });

  group('the bill', () {
    testWidgets('every fee has a row of its own, also the one for a small order', (tester) async {
      await _open(tester, _Api(_placed('unpaid', order: 'pending_payment')));
      for (final (fee, amount) in [
        ('Products', '₦3,000'),
        ('Delivery', '₦1,200'),
        ('Small order fee', '₦500'),
        ('Service fee', '₦150'),
        ('VAT on fees', '₦150'),
      ]) {
        final row = find.ancestor(of: find.text(fee), matching: find.byType(Row)).first;
        expect(
          find.descendant(of: row, matching: find.text(amount)),
          findsOneWidget,
          reason: fee,
        );
      }
      await _close(tester);
    });

    testWidgets('it says who pays for what: everyone their own things, or the host', (tester) async {
      const own = 'Each person pays for their own items. ';
      const rest = 'Delivery, fees, VAT and any discount are shared in proportion to what each person ordered.';
      await _open(tester, _Api(_placed('unpaid', order: 'pending_payment')));
      expect(find.text('$own$rest'), findsOneWidget);
      await _close(tester);
      await _open(tester, _Api({..._placed('unpaid', order: 'pending_payment'), 'split_mode': 'host'}));
      expect(find.text(rest), findsOneWidget);
      await _close(tester);
    });

    testWidgets('an older answer without them still shows the total and the shares', (tester) async {
      final group = _placed('unpaid', order: 'pending_payment');
      (group['order'] as Map).remove('breakdown');
      await _open(tester, _Api(group));
      expect(find.text('Products'), findsNothing);
      expect(find.text('Service fee'), findsNothing);
      expect(find.text('₦5,000'), findsOneWidget);
      expect(find.text('Pay my share · ₦2,500'), findsOneWidget);
      await _close(tester);
    });
  });

  group('what comes back', () {
    testWidgets('who has paid a share sees it here, and can say where to send it', (tester) async {
      final api = _Api(_placed('paid'))..money = const [_needsDetails];
      await _open(tester, api);
      expect(find.text('Refund of ₦2,500'), findsOneWidget);
      expect(find.text(_needsDetails['text']! as String), findsOneWidget);
      expect(find.text('Add bank details'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('also when the group order was cancelled', (tester) async {
      final api = _Api(_placed('paid', status: 'cancelled', order: 'cancelled'))..money = const [_needsDetails];
      await _open(tester, api);
      expect(find.text('Refund of ₦2,500'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('also what came too late, or for a share that the host had paid', (tester) async {
      for (final group in [
        _placed('unpaid', status: 'cancelled', order: 'cancelled'),
        _placed('paid', paidByHost: true),
      ]) {
        final api = _Api(group)..money = const [];
        await _open(tester, api);
        expect(find.textContaining('Refund'), findsNothing);
        // The server writes it down a moment after the payment, and nothing in the group changes with it.
        api.money = const [_needsDetails];
        await tester.pump(const Duration(seconds: 30));
        await tester.pumpAndSettle();
        expect(find.text('Refund of ₦2,500'), findsOneWidget);
        expect(find.text('Add bank details'), findsOneWidget);
        await _close(tester);
      }
    });

    testWidgets('nothing for who has paid nothing, and nothing is asked before there is an order', (tester) async {
      for (final (group, asked) in [(_placed('unpaid', order: 'pending_payment'), 1), (_group(host: false), 0)]) {
        final api = _Api(group);
        await _open(tester, api);
        expect(api.refundReads, asked);
        expect(find.textContaining(RegExp('refund', caseSensitive: false)), findsNothing);
        await _close(tester);
      }
    });
  });

  group('choosing their own things', () {
    testWidgets('a note goes with it and is shown, and nothing typed is lost without a connection', (tester) async {
      final api = _Api(_group())..refusal = _offline;
      await _open(tester, api);
      expect(find.text('“No egg, please”'), findsOneWidget);
      await _tap(tester, find.text('Add items'));
      expect(find.text('₦4,200 · Sold out'), findsOneWidget);
      await _tap(tester, find.text('Party Jollof Rice'));
      await tester.enterText(find.widgetWithText(TextField, 'Notes for the kitchen (optional)'), 'Less pepper');
      await _tap(tester, find.text('Add to cart · ₦5,500'), twice: true);
      expect(api.chosen, hasLength(1));
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.widgetWithText(TextField, 'Less pepper'), findsOneWidget);

      // The server had it already, but nobody heard: the second time doesn't add it twice.
      api
        ..refusal = null
        ..then = _group(
          more: {
            'lines': [
              _line('l1', 'u1', 'Moi Moi', notes: 'No egg, please'),
              _line('l3', 'u1', 'Party Jollof Rice', notes: 'Less pepper'),
            ],
          },
        );
      await _tap(tester, find.text('Add to cart · ₦5,500'));
      expect(api.chosen.last.map((l) => (l.itemId, l.notes)), [
        ('moi-moi', 'No egg, please'),
        ('jollof', 'Less pepper'),
      ]);
      expect(api.chosen.first, api.chosen.last);
      expect(find.byType(ItemSheet), findsNothing);
      expect(find.text('Add items'), findsOneWidget);
      expect(find.text('“Less pepper”'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('what they are allergic to has a place of its own, and the shop is warned by it', (tester) async {
      final api = _Api(
        _group(
          more: {
            'lines': [
              _line('l1', 'u1', 'Moi Moi', notes: 'Allergies: peanuts · No egg, please'),
              _line('l2', 'u2', 'Chapman', notes: 'Allergies: fish'),
            ],
          },
        ),
      );
      await _open(tester, api);
      final allergies = find.widgetWithText(TextField, 'Any allergies? (optional)');
      Future<void> choose() async {
        await _tap(tester, find.text('Add items'));
        await _tap(tester, find.text('Party Jollof Rice'));
      }

      await choose();
      expect(tester.widget<TextField>(allergies).controller!.text, 'peanuts', reason: 'theirs, not their friend’s');
      await tester.enterText(allergies, 'peanuts, shellfish');
      await tester.enterText(find.widgetWithText(TextField, 'Notes for the kitchen (optional)'), 'Less pepper');
      await _tap(tester, find.text('Add to cart · ₦5,500'));
      expect(api.chosen.single.last.notes, 'Allergies: peanuts, shellfish · Less pepper');

      await choose();
      expect(tester.widget<TextField>(allergies).controller!.text, 'peanuts, shellfish', reason: 'said once is enough');
      await tester.enterText(allergies, '');
      await _tap(tester, find.text('Add to cart · ₦5,500'));
      expect(api.chosen.last.last.notes, isNull);
      await _close(tester);
    });

    testWidgets('one after the other, before the group could be read again: nothing is lost and nothing comes back', (
      tester,
    ) async {
      final api = _Keeps(_group())
        ..alsoSells = const [MenuItem(id: 'water', restaurantId: 'r-jollof', name: 'Table Water', priceKobo: 30000)];
      await _open(tester, api);
      final slow = Completer<void>();
      api.readComes = slow.future;
      Iterable<String> sent() => api.chosen.last.map((l) => l.itemId);
      for (final dish in ['Party Jollof Rice', 'Table Water']) {
        await _tap(tester, find.text('Add items'));
        await _tap(tester, find.text(dish).last);
        await _tap(tester, find.textContaining('Add to cart'));
      }
      expect(sent(), ['moi-moi', 'jollof', 'water']);
      expect(find.byTooltip('Remove Table Water'), findsOneWidget, reason: 'the answer is shown at once');

      await _tap(tester, find.byTooltip('Remove Party Jollof Rice'));
      expect(sent(), ['moi-moi', 'water']);
      await _tap(tester, find.byTooltip('Remove Moi Moi'));
      expect(sent(), ['water']);
      expect(find.byTooltip('Remove Party Jollof Rice'), findsNothing);
      slow.complete();
      await tester.pumpAndSettle();
      expect(find.byTooltip('Remove Table Water'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('two sizes of one thing can be told apart', (tester) async {
      final api = _Api(_group())
        ..alsoSells = const [
          MenuItem(id: 'oil-30', restaurantId: 'r-jollof', name: 'Hair Oil', unitLabel: '30 ml', priceKobo: 250000),
          MenuItem(id: 'oil-50', restaurantId: 'r-jollof', name: 'Hair Oil', unitLabel: '50 ml', priceKobo: 380000),
        ];
      await _open(tester, api);
      await _tap(tester, find.text('Add items'));
      expect(find.text('Hair Oil · 30 ml'), findsOneWidget);
      expect(find.text('Hair Oil · 50 ml'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('a menu that can’t be read says why, and tries again', (tester) async {
      final api = _Api(_group())..noMenu = true;
      await _open(tester, api);
      await _tap(tester, find.text('Add items'));
      expect(find.text(_noConnection), findsOneWidget);
      api.noMenu = false;
      await _tap(tester, find.text('Try again'));
      expect(find.text('Party Jollof Rice'), findsOneWidget);
      await _close(tester);
    });
  });

  group('starting one', () {
    Widget opens(RestaurantCard shop) => Scaffold(
      body: Builder(
        builder: (context) => FilledButton(
          onPressed: () => showModalBottomSheet<void>(
            context: context,
            isScrollControlled: true,
            showDragHandle: true,
            builder: (_) => StartGroupSheet(shop: shop),
          ),
          child: const Text('open'),
        ),
      ),
    );
    const shop = RestaurantCard(id: 'r-jollof', name: 'Jollof Junction');
    final opener = opens(shop);

    testWidgets('only in a way that its shop has', (tester) async {
      for (final (only, noWay, why) in [
        (shop.copyWith(supportsPickup: false), 'Pickup', 'Jollof Junction does not offer pickup'),
        (shop.copyWith(supportsDelivery: false), 'Delivery', 'Jollof Junction does not offer delivery'),
      ]) {
        final api = _Api(_group());
        await _open(tester, api, page: opens(only), phone: const Size(420, 900));
        await _tap(tester, find.text('open'));
        expect(find.text(why), findsOneWidget);
        await _tap(tester, find.text(noWay));
        final delivery = noWay == 'Pickup';
        final street = find.widgetWithText(TextField, 'Street address');
        expect(street, delivery ? findsOneWidget : findsNothing);
        if (delivery) await tester.enterText(street, '5 Test Close');
        await _tap(tester, find.byKey(const ValueKey('start-group')));
        expect(api.started, [delivery ? ('delivery', '5 Test Close') : ('pickup', null)]);
        await _close(tester);
      }
    });

    testWidgets('the answer comes while the sheet goes away: the page under it stays', (tester) async {
      await _open(tester, _Api(_group()), page: opener, phone: const Size(420, 900));
      final router = GoRouter.of(tester.element(find.text('open')));
      unawaited(router.push('/on-top'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      await _tap(tester, find.text('Pickup'));
      await tester.tap(find.byKey(const ValueKey('start-group')));
      await tester.tapAt(const Offset(200, 20)); // beside the sheet
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 20));
      expect(find.byType(StartGroupSheet), findsOneWidget, reason: 'it is still closing, and there is no answer yet');
      await tester.pumpAndSettle();
      expect(find.text('PAGE /group/g1'), findsOneWidget);
      router.pop();
      await tester.pumpAndSettle();
      expect(find.text('open'), findsOneWidget);
      expect(router.canPop(), isTrue, reason: 'the page that the group was started from');
    });

    // An overflow fails the test by itself.
    testWidgets('it fits on a small phone with large letters, also with the keyboard', (tester) async {
      for (final letters in [1.6, 2.0]) {
        await _open(tester, _Api(_group()), page: opener, phone: const Size(360, 640), letters: letters);
        await tester.tap(find.text('open'));
        await tester.pumpAndSettle();
        await _tap(tester, find.widgetWithText(TextField, 'Phone number'));
        tester.view.viewInsets = const FakeViewPadding(bottom: 300);
        await tester.pumpAndSettle();
        final start = find.byKey(const ValueKey('start-group'));
        await _tap(tester, start);
        final problem = find.text('Enter the street address for the delivery');
        expect(tester.getBottomLeft(problem).dy, lessThanOrEqualTo(340), reason: 'seen above the keyboard');
        await tester.ensureVisible(start);
        await tester.pumpAndSettle();
        expect(tester.getBottomLeft(start).dy, lessThanOrEqualTo(340), reason: 'above the keyboard');
        await _tap(tester, find.byKey(const ValueKey('group-door')));
        final gate = find.widgetWithText(TextField, 'Gate or entrance (optional)');
        await _tap(tester, gate);
        expect(tester.getBottomLeft(gate).dy, lessThanOrEqualTo(340), reason: 'above the keyboard');
        await tester.enterText(gate, 'Second gate, by the pharmacy');
        await _tap(tester, find.text('Save'), twice: true);
        expect(find.text('Second gate, by the pharmacy'), findsOneWidget);
        expect(start, findsOneWidget, reason: 'the second press closes nothing else');
        tester.view.viewInsets = FakeViewPadding.zero;
        await _close(tester);
      }
    });
  });

  group('everybody can use it', () {
    final everything = _group(
      more: {
        'lines': [_line('l1', 'u1', 'Moi Moi', notes: 'No egg, please', problem: 'Sold out now')],
      },
    );

    testWidgets('it fits on a small phone with large letters', (tester) async {
      for (final letters in [1.6, 2.0]) {
        await _open(tester, _Api(everything)..refusal = _blocked, phone: const Size(360, 5000), letters: letters);
        await _tap(tester, _place);
        expect(find.text('Write to Support'), findsOneWidget);
        await _close(tester);
        final paid = _Api(_placed('paid'))..money = const [_needsDetails];
        await _open(tester, paid, phone: const Size(360, 5000), letters: letters);
        expect(find.text('Add bank details'), findsOneWidget);
        await _close(tester);
      }
    });

    testWidgets('with fingers and with a screen reader', (tester) async {
      final semantics = tester.ensureSemantics();
      for (final brightness in Brightness.values) {
        await _open(tester, _Api(everything)..refusal = _blocked, phone: const Size(360, 3000), brightness: brightness);
        await _tap(tester, _place);
        expect(find.text('Write to Support'), findsOneWidget);
        for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
          await expectLater(tester, meetsGuideline(rule), reason: '$brightness');
        }
        await _close(tester);
      }
      semantics.dispose();
    });
  });
}
