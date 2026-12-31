import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/screens/help_screen.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/new_request_screen.dart';
import 'package:gud_meal_rider/screens/request_screen.dart';

import 'fake_server.dart';

final _aPast = {
  ...jobJson('o1', 'AB12CD'),
  'status': 'delivered',
  'delivered_at': '2026-12-24T13:00:00Z',
  'delivery_address': {
    'line1': 'Lekki Phase 1',
    'location': {'lat': 6.441, 'lng': 3.46},
  },
};

/// "Our team answered", as the list of notices has it.
Map<String, dynamic> _answered(String id, String request) => {
  'id': id,
  'kind': 'support',
  'title': 'Our team answered',
  'body': 'Your payout is on its way.',
  'data': {'ticket_id': request, 'role': 'rider'},
  'created_at': '2026-12-25T18:00:00Z',
  'read_at': null,
};

Map<String, dynamic> _said(String from, String text) => {'at': '2026-12-25T18:00:00Z', 'from': from, 'text': text};

Future<void> _openMenu(WidgetTester tester, String entry) async {
  await press(tester, find.byTooltip('Your account'));
  await press(tester, find.text(entry));
}

final _words = find.widgetWithText(TextField, 'What happened?');
final _reply = find.widgetWithText(TextField, 'Write to our team');

