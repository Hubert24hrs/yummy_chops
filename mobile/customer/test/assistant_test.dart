import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/assistant/assistant_screen.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:gud_meal_customer/ui/payment_picker.dart';

import 'pages.dart';

/// Yummy's page: what its cards say, and what happens when the phone or the connection does not help. How an answer is
/// written and reported is in assistant_reply_test.dart and answer_report_test.dart.
class _Agents extends GudMealAgentsApi {
  _Agents(this.answer) : super(baseUrl: 'http://fake', token: () async => 'tok');
  final FutureOr<ChatResponse> Function() answer;
  final decisions = <bool>[];

  /// What the server says to their decision instead.
  ApiException? noDecision;

  @override
  Future<ChatResponse> chat(String message, {String? threadId, DeliveryAddress? address}) async => answer();

  @override
  Future<ChatResponse> decide(String threadId, {required bool approved, required String toolCallId}) async {
    decisions.add(approved);
    if (noDecision != null) throw noDecision!;
    return const ChatResponse(threadId: 't1', status: 'completed', reply: 'Done.');
  }
}

ChatResponse _card(Map<String, dynamic> card) =>
    ChatResponse(threadId: 't1', status: 'completed', reply: 'Here you go', cards: [card]);

ChatResponse _question(Map<String, dynamic> preview, {String? reply}) => ChatResponse(
  threadId: 't1',
  status: 'approval_required',
  reply: reply,
  approval: ChatApproval(tool: 'confirm_order', toolCallId: 'c1', preview: preview),
);

Future<_Agents> _open(
  WidgetTester tester,
  FutureOr<ChatResponse> Function() answer, {
  Size size = const Size(400, 900),
  double letters = 1,
}) async {
  final agents = _Agents(answer);
  final app = appWith(TestApi(), more: [agentsApiProvider.overrideWithValue(agents)]);
  await pumpPage(tester, const AssistantScreen(), app, size: size, letters: letters);
  return agents;
}

Future<void> _say(WidgetTester tester, String text) async {
  await tester.enterText(find.byType(TextField), text);
  await tester.testTextInput.receiveAction(TextInputAction.send);
  await tester.pump(const Duration(milliseconds: 100));
}

/// The amount beside [name] on the card.
String _amount(WidgetTester tester, String name) {
  final line = find.ancestor(of: find.text(name), matching: find.byType(Row)).first;
  return tester.widgetList<Text>(find.descendant(of: line, matching: find.byType(Text))).last.data!;
}

