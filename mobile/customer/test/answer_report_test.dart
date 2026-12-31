import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/assistant/assistant_screen.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart';
import 'package:gud_meal_customer/providers.dart';

/// Google Play asks every app with AI answers for a way to report an offensive one without leaving the app.
/// The chat with Yummy had none (audit of 25 December 2026).
class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 'tok');
  final reports = <(String, String, String?)>[];
  bool offline = false;

  @override
  Future<List<DeliveryAddress>> addresses() async => const [];

  @override
  Future<void> reportAnswer({required String reason, required String answer, String? question}) async {
    if (offline) throw ApiException(0, 'network', "We couldn't reach Yummy Chops.");
    reports.add((reason, answer, question));
  }
}

class _Agents extends GudMealAgentsApi {
  _Agents() : super(baseUrl: 'http://fake', token: () async => 'tok');
  bool down = false;

  @override
  Future<ChatResponse> chat(String message, {String? threadId, DeliveryAddress? address}) async {
    if (down) throw ApiException(503, 'unavailable', 'Yummy is resting.');
    return ChatResponse(threadId: 't1', status: 'completed', reply: 'Answer to $message');
  }
}

Future<void> _open(WidgetTester tester, _Api api, _Agents agents) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada Obi'))),
      apiProvider.overrideWithValue(api),
      agentsApiProvider.overrideWithValue(agents),
      contactPhoneStoreProvider.overrideWithValue(MemoryContactPhoneStore()),
    ],
    child: MaterialApp(theme: buildGudMealTheme(Brightness.light), home: const AssistantScreen()),
  ));
  await _wait(tester);
}

/// Yummy's face blinks for as long as it is on screen, so that screen never settles.
Future<void> _wait(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _say(WidgetTester tester, String text) async {
  await tester.enterText(find.byType(TextField), text);
  await tester.testTextInput.receiveAction(TextInputAction.send);
  await _wait(tester);
}

void main() {
  testWidgets('an answer goes to the team with its question, and says so', (tester) async {
    final api = _Api();
    await _open(tester, api, _Agents());
    expect(find.text('Report'), findsNothing); // the greeting is ours, not the AI's
    await _say(tester, 'first question');
    await _say(tester, 'second question');
    expect(find.text('Report'), findsNWidgets(2));
    final button = find.ancestor(of: find.text('Report').last, matching: find.bySubtype<TextButton>());
    expect(tester.getSize(button).height, greaterThanOrEqualTo(48));

    await tester.tap(find.text('Report').last);
    await _wait(tester);
    expect(find.text('What is wrong with this answer?'), findsOneWidget);
    await tester.tap(find.text('It is offensive or unsafe'));
    await _wait(tester);
    expect(api.reports, [('offensive', 'Answer to second question', 'second question')]);
    expect(find.text('Thank you. Our team will look at this answer.'), findsOneWidget);
    expect(find.text('Report'), findsOneWidget); // the first answer can still be reported, the second not twice
  });

  testWidgets('closing the choices reports nothing, and a failed report can be tried again', (tester) async {
    final api = _Api()..offline = true;
    await _open(tester, api, _Agents());
    await _say(tester, 'hello');
    await tester.tap(find.text('Report'));
    await _wait(tester);
    await tester.tapAt(const Offset(20, 20)); // beside the sheet
    await _wait(tester);
    expect(api.reports, isEmpty);
    expect(find.text('Report'), findsOneWidget);

    await tester.tap(find.text('Report'));
    await _wait(tester);
    await tester.tap(find.text('It is wrong'));
    await _wait(tester);
    expect(find.text("We couldn't reach Yummy Chops."), findsOneWidget);
    api.offline = false;
    await tester.tap(find.text('Report'));
    await _wait(tester);
    await tester.tap(find.text('It is wrong'));
    await _wait(tester);
    expect(api.reports, [('wrong', 'Answer to hello', 'hello')]);
  });

  testWidgets('a reason that is pressed twice closes the choices, not the chat', (tester) async {
    final api = _Api();
    await _open(tester, api, _Agents());
    await _say(tester, 'hello');
    await tester.tap(find.text('Report'));
    await _wait(tester);
    final press = tester.widget<ListTile>(find.widgetWithText(ListTile, 'It is wrong')).onTap!;
    press();
    press();
    await _wait(tester);
    expect(find.byType(AssistantScreen), findsOneWidget);
    expect(api.reports, [('wrong', 'Answer to hello', 'hello')]);
  });

  testWidgets('a message that Yummy cannot be reached is not an answer to report', (tester) async {
    await _open(tester, _Api(), _Agents()..down = true);
    await _say(tester, 'hello');
    expect(find.text('Yummy is resting.', findRichText: true), findsOneWidget);
    expect(find.text('Report'), findsNothing);
  });
}