void main() {
  group('a new request', () {
    testWidgets('goes to our team once, and opens with its number', (tester) async {
      final server = FakeServer();
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      expect(find.byType(HelpScreen), findsOneWidget);
      expect(find.textContaining('Nothing yet'), findsOneWidget);

      await press(tester, buttonNamed('Write to our team'));
      await press(tester, buttonNamed('Send to our team'));
      expect(find.text('Choose what it is about'), findsOneWidget);
      expect(find.text('Tell us in a few words what happened'), findsOneWidget);
      expect(server.calls, isEmpty);

      await press(tester, find.text('Pay and payouts'));
      expect(find.text('Choose what it is about'), findsNothing);
      await tester.enterText(_words, '  My payout of Friday is missing ');
      await pressTwice(tester, buttonNamed('Send to our team'));
      expect(server.calls, ['ask as rider payment: My payout of Friday is missing']);
      expect(find.byType(RequestScreen), findsOneWidget);
      expect(find.text('Sent. Your number is HELP-3U6ZR4'), findsOneWidget);
      expect(find.text('HELP-3U6ZR4'), findsOneWidget);
      expect(find.text('Waiting for our team'), findsOneWidget);
      expect(find.text('We aim to answer within 2 hours.'), findsOneWidget);
      expect(find.text('My payout of Friday is missing'), findsOneWidget);

      await press(tester, find.byType(BackButton)); // not back to the form
      expect(find.byType(NewRequestScreen), findsNothing);
      expect(find.textContaining('HELP-3U6ZR4 · '), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('says no to a second one while the first is on its way', (tester) async {
      final server = FakeServer()..slow = Completer();
      await openApp(tester, server);
      await goTo(tester, '/help/new');
      await press(tester, find.text('Something else'));
      await tester.enterText(_words, 'I have a question');
      await tester.tap(buttonNamed('Send to our team'));
      await tester.pump();
      expect(isOn(tester, buttonNamed('Sending…')), isFalse);
      expect(tester.widget<TextField>(_words).readOnly, isTrue); // what is typed now would be lost
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(server.calls, ['ask as rider other: I have a question']);
      await closeApp(tester);
    });

    for (final older in [false, true]) {
      testWidgets('can be about the delivery in hand or one of the last${older ? ', also with an older server' : ''}', (
        tester,
      ) async {
        final inHand = jobJson('o2', 'EF34GH', shop: 'CareFirst Pharmacy');
        // An older server has the one in hand in both lists.
        final server = FakeServer([inHand])
          ..past.addAll([
            if (older) inHand,
            {..._aPast},
          ]);
        await openApp(tester, server);
        await goTo(tester, '/help/new');
        await press(tester, find.text('Is it about a delivery?'));
        expect(find.text('Jollof Junction · #AB12CD'), findsOneWidget);
        await press(tester, find.text('CareFirst Pharmacy · #EF34GH'));
        expect(find.text('About CareFirst Pharmacy · #EF34GH'), findsOneWidget);
        await closeApp(tester);
      });
    }

    testWidgets('names each delivery by how it ended for the rider', (tester) async {
      final server = FakeServer([jobJson('o9', 'NOW999')])
        ..past.addAll([
          {..._aPast, 'status': 'refunded', 'delivered_at': '2026-12-24T13:00:00Z'},
          {..._aPast, 'id': 'o2', 'short_code': 'EF34GH', 'status': 'refund_pending', 'delivered_at': null},
          {..._aPast, 'id': 'o3', 'short_code': 'IJ56KL', 'status': 'disputed', 'delivered_at': null},
        ]);
      await openApp(tester, server);
      await goTo(tester, '/help/new');
      await press(tester, find.text('Is it about a delivery?'));
      String said(String code) {
        final line = find.widgetWithText(ListTile, 'Jollof Junction · #$code');
        return (tester.widget<ListTile>(line).subtitle! as Text).data!;
      }

      expect(said('NOW999'), 'Rider assigned');
      expect(said('AB12CD'), endsWith(' · Delivered'));
      expect(said('EF34GH'), 'Cancelled');
      expect(said('IJ56KL'), 'Stopped');
      await closeApp(tester);
    });

    testWidgets('can be about none; a newcomer has none to choose', (tester) async {
      final server = FakeServer();
      await openApp(tester, server);
      await goTo(tester, '/help/new');
      await press(tester, find.text('Is it about a delivery?'));
      expect(find.text('You have no deliveries yet.'), findsOneWidget);
      await press(tester, find.text('It is not about a delivery'));
      expect(find.text('Is it about a delivery?'), findsOneWidget);
      await closeApp(tester);

      server.past.add({..._aPast});
      await openApp(tester, server);
      await goTo(tester, '/help/new');
      await press(tester, find.text('Is it about a delivery?'));
      await press(tester, find.text('Jollof Junction · #AB12CD'));
      expect(find.text('About Jollof Junction · #AB12CD'), findsOneWidget);

      await press(tester, find.text('About Jollof Junction · #AB12CD'));
      await press(tester, find.text('It is not about a delivery'));
      expect(find.text('Is it about a delivery?'), findsOneWidget);

      await press(tester, find.text('Is it about a delivery?'));
      await press(tester, find.text('Jollof Junction · #AB12CD'));
      await press(tester, find.text('A shop'));
      await tester.enterText(_words, 'They made me wait an hour');
      await press(tester, buttonNamed('Send to our team'));
      expect(server.calls, ['ask as rider shop o1: They made me wait an hour']);
      await closeApp(tester);
    });

    testWidgets('goes out also when the last deliveries can not be read', (tester) async {
      final server = FakeServer()..refuses['past deliveries'] = serverTrouble;
      await openApp(tester, server);
      await goTo(tester, '/help/new?job=o1');
      expect(find.text('About the delivery you chose'), findsOneWidget);
      await press(tester, find.text('About the delivery you chose'));
      expect(find.text('Something went wrong.'), findsOneWidget);
      server.refuses.clear();
      server.past.add({..._aPast});
      await press(tester, find.text('Try again'));
      expect(find.text('Jollof Junction · #AB12CD'), findsOneWidget);
      await press(tester, find.text('Jollof Junction · #AB12CD'));
      await press(tester, find.text('My account'));
      await tester.enterText(_words, 'My name is wrong');
      await press(tester, buttonNamed('Send to our team'));
      expect(server.calls, ['ask as rider account o1: My name is wrong']);
      await closeApp(tester);
    });

    testWidgets('keeps every word when it did not get there, and is not sent twice when only the answer was lost', (
      tester,
    ) async {
      final server = FakeServer()..connection = true;
      await openApp(tester, server);
      await goTo(tester, '/help/new');
      await press(tester, find.text('Something else'));
      await tester.enterText(_words, 'I have a question');
      server.connection = false;
      await press(tester, buttonNamed('Send to our team'));
      expect(find.text(unreachable), findsOneWidget);
      expect(find.text('I have a question'), findsOneWidget);

      server
        ..connection = true
        ..loses.add('ask as rider other: I have a question');
      await press(tester, buttonNamed('Send to our team'));
      expect(find.text(unreachable), findsOneWidget);
      await press(tester, buttonNamed('Send to our team'));
      expect(find.byType(RequestScreen), findsOneWidget);
      expect(server.requests, hasLength(1));
      await closeApp(tester);
    });

    testWidgets("says what the server says when it doesn't take it", (tester) async {
      final server = FakeServer()
        ..refuses['ask as rider other: I have a question'] = ApiException(403, 'permission_denied', 'Not one of yours');
      await openApp(tester, server);
      await goTo(tester, '/help/new');
      await press(tester, find.text('Something else'));
      await tester.enterText(_words, 'I have a question');
      await press(tester, buttonNamed('Send to our team'));
      expect(find.text('Not one of yours'), findsOneWidget);
      expect(find.byType(NewRequestScreen), findsOneWidget);
      await closeApp(tester);
    });
  });

  group("the rider's requests", () {
    testWidgets('are a list, the new answers stand out until they are read', (tester) async {
      final server = FakeServer()
        ..requests.addAll([
          requestJson('t1', {
            'order_id': 'o1',
            'order_code': 'AB12CD',
            'restaurant_name': 'Jollof Junction',
            'messages': [_said('team', 'Your payout is on its way.')],
          }),
          requestJson('t2', {'category_label': 'My account', 'reference': 'HELP-2B', 'status_label': 'Solved'}),
          requestJson('t3', {'category_label': 'A shop', 'reference': 'HELP-3C'}),
          requestJson('t4', {'category_label': 'Something else', 'reference': 'HELP-4D'}),
        ])
        ..notes.addAll([_answered('n1', 't1'), _answered('n2', 't9')]);
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      expect(find.text('Pay and payouts'), findsOneWidget);
      expect(find.textContaining('HELP-3U6ZR4 · #AB12CD'), findsOneWidget);
      expect(find.text('Solved'), findsOneWidget);
      expect(find.text('New answer'), findsOneWidget);
      expect(find.text('Something else'), findsNothing); // the older ones on request
      await press(tester, find.text('Show all 4'));
      expect(find.text('Something else'), findsOneWidget);

      await press(tester, find.text('Pay and payouts'));
      expect(find.text('Jollof Junction · #AB12CD'), findsOneWidget);
      expect(server.calls, ['read n1 of rider']); // the other notice is about something else
      await press(tester, find.byType(BackButton));
      expect(find.text('New answer'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('a new answer to an older one is not behind "Show all"', (tester) async {
      final server = FakeServer()
        ..requests.addAll([
          requestJson('t1', {'category_label': 'My account'}),
          requestJson('t2', {'category_label': 'A shop'}),
          requestJson('t3', {'category_label': 'Something else'}),
          requestJson('t4', {
            'messages': [_said('team', 'Your payout is on its way.')],
          }),
          requestJson('t5', {'category_label': 'A delivery'}),
        ])
        ..notes.add(_answered('n1', 't4'));
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      expect(find.text('New answer'), findsOneWidget);
      expect(find.textContaining('Show all'), findsNothing);
      await press(tester, find.text('Pay and payouts'));
      expect(find.text('Your payout is on its way.'), findsOneWidget);
      await press(tester, find.byType(BackButton));
      expect(find.text('New answer'), findsNothing);
      expect(find.text('Pay and payouts'), findsOneWidget); // read, and still where it was
      await closeApp(tester);
    });

    testWidgets('that our team has one is no answer to it', (tester) async {
      Map<String, dynamic> received(String id, String request) => {
        ..._answered(id, request),
        'title': 'We have your request',
        'body': 'Closing my account, number HELP-3U6ZR4. We aim to answer within 2 hours.',
      };
      final server = FakeServer()
        ..requests.addAll([
          requestJson('t1', {'category_label': 'Closing my account'}),
          requestJson('t2', {'category_label': 'A shop', 'status': 'in_progress', 'status_label': 'Being looked into'}),
          requestJson('t3', {
            'messages': [_said('team', 'It is on its way.')],
          }),
          requestJson('t4', {
            'category_label': 'Something else',
            'status': 'escalated',
            'status_label': 'Passed on to a senior member of our team',
          }),
        ])
        ..notes.addAll([
          received('n1', 't1'),
          _answered('n2', 't2'),
          _answered('n3', 't3'),
          received('n4', 't3'),
          received('n5', 't4'),
        ]);
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      await press(tester, find.text('Show all 4'));
      Finder newAnswer(String request) =>
          find.descendant(of: find.widgetWithText(ListTile, request), matching: find.text('New answer'));
      expect(newAnswer('Closing my account'), findsNothing); // just sent
      expect(newAnswer('Something else'), findsNothing); // moved up because nobody answered in time
      expect(newAnswer('A shop'), findsOneWidget);
      expect(newAnswer('Pay and payouts'), findsOneWidget);

      await press(tester, find.text('Closing my account'));
      expect(server.calls, ['read n1 of rider']);
      await press(tester, find.byType(BackButton));
      await press(tester, find.byType(BackButton));
      server.requests[0] = requestJson('t1', {
        'category_label': 'Closing my account',
        'messages': [_said('team', 'We call you tomorrow.')],
      });
      server.notes.add(_answered('n6', 't1'));
      await _openMenu(tester, 'Help');
      expect(newAnswer('Closing my account'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('are read again when the page opens; without a connection what was there stays', (tester) async {
      final server = FakeServer()..requests.add(requestJson('t1'));
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      await press(tester, find.byType(BackButton));
      server.requests[0] = requestJson('t1', {'status_label': 'Our team is on it'});
      await _openMenu(tester, 'Help');
      expect(find.text('Our team is on it'), findsOneWidget);
      await press(tester, find.byType(BackButton));
      server.connection = false;
      await _openMenu(tester, 'Help');
      expect(find.text(unreachable), findsWidgets);
      expect(find.text('Our team is on it'), findsOneWidget);
      server.connection = true;
      await press(tester, find.text('Try again'));
      expect(find.text(unreachable), findsNothing);
      await closeApp(tester);
    });

    testWidgets('are not asked for by somebody who is no rider: they find the contacts', (tester) async {
      final server = FakeServer()
        ..refuses['profile'] = ApiException(403, 'permission_denied', 'Rider account required')
        ..refuses['kyc'] = ApiException(403, 'permission_denied', 'Rider account required');
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      expect(find.text('Write to our team'), findsNothing);
      expect(find.text('Once you have signed up as a rider, you can write to our team here.'), findsOneWidget);
      expect(find.text('+2348000000002'), findsOneWidget);
      await closeApp(tester);
    });
  });

  group('the other ways to reach us', () {
    testWidgets('open outside the app', (tester) async {
      final opened = <String>[];
      var opens = true;
      await openApp(
        tester,
        FakeServer(),
        opener: (uri) async {
          opened.add('$uri');
          return opens;
        },
      );
      await _openMenu(tester, 'Help');
      for (final way in ['WhatsApp', 'Call us', 'Email']) {
        await press(tester, find.text(way));
      }
      expect(opened, ['https://wa.me/2348000000001', 'tel:+2348000000002', 'mailto:help@example.com']);
      expect(find.text('Every day, 8am to 10pm'), findsOneWidget);
      opens = false;
      await press(tester, find.text('Call us'));
      expect(find.text('Could not open that on this phone'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('are only the ones that are set up', (tester) async {
      final server = FakeServer()..contacts = const SupportContacts(email: 'help@example.com');
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      expect(find.text('Email'), findsOneWidget);
      expect(find.text('WhatsApp'), findsNothing);
      expect(find.text('Call us'), findsNothing);
      await closeApp(tester);

      server.contacts = const SupportContacts();
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      expect(find.text('Other ways to reach us'), findsNothing);
      expect(buttonNamed('Write to our team'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('come with an error of their own, and the requests stay', (tester) async {
      final server = FakeServer()
        ..requests.add(requestJson('t1'))
        ..refuses['contacts'] = serverTrouble;
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      expect(find.text('Something went wrong.'), findsOneWidget);
      expect(find.text('Pay and payouts'), findsOneWidget);
      server.refuses.clear();
      await press(tester, find.text('Try again'));
      expect(find.text('Call us'), findsOneWidget);
      await closeApp(tester);
    });
  });

  group('a request', () {
    testWidgets('is a conversation', (tester) async {
      final server = FakeServer()
        ..requests.add(
          requestJson('t1', {
            'messages': [_said('team', 'Which week was it?'), _said('rider', 'The last one'), _said('shop', 'Hello')],
          }),
        );
      await openApp(tester, server);
      await goTo(tester, '/help/t1');
      expect(find.text('You'), findsNWidgets(2)); // what they asked first, and what they answered
      expect(find.text('Our team'), findsOneWidget);
      expect(find.text('The shop'), findsOneWidget);

      await press(tester, buttonNamed('Send'));
      expect(find.text('Write a few words first'), findsOneWidget);
      await tester.enterText(_reply, 'It was 5,000 naira');
      await pressTwice(tester, buttonNamed('Send'));
      expect(server.calls, ['reply t1: It was 5,000 naira']);
      expect(find.text('Write a few words first'), findsNothing);
      expect(find.text('It was 5,000 naira'), findsOneWidget); // in the conversation, no longer in the field
      expect(find.text('You'), findsNWidgets(3));
      await closeApp(tester);
    });

    testWidgets('is looked at again every half a minute, until it is over', (tester) async {
      final server = FakeServer()..requests.add(requestJson('t1'));
      await openApp(tester, server);
      await goTo(tester, '/help/t1');
      server.requests[0] = requestJson('t1', {
        'status': 'resolved',
        'status_label': 'Solved',
        'answer_text': null,
        'updated_at': '2026-12-25T19:00:00Z',
        'messages': [_said('team', 'It is on its way')],
        'can': {'reply': true, 'photo': false, 'escalate': false, 'reopen': true, 'rate': true},
      });
      server.notes.add(_answered('n1', 't1'));
      await tester.pump(const Duration(seconds: 30));
      await tester.pumpAndSettle();
      expect(find.text('It is on its way'), findsOneWidget);
      expect(find.text('Solved'), findsOneWidget);
      expect(server.calls, ['read n1 of rider']); // seen on the page: no news any more
      server.requests[0] = requestJson('t1', {'status_label': 'Not looked at'});
      await tester.pump(const Duration(seconds: 60));
      await tester.pumpAndSettle();
      expect(find.text('Solved'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('keeps the words of a reply that did not get there', (tester) async {
      final server = FakeServer()..requests.add(requestJson('t1'));
      await openApp(tester, server);
      await goTo(tester, '/help/t1');
      await tester.enterText(_reply, 'It was 5,000 naira');
      server.refuses['reply t1: It was 5,000 naira'] = serverTrouble;
      await press(tester, buttonNamed('Send'));
      expect(find.text('Something went wrong.'), findsOneWidget);
      expect(tester.widget<TextField>(_reply).controller!.text, 'It was 5,000 naira');

      // This time it does, and only the answer is lost.
      server
        ..refuses.clear()
        ..loses.add('reply t1: It was 5,000 naira');
      await press(tester, buttonNamed('Send'));
      expect(tester.widget<TextField>(_reply).controller!.text, isEmpty);
      expect(find.text('It was 5,000 naira'), findsOneWidget);
      expect(find.text(unreachable), findsNothing);
      await closeApp(tester);
    });

    testWidgets('keeps what is typed while a reply is on its way', (tester) async {
      final server = FakeServer()..requests.add(requestJson('t1'));
      await openApp(tester, server);
      await goTo(tester, '/help/t1');
      await tester.enterText(_reply, 'It was 5,000 naira');
      server.slow = Completer();
      await tester.tap(buttonNamed('Send'));
      await tester.pump();
      await tester.enterText(_reply, 'It was 5,000 naira, two weeks ago');
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(server.calls, ['reply t1: It was 5,000 naira']);
      expect(tester.widget<TextField>(_reply).controller!.text, 'It was 5,000 naira, two weeks ago');
      await closeApp(tester);
    });

    testWidgets('was closed meanwhile: the words stay to be copied', (tester) async {
      final server = FakeServer()..requests.add(requestJson('t1'));
      await openApp(tester, server);
      await goTo(tester, '/help/t1');
      await tester.enterText(_reply, 'One more thing');
      server.refuses['reply t1: One more thing'] = ApiException(409, 'conflict', 'This request is closed.');
      server.requests[0] = requestJson('t1', {'status': 'closed', 'status_label': 'Closed', 'can': const {}});
      await press(tester, buttonNamed('Send'));
      expect(find.text('This request is closed.'), findsOneWidget);
      expect(_reply, findsNothing);
      expect(find.text('One more thing'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('takes photos, and shows the ones it has', (tester) async {
      final server = FakeServer()
        ..requests.add(requestJson('t1', {'photos': 1}))
        ..refuses['photo 0 of t1'] = serverTrouble;
      final photos = FakePhotos();
      await openApp(tester, server, photos: photos);
      await goTo(tester, '/help/t1');
      server.refuses.clear();
      await press(tester, find.byTooltip('Photo 1 of 1 did not load. Try again'));
      expect(find.bySemanticsLabel('Photo 1 of 1'), findsOneWidget);

      photos.next = PlatformException(code: 'camera_access_denied');
      await press(tester, buttonNamed('Add a photo'));
      await press(tester, buttonNamed('Take a photo'));
      expect(find.textContaining('The app may not use the camera'), findsOneWidget);
      photos.next = aPhoto;
      server.refuses['photo for t1'] = serverTrouble;
      await press(tester, buttonNamed('Choose a photo'));
      expect(find.text('Something went wrong.'), findsOneWidget);
      server.refuses.clear();
      await press(tester, buttonNamed('Send the photo again'));
      expect(server.calls, ['photo for t1', 'photo for t1']);
      expect(find.bySemanticsLabel('Photo 2 of 2'), findsOneWidget);
      expect(find.text('Send the photo again'), findsNothing);

      server.refuses['photo for t1'] = ApiException(409, 'conflict', 'A request can have 4 photos');
      await press(tester, buttonNamed('Add a photo'));
      await press(tester, buttonNamed('Choose a photo'));
      expect(find.text('A request can have 4 photos'), findsOneWidget);
      await press(tester, buttonNamed('Leave it out'));
      expect(find.text('A request can have 4 photos'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('goes to a manager, comes back, and is rated, once each', (tester) async {
      final server = FakeServer()
        ..requests.add(
          requestJson('t1', {
            'can': {'reply': true, 'photo': true, 'escalate': true, 'reopen': false, 'rate': false},
          }),
        );
      await openApp(tester, server);
      await goTo(tester, '/help/t1');
      await press(tester, buttonNamed('This is not solved: ask a manager'));
      await tester.enterText(find.widgetWithText(TextField, 'What is still wrong? (optional)'), 'Nobody called');
      await pressTwice(tester, buttonNamed('Ask a manager'));
      expect(server.calls, ['manager t1: Nobody called']);
      expect(find.text('Passed on to a senior member of our team'), findsOneWidget);
      expect(buttonNamed('This is not solved: ask a manager'), findsNothing);

      server.calls.clear();
      server.requests[0] = requestJson('t1', {
        'status': 'resolved',
        'status_label': 'Solved',
        'can': {'reply': true, 'photo': false, 'escalate': false, 'reopen': true, 'rate': true},
      });
      await tester.pump(const Duration(seconds: 30));
      await tester.pumpAndSettle();
      await press(tester, find.byTooltip('4 stars'));
      await tester.enterText(find.widgetWithText(TextField, 'What can we do better? (optional)'), 'Be quicker');
      await pressTwice(tester, buttonNamed('Send rating'));
      expect(server.calls, ['rate t1 4: Be quicker']);
      expect(find.text('You gave our help 4 of 5 stars. Thank you.'), findsOneWidget);

      await press(tester, buttonNamed('It is not solved'));
      await press(tester, buttonNamed('Open it again'));
      expect(find.text('Tell us in a few words what is still wrong'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'What is still wrong?'), 'The money is not there');
      server.refuses['reopen t1: The money is not there'] = serverTrouble;
      await press(tester, buttonNamed('Open it again'));
      expect(find.text('Something went wrong.'), findsOneWidget); // the sheet stays, with the words
      server.refuses.clear();
      await press(tester, buttonNamed('Open it again'));
      expect(server.calls.last, 'reopen t1: The money is not there');
      expect(find.text('Waiting for our team'), findsOneWidget);
      expect(find.text('The money is not there'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('has a number that can be copied', (tester) async {
      final copied = <Object?>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') copied.add((call.arguments as Map)['text']);
        return null;
      });
      addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));
      await openApp(tester, FakeServer()..requests.add(requestJson('t1')));
      await goTo(tester, '/help/t1');
      await press(tester, find.byTooltip('Copy the number of your request'));
      expect(copied, ['HELP-3U6ZR4']);
      expect(find.text('Copied'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('that can not be read says so; one from an older server shows what there is', (tester) async {
      final server = FakeServer()
        ..requests.add({'id': 't1', 'category': 'payment', 'status': 'in_progress', 'description': 'Where is my pay?'})
        ..refuses['request t1'] = serverTrouble;
      await openApp(tester, server);
      await _openMenu(tester, 'Help');
      await press(tester, find.text('Pay and payouts'));
      expect(find.text('Something went wrong.'), findsOneWidget);
      server.refuses.clear();
      await press(tester, find.text('Try again'));
      expect(find.text('Where is my pay?'), findsOneWidget);
      expect(find.text('Pay and payouts'), findsOneWidget);
      expect(find.byTooltip('Copy the number of your request'), findsNothing);
      await closeApp(tester);
    });
  });

  testWidgets('help is on top of the dashboard', (tester) async {
    await openApp(tester, FakeServer());
    await _openMenu(tester, 'Help');
    await press(tester, find.byType(BackButton));
    expect(find.byType(RiderHomeScreen), findsOneWidget);
    await closeApp(tester);
  });

  for (final dark in [false, true]) {
    testWidgets('help fits a narrow phone with large letters${dark ? ', dark' : ''}', (tester) async {
      tester.platformDispatcher.platformBrightnessTestValue = dark ? Brightness.dark : Brightness.light;
      addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
      final server = FakeServer()
        ..past.add({..._aPast})
        ..notes.add(_answered('n1', 't1'))
        ..requests.addAll([
          requestJson('t1', {
            'order_code': 'AB12CD',
            'restaurant_name': 'CareFirst Pharmacy and Beauty Store Lekki',
            'photos': 3,
            'messages': [_said('team', 'We asked the bank, and it says that your payout went out this morning.')],
            'can': {'reply': true, 'photo': true, 'escalate': true, 'reopen': true, 'rate': true},
          }),
        ]);
      await openApp(tester, server, screen: const Size(360, 3000), letters: 1.6);
      await _openMenu(tester, 'Help');
      await usableByEverybody(tester, 'help');
      await press(tester, buttonNamed('Write to our team'));
      await press(tester, buttonNamed('Send to our team'));
      await usableByEverybody(tester, 'a new request');
      await press(tester, find.text('Is it about a delivery?'));
      await usableByEverybody(tester, 'the last deliveries');
      await press(tester, find.text('Jollof Junction · #AB12CD'));
      await press(tester, find.byType(BackButton));
      await press(tester, find.text('Pay and payouts'));
      await press(tester, find.byTooltip('5 stars'));
      await usableByEverybody(tester, 'a request');
      await press(tester, buttonNamed('It is not solved'));
      await usableByEverybody(tester, 'a few words more');
      await closeApp(tester);
    });
  }
}
