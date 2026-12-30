import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/app.dart';
import 'package:gud_meal_rider/photos.dart';
import 'package:gud_meal_rider/saved_steps.dart';
import 'package:gud_meal_rider/screens/delivery_screen.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/trip_screen.dart';
import 'package:gud_meal_rider/step_store.dart';

import 'fake_server.dart';

const _saved = 'Not sent yet. We send it when you have a connection.';
const _offline =
    'No connection. The steps you tap are kept and sent later. Codes, photos and reports need a connection.';
const _askReady = 'Is it ready? Ask the shop to press Ready first, then tap the button.';
const _notReady = 'The shop has not marked this order ready yet. Ask them to press Ready.';
const _notYours =
    'This delivery is no longer yours. If you have the order with you, stay where you are: our team will call you.';

void main() {
  group('without a connection', () {
    testWidgets('what is tapped is kept and sent in its order; a code is not, and stays where it was typed', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      final phone = MemoryStepStore();
      await openApp(tester, server, store: phone);
      await press(tester, tripCard);
      server.connection = false;
      await press(tester, atStop(0, buttonNamed('Picked up')));
      expect(atStop(0, find.text(_saved)), findsOneWidget);
      expect(atStop(0, buttonNamed('Picked up')), findsNothing);
      expect(find.textContaining('1 pickup, then the customer'), findsOneWidget);
      expect(find.text("I can't do this delivery"), findsNothing); // not while something waits
      await later(tester);
      expect(find.text(_offline), findsOneWidget);

      await press(tester, atStop(1, buttonNamed('Picked up')));
      expect(find.textContaining('Everything is collected: now to the customer'), findsOneWidget);
      await press(tester, atStop(2, buttonNamed("I'm outside")));
      expect(atStop(2, find.text(_saved)), findsOneWidget);
      await giveCode(tester, '4118');
      expect(atStop(2, find.text(RiderSteps.noConnection)), findsOneWidget);
      expect(find.text('4118'), findsOneWidget); // typed once is enough
      expect(find.textContaining('Well done'), findsNothing);
      expect(server.calls, isEmpty);
      expect(phone.text, isNot(contains('4118')));

      server.connection = true;
      await later(tester);
      // Not that they are outside: the customer stands in front of them, with the code.
      expect(server.calls, ['pickup o1', 'pickup o2', 'on the way o1', 'on the way o2']);
      // With the time of the tap, not of the sending.
      expect(server.times['pickup o1']!.isAfter(server.times['pickup o2']!), isFalse);
      expect(find.byType(TripScreen), findsOneWidget); // nobody has checked the code yet
      await press(tester, buttonNamed('Delivered'));
      expect(server.calls.skip(4), ['deliver o1 4118', 'deliver o2 4118']);
      expect(server.times['deliver o1 4118'], isNotNull);
      expect(find.byType(TripScreen), findsNothing);
      expect(find.text('Delivered. Well done!'), findsOneWidget);
      expect(find.text('No active deliveries'), findsOneWidget);
      expect(phone.text, isNull);
      await closeApp(tester);
    });

    testWidgets('a single delivery: what is tapped waits, and the code is given once there is a connection', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')])..plansTrips = false;
      final phone = MemoryStepStore();
      await openApp(tester, server, store: phone);
      await press(tester, find.text('Jollof Junction · #AB12CD'));
      server.connection = false;
      await press(tester, buttonNamed('Confirm pickup'));
      await press(tester, buttonNamed('Start trip to customer'));
      expect(find.text(_saved), findsOneWidget);
      await giveCode(tester, '4118', button: 'Complete delivery');
      expect(find.text(RiderSteps.noConnection), findsOneWidget);
      expect(find.text('4118'), findsOneWidget);
      expect(phone.text, isNot(contains('4118')));
      server.connection = true;
      await press(tester, buttonNamed('Complete delivery')); // at once: what waits goes first
      expect(server.calls, ['pickup o1', 'on the way o1', 'deliver o1 4118']);
      expect(find.text('Delivered. Well done!'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('the app is opened again: the dashboard says what waits, and sends it', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      final phone = MemoryStepStore();
      await openApp(tester, server, store: phone);
      await press(tester, tripCard);
      server.connection = false;
      await press(tester, buttonNamed('Picked up'));
      await press(tester, buttonNamed("I'm outside"));
      await closeApp(tester);

      await openApp(tester, server, store: phone);
      expect(find.text('Waiting to be sent'), findsOneWidget);
      expect(find.text('#AB12CD · Picked up, On the way, Outside'), findsOneWidget);
      expect(find.text(_saved), findsOneWidget);
      expect(find.textContaining('elivered'), findsNothing);
      expect(find.text('No active deliveries'), findsNothing); // that is not known now
      server.connection = true;
      await later(tester);
      expect(server.calls, ['pickup o1', 'on the way o1', 'arrived o1 door']);
      expect(find.text('Waiting to be sent'), findsNothing);
      expect(phone.text, isNull);
      await closeApp(tester);
    });

    testWidgets('the job is taken away while a tap waits: the rider reads it, also after the app was closed', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      final phone = MemoryStepStore();
      await openApp(tester, server, store: phone);
      await press(tester, tripCard);
      server.connection = false;
      await press(tester, buttonNamed('Picked up'));
      await closeApp(tester);

      server
        ..connection = true
        ..refuses['pickup o1'] = ApiException(409, 'not_your_delivery', _notYours)
        ..jobs.clear();
      await openApp(tester, server, store: phone);
      expect(server.calls, ['pickup o1']);
      expect(find.text('Waiting to be sent'), findsNothing);
      expect(find.text(_notYours), findsOneWidget);
      expect(find.text('No active deliveries'), findsOneWidget);
      await press(tester, buttonNamed('OK'));
      expect(find.text(_notYours), findsNothing);
      expect(phone.text, isNull);
      await closeApp(tester);
    });

    testWidgets('the answer to the right code is lost: the rider hears that it is delivered', (tester) async {
      for (final leaves in [false, true]) {
        final server = FakeServer([jobJson('o1', 'AB12CD')..['status'] = 'in_transit'])..loses.add('deliver o1 4118');
        await openApp(tester, server);
        await press(tester, tripCard);
        server.refuses['past deliveries'] = noNetwork; // it can't be known yet
        await giveCode(tester, '4118');
        expect(atStop(1, find.text(RiderSteps.noConnection)), findsOneWidget);
        expect(find.text('4118'), findsOneWidget);
        // The next list comes without this order. The circle that turns now never comes to rest.
        for (final time in const [Duration(seconds: 5), Duration.zero, Duration.zero]) {
          await tester.pump(time);
        }
        expect(find.text('We are checking whether it is delivered…'), findsOneWidget);
        expect(find.textContaining('Well done'), findsNothing);
        if (leaves) {
          await tester.pageBack();
          await tester.pumpAndSettle();
        }
        server.refuses.clear();
        await later(tester);
        expect(find.byType(TripScreen), findsNothing);
        expect(find.text('Delivered. Well done!'), findsOneWidget);
        expect(server.calls, ['deliver o1 4118']);
        await closeApp(tester);
      }
    });

    testWidgets('a wrong code is shown and asked again', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')..['status'] = 'in_transit']);
      const wrong = 'That code is not right. Ask the customer to read it again.';
      server.refuses['deliver o1 4118'] = ApiException(422, 'incorrect_code', wrong);
      await openApp(tester, server);
      await press(tester, tripCard);
      await giveCode(tester, '4118');
      expect(atStop(1, find.text(wrong)), findsOneWidget); // in the server's words
      expect(find.text('4118'), findsNothing); // the next one is typed
      expect(find.byType(TripScreen), findsOneWidget);
      // The dashboard says so too, for a rider who has gone on.
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('#AB12CD'), findsOneWidget);
      expect(find.text(wrong), findsOneWidget);
      await press(tester, tripCard);
      await giveCode(tester, '5229');
      expect(server.calls, ['deliver o1 4118', 'deliver o1 5229']);
      expect(find.text(wrong), findsNothing);
      expect(find.text('Delivered. Well done!'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('the trip opens with what the dashboard heard last; without that it says why and tries again', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      await openApp(tester, server);
      server.connection = false;
      await press(tester, tripCard);
      expect(atStop(0, find.text('Jollof Junction')), findsOneWidget);
      expect(find.text(_offline), findsOneWidget);
      await closeApp(tester);

      await openApp(tester, server);
      expect(find.text(unreachable), findsOneWidget); // once, not for every part of the page
      expect(tripCard, findsNothing);
      final app = ProviderScope.containerOf(tester.element(find.byType(RiderHomeScreen)));
      unawaited(app.read(routerProvider).push('/trips/T'));
      await tester.pumpAndSettle();
      expect(find.byType(TripScreen), findsOneWidget);
      expect(find.text(unreachable), findsOneWidget);
      server.connection = true;
      await press(tester, buttonNamed('Try again'));
      expect(atStop(0, find.text('Jollof Junction')), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('an emergency call is never closed by a delivery that gets through', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')..['status'] = 'in_transit']);
      await openApp(tester, server);
      await press(tester, tripCard);
      server.slow = Completer<void>();
      await tester.enterText(find.byType(TextField), '4118');
      await tester.pump();
      await tester.tap(buttonNamed('Delivered'));
      await tester.pump();
      await tester.tap(find.byTooltip('Emergency'));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsOneWidget);
      server.slow!.complete();
      await later(tester);
      expect(server.calls, contains('deliver o1 4118'));
      expect(find.byType(AlertDialog), findsOneWidget);
      Navigator.of(tester.element(find.byType(AlertDialog))).pop();
      await tester.pumpAndSettle();
      await later(tester);
      expect(find.byType(TripScreen), findsNothing);
      await closeApp(tester);
    });

    testWidgets('signing out says that something has not been sent', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      final phone = MemoryStepStore();
      await openApp(tester, server, store: phone);
      await press(tester, tripCard);
      server.connection = false;
      await press(tester, buttonNamed('Picked up'));
      await closeApp(tester);
      await openApp(tester, server, store: phone); // without its list of deliveries
      await tester.tap(find.byTooltip('Your account'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Sign out'));
      await tester.pumpAndSettle();
      expect(
        find.text('Something you tapped has not been sent yet. We send it when you sign in again on this phone.'),
        findsOneWidget,
      );
      await tester.tap(find.text('Stay signed in'));
      await tester.pumpAndSettle();
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(phone.text, isNotNull);
      await closeApp(tester);
    });
  });

  group('at the shop', () {
    testWidgets('not ready yet: when, what to do, and what the server says to a rider who is too early', (
      tester,
    ) async {
      final soon = DateTime.now().add(const Duration(minutes: 25));
      final server = FakeServer([jobJson('o1', 'AB12CD', ready: false, readyBy: soon)]);
      server.refuses['pickup o1'] = ApiException(409, 'not_ready', _notReady);
      await openApp(tester, server);
      await press(tester, tripCard);
      expect(find.text('Ready at about ${formatLocalWhen(soon)}'), findsOneWidget);
      expect(find.text(_askReady), findsOneWidget);
      await press(tester, buttonNamed('Picked up'));
      expect(find.text(_notReady), findsOneWidget);
      expect(find.text(_askReady), findsNothing); // not the same thing twice
      expect(find.textContaining('Not sent yet'), findsNothing); // it is with the shop

      final past = DateTime.now().subtract(const Duration(minutes: 5));
      server.jobs['o1']!['ready_by'] = past.toUtc().toIso8601String();
      await later(tester);
      expect(find.text('Not ready yet. The shop said about ${formatLocalWhen(past)}.'), findsOneWidget);

      server
        ..refuses.clear()
        ..jobs['o1']!['ready'] = true;
      await later(tester);
      expect(find.text('Ready to collect'), findsOneWidget);
      expect(find.text(_askReady), findsNothing);
      expect(find.text(_notReady), findsNothing);
      await press(tester, buttonNamed('Picked up'));
      expect(server.calls, ['pickup o1', 'pickup o1', 'on the way o1']);
      await closeApp(tester);
    });

    testWidgets('our team has switched that rule off: the rider can collect, although the shop never pressed Ready', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', ready: false)]);
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, buttonNamed('Picked up'));
      expect(server.calls, ['pickup o1', 'on the way o1']);
      expect(find.text('Picked up'), findsOneWidget);
      await closeApp(tester);
    });

    for (final (where, job, button) in [
      ('on a trip', tripCard, 'Picked up'),
      ('without one', find.text('Jollof Junction · #AB12CD'), 'Confirm pickup'),
    ]) {
      testWidgets("not ready yet, $where: the shop's code that was typed is not lost", (tester) async {
        final server = FakeServer([jobJson('o1', 'AB12CD', ready: false, pickupCode: true)])
          ..plansTrips = button == 'Picked up'
          ..refuses['pickup o1 2222'] = ApiException(409, 'not_ready', _notReady);
        await openApp(tester, server);
        await press(tester, job);
        expect(find.text(_askReady), findsOneWidget);
        await giveCode(tester, '2222', button: button);
        expect(find.text(_notReady), findsOneWidget);
        expect(find.text(_askReady), findsNothing);
        expect(find.text('2222'), findsOneWidget);
        server
          ..refuses.clear()
          ..jobs['o1']!['ready'] = true;
        await later(tester);
        expect(find.text(_notReady), findsNothing);
        await press(tester, buttonNamed(button));
        expect(server.calls.take(2), ['pickup o1 2222', 'pickup o1 2222']);
        expect(server.jobs['o1']!['status'], isNot('rider_assigned'));
        await closeApp(tester);
      });
    }

    testWidgets('without a connection it may have changed: the rider can go on, and the server has the last word', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', ready: false)]);
      server.refuses['pickup o1'] = ApiException(409, 'not_ready', _notReady);
      await openApp(tester, server);
      await press(tester, tripCard);
      server.connection = false;
      await later(tester);
      await press(tester, buttonNamed('Picked up'));
      expect(find.text(_saved), findsOneWidget);
      server.connection = true;
      await later(tester);
      expect(find.text(_notReady), findsOneWidget);
      expect(find.text('Not confirmed yet. We keep trying until the shop has pressed Ready.'), findsOneWidget);
      server
        ..refuses.clear()
        ..jobs['o1']!['ready'] = true;
      await later(tester);
      expect(find.text(_notReady), findsNothing);
      expect(server.jobs['o1']!['status'], 'in_transit');
      await closeApp(tester);
    });

    testWidgets("the shop's code: asked for when it is needed, and again when it is wrong", (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', pickupCode: true)]);
      const wrong = 'That code is not right. Ask the shop to read it again.';
      server.refuses['pickup o1 1111'] = ApiException(422, 'incorrect_code', wrong);
      await openApp(tester, server);
      await press(tester, tripCard);
      expect(find.text('Pickup code from the shop'), findsOneWidget);
      expect(isOn(tester, buttonNamed('Picked up')), isFalse);
      await giveCode(tester, '1111', button: 'Picked up');
      expect(find.text(wrong), findsOneWidget);
      await giveCode(tester, '2222', button: 'Picked up');
      expect(server.calls, ['pickup o1 1111', 'pickup o1 2222', 'on the way o1']);
      await closeApp(tester);
    });

    testWidgets('a code that is asked for only now: the field appears, with what the server says', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      const ask = 'Ask the shop for the pickup code of this order.';
      server.refuses['pickup o1'] = ApiException(422, 'incorrect_code', ask);
      await openApp(tester, server);
      await press(tester, tripCard);
      expect(find.byType(TextField), findsNothing);
      await press(tester, buttonNamed('Picked up'));
      expect(find.text(ask), findsOneWidget);
      await giveCode(tester, '2222', button: 'Picked up');
      expect(server.calls, ['pickup o1', 'pickup o1 2222', 'on the way o1']);
      await closeApp(tester);
    });

    testWidgets('"I\'m at the shop" and "I\'m outside" are told once', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      server.slow = Completer<void>();
      await tester.tap(buttonNamed("I'm at the shop"));
      await tester.tap(buttonNamed("I'm at the shop"));
      await tester.pump();
      expect(isOn(tester, buttonNamed("I'm at the shop")), isFalse);
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(find.text('The shop knows you are here.'), findsOneWidget);
      expect(find.text("I'm at the shop"), findsNothing);
      await later(tester);
      expect(find.text('The shop knows you are here.'), findsOneWidget);

      await press(tester, buttonNamed('Picked up'));
      await press(tester, buttonNamed("I'm outside"));
      expect(find.text('The customer knows you are outside.'), findsOneWidget);
      expect(server.calls, ['arrived o1 shop', 'pickup o1', 'on the way o1', 'arrived o1 door']);
      await closeApp(tester);
    });

    testWidgets('trouble on the server: "I\'m at the shop" is kept and told by itself', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')])..refuses['arrived o1 shop'] = serverTrouble;
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, buttonNamed("I'm at the shop"));
      expect(find.text('Not sent yet. We try again in a moment. Something went wrong.'), findsOneWidget);
      expect(find.text("I'm at the shop"), findsNothing);
      server.refuses.clear();
      await later(tester);
      expect(find.text('The shop knows you are here.'), findsOneWidget);
      await closeApp(tester);
    });

    for (final (where, job, button) in [
      ('on a trip', tripCard, 'Picked up'),
      ('without one', find.text('Jollof Junction · #AB12CD'), 'Confirm pickup'),
    ]) {
      testWidgets('something is sold out, $where: nobody collects it before the customer has chosen', (tester) async {
        final server = FakeServer([
          {...jobJson('o1', 'AB12CD', ready: false), 'can_collect': false, 'customer_is_choosing': true},
        ])..plansTrips = button == 'Picked up';
        await openApp(tester, server);
        await press(tester, job);
        expect(
          find.text(
            'The customer is choosing something else for something that is sold out. The shop will tell you when it is '
            'ready.',
          ),
          findsOneWidget,
        );
        expect(find.text(_askReady), findsNothing);
        expect(isOn(tester, buttonNamed(button)), isFalse);

        // The customer has chosen, and the shop has pressed Ready.
        server.jobs['o1']!.addAll({'ready': true, 'can_collect': true, 'customer_is_choosing': false});
        await later(tester);
        expect(find.text('Ready to collect'), findsOneWidget);
        await press(tester, buttonNamed(button));
        expect(server.calls.first, 'pickup o1');
        await closeApp(tester);
      });

      testWidgets('what is in the order has changed, $where: the rider checks it before they take it', (tester) async {
        final server = FakeServer([jobJson('o1', 'AB12CD')])..plansTrips = button == 'Picked up';
        await openApp(tester, server);
        await press(tester, job);
        server.jobs['o1']!['items'] = [
          {'name': 'Ofada Rice', 'quantity': 1},
        ];
        await press(tester, buttonNamed(button));
        expect(server.calls, isEmpty);
        expect(find.textContaining('1× Ofada Rice'), findsOneWidget);
        expect(find.text('This order has changed. Check what you collect.'), findsOneWidget);
        expect(
          find.text('This order has just changed. Check what you collect, then press the button again.'),
          findsOneWidget,
        );
        await press(tester, buttonNamed(button));
        expect(server.calls.first, 'pickup o1');
        await closeApp(tester);
      });

      testWidgets('whether it can be collected is what the server says, $where', (tester) async {
        final server = FakeServer([
          {...jobJson('o1', 'AB12CD', ready: false), 'can_collect': false},
        ])..plansTrips = button == 'Picked up';
        await openApp(tester, server);
        await press(tester, job);
        expect(find.text('The kitchen is still preparing this order.'), findsOneWidget);
        expect(find.text(_askReady), findsOneWidget);
        expect(isOn(tester, buttonNamed(button)), isFalse);
        // Our team has switched that rule off: not marked ready, and it can be taken.
        server.jobs['o1']!['can_collect'] = true;
        await later(tester);
        expect(find.text(_askReady), findsNothing);
        expect(isOn(tester, buttonNamed(button)), isTrue);
        // Without a connection nobody knows what the shop has done since.
        server.jobs['o1']!['can_collect'] = false;
        await later(tester);
        expect(isOn(tester, buttonNamed(button)), isFalse);
        server.connection = false;
        await later(tester);
        expect(isOn(tester, buttonNamed(button)), isTrue);
        await closeApp(tester);
      });
    }

    testWidgets('the shop takes it back just as the rider presses: nothing is sent', (tester) async {
      final server = FakeServer([
        {...jobJson('o1', 'AB12CD'), 'can_collect': true},
      ]);
      await openApp(tester, server);
      await press(tester, tripCard);
      server.jobs['o1']!.addAll({'ready': false, 'can_collect': false, 'customer_is_choosing': true});
      await press(tester, buttonNamed('Picked up'));
      expect(server.calls, isEmpty);
      expect(find.textContaining('The customer is choosing something else'), findsOneWidget);
      expect(isOn(tester, buttonNamed('Picked up')), isFalse);
      await closeApp(tester);
    });

    testWidgets('an order is called off: the next shop does not count as told', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, atStop(0, buttonNamed("I'm at the shop")));
      expect(atStop(0, find.text('The shop knows you are here.')), findsOneWidget);
      server.jobs.remove('o1');
      await later(tester);
      expect(atStop(0, find.text('Jollof Junction')), findsOneWidget);
      expect(find.text('The shop knows you are here.'), findsNothing);
      await press(tester, atStop(0, buttonNamed("I'm at the shop")));
      expect(server.calls, ['arrived o1 shop', 'arrived o2 shop']);
      await closeApp(tester);
    });

    testWidgets('the server has noticed by itself that the rider is there', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')..['arrived_at_shop_at'] = FakeServer.then]);
      await openApp(tester, server);
      await press(tester, tripCard);
      expect(find.text('The shop knows you are here.'), findsOneWidget);
      expect(find.text("I'm at the shop"), findsNothing);
      await closeApp(tester);
    });
  });

  group('giving a delivery back', () {
    testWidgets('everything that is not collected goes, says why, and the rider is on the dashboard again', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, atStop(0, buttonNamed("I can't do this delivery")));
      expect(
        find.text(
          'Both orders that you have not collected yet go to another rider. If this shop is closed, only this order '
          'goes and you keep the other one.',
        ),
        findsOneWidget,
      );
      expect(isOn(tester, buttonNamed('Give back 2 orders')), isFalse); // the reason first
      await tester.tap(find.text('A problem with the bike'));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Give back 2 orders'));
      await tester.pumpAndSettle();
      expect(server.calls, ['hand back o1 bike_problem']);
      expect(find.text('Given back. We are looking for another rider.'), findsOneWidget);
      expect(find.byType(TripScreen), findsNothing);
      expect(find.text('No active deliveries'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('a closed shop gives back only its own order: the rest of the trip stays', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, atStop(0, buttonNamed("I can't do this delivery")));
      await tester.tap(find.text('The shop is closed'));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Give back this order'));
      await tester.pumpAndSettle();
      expect(server.calls, ['hand back o1 shop_closed']);
      expect(find.byType(TripScreen), findsOneWidget);
      expect(find.text('CareFirst Pharmacy'), findsNothing);
      expect(atStop(0, find.text('Jollof Junction')), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('kept after all; and what the server says when it refuses', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      server.refuses['hand back o1 personal'] = ApiException(
        409,
        'invalid_transition',
        'You have collected this order.',
      );
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, buttonNamed("I can't do this delivery"));
      expect(find.text('Another rider gets it. Tell us why:'), findsOneWidget);
      await tester.tap(buttonNamed('Keep it'));
      await tester.pumpAndSettle();
      expect(server.calls, isEmpty);

      await press(tester, buttonNamed("I can't do this delivery"));
      await tester.tap(find.text('A personal reason'));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Give back this order'));
      await tester.pumpAndSettle();
      expect(find.text('You have collected this order.'), findsOneWidget);
      await tester.tap(buttonNamed('Keep it'));
      await tester.pumpAndSettle();
      expect(find.text('You have collected this order.'), findsNothing);
      expect(find.byType(TripScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('the trip changes while the rider chooses why: it is given back all the same', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, atStop(1, buttonNamed("I can't do this delivery")));
      server.jobs.remove('o1'); // called off: the other order moves up
      await later(tester);
      expect(atStop(0, find.text('Jollof Junction')), findsOneWidget);
      await tester.tap(find.text('An accident'));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Give back 2 orders'));
      await tester.pumpAndSettle();
      expect(server.calls, ['hand back o2 accident']);
      expect(find.text('Given back. We are looking for another rider.'), findsOneWidget);
      expect(find.byType(TripScreen), findsNothing);
      expect(find.text('No active deliveries'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('a package: its own words, no reasons about a shop, and back to the dashboard', (tester) async {
      final server = FakeServer([packageJson()]);
      await openApp(tester, server);
      await press(tester, find.text('Package from Ada · #PK12GE'));
      expect(find.byType(DeliveryScreen), findsOneWidget);
      await press(tester, buttonNamed("I'm at the pickup point"));
      expect(find.text('The sender knows you are here.'), findsOneWidget);
      await press(tester, buttonNamed("I can't do this delivery"));
      expect(find.text('The shop is closed'), findsNothing);
      expect(find.text('The shop takes too long'), findsNothing);
      await tester.tap(find.text('Too far away'));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Give back this order'));
      await tester.pumpAndSettle();
      expect(server.calls, ['arrived p1 shop', 'hand back p1 too_far']);
      expect(find.byType(DeliveryScreen), findsNothing);
      expect(find.text('No active deliveries'), findsOneWidget);
      await closeApp(tester);
    });
  });

  testWidgets("a package: it is the recipient's code, also when it is wrong", (tester) async {
    final server = FakeServer([packageJson()..['status'] = 'in_transit']);
    const wrong = 'That code is not right. Ask the person at the door to read it again.';
    server.refuses['deliver p1 5229'] = ApiException(422, 'incorrect_code', wrong);
    await openApp(tester, server);
    await press(tester, find.text('Package from Ada · #PK12GE'));
    expect(find.text("Recipient's delivery code"), findsOneWidget);
    await giveCode(tester, '5229', button: 'Complete delivery');
    expect(find.text(wrong), findsOneWidget);
    expect(find.textContaining('ustomer'), findsNothing);
    await closeApp(tester);
  });

  group('a delivery that is not theirs any more', () {
    testWidgets('leaves the list, and what the server said stays until it is read', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      final gone = ApiException(409, 'not_your_delivery', _notYours);
      await openApp(tester, server);
      await press(tester, tripCard);
      server
        ..refuses['pickup o1'] = gone
        ..jobs.remove('o1');
      await press(tester, buttonNamed('Picked up').first);
      expect(find.text('CareFirst Pharmacy'), findsNothing);
      expect(find.text(_notYours), findsOneWidget);
      expect(find.text('#AB12CD'), findsOneWidget);
      expect(atStop(0, find.text('Jollof Junction')), findsOneWidget); // the rest of the trip goes on

      server
        ..refuses['arrived o2 shop'] = gone
        ..jobs.remove('o2');
      await press(tester, buttonNamed("I'm at the shop"));
      expect(find.text(_notYours), findsNWidgets(2)); // the trip is over: one for each order
      await press(tester, buttonNamed('OK').first);
      expect(find.text(_notYours), findsOneWidget);
      await press(tester, buttonNamed('Back to your deliveries'));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(find.text(_notYours), findsOneWidget);
      expect(find.text('No active deliveries'), findsOneWidget);
      await press(tester, buttonNamed('OK'));
      expect(find.text(_notYours), findsNothing);
      await closeApp(tester);
    });

    testWidgets('on a page of its own: "Confirm pickup" says why it is gone', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')])..plansTrips = false;
      await openApp(tester, server);
      await press(tester, find.text('Jollof Junction · #AB12CD'));
      server
        ..refuses['pickup o1'] = ApiException(409, 'not_your_delivery', _notYours)
        ..jobs.clear();
      await press(tester, buttonNamed('Confirm pickup'));
      expect(find.text(_notYours), findsOneWidget);
      await press(tester, buttonNamed('Back to your deliveries'));
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('a package too', (tester) async {
      final server = FakeServer([packageJson()]);
      await openApp(tester, server);
      await press(tester, find.text('Package from Ada · #PK12GE'));
      server
        ..refuses['report p1 other'] = ApiException(409, 'not_your_delivery', _notYours)
        ..jobs.clear();
      await press(tester, buttonNamed('Report a problem'));
      await tester.tap(find.text('Something else'));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Send'));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Cancel'));
      await tester.pumpAndSettle();
      expect(find.text(_notYours), findsOneWidget);
      expect(buttonNamed('Back to your deliveries'), findsOneWidget);
      await closeApp(tester);
    });
  });

  group('"Report a problem"', () {
    testWidgets('what can be wrong at the shop, what they write is not lost, and what to do next', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, buttonNamed('Report a problem'));
      expect(find.text('The order is not ready yet'), findsOneWidget);
      expect(find.text('The shop is closed'), findsOneWidget);
      expect(find.text("I can't reach the customer"), findsNothing);
      expect(isOn(tester, buttonNamed('Send')), isFalse);
      await tester.tap(find.text('The shop is closed'));
      await tester.enterText(find.byType(TextField), ' The gate is locked ');
      await tester.pumpAndSettle();
      server.connection = false;
      await tester.tap(buttonNamed('Send'));
      await tester.pumpAndSettle();
      expect(find.text(unreachable), findsOneWidget);
      expect(find.text(' The gate is locked '), findsOneWidget);

      server
        ..connection = true
        ..slow = Completer<void>();
      await tester.tap(buttonNamed('Send'));
      await tester.tap(buttonNamed('Send'));
      await tester.pump();
      expect(isOn(tester, buttonNamed('Sending…')), isFalse);
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(server.calls, ['report o1 shop_closed: The gate is locked']);
      expect(find.text('Call them again and wait at least 10 minutes. Our team can see it too.'), findsOneWidget);
      await tester.tap(buttonNamed('OK'));
      await tester.pumpAndSettle();
      expect(find.text('Sent to our team'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('and with the customer, without a note', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')..['status'] = 'in_transit']);
      await openApp(tester, server);
      await press(tester, tripCard);
      await press(tester, buttonNamed('Report a problem'));
      expect(find.text('The shop is closed'), findsNothing);
      expect(find.text("I can't find the address"), findsOneWidget);
      expect(find.text("The customer won't take it"), findsOneWidget);
      await tester.tap(find.text("I can't reach the customer"));
      await tester.pumpAndSettle();
      await tester.tap(buttonNamed('Send'));
      await tester.pumpAndSettle();
      expect(server.calls, ['report o1 customer_unreachable']);
      await closeApp(tester);
    });

    testWidgets('the words of its field are not cut on a narrow phone', (tester) async {
      await openApp(tester, FakeServer([packageJson()]), screen: const Size(360, 900));
      await goTo(tester, '/deliveries/p1');
      await press(tester, buttonNamed('Report a problem'));
      expect(find.text('You can leave this empty'), findsOneWidget);
      expect(cutOff(tester, find.byType(TextField)), isEmpty);
      await closeApp(tester);
    });

    testWidgets('a package has a sender and a recipient, and nobody has to be called at a hub', (tester) async {
      final server = FakeServer([packageJson()]);
      Future<void> offers(String when, List<String> reasons, {Map<String, dynamic> job = const {}}) async {
        server.jobs['p1'] = {...packageJson(), ...job};
        await openApp(tester, server);
        await goTo(tester, '/deliveries/p1');
        await press(tester, buttonNamed('Report a problem'));
        final list = tester.widgetList<RadioListTile<String>>(find.byType(RadioListTile<String>));
        expect([for (final line in list) (line.title! as Text).data], [...reasons, 'Something else'], reason: when);
        await closeApp(tester);
      }

      const address = "I can't find the address";
      const sender = ["I can't reach the sender", address];
      const recipient = ["I can't reach the recipient", address, "The recipient won't take it"];
      await offers('to the sender', sender);
      await offers('to the recipient', recipient, job: {'status': 'in_transit'});
      const first = {'leg_kind': 'first_mile', 'hub_handover': true}, last = {'leg_kind': 'last_mile'};
      await offers('a waybill, to the sender', sender, job: first);
      await offers('a waybill, to the hub', [address], job: {...first, 'status': 'in_transit'});
      await offers('a waybill, to the hub where it waits', [address], job: last);
      await offers('a waybill, to the recipient', recipient, job: {...last, 'status': 'in_transit'});
      const back = {...last, 'hub_handover': true, 'called_back': true, 'status': 'in_transit'};
      await offers('a waybill, back to the hub', [address], job: back);
    });
  });

  for (final (state, closed) in [('is closed', true), ('is just closing', false)]) {
    testWidgets('a list that $state when the answer comes: the rider hears it all the same, and the page stays', (
      tester,
    ) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      Future<void> closedTooSoon(String open, String send, String hears) async {
        await press(tester, atStop(0, buttonNamed(open)));
        await tester.tap(find.text('The shop is closed'));
        await tester.pumpAndSettle();
        server.slow = Completer<void>();
        await tester.tap(buttonNamed(send));
        await tester.pump();
        await tester.tapAt(const Offset(400, 20));
        await tester.pump();
        if (closed) await tester.pumpAndSettle();
        expect(find.text('The shop is closed'), closed ? findsNothing : findsOneWidget);
        server.slow!.complete();
        await tester.pumpAndSettle();
        expect(find.text('The shop is closed'), findsNothing);
        expect(find.text(hears), findsOneWidget);
        expect(find.byType(TripScreen), findsOneWidget);
        await later(tester); // it goes by itself
      }

      const report = 'Report a problem', back = "I can't do this delivery";
      final broken = ApiException(500, 'internal', 'Something went wrong.');
      server
        ..refuses['report o1 shop_closed'] = broken
        ..refuses['hand back o1 shop_closed'] = broken;
      await closedTooSoon(report, 'Send', 'Something went wrong.');
      await closedTooSoon(back, 'Give back this order', 'Something went wrong.');
      server.refuses.clear();
      await closedTooSoon(report, 'Send', 'Call them again and wait at least 10 minutes. Our team can see it too.');
      await closedTooSoon(back, 'Give back this order', 'Given back. We are looking for another rider.');
      expect(atStop(0, find.text('Jollof Junction')), findsOneWidget);
      await closeApp(tester);
    });
  }

  testWidgets('typing the code goes on while the connection comes and goes', (tester) async {
    final server = FakeServer([jobJson('o1', 'AB12CD')..['status'] = 'in_transit', packageJson()..['status'] = 'in_transit']);
    await openApp(tester, server);
    bool typing() => tester.widget<EditableText>(find.byType(EditableText)).focusNode.hasFocus;
    for (final (job, done) in [(tripCard, 'Delivered'), (find.text('Package from Ada · #PK12GE'), 'Complete delivery')]) {
      await press(tester, job);
      await tester.enterText(find.byType(TextField), '41');
      for (final connection in [false, true]) {
        server.connection = connection;
        await later(tester);
        expect(find.text(_offline), connection ? findsNothing : findsOneWidget);
        expect(typing(), isTrue, reason: 'the keyboard stays open ($done)');
        expect(find.text('41'), findsOneWidget);
      }
      await giveCode(tester, '4118', button: done);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
    }
    await closeApp(tester);
  });

  group('two quick presses count once', () {
    testWidgets('on an offer, and the dashboard stays', (tester) async {
      final server = FakeServer(const [])..open = [anOffer];
      await openApp(tester, server);
      for (final keep in ['Keep this offer', 'Too far away']) {
        await pressTwice(tester, buttonNamed('Decline'));
        expect(find.text('Why not this one?'), findsOneWidget);
        await pressTwice(tester, find.text(keep));
        expect(find.text('Why not this one?'), findsNothing);
        expect(find.byType(RiderHomeScreen), findsOneWidget);
      }
      expect(server.calls, ['decline a1 too_far']);
      await closeApp(tester);
    });

    testWidgets('on an offer that they take: one job, one page', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD')])..open = [anOffer];
      await openApp(tester, server);
      await pressTwice(tester, buttonNamed('Accept'));
      expect(server.calls, ['accept a1']);
      expect(find.byType(TripScreen, skipOffstage: false), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      expect(isOn(tester, buttonNamed('Accept')), isFalse); // theirs: until the server's list knows it too
      server.open = [anOffer.copyWith(id: 'a2')];
      await later(tester);
      expect(isOn(tester, buttonNamed('Accept')), isTrue); // the next one, in the same place
      await closeApp(tester);
    });

    testWidgets('on a trip, and it stays on the screen', (tester) async {
      final server = FakeServer([jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), jobJson('o2', 'EF34GH')]);
      await openApp(tester, server);
      await press(tester, tripCard);
      for (final (open, close) in [("I can't do this delivery", 'Keep it'), ('Report a problem', 'Cancel')]) {
        await pressTwice(tester, atStop(0, buttonNamed(open)));
        expect(buttonNamed(close), findsOneWidget);
        await pressTwice(tester, buttonNamed(close));
        expect(buttonNamed(close), findsNothing);
        expect(find.byType(TripScreen), findsOneWidget);
      }
      await press(tester, atStop(0, buttonNamed("I can't do this delivery")));
      await tester.tap(find.text('The shop is closed'));
      await tester.pumpAndSettle();
      await pressTwice(tester, buttonNamed('Give back this order'));
      expect(find.byType(TripScreen), findsOneWidget);
      await pressTwice(tester, buttonNamed('Picked up'));
      await tester.enterText(find.byType(TextField), '4118');
      await tester.pump();
      await pressTwice(tester, buttonNamed('Delivered'));
      expect(server.calls, ['hand back o1 shop_closed', 'pickup o2', 'on the way o2', 'deliver o2 4118']);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('on a package', (tester) async {
      final server = FakeServer([packageJson()]);
      await openApp(tester, server);
      await press(tester, find.text('Package from Ada · #PK12GE'));
      await pressTwice(tester, buttonNamed('Package collected'));
      await pressTwice(tester, buttonNamed('Start trip to recipient'));
      await tester.enterText(find.byType(TextField), '5229');
      await tester.pump();
      await pressTwice(tester, buttonNamed('Complete delivery'));
      expect(server.calls, ['pickup p1', 'on the way p1', 'deliver p1 5229']);
      expect(find.byType(RiderHomeScreen), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('with a wrong code: it is one try of the few they have', (tester) async {
      const wrong = 'That code is not right. Ask the customer to read it again.';
      for (final (job, open, button) in [
        (jobJson('o1', 'AB12CD'), tripCard, 'Delivered'),
        (packageJson(), find.text('Package from Ada · #PK12GE'), 'Complete delivery'),
      ]) {
        final call = 'deliver ${job['id']} 1111';
        final server = FakeServer([
          {...job, 'status': 'in_transit'},
        ])..refuses[call] = ApiException(422, 'incorrect_code', wrong);
        await openApp(tester, server);
        await press(tester, open);
        await tester.enterText(find.byType(TextField), '1111');
        await tester.pump();
        await pressTwice(tester, buttonNamed(button));
        expect(server.calls, [call]);
        expect(find.text(wrong), findsOneWidget);
        await closeApp(tester);
      }
    });
  });

  testWidgets('a photo of an interstate package at the door is for our team: its sender has another order', (tester) async {
    final server = FakeServer([
      {
        ...packageJson(),
        'restaurant_name': 'Waybill YCW7K3P9Q2X (from the hub)',
        'status': 'in_transit',
        'leg_kind': 'last_mile',
        'hub_handover': false,
        'photo_at': FakeServer.then,
      },
    ]);
    await openApp(tester, server);
    await press(tester, find.text('Waybill YCW7K3P9Q2X (from the hub) · #PK12GE'));
    expect(find.text('Photo added. Our team can see it.'), findsOneWidget);
    expect(find.text('Photo added. The customer can see it.'), findsNothing);
    await closeApp(tester);
  });

  testWidgets('an interstate package that is stopped on the way goes to the hub', (tester) async {
    const stopped = 'This delivery was stopped. Please bring the package to the hub';
    const where = 'The sender has stopped this delivery. Take the package back to Yummy Chops Hub, Enugu.';
    final parcel = packageJson()['parcel'] as Map<String, dynamic>;
    final address = packageJson()['delivery_address'] as Map<String, dynamic>;
    final job = {
      ...packageJson(),
      'restaurant_name': 'Waybill YCW7K3P9Q2X (from the hub)',
      'status': 'picked_up',
      'leg_kind': 'last_mile',
      'hub_handover': false,
      'called_back': false,
      'called_back_text': null,
    };
    final server = FakeServer([job]);
    server.refuses['deliver p1 5229'] = ApiException(409, 'invalid_transition', stopped);
    final opened = <Uri>[];
    var opens = true;
    await openApp(
      tester,
      server,
      opener: (uri) async {
        opened.add(uri);
        return opens;
      },
    );
    await press(tester, find.text('Waybill YCW7K3P9Q2X (from the hub) · #PK12GE'));
    expect(find.text('Interstate · from the hub · medium'), findsOneWidget);
    expect(buttonNamed('Start trip to recipient'), findsOneWidget);
    expect(find.byKey(const ValueKey('called-back')), findsNothing);

    // The sender called it off, and the rider is at the recipient's door already.
    server.jobs['p1'] = {
      ...job,
      'hub_handover': true,
      'called_back': true,
      'called_back_text': where,
      'delivery_address': {
        ...address,
        'line1': '1 Hub Road',
        'location': {'lat': 6.46, 'lng': 7.55},
      },
      'parcel': {
        ...parcel,
        'dropoff': {...parcel['dropoff'] as Map<String, dynamic>, 'name': 'Yummy Chops Hub, Enugu'},
      },
    };
    await tester.enterText(find.byType(TextField), '5229');
    await tester.pump();
    await press(tester, buttonNamed('Complete delivery'));
    expect(find.text(stopped), findsOneWidget);
    // On top, in the server's words; nothing is left to collect and there is no code to ask for.
    expect(find.text(where), findsOneWidget);
    expect(
      tester.getTopLeft(find.text(where)).dy,
      lessThan(tester.getTopLeft(find.textContaining('#PK12GE')).dy),
    );
    expect(find.text('Interstate · to the hub · medium'), findsOneWidget);
    expect(find.textContaining('Pickup: '), findsNothing);
    expect(find.text('Drop-off: Yummy Chops Hub, Enugu'), findsOneWidget);
    expect(find.text('Hand the package to the hub staff'), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
    expect(buttonNamed('Complete delivery'), findsNothing);
    expect(find.text('Add a photo'), findsNothing);
    await press(tester, find.byTooltip('Navigate')); // there is only the way to the hub
    expect(opened.single.queryParameters['destination'], '6.460000,7.550000');
    opens = false;
    await press(tester, find.byTooltip('Call Yummy Chops Hub, Enugu'));
    expect(opened.last, Uri.parse('tel:+2348055555555'));
    expect(find.text('Could not open that on this phone'), findsOneWidget);
    await press(tester, buttonNamed('Start trip to the hub'));
    expect(server.calls, ['deliver p1 5229', 'on the way p1']);

    // The dashboard says so too. The hub's scan ends the job; the rider hears that it is over.
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.textContaining('Stopped: take the package to the hub'), findsOneWidget);
    await press(tester, find.text('Waybill YCW7K3P9Q2X (from the hub) · #PK12GE'));
    server.jobs.clear();
    await later(tester);
    expect(find.text('This job is closed. Do you still have the package? Then bring it to the hub.'), findsOneWidget);
    await closeApp(tester);
  });

  group('a photo at the door', () {
    const beside = 'If a neighbour or the gate takes it. The code is needed all the same.';

    testWidgets('one for all orders of the trip, once, and the code is still asked for', (tester) async {
      final server = FakeServer([
        {...jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), 'status': 'in_transit'},
        {...jobJson('o2', 'EF34GH'), 'status': 'in_transit'},
      ]);
      final photos = FakePhotos();
      await openApp(tester, server, photos: photos);
      await press(tester, tripCard);
      expect(find.text(beside), findsOneWidget);
      await press(tester, buttonNamed('Add a photo'));
      await pressTwice(tester, buttonNamed('Take a photo'));
      expect(photos.asked, [PhotoFrom.camera]);
      expect(server.calls, ['photo o1', 'photo o2']);
      expect(find.text('Photo added. The customer can see it.'), findsOneWidget);
      expect(find.text(beside), findsNothing);
      expect(buttonNamed('Delivered'), findsOneWidget); // it never takes the place of the code
      await giveCode(tester, '4118');
      expect(server.calls.skip(2), ['deliver o1 4118', 'deliver o2 4118']);
      await closeApp(tester);
    });

    testWidgets('no camera, a photo that does not get there, and sending only what is left', (tester) async {
      final server = FakeServer([
        {...jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy'), 'status': 'in_transit'},
        {...jobJson('o2', 'EF34GH'), 'status': 'in_transit'},
      ])..refuses['photo o2'] = serverTrouble;
      final photos = FakePhotos()..next = PlatformException(code: 'camera_access_denied');
      await openApp(tester, server, photos: photos);
      await press(tester, tripCard);
      await press(tester, buttonNamed('Add a photo'));
      await press(tester, buttonNamed('Take a photo'));
      expect(find.textContaining('The app may not use the camera.'), findsOneWidget);
      photos.next = null; // they looked, and changed their mind
      await press(tester, buttonNamed('Choose a photo'));
      expect(server.calls, isEmpty);
      photos.next = aPhoto;
      await press(tester, buttonNamed('Choose a photo'));
      expect(photos.asked, [PhotoFrom.camera, PhotoFrom.gallery, PhotoFrom.gallery]);
      expect(find.text('Something went wrong.'), findsOneWidget);
      expect(find.text('Photo added. The customer can see it.'), findsNothing);
      server.refuses.clear();
      await press(tester, buttonNamed('Send the photo again'));
      expect(server.calls, ['photo o1', 'photo o2', 'photo o2']);
      expect(find.text('Photo added. The customer can see it.'), findsOneWidget);

      // A second one takes the place of the first.
      server.refuses['photo o1'] = serverTrouble;
      await press(tester, buttonNamed('Change the photo'));
      expect(find.text('A second photo takes the place of the first.'), findsOneWidget);
      await press(tester, buttonNamed('Take a photo'));
      await press(tester, buttonNamed('Leave it out'));
      expect(find.text('Something went wrong.'), findsNothing);
      expect(buttonNamed('Change the photo'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('of a package; delivered while it was on its way, the rider hears when it did not get there', (
      tester,
    ) async {
      final server = FakeServer([
        {...packageJson(), 'status': 'in_transit'},
      ]);
      await openApp(tester, server);
      await press(tester, find.text('Package from Ada · #PK12GE'));
      expect(find.text(beside), findsOneWidget);
      await press(tester, buttonNamed('Add a photo'));
      server
        ..slow = Completer()
        ..refuses['photo p1'] = serverTrouble;
      await tester.tap(buttonNamed('Take a photo'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(find.text('Sending your photo…'), findsOneWidget);
      final uploading = server.slow!;
      server.slow = null; // the code gets through first
      await tester.enterText(find.byType(TextField), '5229');
      await tester.pump();
      await tester.tap(buttonNamed('Complete delivery'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(find.byType(DeliveryScreen), findsNothing);
      uploading.complete();
      await tester.pump(const Duration(seconds: 5)); // after "Delivered. Well done!"
      await tester.pumpAndSettle();
      expect(server.calls, ['photo p1', 'deliver p1 5229']);
      expect(
        find.text('Your photo was not sent. For an hour you can add it again: open Earnings, then Past deliveries.'),
        findsOneWidget,
      );
      // And there it is.
      server.refuses.clear();
      await goTo(tester, '/past-deliveries');
      await press(tester, buttonNamed('Add a photo'));
      await press(tester, buttonNamed('Take a photo'));
      expect(server.photos.keys, ['p1']);
      await closeApp(tester);
    });

    testWidgets('one that did not get there after the rider left the page is added again on it', (tester) async {
      final server = FakeServer([
        {...packageJson(), 'status': 'in_transit'},
      ]);
      await openApp(tester, server);
      await press(tester, find.text('Package from Ada · #PK12GE'));
      await press(tester, buttonNamed('Add a photo'));
      server
        ..slow = Completer()
        ..refuses['photo p1'] = serverTrouble;
      await press(tester, buttonNamed('Take a photo'));
      expect(find.text('Sending your photo…'), findsOneWidget);
      await tester.pageBack(); // the job goes on
      await tester.pumpAndSettle();
      server.slow!.complete();
      await tester.pumpAndSettle();
      expect(find.text('Your photo was not sent. Open the delivery to add it again.'), findsOneWidget);
      server.refuses.clear();
      await press(tester, find.text('Package from Ada · #PK12GE'));
      await press(tester, buttonNamed('Add a photo'));
      await press(tester, buttonNamed('Take a photo'));
      expect(server.photos.keys, ['p1']);
      await closeApp(tester);
    });

    testWidgets('one that did not get there is kept while the rider reads the rest of the page', (tester) async {
      final server = FakeServer([
        {...packageJson(), 'status': 'in_transit'},
      ])..refuses['photo p1'] = serverTrouble;
      await openApp(tester, server, screen: const Size(320, 480), letters: 1.6);
      await goTo(tester, '/deliveries/p1');
      final page = find.descendant(of: find.byType(DeliveryScreen), matching: find.byType(Scrollable)).first;
      Future<void> scrollTo(Finder what, double step) async {
        await tester.scrollUntilVisible(what, step, scrollable: page);
        await tester.pumpAndSettle();
      }

      await scrollTo(buttonNamed('Add a photo'), 150);
      await press(tester, buttonNamed('Add a photo'));
      await press(tester, buttonNamed('Take a photo'));
      expect(find.text('Something went wrong.'), findsOneWidget);
      await scrollTo(find.textContaining('#PK12GE').hitTestable(), -150);
      expect(buttonNamed('Send the photo again').hitTestable(), findsNothing);
      server.refuses.clear();
      await scrollTo(buttonNamed('Send the photo again'), 150);
      await press(tester, buttonNamed('Send the photo again'));
      expect(server.photos['p1'], aPhoto);
      expect(find.text('Photo added. The customer can see it.'), findsOneWidget);
      await closeApp(tester);
    });

    testWidgets('one that is there already is said, before the pickup nobody asks for one', (tester) async {
      final server = FakeServer([
        {...packageJson(), 'status': 'in_transit', 'photo_at': FakeServer.then},
        jobJson('o1', 'AB12CD'),
      ]);
      await openApp(tester, server);
      await press(tester, find.text('Package from Ada · #PK12GE'));
      expect(find.text('Photo added. The customer can see it.'), findsOneWidget);
      expect(buttonNamed('Change the photo'), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
      await press(tester, tripCard);
      expect(find.text('Add a photo'), findsNothing);
      await closeApp(tester);
    });
  });

  group('a package that its sender booked for later', () {
    Map<String, dynamic> booked(DateTime at) => {
      ...packageJson(),
      'ready': true,
      'can_collect': true,
      'scheduled_for': at.toUtc().toIso8601String(),
    };

    testWidgets('says when to collect it, in Nigerian time, wherever it is opened', (tester) async {
      final at = DateTime.now().add(const Duration(minutes: 30));
      final server = FakeServer([booked(at)]);
      await openApp(tester, server);
      await press(tester, find.text('Package from Ada · #PK12GE'));
      expect(find.text('Collect it at ${formatLagosWhen(at)}'), findsOneWidget);
      expect(find.text('Ready to collect'), findsNothing);
      expect(isOn(tester, buttonNamed('Package collected')), isTrue); // when is the server's decision
      await tester.pageBack();
      await tester.pumpAndSettle();
      await goTo(tester, '/trips/p1'); // the page of a trip shows a package the same way
      expect(find.text('Collect it at ${formatLagosWhen(at)}'), findsOneWidget);
      await press(tester, buttonNamed('Package collected'));
      expect(find.textContaining('Collect it at'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('its time has come, or there is none: nothing is said, as before', (tester) async {
      for (final job in [booked(DateTime.now().subtract(const Duration(minutes: 1))), packageJson()]) {
        await openApp(tester, FakeServer([job]));
        await press(tester, find.text('Package from Ada · #PK12GE'));
        expect(find.textContaining('Collect it at'), findsNothing);
        expect(find.text('Ready to collect'), findsNothing);
        await closeApp(tester);
      }
    });

    testWidgets('the time of an order from a shop is when the customer wants it: it is not shown', (tester) async {
      final at = DateTime.now().add(const Duration(hours: 1)).toUtc().toIso8601String();
      final server = FakeServer([
        {...jobJson('o1', 'AB12CD'), 'scheduled_for': at},
      ])..plansTrips = false;
      await openApp(tester, server);
      await press(tester, find.text('Jollof Junction · #AB12CD'));
      expect(find.text('Ready to collect'), findsOneWidget);
      expect(find.textContaining('Collect it at'), findsNothing);
      await closeApp(tester);
    });
  });

  group('an offer', () {
    testWidgets('without a distance shows none; a package says by itself where and when', (tester) async {
      DeliveryOffer offer(Map<String, dynamic> change) => DeliveryOffer.fromJson({
        'id': 'a1',
        'order_id': 'o1',
        'restaurant_name': 'Package pickup in Lekki Phase 1 at 12:00 PM',
        'job': 'Package pickup in Lekki Phase 1 at 12:00 PM',
        'distance_to_restaurant_km': null,
        'payout_kobo': 60990,
        'expires_at': '2030-01-01T00:00:00Z',
        'expires_in_seconds': 40,
        'pickup': {'lat': 6.43, 'lng': 3.42},
        'dropoff_area': 'Yaba',
        ...change,
      });
      final server = FakeServer()..open = [offer(const {})];
      await openApp(tester, server);
      expect(find.text('Package pickup in Lekki Phase 1 at 12:00 PM'), findsOneWidget);
      expect(find.text('Drop-off in Yaba'), findsOneWidget);
      expect(find.textContaining('km'), findsNothing);
      expect(find.textContaining('null'), findsNothing);
      server.open = [
        offer(const {'dropoff_area': null}),
      ];
      await later(tester);
      expect(find.textContaining('rop-off'), findsNothing); // no empty line either
      expect(find.textContaining('km'), findsNothing);
      await closeApp(tester);
    });
  });

  group('an offer the rider does not want', () {
    Future<FakeServer> offered(WidgetTester tester) async {
      final server = FakeServer(const [])..open = [anOffer];
      await openApp(tester, server);
      await press(tester, buttonNamed('Decline'));
      expect(find.text('Why not this one?'), findsOneWidget);
      return server;
    }

    testWidgets('the reason is one tap', (tester) async {
      final server = await offered(tester);
      await tester.tap(find.text('The pay is too low'));
      await tester.pumpAndSettle();
      expect(server.calls, ['decline a1 low_pay']);
      expect(find.text('Decline'), findsNothing);
      await closeApp(tester);
    });

    testWidgets('and may be skipped', (tester) async {
      final server = await offered(tester);
      await tester.tap(buttonNamed('Decline without a reason'));
      await tester.pumpAndSettle();
      expect(server.calls, ['decline a1 null']);
      await closeApp(tester);
    });

    testWidgets('kept after all, by the button or by closing the list', (tester) async {
      final server = await offered(tester);
      await tester.tapAt(const Offset(400, 20));
      await tester.pumpAndSettle();
      expect(find.text('Why not this one?'), findsNothing);
      await press(tester, buttonNamed('Decline'));
      await tester.tap(buttonNamed('Keep this offer'));
      await tester.pumpAndSettle();
      expect(find.text('Why not this one?'), findsNothing);
      expect(server.calls, isEmpty);
      expect(isOn(tester, buttonNamed('Accept')), isTrue);
      await closeApp(tester);
    });

    testWidgets('gone while the rider was choosing: the server says so', (tester) async {
      final server = await offered(tester);
      server
        ..open = const []
        ..refuses['decline a1 too_far'] = ApiException(409, 'offer_expired', 'This offer is no longer available.');
      await later(tester);
      await tester.tap(find.text('Too far away'));
      await tester.pumpAndSettle();
      expect(find.text('This offer is no longer available.'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await closeApp(tester);
    });
  });

  testWidgets('a slow connection: an offer still comes, although the app looks again before the answer is there', (
    tester,
  ) async {
    final server = FakeServer(const []);
    await openApp(tester, server);
    server
      ..offersTake = const Duration(seconds: 7)
      ..open = [anOffer];
    for (var second = 0; second < 13; second++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(buttonNamed('Accept'), findsOneWidget);
    await closeApp(tester);
    await tester.pump(server.offersTake);
  });

  testWidgets('a server without reliable orders: nothing new is offered, and a delivery works as before', (
    tester,
  ) async {
    final server = FakeServer([oldAnswer(jobJson('o1', 'AB12CD')), oldAnswer(packageJson())]);
    void nothingNew() {
      for (final label in ["I'm at the shop", "I'm at the pickup point", "I'm outside", 'Report a problem']) {
        expect(find.text(label), findsNothing);
      }
      expect(find.text("I can't do this delivery"), findsNothing);
    }

    await openApp(tester, server);
    await press(tester, tripCard);
    nothingNew();
    await press(tester, buttonNamed('Picked up')); // the next shop, ready or not
    nothingNew();
    await giveCode(tester, '4118');
    expect(find.text('Delivered. Well done!'), findsOneWidget);
    await press(tester, find.text('Package from Ada · #PK12GE'));
    nothingNew();
    await press(tester, buttonNamed('Package collected'));
    await press(tester, buttonNamed('Start trip to recipient'));
    nothingNew();
    await giveCode(tester, '5229', button: 'Complete delivery');
    expect(server.calls, [
      'pickup o1',
      'on the way o1',
      'deliver o1 4118',
      'pickup p1',
      'on the way p1',
      'deliver p1 5229',
    ]);
    await closeApp(tester);
  });

  testWidgets('the dashboard: what is wrong and "Try again", one press at a time', (tester) async {
    final server = FakeServer([jobJson('o1', 'AB12CD')])..connection = false;
    await openApp(tester, server);
    expect(find.text(unreachable), findsOneWidget);
    // Nothing is known: not that there is no work, nor that the rider is offline.
    expect(find.text('No active deliveries'), findsNothing);
    expect(find.text('Go online to start'), findsNothing);
    expect(find.text('0'), findsNothing);
    await tester.tap(buttonNamed('Try again'));
    await tester.pump();
    expect(isOn(tester, buttonNamed('Trying…')), isFalse);
    server.connection = true;
    await later(tester);
    expect(find.text(unreachable), findsNothing);
    expect(find.text('Finish your delivery'), findsOneWidget); // now it is known what the rider can do
    expect(find.text('0'), findsOneWidget);
    expect(tripCard, findsOneWidget);

    // Later on, with something to show, it is a line and nothing goes away.
    server.connection = false;
    await later(tester);
    expect(find.text(unreachable), findsOneWidget);
    expect(tripCard, findsOneWidget);
    expect(find.text("You're online"), findsOneWidget);
    await closeApp(tester);
  });

  for (final brightness in Brightness.values) {
    testWidgets('can be used with fingers and with a screen reader, ${brightness.name}', (tester) async {
      final semantics = tester.ensureSemantics();
      tester.platformDispatcher.platformBrightnessTestValue = brightness;
      addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
      Future<void> check(String page) => usableByEverybody(tester, page);

      final server = FakeServer([jobJson('o1', 'AB12CD', ready: false, pickupCode: true), jobJson('o2', 'EF34GH'), packageJson()])
        ..open = [anOffer];
      server.refuses['pickup o1 2222'] = ApiException(409, 'not_ready', _notReady);
      await openApp(tester, server, screen: const Size(360, 3000));
      await check('the dashboard');
      await press(tester, buttonNamed('Decline'));
      await check('why not');
      await press(tester, buttonNamed('Keep this offer'));
      await press(tester, tripCard);
      await check('a trip');
      await tester.enterText(find.byType(TextField), '2222');
      await tester.pump();
      await press(tester, atStop(0, buttonNamed('Picked up')));
      expect(find.text(_notReady), findsOneWidget);
      await check('a pickup that is refused');
      await press(tester, atStop(0, buttonNamed('Report a problem')));
      await check('a report');
      await press(tester, buttonNamed('Cancel'));
      await press(tester, atStop(0, buttonNamed("I can't do this delivery")));
      await check('giving it back');
      await press(tester, buttonNamed('Keep it'));
      server.connection = false;
      await later(tester);
      await check('a trip without a connection');
      await tester.pageBack();
      await tester.pumpAndSettle();
      await press(tester, find.text('Package from Ada · #PK12GE'));
      await press(tester, buttonNamed('Package collected'));
      await check('a package without a connection');
      server.connection = true;
      await later(tester);
      await check('a package on its way');
      await closeApp(tester);
      semantics.dispose();
    });
  }

  for (final letters in [1.0, 1.6, 2.0]) {
    testWidgets('fits on a narrow phone with letters x$letters', (tester) async {
      final server = FakeServer([
        jobJson('o1', 'AB12CD', shop: 'CareFirst Pharmacy and Stores', ready: false, pickupCode: true),
        jobJson('o2', 'EF34GH', ready: false, readyBy: DateTime.now().add(const Duration(minutes: 25))),
        packageJson(),
      ])..open = [anOffer];
      Future<void> scrollTo(Type page, Finder what, [double step = 150]) {
        final list = find.descendant(of: find.byType(page), matching: find.byType(Scrollable)).first;
        return tester.scrollUntilVisible(what, step, scrollable: list);
      }

      Future<void> tapIn(Type page, Finder what) async {
        await scrollTo(page, what);
        await press(tester, what);
      }

      // A page that does not fit fails the test by itself.
      await openApp(tester, server, screen: const Size(360, 640), letters: letters);
      await tapIn(RiderHomeScreen, buttonNamed('Decline'));
      await press(tester, buttonNamed('Keep this offer'));
      await tapIn(RiderHomeScreen, tripCard);
      await tapIn(TripScreen, atStop(0, buttonNamed("I'm at the shop")));
      await tapIn(TripScreen, atStop(0, buttonNamed('Report a problem')));
      await tester.tap(find.text('The shop is closed'));
      await tester.pumpAndSettle();
      await press(tester, buttonNamed('Send'));
      await press(tester, buttonNamed('OK'));
      await tapIn(TripScreen, atStop(0, buttonNamed("I can't do this delivery")));
      await press(tester, buttonNamed('Keep it'));
      server.connection = false;
      await later(tester);
      await scrollTo(TripScreen, find.byType(TextField), -150);
      await tester.enterText(find.byType(TextField), '2222');
      await tapIn(TripScreen, atStop(0, buttonNamed('Picked up')));
      await scrollTo(TripScreen, atStop(0, find.text(RiderSteps.noConnection)), -150);
      await tapIn(TripScreen, atStop(1, buttonNamed('Report a problem')));
      await press(tester, find.text('Something else'));
      await press(tester, buttonNamed('Send'));
      expect(find.text(unreachable), findsOneWidget);
      await press(tester, buttonNamed('Cancel'));
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tapIn(RiderHomeScreen, find.text('Package from Ada · #PK12GE'));
      await tapIn(DeliveryScreen, buttonNamed('Package collected'));
      expect(find.text(_saved), findsOneWidget);
      await closeApp(tester);
    });
  }
}
