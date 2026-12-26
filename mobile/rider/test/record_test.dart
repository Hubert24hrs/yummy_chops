import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/screens/record_screen.dart';

import 'fake_server.dart';

/// As the server sends it.
const _good = {
  'offers': 15,
  'accepted': 12,
  'declined': 2,
  'missed': 1,
  'handed_back': 1,
  'taken_away': 0,
  'delivered': 14,
  'acceptance_rate': 0.8,
  'on_time_rate': 0.955,
  'to_shop_minutes': 8.6,
  'wait_at_shop_minutes': 0.4,
  'reasons': [
    {'text': 'Too far away', 'count': 2},
    {'text': 'The shop is closed', 'count': 1},
  ],
  'complaints': 1,
  'rating': 4.72,
  'rating_count': 101,
};

/// A newcomer: nothing to work anything out from. The rating is the one everybody starts with.
const _nothing = {
  'offers': 0,
  'accepted': 0,
  'declined': 0,
  'missed': 0,
  'handed_back': 0,
  'taken_away': 0,
  'delivered': 0,
  'acceptance_rate': null,
  'on_time_rate': null,
  'to_shop_minutes': null,
  'wait_at_shop_minutes': null,
  'reasons': <Object>[],
  'complaints': 0,
  'rating': 5.0,
  'rating_count': 0,
};

/// The value that stands with this title.
Finder _figure(String title, String value) => find.descendant(
  of: find.ancestor(of: find.text(title), matching: find.byType(MergeSemantics)),
  matching: find.text(value),
);

void main() {
  testWidgets('every figure comes with a sentence, for 7, 30 or 90 days', (tester) async {
    final server = FakeServer()..record = _good;
    await openApp(tester, server);
    await press(tester, find.byTooltip('Your account'));
    await press(tester, find.text('My record'));
    expect(find.byType(RecordScreen), findsOneWidget);
    for (final (title, value) in [
      ('Delivered', '14'),
      ('On time', '96%'),
      ('To the shop', '9 min'),
      ('Waiting at the shop', 'Under 1 min'),
      ('Jobs you took', '80%'),
      ('Jobs you declined', '2'),
      ('Offers you missed', '1'),
      ('Jobs you gave back', '1'),
      ('Jobs that went to another rider', '0'),
      ('Your rating', '★ 4.7'),
      ('Complaints', '1'),
    ]) {
      expect(_figure(title, value), findsOneWidget, reason: title);
    }
    expect(find.text('You took 12 of the 15 jobs that we offered you.'), findsOneWidget);
    expect(find.textContaining('From all 101 ratings'), findsOneWidget);
    expect(find.text('Too far away · 2 times'), findsOneWidget);
    expect(find.text('The shop is closed · once'), findsOneWidget);
    expect(find.text('No data yet'), findsNothing);

    server.record = {..._good, 'delivered': 3};
    await press(tester, find.text('7 days'));
    expect(_figure('Delivered', '3'), findsOneWidget);
    server.record = {..._good, 'delivered': 41};
    await press(tester, find.text('90 days'));
    expect(_figure('Delivered', '41'), findsOneWidget);
    await closeApp(tester);
  });

  testWidgets('a newcomer reads "No data yet" where there is nothing to work it out from', (tester) async {
    await openApp(tester, FakeServer()..record = _nothing);
    await goTo(tester, '/record');
    for (final title in ['On time', 'To the shop', 'Waiting at the shop', 'Jobs you took', 'Your rating']) {
      expect(_figure(title, 'No data yet'), findsOneWidget, reason: title);
    }
    expect(_figure('Complaints', 'None'), findsOneWidget);
    expect(find.textContaining('Well done!'), findsNothing); // nothing delivered yet
    expect(find.textContaining('Your reasons'), findsNothing);
    expect(find.textContaining('★ 5'), findsNothing); // a rating nobody gave
    await closeApp(tester);
  });

  testWidgets('after the very first job the sentences speak of one', (tester) async {
    const first = {
      'offers': 1,
      'accepted': 1,
      'acceptance_rate': 1.0,
      'delivered': 1,
      'rating': 4.0,
      'rating_count': 1,
    };
    await openApp(tester, FakeServer()..record = {..._nothing, ...first});
    await goTo(tester, '/record');
    expect(_figure('Jobs you took', '100%'), findsOneWidget);
    expect(find.text('We offered you one job in these days.'), findsOneWidget);
    expect(_figure('Your rating', '★ 4.0'), findsOneWidget);
    expect(find.textContaining('From the one rating that a customer gave you'), findsOneWidget);
    expect(find.textContaining('Well done!'), findsOneWidget);
    await closeApp(tester);
  });

  testWidgets('no connection: it says so and tries again; an answer without fields does not break it', (tester) async {
    final server = FakeServer()..refuses['record of 30 days'] = serverTrouble;
    await openApp(tester, server);
    await goTo(tester, '/record');
    expect(find.text('Something went wrong.'), findsOneWidget);
    server.refuses.clear();
    await press(tester, find.text('Try again')); // it is empty
    expect(_figure('Delivered', '0'), findsOneWidget);
    expect(_figure('Your rating', 'No data yet'), findsOneWidget);

    server.record = {'delivered': 'many'}; // nothing this app can read: no technical words
    await press(tester, find.text('7 days'));
    expect(find.text('Something went wrong. Please try again in a moment.'), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
    await closeApp(tester);
  });

  testWidgets('is not offered to somebody who is no rider', (tester) async {
    await openApp(
      tester,
      FakeServer()
        ..refuses['profile'] = ApiException(403, 'permission_denied', 'Rider account required')
        ..refuses['kyc'] = ApiException(403, 'permission_denied', 'Rider account required'),
    );
    await press(tester, find.byTooltip('Your account'));
    expect(find.text('My record'), findsNothing);
    expect(find.text('Help'), findsOneWidget);
    await closeApp(tester);
  });

  for (final letters in [1.0, 1.6]) {
    testWidgets('fits a narrow phone with letters x$letters', (tester) async {
      await openApp(
        tester,
        FakeServer()..record = {..._good, 'wait_at_shop_minutes': null},
        screen: const Size(360, 4000),
        letters: letters,
      );
      await goTo(tester, '/record');
      await usableByEverybody(tester, 'the record');
      await closeApp(tester);
    });
  }
}
