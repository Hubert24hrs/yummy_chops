import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/support/support_screen.dart';
import 'package:gud_meal_customer/providers.dart';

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

class _TicketsApi extends GudMealApi {
  _TicketsApi() : super(baseUrl: 'http://fake', token: () async => 't');

  @override
  Future<List<MyTicket>> myTickets() async => [
        MyTicket(
          id: 't1',
          category: 'missing_item',
          description: 'The plantain was missing',
          status: 'resolved',
          resolution: 'Sorry! We have refunded ₦800 to your card.',
          createdAt: DateTime.utc(2026, 12, 24, 10),
        ),
        MyTicket(id: 't2', category: 'rider', description: 'Nobody came', status: 'open', createdAt: DateTime.utc(2026, 12, 23, 9)),
      ];
}

void main() {
  testWidgets("shows the customer's tickets with the team's answer", (tester) async {
    tester.view.physicalSize = const Size(1080, 4200);
    tester.view.devicePixelRatio = 2.6;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'u1', name: 'Ada'))),
        apiProvider.overrideWithValue(_TicketsApi()),
        supportContactsProvider.overrideWith((ref) async => const SupportContacts(email: 'customercare@yummy247.com')),
      ],
      child: MaterialApp(theme: buildGudMealTheme(Brightness.light), home: const SupportScreen()),
    ));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('Your tickets'), findsOneWidget);
    expect(find.text('The plantain was missing'), findsOneWidget);
    expect(find.text('Sorry! We have refunded ₦800 to your card.'), findsOneWidget);
    expect(find.text('Resolved'), findsOneWidget);
    expect(find.text('Waiting for our team'), findsOneWidget);
  });

  testWidgets('offers the real customer-care email while WhatsApp and phone are still coming soon', (tester) async {
    await showSupport(
      tester,
      const SupportContacts(email: 'customercare@yummy247.com', hours: 'Every day, 8am to 10pm'),
    );
    expect(find.text('customercare@yummy247.com'), findsOneWidget);
    expect(find.text('Coming soon. Use Yummy or open a ticket for now.'), findsNWidgets(2));
    final email = tester.widget<ListTile>(find.ancestor(of: find.text('Email'), matching: find.byType(ListTile)));
    expect(email.enabled, isTrue);
    final whatsapp = tester.widget<ListTile>(find.ancestor(of: find.text('WhatsApp'), matching: find.byType(ListTile)));
    expect(whatsapp.enabled, isFalse);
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
    expect(find.text('Coming soon. Use Yummy or open a ticket for now.'), findsNothing);
  });
}
