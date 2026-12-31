import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/screens/earnings_screen.dart';
import 'package:gud_meal_rider/screens/help_screen.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/kyc_screen.dart';
import 'package:gud_meal_rider/screens/notices_screen.dart';
import 'package:gud_meal_rider/screens/request_screen.dart';
import 'package:gud_meal_rider/screens/trip_screen.dart';

import 'fake_server.dart';
import 'rider_test.dart' show FakeLocation;

/// One line of the rider's notices, as the server sends it.
Map<String, dynamic> _note(
  String id,
  String kind,
  String title, {
  Map<String, String> data = const {},
  bool read = false,
}) => {
  'id': id,
  'kind': kind,
  'title': title,
  'body': 'All about $id',
  'data': data,
  'created_at': '2026-12-25T18:00:00Z',
  'read_at': read ? '2026-12-25T19:00:00Z' : null,
};

final _answer = _note('n1', 'support', 'Our team answered', data: {'ticket_id': 't1', 'role': 'rider'});

/// Where the phone says that it takes notices.
class _Server extends GudMealApi {
  _Server() : super(baseUrl: 'http://fake', token: () async => 't');
  @override
  Future<void> registerPhone(String address, String app) async {}
  @override
  Future<void> forgetPhone(String address) async {}
}

final _auth = FakeAuthRepository(const GmUser(uid: 'demo-rider-1'));
late FakeNoticePhone _phone;

/// The phone shows the notices of this app. [opener]: the one that opened it.
Future<PhoneNotices> _start({Notice? opener}) async {
  _phone = FakeNoticePhone(opener: opener);
  final notices = PhoneNotices(app: PhoneApp.rider, auth: _auth, api: _Server(), phone: _phone);
  addTearDown(notices.dispose);
  await notices.start();
  return notices;
}