void main() {
  testWidgets('says what it can do, without what nobody can order yet', (tester) async {
    await _open(tester, () => _card(const {}));
    expect(find.textContaining('food, groceries, foodstuff and beauty products', findRichText: true), findsOneWidget);
    expect(find.textContaining(RegExp('pharmac|medicine', caseSensitive: false), findRichText: true), findsNothing);
  });

  testWidgets('an answer without cards is its words, and one without words is no empty bubble', (tester) async {
    var words = 'It is in your cart already.';
    await _open(tester, () => ChatResponse(threadId: 't1', status: 'completed', reply: words));
    await _say(tester, 'Add the rice');
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text(words), findsOneWidget);
    words = '';
    await _say(tester, 'And now?');
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('I have no answer to that. Please ask me in other words.'), findsOneWidget);
    expect(find.byType(ReportAnswer), findsOneWidget, reason: 'only what Yummy wrote can be reported');
  });

  testWidgets('who leaves while Yummy is thinking is not followed by the answer', (tester) async {
    for (final answer in <void Function(Completer<ChatResponse>)>[
      (it) => it.complete(_card(const {})),
      (it) => it.completeError(offline),
    ]) {
      final thinking = Completer<ChatResponse>();
      await _open(tester, () => thinking.future);
      await _say(tester, 'jollof for two');
      expect(find.text('Yummy is thinking…'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      answer(thinking);
      await tester.pump();
      expect(tester.takeException(), isNull);
    }
  });

  group('its cards', () {
    testWidgets('a shop that takes no orders now says why, without minutes and a fee', (tester) async {
      await _open(
        tester,
        () => _card(const {
          'type': 'restaurants',
          'items': [
            {'restaurant_id': 'r1', 'name': 'Jollof Junction', 'eta_minutes': 25, 'delivery_fee': '₦800'},
            {
              'restaurant_id': 'r2',
              'name': 'Suya Lane',
              'eta_minutes': null,
              'delivery_fee': '₦700',
              'no_orders_now': 'Closed, opens 8:00 AM',
            },
          ],
        }),
      );
      await _say(tester, 'jollof');
      await settle(tester);
      expect(find.text('25 min · ₦800 delivery'), findsOneWidget);
      expect(find.text('Closed, opens 8:00 AM'), findsOneWidget);
      expect(find.textContaining('₦700'), findsNothing);
    });

    testWidgets('a package that was called off is not expected any more', (tester) async {
      for (final (where, expected) in [('On the road to Enugu', findsOneWidget), ('Cancelled', findsNothing)]) {
        await _open(
          tester,
          () => _card({
            'type': 'waybill_tracking',
            'tracking_code': 'YCW2ABC3DEF',
            'route': 'Lagos to Enugu',
            'status': where,
            'expected': '28–30 Dec',
            'delivered': false,
            'history': const <String>[],
          }),
        );
        await _say(tester, 'where is my package');
        await settle(tester);
        expect(find.text(where), findsOneWidget);
        expect(find.textContaining('Expected 28–30 Dec'), expected);
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets('a payment page that this phone can’t open is said', (tester) async {
      const links = MethodChannel('plugins.flutter.io/url_launcher');
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        links,
        (call) async => throw PlatformException(code: 'ACTIVITY_NOT_FOUND'),
      );
      addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(links, null));
      await _open(
        tester,
        () => _card(const {'type': 'payment_link', 'url': 'https://pay.example.com/o1', 'amount': '₦3,673'}),
      );
      await _say(tester, 'pay');
      await settle(tester);
      await tester.tap(find.text('Pay ₦3,673 securely'));
      await settle(tester);
      expect(find.text(payPageDidNotOpen), findsOneWidget);
    });
  });

  group('what they are asked to approve', () {
    const order = {
      'items': ['2 × Moi Moi'],
      'subtotal': '₦2,400',
      'delivery_fee': '₦800',
      'service_fee': '₦570',
      'service_fee_includes': 'a small order fee of ₦300',
      'vat': '₦103',
      'discount': '₦200',
      'total': '₦3,673',
      'fulfillment': 'delivery',
      'service': 'food',
      'estimated_arrival': '2:20 PM',
    };
    Map<String, dynamic> place(Map<String, dynamic> more) => {
      'title': 'Place order K7M2QX from Jollof Junction?',
      'order': {...order, ...more},
    };

    testWidgets('names every amount that is in the total, and what the service fee includes', (tester) async {
      final agents = await _open(tester, () => _question(place(const {})), size: const Size(400, 1200));
      await _say(tester, 'order it');
      await settle(tester);
      for (final (name, amount) in [
        ('Subtotal', '₦2,400'),
        ('Delivery', '₦800'),
        ('Service fee\nIncludes a small order fee of ₦300', '₦570'),
        ('VAT', '₦103'),
        ('Discount', '-₦200'),
        ('Total', '₦3,673'),
      ]) {
        expect(_amount(tester, name), amount, reason: name);
      }
      expect(find.text('Estimated arrival 2:20 PM'), findsOneWidget);
      expect(find.textContaining('Ready about'), findsNothing);

      await pressTwice(tester, find.widgetWithText(FilledButton, 'Approve'));
      expect(agents.decisions, [true]);
    });

    testWidgets(
      'an order to collect is ready then, and nobody brings it; only the recipient of a waybill collects it',
      (tester) async {
        await _open(
          tester,
          () => _question(
            place(const {
              'fulfillment': 'pickup',
              'delivery_fee': '₦0',
              'discount': null,
              'service_fee_includes': null,
            }),
          ),
          size: const Size(400, 1200),
        );
        await _say(tester, 'order it');
        await settle(tester);
        expect(find.text('Ready about 2:20 PM'), findsOneWidget);
        expect(find.textContaining('arrival'), findsNothing);
        expect(find.text('Delivery'), findsNothing);
        expect(find.text('Discount'), findsNothing);
        expect(_amount(tester, 'Service fee'), '₦570');
        await tester.pumpWidget(const SizedBox());

        await _open(
          tester,
          () => _question(place(const {'fulfillment': 'pickup', 'service': 'waybill', 'estimated_arrival': null})),
        );
        await _say(tester, 'pay for it');
        await settle(tester);
        expect(_amount(tester, 'Delivery'), '₦800');
      },
    );

    testWidgets('comes again when its answer got lost: once, and not as something that Yummy wrote', (tester) async {
      String? first;
      const again = 'Please answer this first:';
      final agents = await _open(
        tester,
        () => _question(place(const {}), reply: first),
        size: const Size(400, 2400),
      );
      await _say(tester, 'order it');
      await settle(tester);
      first = again;
      await _say(tester, 'did you order it?');
      await settle(tester);
      expect(find.textContaining(again, findRichText: true), findsOneWidget);
      expect(find.byType(ReportAnswer), findsNothing);
      final approve = find.widgetWithText(FilledButton, 'Approve');
      expect(approve, findsOneWidget, reason: 'the first card does not ask any more');

      // The server had their answer already. The card does not come back: it could only be refused again.
      const have = 'Yummy has your answer to this already. Look under Orders, or ask what came of it.';
      agents.noDecision = ApiException(409, 'conflict', have);
      await tester.tap(approve);
      await settle(tester);
      expect(find.textContaining(have, findRichText: true), findsOneWidget);
      expect(approve, findsNothing);
      expect(agents.decisions, [true]);
    });

    testWidgets('a package has its fees, too', (tester) async {
      await _open(
        tester,
        () => _question(const {
          'title': 'Book a small package delivery for ₦2,193?',
          'parcel': {
            'from': '5 Admiralty Way (Ada)',
            'to': '12 Herbert Macaulay Way (Tunde)',
            'delivery_fee': '₦1,800',
            'service_fee': '₦240',
            'vat': '₦153',
            'total': '₦2,193',
          },
        }),
      );
      await _say(tester, 'send it');
      await settle(tester);
      for (final (name, amount) in [
        ('Delivery', '₦1,800'),
        ('Booking fee', '₦240'),
        ('VAT', '₦153'),
        ('Total', '₦2,193'),
      ]) {
        expect(_amount(tester, name), amount, reason: name);
      }
    });

    testWidgets('fits a small phone with large letters', (tester) async {
      await _open(tester, () => _question(place(const {})), size: const Size(360, 740), letters: 1.6);
      await _say(tester, 'order it');
      await settle(tester);
      expect(tester.takeException(), isNull);
      await tester.ensureVisible(find.text('Approve'));
      await settle(tester);
      expect(tester.takeException(), isNull);
    });
  });

  // The last one: the phone's speech recognition stays switched on for the rest of a run, as in the app.
  testWidgets('speaking: the phone refuses, can’t do it, or stops by itself', (tester) async {
    const phone = MethodChannel('plugin.csdcorp.com/speech_to_text');
    final messenger = tester.binding.defaultBinaryMessenger;
    late FutureOr<bool> Function() microphone;
    final asked = <String>[];
    messenger.setMockMethodCallHandler(phone, (call) async {
      asked.add(call.method);
      return switch (call.method) {
        'initialize' => await microphone(),
        'listen' => true,
        _ => null,
      };
    });
    addTearDown(() => messenger.setMockMethodCallHandler(phone, null));
    Future<void> phoneSays(String what, String details) async {
      await messenger.handlePlatformMessage(
        phone.name,
        phone.codec.encodeMethodCall(MethodCall(what, details)),
        (_) {},
      );
      await tester.pump();
    }

    Future<void> hears(String words) => phoneSays(
      'textRecognition',
      jsonEncode({
        'alternates': [
          {'recognizedWords': words, 'confidence': 0.9},
        ],
        'resultType': 0,
      }),
    );
    Future<void> press(String button) async {
      await tester.tap(find.byTooltip(button));
      await tester.pump();
      await settle(tester); // the list goes to what was said last
    }

    await _open(tester, () => _card(const {}));
    microphone = () => false;
    await press('Speak');
    const allow = 'Allow the microphone for Yummy Chops in your phone’s settings';
    expect(find.textContaining(allow, findRichText: true), findsOneWidget);
    expect(find.byTooltip('Speak'), findsOneWidget);
    expect(find.text('What do you offer?'), findsOneWidget, reason: 'they have not said anything yet');

    microphone = () => throw PlatformException(code: 'recognizerNotAvailable');
    await press('Speak');
    expect(find.textContaining('This phone can’t turn what you say into words.', findRichText: true), findsOneWidget);
    expect(find.byTooltip('Speak'), findsOneWidget);

    // Pressed again while the phone still asks whether Yummy may listen.
    final asking = Completer<bool>();
    microphone = () => asking.future;
    await press('Speak');
    await press('Stop');
    asking.complete(true);
    await settle(tester);
    expect(asked, isNot(contains('listen')));
    expect(find.byTooltip('Speak'), findsOneWidget);

    await press('Speak');
    expect(asked, contains('listen'));
    await phoneSays('notifyStatus', 'listening');
    await hears('jollof for two');
    expect(find.widgetWithText(TextField, 'jollof for two'), findsOneWidget);
    expect(find.byTooltip('Stop'), findsOneWidget);
    await phoneSays('notifyStatus', 'notListening'); // nobody has said more
    expect(find.byTooltip('Speak'), findsOneWidget);

    // They leave while it listens.
    await press('Speak');
    await phoneSays('notifyStatus', 'listening');
    await tester.pumpWidget(const SizedBox());
    await hears('and a Chapman');
    await phoneSays('notifyStatus', 'notListening');
    expect(tester.takeException(), isNull);
  });
}
