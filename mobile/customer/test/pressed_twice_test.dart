import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/location/address_picker.dart';
import 'package:gud_meal_customer/features/location/addresses_screen.dart';
import 'package:gud_meal_customer/features/location/delivery_location.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:gud_meal_customer/ui/components.dart';

import 'pages.dart';

/// A button that closes a sheet, a question or a page is often pressed twice. Only that closes, never the page under it.
/// (The answers of Yummy are in answer_report_test.dart, the orders and the cart in their own files.)

const _home = DeliveryAddress(
  id: 'a1',
  label: 'Home',
  line1: '5 Admiralty Way',
  area: 'Lekki Phase 1',
  city: 'Lagos',
  location: lekki,
);

class _Book extends TestApi {
  _Book() {
    book = const [_home];
  }
  final removed = <String>[];

  @override
  Future<void> deleteAddress(String id) {
    removed.add(id);
    return answer(() => book = const []);
  }
}

void main() {
  /// Shows [page] over the first one of the app.
  Future<ProviderContainer> show(WidgetTester tester, Widget page, {_Book? api}) async {
    final app = appWith(api ?? _Book());
    await pumpPage(tester, const Scaffold(body: Text('THE FIRST PAGE')), app);
    Navigator.of(tester.element(find.text('THE FIRST PAGE')))
        .push(MaterialPageRoute<void>(builder: (_) => page))
        .ignore();
    await settle(tester);
    return app;
  }

  /// A page whose button opens something.
  Widget opens(void Function(BuildContext context, WidgetRef ref) what) => Scaffold(
    appBar: AppBar(title: const Text('THE PAGE')),
    body: Consumer(
      builder: (context, ref, _) => FilledButton(onPressed: () => what(context, ref), child: const Text('Open')),
    ),
  );

  testWidgets('an area in the list', (tester) async {
    final app = await show(tester, opens(showAreaPicker));
    final before = app.read(areaProvider);
    await tester.tap(find.text('Open'));
    await settle(tester);
    final other = find.widgetWithIcon(ListTile, Icons.place_outlined).last;
    await pressTwice(tester, other);
    expect(find.text('THE PAGE'), findsOneWidget);
    expect(app.read(areaProvider), isNot(before));
  });

  testWidgets('"Use a saved address" in that list', (tester) async {
    await show(tester, opens(showAreaPicker));
    await tester.tap(find.text('Open'));
    await settle(tester);
    await pressTwice(tester, find.widgetWithText(ListTile, 'Use a saved address'));
    expect(find.text('PAGE /addresses'), findsOneWidget);
    await tester.pageBack();
    await settle(tester);
    expect(find.text('THE PAGE'), findsOneWidget, reason: 'the addresses were opened once');
  });

  testWidgets('a saved address in the search', (tester) async {
    PickedAddress? picked;
    await show(tester, opens((context, _) async => picked = await pickDeliveryAddress(context)));
    await tester.tap(find.text('Open'));
    await settle(tester);
    await pressTwice(
      tester,
      find.ancestor(of: find.textContaining('5 Admiralty Way'), matching: find.byType(ListTile)),
    );
    expect(picked?.address.id, 'a1');
    expect(find.text('THE PAGE'), findsOneWidget);
  });

  testWidgets('the question before an address is removed', (tester) async {
    final api = _Book();
    await show(tester, const AddressesScreen(), api: api);
    await tester.tap(find.text('Remove'));
    await settle(tester);
    await pressTwice(tester, find.widgetWithText(TextButton, 'Keep it'));
    expect(find.byType(AddressesScreen), findsOneWidget);
    await tester.tap(find.text('Remove'));
    await settle(tester);
    await pressTwice(tester, find.widgetWithText(FilledButton, 'Yes, remove it'));
    expect(find.byType(AddressesScreen), findsOneWidget);
    expect(api.removed, ['a1']);
  });

  testWidgets('"Where should we deliver?"', (tester) async {
    await show(
      tester,
      opens(
        (context, _) =>
            Navigator.of(context).push(MaterialPageRoute<bool>(builder: (_) => const DeliveryLocationScreen())),
      ),
    );
    await tester.tap(find.text('Open'));
    await settle(tester);
    await pressTwice(tester, find.widgetWithText(TextButton, 'Not now'));
    expect(find.text('THE PAGE'), findsOneWidget);
  });
}
