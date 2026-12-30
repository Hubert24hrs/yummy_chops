import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/favourites.dart';
import 'package:gud_meal_customer/features/cart/cart_controller.dart';
import 'package:gud_meal_customer/features/restaurant/restaurant_screen.dart';
import 'package:gud_meal_customer/features/restaurant/shop_view.dart';
import 'package:gud_meal_customer/providers.dart';

import 'pages.dart';

/// A shop's page: what is left, what is sold out, why it takes no orders now, and that the menu does not grow old while
/// somebody chooses.

/// As `GET /v1/restaurants/{id}` answers. Only what a test is about is said.
Map<String, dynamic> dish(String id, String name, [Map<String, dynamic> more = const {}]) => {
  'id': id,
  'restaurant_id': 'r-jollof',
  'name': name,
  'price_kobo': 550000,
  ...more,
};

Map<String, dynamic> menu(
  List<Map<String, dynamic>> dishes, {
  Map<String, dynamic> shop = const {},
  Map<String, dynamic> groups = const {},
}) => {
  'restaurant': {
    'id': 'r-jollof',
    'name': 'Jollof Junction',
    'vertical': 'food',
    'is_open': true,
    'rating': 4.7,
    ...shop,
  },
  'address': '12 Admiralty Way, Lekki Phase 1',
  'sections': [
    {
      'category': {'id': 'rice', 'name': 'Rice'},
      'items': dishes,
    },
  ],
  'option_groups': groups,
};

Map<String, dynamic> proteins({bool turkey = true, bool chicken = true, bool needed = true}) => {
  'protein': {
    'id': 'protein',
    'name': 'Protein',
    'min_select': needed ? 1 : 0,
    'max_select': 1,
    'choices': [
      {'id': 'chicken', 'name': 'Chicken', 'price_delta_kobo': 100000, 'is_available': chicken},
      {'id': 'turkey', 'name': 'Turkey', 'price_delta_kobo': 250000, 'is_available': turkey},
    ],
  },
};

class _Api extends TestApi {
  _Api(this.now);
  Map<String, dynamic> now;
  int reads = 0;

  @override
  Future<RestaurantDetail> restaurant(String id, {GeoPoint? near}) {
    reads++;
    return answer(() => RestaurantDetail.fromJson(now));
  }
}

/// Everything on one long page.
const tall = Size(400, 1600);
const jollof = RestaurantScreen(id: 'r-jollof');

/// A page that leads to the shop, so that there is a way back.
final _toTheShop = Builder(
  builder: (context) => TextButton(
    onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => jollof)),
    child: const Text('To the shop'),
  ),
);

FilledButton addButton(WidgetTester tester) =>
    tester.widget(find.ancestor(of: find.textContaining('Add to cart'), matching: find.byType(FilledButton)));

Future<void> open(WidgetTester tester, String dish) async {
  await tester.tap(find.text(dish));
  await settle(tester);
}

