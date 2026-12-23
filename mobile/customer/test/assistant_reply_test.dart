import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_customer/features/assistant/assistant_screen.dart';

/// Yummy's replies arrive with a little Markdown. Found on 23 Dec: the app and the website showed it as asterisks
/// ("**Lagos**", "*   🍔 **Order Food:**").
void main() {
  List<String> shown(WidgetTester tester) =>
      tester.widgetList<RichText>(find.byType(RichText)).map((r) => r.text.toPlainText()).toList();

  testWidgets('bold, lists and headings show as formatting, not as asterisks', (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(
        body: GudyReplyText(
          'We deliver in **Lagos** and **Enugu**:\n\n*   🍔 **Order Food:** meals\n- 💊 **Pharmacy:** medicines\n\n'
          '### Next\nWhat would you like?',
        ),
      ),
    ));
    final texts = shown(tester);
    expect(texts.join('\n'), isNot(contains('*')));
    expect(texts.join('\n'), isNot(contains('#')));
    expect(texts, containsAll(['We deliver in Lagos and Enugu:', '•  🍔 Order Food: meals', '•  💊 Pharmacy: medicines', 'Next']));

    final bold = <String>[];
    for (final r in tester.widgetList<RichText>(find.byType(RichText))) {
      r.text.visitChildren((span) {
        if (span is TextSpan && span.style?.fontWeight == FontWeight.w700 && span.text != null) bold.add(span.text!);
        return true;
      });
    }
    expect(bold, ['Lagos', 'Enugu', 'Order Food:', 'Pharmacy:']);
  });

  testWidgets('a lone ** and sums stay as they are', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: GudyReplyText('2 ** 3 is 8, and 4 * 5 is 20'))));
    expect(find.text('2 ** 3 is 8, and 4 * 5 is 20', findRichText: true), findsOneWidget);
  });
}