void main() {
  testWidgets('the bell says how much is new until the list was opened; there it stands out', (tester) async {
    final server = FakeServer()
      ..notes.addAll([
        _note('n1', 'rider_payout', 'Your money is on its way'),
        _note('n2', 'rider_bank', 'Bank account saved'),
        _note('n3', 'rider_kyc', 'You are verified', read: true),
      ]);
    await openApp(tester, server);
    await press(tester, find.byTooltip('Notices, 2 new'));
    expect(find.byType(NoticesScreen), findsOneWidget);
    expect(find.text('Your money is on its way'), findsOneWidget);
    expect(find.text('All about n1'), findsOneWidget);
    expect(find.textContaining('New · ', findRichText: true), findsNWidgets(2));
    expect(server.calls, ['read all of rider']);

    await press(tester, find.byType(BackButton));
    expect(find.byTooltip('Notices'), findsOneWidget);
    await press(tester, find.byTooltip('Notices'));
    expect(find.textContaining('New · ', findRichText: true), findsNothing);
    expect(server.calls, ['read all of rider']);
    await closeApp(tester);
  });

  testWidgets('a press opens what it is about; what is over or is for another app has only its words', (tester) async {
    final server = FakeServer([jobJson('o1', 'AB12CD')])
      ..requests.add(requestJson('t1'))
      ..notes.addAll([
        _answer,
        _note('n2', 'rider_payout', 'Your money is on its way'),
        _note('n3', 'rider_kyc', 'You are verified'),
        _note('n4', 'job', 'Your order is ready', data: {'order_id': 'o1'}),
        _note('n5', 'job', 'This order was called off', data: {'order_id': 'o9'}),
        _note('n6', 'support', 'About your own dinner', data: {'ticket_id': 't7', 'role': 'customer'}),
        _note('n7', 'something_new', 'From a newer server'),
      ]);
    await openApp(tester, server);
    await press(tester, find.byTooltip('Notices, 7 new'));
    for (final (title, page) in [
      ('Our team answered', RequestScreen),
      ('Your money is on its way', EarningsScreen),
      ('You are verified', KycScreen),
      ('Your order is ready', TripScreen),
    ]) {
      await press(tester, find.text(title));
      expect(find.byType(page), findsOneWidget, reason: title);
      await press(tester, find.byType(BackButton).last);
      expect(find.byType(NoticesScreen), findsOneWidget, reason: title);
    }
    for (final title in ['This order was called off', 'About your own dinner', 'From a newer server']) {
      final row = tester.widget<ListTile>(find.widgetWithText(ListTile, title));
      expect(row.onTap, isNull, reason: title);
      expect(row.trailing, isNull, reason: title);
    }
    await closeApp(tester);
  });

  testWidgets('older news that is not in the list any more does not keep the dot', (tester) async {
    final server = FakeServer()
      ..notes.add(_note('n1', 'rider_kyc', 'You are verified', read: true))
      ..olderNews = 1;
    await openApp(tester, server);
    await press(tester, find.byTooltip('Notices, 1 new'));
    expect(server.calls, ['read all of rider']);
    await press(tester, find.byType(BackButton));
    expect(find.byTooltip('Notices'), findsOneWidget);
    await closeApp(tester);
  });

  testWidgets('nothing yet, no connection, and trying again', (tester) async {
    final server = FakeServer();
    await openApp(tester, server);
    server.connection = false;
    await press(tester, find.byTooltip('Notices'));
    expect(find.text(unreachable), findsOneWidget);
    server.connection = true;
    await press(tester, find.text('Try again'));
    expect(find.textContaining('Nothing yet'), findsOneWidget);
    expect(find.text(unreachable), findsNothing);
    await closeApp(tester);
  });

  testWidgets('a server that does not count them yet: a bell without a dot, and no error', (tester) async {
    final server = FakeServer()..refuses['unread of rider'] = ApiException(404, 'not_found', 'Not Found');
    await openApp(tester, server);
    expect(find.byTooltip('Notices'), findsOneWidget);
    expect(find.text('Not Found'), findsNothing);
    await closeApp(tester);
  });

  testWidgets('they stay new when the server can not be told', (tester) async {
    final server = FakeServer()
      ..notes.add(_answer)
      ..refuses['read all of rider'] = serverTrouble;
    await openApp(tester, server);
    await press(tester, find.byTooltip('Notices, 1 new'));
    expect(find.text('Something went wrong.'), findsNothing);
    server.refuses.clear();
    await press(tester, find.byType(BackButton));
    await press(tester, find.byTooltip('Notices, 1 new'));
    expect(server.calls, ['read all of rider', 'read all of rider']);
    await press(tester, find.byType(BackButton));
    expect(find.byTooltip('Notices'), findsOneWidget);
    await closeApp(tester);
  });

  group('the notice of an answer', () {
    const answer = Notice(
      kind: NoticeKind.support,
      title: 'Our team answered',
      body: 'It is on its way',
      data: {'ticket_id': 't1', 'role': 'rider'},
      channel: 'account_v1',
      tag: 'ticket-t1',
    );

    testWidgets('opens the request on top of the dashboard, and is gone from the phone then', (tester) async {
      final server = FakeServer()
        ..requests.add(requestJson('t1'))
        ..notes.add({..._answer});
      final notices = await _start(opener: answer);
      _phone.showing['ticket-t1'] = answer;
      await openApp(tester, server, auth: _auth, notices: notices);
      expect(find.byType(RequestScreen), findsOneWidget);
      expect(_phone.showing, isEmpty);
      expect(server.calls, ['read n1 of rider']);
      await press(tester, find.byType(BackButton));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(find.byTooltip('Notices'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('comes with a dot; while the request is on the screen the answer shows there instead', (tester) async {
      final server = FakeServer()..requests.add(requestJson('t1'));
      await openApp(tester, server, auth: _auth, notices: await _start());
      server.notes.add({..._answer});
      _phone.arrive(answer);
      await tester.pumpAndSettle();
      expect(_phone.shown.map((notice) => notice.title), ['Our team answered']);
      expect(find.byTooltip('Notices, 1 new'), findsOneWidget);

      await goTo(tester, '/help/t1');
      server
        ..notes.insert(0, {..._answer, 'id': 'n2'})
        ..requests[0] = requestJson('t1', {
          'updated_at': '2026-12-25T19:00:00Z',
          'messages': [
            {'at': '2026-12-25T19:00:00Z', 'from': 'team', 'text': 'It is on its way'},
          ],
        });
      _phone.arrive(answer);
      await tester.pumpAndSettle();
      expect(_phone.shown, hasLength(1));
      expect(find.text('It is on its way'), findsOneWidget);
      expect(server.calls, ['read n1 of rider', 'read n2 of rider']);
      await closeApp(tester);
    });

    testWidgets('for the same person as a customer: only its words, in a box', (tester) async {
      await openApp(tester, FakeServer(), auth: _auth, notices: await _start());
      _phone.tap(
        const Notice(
          kind: NoticeKind.support,
          title: 'Customer care',
          body: 'Your dinner is on its way.',
          data: {'ticket_id': 't7', 'role': 'customer'},
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(RequestScreen), findsNothing);
      expect(find.widgetWithText(AlertDialog, 'Customer care'), findsOneWidget);
      await closeApp(tester);
    });
  });

  group('our team suspends the rider', () {
    const title = 'Your rider account is suspended';
    const words =
        "You can't take deliveries for now. To know why, or if you think this is a mistake, write to our team under Help.";
    const suspension = Notice(kind: NoticeKind.riderKyc, title: title, body: words, channel: 'account_v1');

    void suspend(FakeServer server) => server
      ..profile = const RiderProfile(uid: 'demo-rider-1', name: 'Chidi Okafor', status: 'suspended')
      ..kyc = {'status': 'verified', 'suspended': true}
      ..notes.insert(0, _note('n1', 'rider_kyc', title));

    /// The dashboard says that they can't ride, and why the switch does not help.
    void expectStopped() {
      expect(find.text("You're offline"), findsOneWidget);
      expect(find.text("You're online"), findsNothing);
      expect(find.textContaining('Your rider account is not active'), findsOneWidget);
      expect(buttonNamed('Get help'), findsOneWidget);
    }

    /// The page behind the notice says so too, with the way to our team.
    Future<void> expectExplained(WidgetTester tester) async {
      expect(find.byType(KycScreen), findsOneWidget);
      expect(find.text(title), findsOneWidget);
      expect(find.text(words), findsOneWidget);
      expect(find.textContaining('You can go online'), findsNothing);
      await press(tester, buttonNamed('Get help'));
      expect(find.byType(HelpScreen), findsOneWidget);
    }

    testWidgets('while the app is open: the dashboard says so at once, and a press on the notice opens the words', (
      tester,
    ) async {
      final server = FakeServer();
      await openApp(tester, server, auth: _auth, notices: await _start());
      expect(find.text("You're online"), findsOneWidget);
      suspend(server);
      _phone.arrive(suspension);
      await tester.pumpAndSettle();
      expect(_phone.shown.single.title, title);
      expect(find.byTooltip('Notices, 1 new'), findsOneWidget);
      expectStopped();
      _phone.tap(suspension);
      await tester.pumpAndSettle();
      await expectExplained(tester);
      await closeApp(tester);
    });

    testWidgets('while they were in another app: the dashboard looks again when they come back', (tester) async {
      final server = FakeServer();
      await openApp(tester, server);
      const [
        AppLifecycleState.inactive,
        AppLifecycleState.hidden,
        AppLifecycleState.paused,
      ].forEach(tester.binding.handleAppLifecycleStateChanged);
      suspend(server);
      const [
        AppLifecycleState.hidden,
        AppLifecycleState.inactive,
        AppLifecycleState.resumed,
      ].forEach(tester.binding.handleAppLifecycleStateChanged);
      await tester.pumpAndSettle();
      expectStopped();
      await press(tester, find.byTooltip('Notices, 1 new'));
      await press(tester, find.text(title));
      await expectExplained(tester);
      await closeApp(tester);
    });

    testWidgets('and no notice got through: as soon as the server takes no position, the dashboard looks again', (
      tester,
    ) async {
      final server = FakeServer();
      final location = FakeLocation();
      await openApp(tester, server, location: location);
      suspend(server);
      await later(tester);
      expect(find.text("You're online"), findsOneWidget); // nobody has told this phone yet
      location.controller.add((const GeoPoint(lat: 6.44, lng: 3.47), 10));
      await tester.pumpAndSettle();
      expectStopped();
      await closeApp(tester);
    });

    testWidgets('and ends it: they can go online again, and the page has no word of it any more', (tester) async {
      const over = Notice(
        kind: NoticeKind.riderKyc,
        title: 'You can take deliveries again',
        body: 'The suspension is over. Go online when you are ready.',
      );
      final server = FakeServer();
      suspend(server);
      await openApp(tester, server, auth: _auth, notices: await _start());
      expectStopped();
      server
        ..profile = const RiderProfile(uid: 'demo-rider-1', name: 'Chidi Okafor', status: 'active')
        ..kyc = {'status': 'verified', 'suspended': false};
      _phone.arrive(over);
      await tester.pumpAndSettle();
      expect(find.text('Go online to get delivery offers'), findsOneWidget);
      expect(find.text('Get help'), findsNothing);
      _phone.tap(over);
      await tester.pumpAndSettle();
      expect(find.byType(KycScreen), findsOneWidget);
      expect(find.text('You can go online and take deliveries.'), findsOneWidget);
      expect(find.text(title), findsNothing);
      expect(find.text('Get help'), findsNothing);
      await closeApp(tester);
    });
  });

  testWidgets('the list fits a narrow phone with large letters', (tester) async {
    final server = FakeServer([jobJson('o1', 'AB12CD')])
      ..notes.addAll([
        _note('n1', 'job', 'The shop says that order #AB12CD is ready to collect', data: {'order_id': 'o1'}),
        _note('n2', 'rider_payout', 'Your money is on its way', read: true),
      ]);
    await openApp(tester, server, screen: const Size(360, 3000), letters: 1.6);
    await press(tester, find.byTooltip('Notices, 1 new'));
    await usableByEverybody(tester, 'the notices');
    await closeApp(tester);
  });
}