void main() {
  group('what is left', () {
    testWidgets('"Only 3 left" on the menu and in its window, and no more can be added', (tester) async {
      final app = appWith(
        _Api(
          menu([
            dish('a', 'Party Jollof', {'stock_left': 3}),
            dish('b', 'Fried Rice', {'stock_left': null}),
            dish('c', 'Ofada'),
          ]),
        ),
      );
      await pumpPage(tester, jollof, app, size: tall);
      expect(find.text('Only 3 left'), findsOneWidget);

      await open(tester, 'Party Jollof');
      expect(find.text('Only 3 left'), findsNWidgets(2));
      for (var i = 0; i < 4; i++) {
        await tester.tap(find.byTooltip('More'), warnIfMissed: false);
        await tester.pump();
      }
      expect(find.text('Add to cart · ₦16,500'), findsOneWidget);
      expect(
        tester
            .widget<IconButton>(find.ancestor(of: find.byIcon(Icons.add), matching: find.byType(IconButton)))
            .onPressed,
        isNull,
      );
      await tester.tap(find.byTooltip('Fewer'));
      await tester.pump();
      await tester.tap(find.text('Add to cart · ₦11,000'));
      await settle(tester);
      expect(app.read(cartProvider).items.single.quantity, 2);
    });

    testWidgets('what is in the cart already counts', (tester) async {
      final app = appWith(
        _Api(
          menu([
            dish('a', 'Party Jollof', {'stock_left': 3}),
            dish('b', 'Last One', {'stock_left': 1}),
          ]),
        ),
      );
      CartItem item(String id) => CartItem(itemId: id, name: id, unitPriceKobo: 550000, quantity: 1);
      final cart = app.read(cartProvider.notifier);
      cart
        ..add('r-jollof', 'Jollof Junction', item('a').copyWith(quantity: 2))
        ..add('r-jollof', 'Jollof Junction', item('b'))
        ..add('r-other', 'Another shop', item('a').copyWith(quantity: 5)); // another shop's dish with the same name
      await pumpPage(tester, jollof, app, size: tall);

      await open(tester, 'Party Jollof');
      expect(addButton(tester).onPressed, isNotNull);
      expect(
        tester
            .widget<IconButton>(find.ancestor(of: find.byIcon(Icons.add), matching: find.byType(IconButton)))
            .onPressed,
        isNull,
      );
      cart.add('r-jollof', 'Jollof Junction', item('a')); // from another window
      await tester.pump();
      expect(find.text('The last 3 are in your cart already'), findsOneWidget);
      expect(addButton(tester).onPressed, isNull);
      await tester.tapAt(const Offset(10, 10));
      await settle(tester);

      await open(tester, 'Last One');
      expect(find.text('The last one is in your cart already'), findsOneWidget);
    });

    testWidgets('a sold-out dish can not be opened, a sold-out choice not chosen', (tester) async {
      final api = _Api(
        menu([
          dish('a', 'Party Jollof', {
            'option_group_ids': ['protein'],
          }),
          dish('b', 'Fried Rice', {'is_available': false, 'stock_left': 0}),
        ], groups: proteins(turkey: false)),
      );
      await pumpPage(tester, jollof, appWith(api), size: tall);
      expect(find.text('₦5,500 · Sold out'), findsOneWidget);
      await open(tester, 'Fried Rice');
      expect(find.byType(ItemSheet), findsNothing);

      await open(tester, 'Party Jollof');
      final turkey = find.widgetWithText(FilterChip, 'Turkey · Sold out');
      expect(tester.widget<FilterChip>(turkey).onSelected, isNull);
      expect(find.text('Choose 1 for “Protein”'), findsOneWidget);
      await tester.tap(find.widgetWithText(FilterChip, 'Chicken +₦1,000'));
      await tester.pump();
      expect(find.text('Add to cart · ₦6,500'), findsOneWidget);
      expect(addButton(tester).onPressed, isNotNull);
    });

    testWidgets('something sells out, or the shop pauses, while its window is open', (tester) async {
      final api = _Api(
        menu([
          dish('a', 'Party Jollof', {
            'option_group_ids': ['protein'],
          }),
        ], groups: proteins(needed: false)),
      );
      await pumpPage(tester, jollof, appWith(api), size: tall);
      await open(tester, 'Party Jollof');
      await tester.tap(find.widgetWithText(FilterChip, 'Turkey +₦2,500'));
      await tester.enterText(find.byType(TextField), 'No onions');
      await tester.pump();
      expect(addButton(tester).onPressed, isNotNull);

      api.now = menu([
        dish('a', 'Party Jollof', {
          'option_group_ids': ['protein'],
        }),
      ], groups: proteins(turkey: false, needed: false));
      await comeBack(tester);
      expect(find.text('Turkey is sold out now. Take it off or choose something else'), findsOneWidget);
      expect(addButton(tester).onPressed, isNull);
      await tester.tap(find.widgetWithText(FilterChip, 'Turkey · Sold out')); // it can be taken off
      await tester.pump();
      expect(addButton(tester).onPressed, isNotNull);
      expect(find.text('No onions'), findsOneWidget, reason: 'what was typed stays');

      api.now = menu([
        dish('a', 'Party Jollof', {'is_available': false}),
      ]);
      await comeBack(tester);
      expect(find.descendant(of: find.byType(ItemSheet), matching: find.text('Sold out')), findsOneWidget);
      expect(addButton(tester).onPressed, isNull);

      api.now = menu([dish('b', 'Fried Rice')]); // taken off the menu
      await comeBack(tester);
      expect(find.descendant(of: find.byType(ItemSheet), matching: find.text('Sold out')), findsOneWidget);

      api.now = menu([dish('a', 'Party Jollof')], shop: {'is_accepting_orders': false});
      await comeBack(tester);
      expect(
        find.descendant(of: find.byType(ItemSheet), matching: find.text('Not taking orders right now')),
        findsOneWidget,
      );
      expect(addButton(tester).onPressed, isNull);
    });

    testWidgets('an option that comes off the menu while the window is open is not chosen any more', (tester) async {
      Map<String, dynamic> now(Map<String, dynamic> groups) => menu([
        dish('a', 'Party Jollof', {
          'option_group_ids': ['protein'],
        }),
      ], groups: groups);
      final api = _Api(now(proteins(needed: false)));
      final app = appWith(api);
      await pumpPage(tester, jollof, app, size: tall);
      await open(tester, 'Party Jollof');
      await tester.tap(find.widgetWithText(FilterChip, 'Turkey +₦2,500'));
      await tester.pump();
      expect(find.text('Add to cart · ₦8,000'), findsOneWidget);

      final chickenOnly = proteins(needed: false);
      ((chickenOnly['protein'] as Map)['choices'] as List).removeLast();
      api.now = now(chickenOnly);
      await comeBack(tester);
      expect(find.textContaining('Turkey'), findsNothing);
      await tester.tap(find.text('Add to cart · ₦5,500'));
      await settle(tester);
      expect(tester.takeException(), isNull);
      expect(app.read(cartProvider).shops.single.items.single.selections, isEmpty);
    });

    testWidgets('a link to a dish opens its window, unless it is sold out or the shop takes no orders', (tester) async {
      const linked = RestaurantScreen(id: 'r-jollof', initialItemId: 'a');
      for (final (now, opens) in [
        (menu([dish('a', 'Party Jollof')]), true),
        (
          menu([
            dish('a', 'Party Jollof', {'is_available': false}),
          ]),
          false,
        ),
        (menu([dish('a', 'Party Jollof')], shop: {'is_accepting_orders': false}), false),
        (menu([dish('b', 'Fried Rice')]), false),
      ]) {
        await pumpPage(tester, linked, appWith(_Api(now)));
        expect(find.byType(ItemSheet), opens ? findsOneWidget : findsNothing);
        await tester.pumpWidget(const SizedBox());
      }
    });
  });

  group('the menu does not grow old', () {
    testWidgets('it is read again when the shop is opened again, and what was there shows until then', (tester) async {
      final api = _Api(menu([dish('a', 'Party Jollof')]));
      final app = appWith(api);
      final router = await pumpPage(tester, jollof, app);
      expect(api.reads, 1);
      router.go('/somewhere');
      await settle(tester);
      api.now = menu([dish('b', 'Fried Rice')]);
      router.go('/');
      await tester.pump();
      await tester.pump();
      expect(find.text('Party Jollof'), findsOneWidget, reason: 'the menu from before shows at once');
      expect(find.byType(CircularProgressIndicator), findsNothing);
      await settle(tester);
      expect(api.reads, 2);
      expect(find.text('Fried Rice'), findsOneWidget);
      expect(find.text('Party Jollof'), findsNothing);
    });

    testWidgets('it is read again after two minutes and when the app comes back; without a connection it stays', (
      tester,
    ) async {
      final api = _Api(menu([dish('a', 'Party Jollof')]));
      await pumpPage(tester, jollof, appWith(api));
      api.now = menu([
        dish('a', 'Party Jollof', {'stock_left': 2}),
      ]);
      await tester.pump(menuIsFreshFor);
      await settle(tester);
      expect(api.reads, 2);
      expect(find.text('Only 2 left'), findsOneWidget);

      api.fails = offline;
      await comeBack(tester);
      expect(api.reads, 3);
      expect(find.text('Party Jollof'), findsOneWidget);
      expect(find.text(offline.message), findsNothing);

      api
        ..fails = null
        ..now = menu([
          dish('a', 'Party Jollof', {'stock_left': 1}),
        ]);
      await tester.pump(menuIsFreshFor); // it tries again by itself
      await settle(tester);
      expect(find.text('Only 1 left'), findsOneWidget);
    });

    testWidgets('pulling the page of a shop, or an aisle, down reads it again', (tester) async {
      for (final vertical in ['food', 'grocery']) {
        Map<String, dynamic> now(String first) => menu(
          [
            for (final n in [first, 'Beans', 'Garri', 'Yam']) dish(n, n),
          ],
          shop: {'vertical': vertical},
        );
        final api = _Api(now('Party Jollof'));
        await pumpPage(tester, jollof, appWith(api));
        Future<void> pull() async {
          await tester.fling(down, const Offset(0, 400), 1500);
          await settle(tester);
        }

        api.now = now('Fried Rice');
        await pull();
        expect(api.reads, 2);
        expect(find.text('Fried Rice'), findsWidgets);
        api.fails = offline;
        await pull();
        expect(api.reads, 3);
        expect(find.text('Fried Rice'), findsWidgets, reason: 'what was there stays');
        if (vertical == 'grocery') {
          await findAndPress(tester, find.text('View more (4)'));
          api
            ..fails = null
            ..now = now('Ofada Rice');
          await pull();
          expect(find.text('Ofada Rice'), findsOneWidget);
        }
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets('no answer at all: the words, "Try again" and the way back', (tester) async {
      final api = _Api(menu([dish('a', 'Party Jollof')]))..fails = offline;
      await pumpPage(tester, _toTheShop, appWith(api));
      await tester.tap(find.text('To the shop'));
      await settle(tester);
      expect(find.text(offline.message), findsOneWidget);
      expect(find.byType(BackButton), findsOneWidget);
      api.fails = null;
      await tester.tap(find.text('Try again'));
      await settle(tester);
      expect(find.text('Party Jollof'), findsOneWidget);
      await tester.pageBack();
      await settle(tester);
      expect(find.text('To the shop'), findsOneWidget);
    });
  });

  group('a shop that takes no orders now', () {
    final soon = DateTime.now().toUtc().add(const Duration(minutes: 40));
    for (final (vertical, page) in [('food', 'a menu'), ('grocery', 'an aisle')]) {
      testWidgets('$page says why, and nothing can be added', (tester) async {
        for (final (state, words) in [
          (
            {'is_accepting_orders': false, 'paused_until': soon.toIso8601String()},
            'Not taking orders right now, back at ${formatLocalSoon(soon)}',
          ),
          ({'is_open': false, 'next_opening_at': soon.toIso8601String()}, 'Closed · opens ${formatLocalSoon(soon)}'),
          ({'is_open': false}, 'Closed now'), // an older answer
        ]) {
          final api = _Api(
            menu(
              [
                dish('a', 'Rice', {'stock_left': 2}),
              ],
              shop: {'vertical': vertical, ...state},
            ),
          );
          await pumpPage(tester, jollof, appWith(api), size: tall);
          expect(find.text(words), findsOneWidget);
          expect(find.text('Order with friends'), findsNothing);
          await tester.tap(find.text('Rice').last);
          await settle(tester);
          expect(find.byType(ItemSheet), findsNothing);
          await tester.pumpWidget(const SizedBox());
        }
      });
    }
  });

  testWidgets('ordering with friends is offered as long as our team has it switched on', (tester) async {
    for (final (answer, offered) in [
      ({'group_orders': true}, findsOneWidget),
      (<String, Object>{}, findsOneWidget), // an older server doesn't say
      ({'group_orders': false}, findsNothing),
    ]) {
      final api = _Api({
        ...menu([dish('a', 'Rice')]),
        ...answer,
      });
      await pumpPage(tester, jollof, appWith(api), size: tall);
      expect(find.text('Order with friends'), offered);
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('a shop says what a delivery costs, and its offers with their codes', (tester) async {
    const terms = {
      'delivery_fee_kobo': 170000,
      'eta_minutes': 27,
      'promotions': [
        {'code': 'JOLLOF20', 'label': '20% off at Jollof Junction (up to ₦2,000)', 'min_subtotal_kobo': 300000},
        {'code': 'FREEDEL', 'label': 'FREEDEL'},
      ],
    };
    // The page with a menu, and the one with aisles.
    for (final (vertical, letters) in [('food', 1.0), ('grocery', 1.0), ('food', 2.0), ('grocery', 2.0)]) {
      final api = _Api(menu([dish('jollof', 'Party Jollof Rice')], shop: {...terms, 'vertical': vertical}));
      await pumpPage(tester, jollof, appWith(api), size: const Size(360, 2400), letters: letters);
      expect(find.text('₦1,700 delivery · 27 min to Lekki Phase 1'), findsOneWidget);
      expect(
        find.text('20% off at Jollof Junction (up to ₦2,000). Type JOLLOF20 at checkout. It works on orders of ₦3,000 or more, before delivery and fees.'),
        findsOneWidget,
      );
      expect(find.text('Type FREEDEL at checkout.'), findsOneWidget);
      await tester.tap(find.byTooltip('Copy the code JOLLOF20'));
      await settle(tester);
      expect(find.text('Copied'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }

    // Where it does not deliver, and from a server that does not say it.
    for (final (shop, words) in [
      ({'delivers_to_location': false, 'delivery_fee_kobo': 170000}, 'Pickup only for Lekki Phase 1'),
      ({'delivery_fee_kobo': 0}, 'Free delivery to Lekki Phase 1'),
      (<String, Object>{}, null),
    ]) {
      await pumpPage(tester, jollof, appWith(_Api(menu([dish('jollof', 'Party Jollof Rice')], shop: shop))), size: tall);
      expect(find.textContaining('Lekki Phase 1'), words == null ? findsOneWidget : findsNWidgets(2), reason: 'its own address');
      if (words != null) expect(find.text(words), findsOneWidget);
      expect(find.textContaining('at checkout'), findsNothing);
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('an aisle shows what is left, and follows the menu', (tester) async {
    final api = _Api(
      menu(
        [
          dish('a', 'Rice', {'stock_left': 4}),
          for (final n in ['Beans', 'Garri', 'Yam']) dish(n, n),
        ],
        shop: {'vertical': 'grocery'},
      ),
    );
    await pumpPage(tester, jollof, appWith(api), size: tall);
    expect(find.text('Only 4 left'), findsWidgets);
    await tester.tap(find.text('View more (4)'));
    await settle(tester);
    expect(find.byType(AisleScreen), findsOneWidget);
    expect(find.text('Only 4 left'), findsOneWidget);
    api.now = menu(
      [
        dish('a', 'Rice', {'is_available': false}),
      ],
      shop: {'vertical': 'grocery'},
    );
    await comeBack(tester);
    expect(find.text('Out of stock'), findsOneWidget);
    expect(find.text('Beans'), findsNothing);
  });

  testWidgets('the name of a shop is whole under its picture, and in the bar between the way back and the heart', (
    tester,
  ) async {
    final semantics = tester.ensureSemantics();
    const name = 'Mama Nkechi’s Original Firewood Kitchen';
    for (final (vertical, letters) in [('food', 1.0), ('grocery', 1.0), ('food', 1.6), ('grocery', 1.6)]) {
      final api = _Api(
        menu([for (var i = 0; i < 12; i++) dish('$i', 'Dish $i')], shop: {'vertical': vertical, 'name': name}),
      );
      await pumpPage(tester, _toTheShop, appWith(api), size: const Size(360, 740), letters: letters);
      await tester.tap(find.text('To the shop'));
      await settle(tester);
      final inBar = find.descendant(of: find.byType(AppBar), matching: find.text(name));
      expect(find.text(name), findsOneWidget);
      expect(inBar, findsNothing);
      expect(
        tester
            .renderObject<RenderParagraph>(find.descendant(of: find.text(name), matching: find.byType(RichText)))
            .didExceedMaxLines,
        isFalse,
      );
      expect(
        tester.getSemantics(find.text(name)),
        isSemantics(label: name, isHeader: true, namesRoute: true),
        reason: 'read out when the page opens',
      );

      await tester.drag(down, const Offset(0, -150)); // the picture is gone, the name still stands below the bar
      await settle(tester);
      expect(find.text(name), findsOneWidget);
      expect(inBar, findsNothing);

      await tester.drag(down, const Offset(0, -150));
      await settle(tester);
      expect(inBar, findsOneWidget);
      for (final button in [find.byType(BackButton), find.byType(FavouriteHeart)]) {
        expect(tester.getRect(inBar).overlaps(tester.getRect(button)), isFalse, reason: '$vertical, letters $letters');
      }
      await tester.pageBack();
      await settle(tester);
      expect(find.text('To the shop'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }
    semantics.dispose();
  });

  group('large letters on a small phone', () {
    final long = [
      dish('a', 'Smoky Party Jollof Rice with Turkey and Fried Plantain', {
        'stock_left': 3,
        'serves': 4,
        'unit_label': 'family pack of 4',
        'option_group_ids': ['protein'],
      }),
      for (final n in ['Beans', 'Garri', 'Yam', 'Honey beans from the market'])
        dish(n, n, {'is_available': n != 'Yam'}),
    ];
    for (final vertical in ['food', 'grocery', 'pharmacy']) {
      testWidgets('the page of a shop ($vertical), an aisle and the window of a product', (tester) async {
        final semantics = tester.ensureSemantics();
        final api = _Api(
          menu(
            long,
            shop: {'vertical': vertical, 'name': 'Mama Nkechi’s Original Firewood Kitchen'},
            groups: proteins(turkey: false),
          ),
        );
        await pumpPage(tester, jollof, appWith(api), size: const Size(360, 740), letters: 1.6);
        await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
        await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
        await readToTheEnd(tester);
        if (vertical != 'food') {
          await findAndPress(tester, find.textContaining('View more'), step: -200);
          for (final stock in ['Only 3 left', 'Out of stock']) {
            final product = tester.getRect(find.ancestor(of: find.text(stock), matching: find.byType(ProductCard)));
            expect(product.expandToInclude(tester.getRect(find.text(stock))), product, reason: '$stock is not cut off');
          }
          await readToTheEnd(tester);
        }
        await findAndPress(tester, find.textContaining('Smoky Party').first, step: -200);
        expect(find.byType(ItemSheet), findsOneWidget);
        expect(tester.takeException(), isNull);
        expect(namesCutOff(tester), isEmpty);
        await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
        await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
        semantics.dispose();
      });
    }
  });
}
