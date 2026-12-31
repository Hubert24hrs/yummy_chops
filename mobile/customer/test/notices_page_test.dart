import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/app.dart';
import 'package:gud_meal_customer/features/home/home_screen.dart';
import 'package:gud_meal_customer/features/notices/notice_choices.dart';
import 'package:gud_meal_customer/features/notices/notices_screen.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/support/support_screen.dart';
import 'package:gud_meal_customer/providers.dart';

/// The bell with a dot, the page "Notices" and what a customer wants to hear (ADR-0044). The notices are the server's of
/// 25 December 2026, shortened and with made-up people.

const _noConnection = "We couldn't reach Yummy Chops. Check your connection and try again.";
ApiException get _offline => ApiException(0, 'network_error', _noConnection);

Map<String, dynamic> _notice(String id, String kind, String title, String body, Map<String, String> data) => {
  'id': id,
  'kind': kind,
  'title': title,
  'body': body,
  'data': data,
  'created_at': '2026-12-25T17:46:06.752941Z',
  'read_at': null,
};

Map<String, dynamic> _soldOut([String id = 'n1']) => _notice(
  id,
  'order',
  'Chapman is sold out',
  "Please choose what we do by 6:03 PM. If we don't hear from you, we cancel your order, and you get all your money back",
  {'order_id': 'o1', 'status': 'restaurant_accepted', 'change_id': 'c1'},
);

/// The server: what it has told this customer, and what they want to hear.
class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 'tok');

  List<Map<String, dynamic>> news = [
    _soldOut(),
    _notice('n2', 'rewards', 'You earned 45 points', 'For your order from Jollof Junction', {}),
    {
      ..._notice('n3', 'order', 'On the way', 'Chidi has picked up your order.', {'order_id': 'o2'}),
      'read_at': '2026-12-25T17:50:00Z',
    },
  ];

  /// New ones that are too old for the list.
  int older = 0;
  Map<String, bool> wanted = {'rewards': true, 'email': true, 'sms': true, 'whatsapp': false};
  Set<String> ways = {};
  bool whatsAppLinked = false;

  /// Why it says no.
  ApiException? noList, noMark, noChoices, noSave;

  int lists = 0, counts = 0;
  final marked = <List<String>?>[];
  final saved = <Map<String, bool>>[];

  @override
  Future<List<PersonalNotice>> notices(String app) async {
    expectSync(app, 'customer'); // also while a page is being drawn
    lists++;
    if (noList != null) throw noList!;
    return news.map(PersonalNotice.fromJson).toList();
  }

  @override
  Future<int> unreadNotices(String app) async {
    expectSync(app, 'customer'); // also while a page is being drawn
    counts++;
    if (noList != null) throw noList!;
    return news.where((n) => n['read_at'] == null).length + older;
  }

  @override
  Future<int> readNotices(String app, {List<String>? ids}) async {
    expectSync(app, 'customer'); // also while a page is being drawn
    marked.add(ids);
    if (noMark != null) throw noMark!;
    news = [
      for (final n in news)
        {...n, if (ids == null || ids.contains(n['id'])) 'read_at': n['read_at'] ?? '2026-12-26T08:00:00Z'},
    ];
    if (ids == null) older = 0;
    return unreadNotices(app);
  }

  @override
  Future<ProfileChoices> profileChoices() async =>
      noChoices != null ? throw noChoices! : ProfileChoices.fromJson({'notices': wanted});
  @override
  Future<ProfileChoices> saveProfileChoices({String? name, String? ifUnavailable, Map<String, bool>? notices}) async {
    saved.add(notices!);
    await Future<void>.delayed(const Duration(milliseconds: 50)); // a second press comes before it
    if (noSave != null) throw noSave!;
    wanted = {...wanted, ...notices};
    return profileChoices();
  }

  @override
  Future<Set<String>> otherNoticeWays() async => noChoices != null ? throw noChoices! : ways;
  @override
  Future<WhatsAppStatus> whatsAppStatus() async => WhatsAppStatus(enabled: true, linked: whatsAppLinked);

  @override
  Future<Order> order(String id) async => Order(
    id: id,
    shortCode: 'AP3YAH',
    status: 'completed',
    restaurantName: 'Jollof Junction',
    payment: const OrderPayment(status: 'paid'),
  );
  @override
  Future<List<OrderEvent>> orderEvents(String id) async => const [];
  @override
  Future<List<CustomerRefund>> refunds(String orderId) async => const [];
  @override
  Future<List<Order>> myOrders() async => const [];
  @override
  Future<OrderSummary> orderSummary() async => const OrderSummary();
  @override
  Future<List<MyTicket>> myTickets({String? role}) async => const [];
  @override
  Future<SupportContacts> supportContacts() async => const SupportContacts();
  @override
  Future<List<DeliveryAddress>> addresses() async => const [
    DeliveryAddress(label: 'Home', line1: '1 Test Close', location: GeoPoint(lat: 6.45, lng: 3.47)),
  ];
}

