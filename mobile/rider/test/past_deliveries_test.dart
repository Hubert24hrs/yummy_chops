import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/screens/earnings_screen.dart';
import 'package:gud_meal_rider/screens/new_request_screen.dart';
import 'package:gud_meal_rider/screens/past_deliveries_screen.dart';

import 'fake_server.dart';

/// A finished job, as the server sends it: only the area is left of the address.
Map<String, dynamic> _done(String id, String code, [Map<String, dynamic> change = const {}]) => {
  ...jobJson(id, code),
  'status': 'completed',
  'restaurant_phone': null,
  'customer_name': 'Ada',
  'picked_up_at': '2026-12-24T12:40:00Z',
  'delivered_at': '2026-12-24T13:00:00Z',
  'photo_at': null,
  'hub_handover': false,
  'delivery_address': {
    'line1': 'Lekki Phase 1',
    'area': 'Lekki Phase 1',
    'location': {'lat': 6.44, 'lng': 3.46},
    'contact_phone': null,
  },
  ...change,
};

final _package = _done('p1', 'PK12GE', {
  'vertical': 'parcel',
  'restaurant_name': 'Package',
  'restaurant_address': 'Yaba',
  'parcel': {
    'pickup': {
      'name': '',
      'phone': '',
      'line1': 'Yaba',
      'location': {'lat': 6.51, 'lng': 3.37},
    },
    'dropoff': {
      'name': '',
      'phone': '',
      'line1': 'Lekki Phase 1',
      'location': {'lat': 6.44, 'lng': 3.46},
    },
    'size': 'medium',
    'category': 'clothing',
  },
});

Finder _card(String title) => find.ancestor(of: find.text(title), matching: find.byType(Card));
Finder _on(String title, Finder what) => find.descendant(of: _card(title), matching: what);

String _justNow() => DateTime.now().toUtc().subtract(const Duration(minutes: 20)).toIso8601String();

