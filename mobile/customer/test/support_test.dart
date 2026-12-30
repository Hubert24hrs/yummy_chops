import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/support/support_screen.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart';

class _Api extends TestApi {
  @override
  Future<List<MyTicket>> myTickets({String? role}) async => const [];
  @override
  Future<List<PersonalNotice>> notices(String app) async => const [];
  @override
  Future<SupportContacts> supportContacts() => answer(() => const SupportContacts(email: 'customercare@yummy247.com'));
}

Future<void> showSupport(WidgetTester tester, SupportContacts contacts) async {
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository()),
      supportContactsProvider.overrideWith((ref) async => contacts),
    ],
    child: MaterialApp(theme: buildGudMealTheme(Brightness.light), home: const SupportScreen()),
  ));
  await tester.pump();
  await tester.pump();
}

void main() {
  testWidgets('offers the real customer-care email while WhatsApp and phone are still coming soon', (tester) async {
    await showSupport(
      tester,
      const SupportContacts(email: 'customercare@yummy247.com', hours: 'Every day, 8am to 10pm'),
    );
    expect(find.text('customercare@yummy247.com'), findsOneWidget);
    expect(find.text('Coming soon. Ask Yummy or write to our team for now.'), findsNWidgets(2));
    final email = tester.widget<ListTile>(find.ancestor(of: find.text('Email'), matching: find.byType(ListTile)));
    expect(email.enabled, isTrue);
    final whatsapp = tester.widget<ListTile>(find.ancestor(of: find.text('WhatsApp'), matching: find.byType(ListTile)));
    expect(whatsapp.enabled, isFalse);
  });

  testWidgets('without a connection nothing is "coming soon": it says why, and is there when they come back', (
    tester,
  ) async {
    const soon = 'Coming soon. Ask Yummy or write to our team for now.';
    final api = _Api()..fails = offline;
    await pumpPage(tester, const SupportScreen(), appWith(api));
    expect(find.textContaining(offline.message), findsOneWidget);
    expect(find.text(soon), findsNothing);
    api.fails = null;
    await tester.tap(find.text('Try again'));
    await settle(tester);
    expect(find.text('customercare@yummy247.com'), findsOneWidget);
    expect(find.text(soon), findsNWidgets(2));

    await tester.pumpWidget(const SizedBox());
    api.fails = offline;
    await pumpPage(tester, const SupportScreen(), appWith(api));
    expect(find.text(soon), findsNothing);
    api.fails = null;
    await comeBack(tester);
    expect(find.text('customercare@yummy247.com'), findsOneWidget);
  });

  testWidgets('answers how to pay: on the secure payment page', (tester) async {
    await showSupport(tester, const SupportContacts(email: 'customercare@yummy247.com'));
    await tester.scrollUntilVisible(find.text('How do I pay?'), 200);
    await tester.tap(find.text('How do I pay?'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('By card, bank transfer or USSD on a secure payment page. Yummy Chops never sees your card details.'), findsOneWidget);
  });

  testWidgets('shows every contact once all three exist', (tester) async {
    await showSupport(
      tester,
      const SupportContacts(whatsapp: '+234 812 345 6789', phone: '+234 1 234 5678', email: 'customercare@yummy247.com', placeholders: false),
    );
    expect(find.text('+234 812 345 6789'), findsOneWidget);
    expect(find.text('+234 1 234 5678'), findsOneWidget);
    expect(find.text('Coming soon. Ask Yummy or write to our team for now.'), findsNothing);
  });
}