/// The whole app of somebody who has an account.
Future<ProviderContainer> _open(
  WidgetTester tester,
  _Api api, {
  Size phone = const Size(420, 1600),
  double letters = 1,
  Brightness brightness = Brightness.light,
}) async {
  tester.view
    ..physicalSize = phone
    ..devicePixelRatio = 1;
  tester.platformDispatcher
    ..textScaleFactorTestValue = letters
    ..platformBrightnessTestValue = brightness
    ..accessibilityFeaturesTestValue = const FakeAccessibilityFeatures(disableAnimations: true);
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
        apiProvider.overrideWithValue(api),
        forYouProvider.overrideWith((ref) async => const <RestaurantCard>[]),
      ],
      child: const GudMealApp(),
    ),
  );
  await tester.pumpAndSettle();
  return ProviderScope.containerOf(tester.element(find.byType(GudMealApp)), listen: false);
}

/// The page goes, and its timers with it, before the test ends.
Future<void> _close(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 1));
}

GoRouter _router(WidgetTester tester) => GoRouter.of(tester.element(find.byType(Scaffold).first));

Future<void> _go(WidgetTester tester, String page) async {
  _router(tester).go(page);
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

final _bell = find.byType(NoticeBell);
String? _says(WidgetTester tester) =>
    tester.widget<IconButton>(find.descendant(of: _bell, matching: find.byType(IconButton))).tooltip;
bool _hasDot(WidgetTester tester) =>
    tester.widget<Badge>(find.descendant(of: _bell, matching: find.byType(Badge))).isLabelVisible;

/// The titles that are marked as new.
List<String> _new(WidgetTester tester) => [
  for (final row in tester.widgetList<ListTile>(find.ancestor(of: find.text('New'), matching: find.byType(ListTile))))
    ((row.title! as Wrap).children.first as Text).data!,
];

void main() {
  group('the bell', () {
    testWidgets('on Home and in Profile: a dot while something is new, and how much', (tester) async {
      final api = _Api();
      await _open(tester, api);
      expect((_says(tester), _hasDot(tester)), ('Notices, 2 new', true));

      // Read on the website meanwhile: counted again when a page with a bell shows, for the first time and later.
      await api.readNotices('customer');
      var counted = api.counts;
      for (final page in ['/profile', '/']) {
        await _go(tester, page);
        expect((_says(tester), _hasDot(tester)), ('Notices', false), reason: page);
        expect(api.counts, ++counted, reason: page);
      }

      // And when the app comes back to the front.
      api.news = [_soldOut('n9'), ...api.news];
      for (final state in [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      for (final state in [AppLifecycleState.hidden, AppLifecycleState.inactive, AppLifecycleState.resumed]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await tester.pumpAndSettle();
      expect(_says(tester), 'Notices, 1 new');

      await _go(tester, '/profile');
      expect(_says(tester), 'Notices, 1 new');
      await _tap(tester, _bell);
      expect(find.byType(NoticesScreen), findsOneWidget);
      await _close(tester);
    });

    testWidgets('it can’t be counted: no dot, and the way there stays', (tester) async {
      final api = _Api()..noList = _offline;
      await _open(tester, api);
      expect((_says(tester), _hasDot(tester)), ('Notices', false));
      await _tap(tester, _bell);
      expect(find.byType(NoticesScreen), findsOneWidget);
      await _close(tester);
    });
  });

  group('the page', () {
    testWidgets('shows the news, marks all of it as read, and what was new stands out', (tester) async {
      final api = _Api();
      await _open(tester, api);
      await _tap(tester, _bell);
      expect(find.text('Chapman is sold out'), findsOneWidget);
      expect(find.textContaining('Please choose what we do by 6:03 PM.'), findsOneWidget);
      expect(find.text(formatLocalWhen(DateTime.utc(2026, 12, 25, 17, 46, 6))), findsNWidgets(3));
      expect(_new(tester), ['Chapman is sold out', 'You earned 45 points']);
      expect(api.marked, [null], reason: 'also the ones that are not on the page');

      // Read again: they are not new for the server any more, and still stand out here.
      await tester.drag(find.byType(ListView), const Offset(0, 400));
      await tester.pumpAndSettle();
      expect(_new(tester), ['Chapman is sold out', 'You earned 45 points']);
      expect(api.marked, hasLength(1));

      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_hasDot(tester), isFalse);
      await _tap(tester, _bell);
      expect(_new(tester), isEmpty);
      expect(api.marked, hasLength(1), reason: 'there is nothing to mark');
      await _close(tester);
    });

    testWidgets('a press opens what it is about', (tester) async {
      final api = _Api()
        ..news = [
          _soldOut(),
          _notice('n2', 'support', 'We answered', 'Your money is on its way.', {'ticket_id': 't1', 'role': 'customer'}),
          _notice('n3', 'support', 'We answered', 'About your question.', {}),
          _notice('n4', 'application', 'We read your application', 'Welcome aboard.', {}),
          _notice('n5', 'something_new', 'From a newer server', 'We tell you all the same.', {}),
        ];
      await _open(tester, api);
      await _tap(tester, _bell);
      await _tap(tester, find.text('Chapman is sold out'));
      expect(tester.widget<OrderScreen>(find.byType(OrderScreen)).id, 'o1');
      await tester.pageBack();
      await tester.pumpAndSettle();

      for (final title in ['We read your application', 'From a newer server']) {
        final row = tester.widget<ListTile>(find.widgetWithText(ListTile, title));
        expect((row.onTap, row.trailing), (null, null), reason: 'there is no page about it');
      }
      await _tap(tester, find.text('About your question.'));
      expect(find.byType(SupportScreen), findsOneWidget);
      await _close(tester);
    });

    testWidgets('what comes while it is open is new too', (tester) async {
      final api = _Api();
      final app = await _open(tester, api);
      await _tap(tester, _bell);
      api.news = [_notice('n8', 'plus', 'Plus ends tomorrow', 'You can start it again.', {}), ...api.news];
      app.invalidate(myNoticesProvider); // as the phone's message does it
      await tester.pumpAndSettle();
      expect(_new(tester), ['Plus ends tomorrow', 'Chapman is sold out', 'You earned 45 points']);
      expect(api.marked, [null, null]);
      await _close(tester);
    });

    testWidgets('older ones that are not in the list don’t keep the dot', (tester) async {
      final api = _Api()..older = 3;
      await api.readNotices('customer', ids: ['n1', 'n2']);
      api.marked.clear();
      await _open(tester, api);
      expect(_says(tester), 'Notices, 3 new');
      await _tap(tester, _bell);
      expect(_new(tester), isEmpty);
      expect(api.marked, [null]);
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(_hasDot(tester), isFalse);
      await _close(tester);
    });

    testWidgets('they can’t be marked: it is not tried for ever, and they stay new', (tester) async {
      final api = _Api()..noMark = _offline;
      final app = await _open(tester, api);
      await _tap(tester, _bell);
      for (var i = 0; i < 3; i++) {
        app.invalidate(myNoticesProvider);
        await tester.pumpAndSettle();
      }
      expect(api.marked, hasLength(1));
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(_says(tester), 'Notices, 2 new');

      api.noMark = null;
      await _tap(tester, _bell);
      expect(_new(tester), ['Chapman is sold out', 'You earned 45 points']);
      expect(api.marked, hasLength(2));
      await _close(tester);
    });

    testWidgets('nothing yet, and no connection', (tester) async {
      final api = _Api()..news = [];
      await _open(tester, api);
      await _tap(tester, _bell);
      expect(find.text('Nothing yet'), findsOneWidget);
      expect(find.text('News about your orders shows up here.'), findsOneWidget);
      expect(api.marked, isEmpty);
      await _close(tester);

      api
        ..news = [_soldOut()]
        ..noList = _offline;
      await _open(tester, api);
      await _tap(tester, _bell);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Nothing yet'), findsNothing);
      api.noList = null;
      await _tap(tester, find.text('Try again'));
      expect(find.text('Chapman is sold out'), findsOneWidget);

      // What is there stays when the connection goes, and says so.
      api.noList = _offline;
      await tester.drag(find.byType(ListView), const Offset(0, 400));
      await tester.pumpAndSettle();
      expect(find.text('Chapman is sold out'), findsOneWidget);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.textContaining('What you see here is from'), findsOneWidget);
      await _close(tester);
    });
  });

  testWidgets('what is on the page of an order is no news any more', (tester) async {
    final api = _Api();
    await _open(tester, api);
    expect(_says(tester), 'Notices, 2 new');
    _router(tester).push('/orders/o1');
    await tester.pumpAndSettle();
    expect(api.marked, [
      ['n1'],
    ]);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(_says(tester), 'Notices, 1 new');
    await _close(tester);
  });

  group('what they want to hear', () {
    Finder row(String label) => find.widgetWithText(SwitchListTile, label);
    bool on(WidgetTester tester, String label) => tester.widget<SwitchListTile>(row(label)).value;
    const texts = 'Text messages (only for people without the app)';

    Future<void> choices(WidgetTester tester) async {
      await _go(tester, '/profile');
      await _tap(tester, find.widgetWithText(ListTile, 'Choose what we send you'));
    }

    testWidgets('only the ways that the server has', (tester) async {
      final api = _Api();
      await _open(tester, api);
      await choices(tester);
      expect(
        find.text('News about an order, your money or an answer from us always reaches you in the app.'),
        findsOneWidget,
      );
      expect(on(tester, 'Points and Plus on this phone'), isTrue);
      expect(find.byType(SwitchListTile), findsNWidgets(1));
      // Not under the bar at the bottom, nor under Yummy's button in the corner.
      expect(find.byType(Switch).hitTestable(), findsOneWidget);
      await _close(tester);

      api.ways = {'email', 'sms', 'whatsapp', 'pigeon'};
      await _open(tester, api);
      await choices(tester);
      expect(
        [
          for (final label in ['E-mail', texts, 'WhatsApp']) on(tester, label),
        ],
        [true, true, false],
      );
      expect(find.textContaining('No WhatsApp number is connected yet.'), findsOneWidget);
      await _close(tester);

      api.whatsAppLinked = true;
      await _open(tester, api);
      await choices(tester);
      expect(row('WhatsApp'), findsOneWidget);
      expect(find.textContaining('No WhatsApp number is connected yet.'), findsNothing);
      await _close(tester);
    });

    testWidgets('only the change is sent, once, and it goes back when it can’t be saved', (tester) async {
      final api = _Api()..ways = {'email'};
      await _open(tester, api);
      await _tap(tester, _bell); // also from the page itself
      await _tap(tester, find.text('Choose what we send you'));
      final press = tester.widget<SwitchListTile>(row('E-mail')).onChanged!;
      press(false);
      press(false);
      await tester.pump(const Duration(milliseconds: 10));
      expect(tester.widget<SwitchListTile>(row('E-mail')).onChanged, isNull);
      await tester.pumpAndSettle();
      expect(api.saved, [
        {'email': false},
      ]);
      expect(on(tester, 'E-mail'), isFalse);
      expect(find.text('Saved'), findsOneWidget);

      api.noSave = _offline;
      await _tap(tester, row('Points and Plus on this phone'));
      expect(api.saved.last, {'rewards': false});
      expect(on(tester, 'Points and Plus on this phone'), isTrue);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.text('Saved'), findsNothing);
      expect(on(tester, 'E-mail'), isFalse);

      api.noSave = null;
      await _tap(tester, row('Points and Plus on this phone'));
      expect(on(tester, 'Points and Plus on this phone'), isFalse);
      expect(find.text(_noConnection), findsNothing);
      await _close(tester);
    });

    testWidgets('they can’t be read: why, and once more', (tester) async {
      final api = _Api()..noChoices = _offline;
      await _open(tester, api);
      await choices(tester);
      expect(find.text(_noConnection), findsOneWidget);
      expect(find.byType(SwitchListTile), findsNothing);
      api.noChoices = null;
      await _tap(tester, find.text('Try again'));
      expect(row('Points and Plus on this phone'), findsOneWidget);
      await _close(tester);
    });

    testWidgets('an answer from before all this: as the server would do it', (tester) async {
      await _open(tester, _Api()..wanted = const {});
      await tester.pump();
      expect(ProfileChoices.fromJson(const {}).rewards, isTrue);
      await choices(tester);
      expect(on(tester, 'Points and Plus on this phone'), isTrue);
      await _close(tester);
    });
  });

  testWidgets('on a small phone with large letters, light and dark, with a finger and with a screen reader', (
    tester,
  ) async {
    final semantics = tester.ensureSemantics();
    for (final brightness in Brightness.values) {
      for (final letters in [1.0, 1.6]) {
        final api = _Api()..ways = {'email', 'sms', 'whatsapp'};
        await _open(tester, api, phone: const Size(360, 640), letters: letters, brightness: brightness);
        Future<void> check(String what) async {
          for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
            await expectLater(tester, meetsGuideline(rule), reason: '$what, $brightness, letters of $letters');
          }
        }

        expect(tester.getSize(_bell), const Size(48, 48));
        await _tap(tester, _bell);
        await check('the page');
        await _tap(tester, find.text('Choose what we send you'));
        expect(find.byType(NoticeChoices), findsOneWidget);
        await check('the choices');
        await _close(tester);
      }
    }
    semantics.dispose();
  });
}