void main() {
  testWidgets('under Earnings: when, from where to which area, and what each one paid', (tester) async {
    final server = FakeServer()
      ..past.addAll([
        jobJson('o9', 'NOW999'), // as an older server does
        _done('o1', 'AB12CD'),
        _package,
        _done('o2', 'EF34GH', {'status': 'cancelled', 'delivered_at': null}),
        _done('o3', 'IJ56KL', {'status': 'refund_pending'}),
      ]);
    await openApp(tester, server);
    await press(tester, find.byTooltip('Earnings'));
    await press(tester, find.text('Past deliveries'));
    expect(find.byType(PastDeliveriesScreen), findsOneWidget);
    expect(find.textContaining('NOW999'), findsNothing); // still in hand: it has its own page

    const shop = 'Jollof Junction · #AB12CD';
    expect(_on(shop, find.textContaining('Delivered · ')), findsOneWidget);
    expect(_on(shop, find.text('From Jollof Junction to Lekki Phase 1')), findsOneWidget);
    expect(_on(shop, find.text('You earned ${formatNaira(60990)}')), findsOneWidget);
    expect(_on('Package · #PK12GE', find.text('From Yaba to Lekki Phase 1')), findsOneWidget);

    // What ended early may pay a part or nothing: no sum that could be wrong.
    const off = 'Jollof Junction · #EF34GH';
    expect(_on(off, find.textContaining('Cancelled · picked up ')), findsOneWidget);
    expect(_on(off, find.textContaining('You earned')), findsNothing);
    // They delivered it. What the customer gets back is not about them.
    const back = 'Jollof Junction · #IJ56KL';
    expect(_on(back, find.textContaining('Delivered · ')), findsOneWidget);
    expect(_on(back, find.textContaining('You earned')), findsNothing);
    expect(find.text('Add a photo'), findsNothing); // too long ago
    await closeApp(tester);
  });

  testWidgets('"Get help with this delivery" opens a request about it', (tester) async {
    final server = FakeServer()..past.addAll([_done('o1', 'AB12CD'), _done('o2', 'EF34GH')]);
    await openApp(tester, server);
    await goTo(tester, '/past-deliveries');
    await press(tester, _on('Jollof Junction · #EF34GH', find.text('Get help with this delivery')));
    expect(find.byType(NewRequestScreen), findsOneWidget);
    expect(find.text('About Jollof Junction · #EF34GH'), findsOneWidget);
    await press(tester, find.text('Pay and payouts'));
    await tester.enterText(find.widgetWithText(TextField, 'What happened?'), 'The pay is not right');
    await press(tester, buttonNamed('Send to our team'));
    expect(server.calls, ['ask as rider payment o2: The pay is not right']);
    await press(tester, find.byType(BackButton).last);
    expect(find.byType(PastDeliveriesScreen), findsOneWidget);
    await closeApp(tester);
  });

  testWidgets('for an hour a photo can still be added, not to what went to a hub', (tester) async {
    final server = FakeServer()
      ..past.addAll([
        _done('o1', 'AB12CD', {'delivered_at': _justNow()}),
        {..._package, 'delivered_at': _justNow(), 'hub_handover': true, 'called_back': true},
      ]);
    await openApp(tester, server);
    await goTo(tester, '/past-deliveries');
    expect(find.textContaining('Brought back to the hub · '), findsOneWidget);
    expect(find.text('Add a photo'), findsOneWidget);
    expect(find.text('Did a neighbour or the gate take it? For an hour you can add a photo.'), findsOneWidget);
    server.refuses['photo o1'] = ApiException(409, 'conflict', 'You can add a photo right after you delivered it');
    await press(tester, buttonNamed('Add a photo'));
    await press(tester, buttonNamed('Take a photo'));
    expect(find.text('You can add a photo right after you delivered it'), findsOneWidget);
    server.refuses.clear();
    await pressTwice(tester, buttonNamed('Send the photo again'));
    expect(server.calls, ['photo o1', 'photo o1']);
    expect(find.text('Photo added. The customer can see it.'), findsOneWidget);
    expect(server.photos['o1'], aPhoto);
    await closeApp(tester);
  });

  testWidgets('nothing yet, no connection, trying again, and an answer without the newer fields', (tester) async {
    final server = FakeServer();
    await openApp(tester, server);
    await goTo(tester, '/past-deliveries');
    expect(find.textContaining('Nothing yet'), findsOneWidget);
    await press(tester, find.byType(BackButton));

    server.refuses['past deliveries'] = serverTrouble;
    await goTo(tester, '/past-deliveries');
    expect(find.text('Something went wrong.'), findsOneWidget);
    server
      ..refuses.clear()
      ..past.add(
        oldAnswer(_done('o1', 'AB12CD', {'delivered_at': null}))
          ..remove('photo_at')
          ..remove('hub_handover')
          ..remove('restaurant_address'),
      );
    await press(tester, find.text('Try again'));
    expect(find.text('Jollof Junction · #AB12CD'), findsOneWidget);
    expect(find.text('Something went wrong.'), findsNothing);
    await closeApp(tester);
  });

  testWidgets('earnings that can not be read say so and can be tried again; the deliveries stay in reach', (
    tester,
  ) async {
    final server = FakeServer()..refuses['earnings'] = serverTrouble;
    await openApp(tester, server);
    await press(tester, find.byTooltip('Earnings'));
    expect(find.byType(EarningsScreen), findsOneWidget);
    expect(find.text('Something went wrong.'), findsOneWidget);
    expect(find.text('Past deliveries'), findsOneWidget);
    server.refuses.clear();
    await tester.tap(find.text('Try again')); // at once: in a moment the page would do it by itself
    await tester.pumpAndSettle();
    expect(find.text('Something went wrong.'), findsNothing);
    expect(find.text('Available to withdraw'), findsOneWidget);
    await closeApp(tester);
    await tester.pump(const Duration(minutes: 5)); // the dashboard's own tries are over
  });

  testWidgets('fits a narrow phone with large letters', (tester) async {
    final server = FakeServer()
      ..past.addAll([
        _done('o1', 'AB12CD', {
          'restaurant_name': 'CareFirst Pharmacy and Beauty Store Lekki',
          'delivered_at': _justNow(),
        }),
        _package,
      ]);
    await openApp(tester, server, screen: const Size(360, 3000), letters: 1.6);
    await press(tester, find.byTooltip('Earnings'));
    await usableByEverybody(tester, 'earnings');
    await press(tester, find.text('Past deliveries'));
    await usableByEverybody(tester, 'past deliveries');
    await closeApp(tester);
  });
}
