import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/favourites.dart' show FavouriteHeart;
import 'package:gud_meal_customer/features/discover/discover_screen.dart';
import 'package:gud_meal_customer/features/home/home_screen.dart';
import 'package:gud_meal_customer/features/location/nearby_map_screen.dart';
import 'package:gud_meal_customer/features/vertical/vertical_screen.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:gud_meal_customer/shops.dart';
import 'package:gud_meal_customer/ui/bubbles.dart';
import 'package:gud_meal_customer/ui/components.dart';

import 'pages.dart';

/// Choosing a shop and a dish: what narrows the lists down, what they say about a shop that takes no orders, and that
/// nothing old stays. The favourites are in favourites_test.dart, a menu in menu_test.dart.

/// As the server sends it (`GET /v1/restaurants`), without the fields that older answers don't have.
RestaurantCard shop(String id, String name, [Map<String, dynamic> more = const {}]) => RestaurantCard.fromJson({
  'id': id,
  'name': name,
  'vertical': 'food',
  'is_open': true,
  'rating': 4.5,
  'rating_count': 100,
  'eta_minutes': 34,
  'delivery_fee_kobo': 80000,
  ...more,
});

typedef Asked = ({
  String vertical,
  GeoPoint? near,
  String? city,
  String sort,
  String? query,
  String? category,
  String? cuisine,
  bool openNow,
  bool pickup,
  double? minRating,
  int? maxMinutes,
  double? maxKm,
  List<int> priceLevels,
  List<String>? ids,
});

class ShopsApi extends TestApi {
  List<RestaurantCard> shops = [shop('r-jollof', 'Jollof Junction'), shop('r-suya', 'Suya Lane')];
  final asked = <Asked>[];

  @override
  Future<bool> pharmaciesOpen() async => true;

  @override
  Future<List<BrowseCategory>> categories(String vertical, {String? city}) =>
      answer(() => const [BrowseCategory(id: 'local', name: 'Local food', emoji: '🍲', merchants: 2)]);

  @override
  Future<List<RestaurantCard>> restaurants({
    GeoPoint? near,
    String? query,
    String? cuisine,
    String vertical = 'food',
    String? category,
    String? city,
    bool pickup = false,
    String sort = 'recommended',
    int limit = 50,
    double? minRating,
    List<int> priceLevels = const [],
    double? maxKm,
    int? maxMinutes,
    bool openNow = false,
    List<String>? ids,
  }) {
    final question = (
      vertical: vertical, near: near, city: city, sort: sort, query: query, category: category, cuisine: cuisine, //
      openNow: openNow, pickup: pickup, minRating: minRating, maxMinutes: maxMinutes, maxKm: maxKm, //
      priceLevels: priceLevels, ids: ids,
    );
    asked.add(question);
    return answer(() => found(question));
  }

  /// What the server finds.
  List<RestaurantCard> Function(Asked asked)? finds;
  List<RestaurantCard> found(Asked asked) => finds?.call(asked) ?? shops;

  List<Map<String, dynamic>> items = const [];
  final searched = <({String words, String? vertical, GeoPoint? near, String? city})>[];

  @override
  Future<({List<Map<String, dynamic>> items, List<RestaurantCard> merchants})> search(
    String query, {
    String? vertical,
    GeoPoint? near,
    String? city,
  }) {
    searched.add((words: query, vertical: vertical, near: near, city: city));
    return answer(() => (items: items, merchants: shops));
  }

  DiscoverFeed feed = const DiscoverFeed();
  DiscoverSection? forYouDishes = const DiscoverSection(id: 'for_you', title: 'For you');

  @override
  Future<DiscoverFeed> discover({String? city, GeoPoint? near, int limit = 6}) => answer(() => feed);

  @override
  Future<DiscoverSection> forYou({String? city, GeoPoint? near, int limit = 6}) =>
      answer(() => forYouDishes ?? (throw ApiException(500, 'internal', 'Something went wrong')));

  List<MapPlace> places = const [];

  @override
  Future<List<MapPlace>> nearbyOnMap({
    required GeoPoint near,
    String vertical = 'food',
    bool openNow = false,
    int limit = 30,
  }) => answer(() => places);
}

/// A pill of the row that scrolls sideways.
Future<void> tapPill(WidgetTester tester, String label) async {
  final pill = find.widgetWithText(FilterPill, label);
  await tester.ensureVisible(pill);
  await settle(tester);
  await tester.tap(pill);
  await settle(tester);
}

void main() {
  group('the page of a service', () {
    testWidgets('chips and the order ask the server, near the chosen place', (tester) async {
      final api = ShopsApi();
      await pumpPage(tester, const VerticalScreen(vertical: 'food'), appWith(api));
      expect(api.asked.last.near, lekki);
      expect(api.asked.last.city, 'lagos');
      expect(find.text('2 found near Lekki Phase 1'), findsOneWidget);

      for (final chip in ['Open now', 'Pickup', 'Rating 4+', 'Up to 30 min', 'Up to 5 km', '₦', '₦₦', '₦₦₦']) {
        await tapPill(tester, chip);
      }
      final last = api.asked.last;
      expect((last.openNow, last.pickup, last.minRating, last.maxMinutes, last.maxKm), (true, true, 4, 30, 5));
      expect(last.priceLevels, unorderedEquals([1, 2, 3, 4]));

      await tapPill(tester, 'Sort by');
      for (final order in ['Recommended', 'Soonest', 'Nearest', 'Best rated', 'Lowest delivery fee']) {
        expect(find.text(order), findsOneWidget);
      }
      await tester.tap(find.text('Soonest'));
      await settle(tester);
      expect(api.asked.last.sort, 'eta');
      expect(find.widgetWithText(FilterPill, 'Soonest'), findsOneWidget);

      await tapPill(tester, 'Rating 4+'); // off again
      expect(api.asked.last.minRating, isNull);
      expect(api.asked.last.maxMinutes, 30);
    });

    testWidgets('what was chosen is still there when the page is opened again, and the shops are read again', (
      tester,
    ) async {
      final api = ShopsApi();
      final app = appWith(api);
      final router = await pumpPage(tester, const VerticalScreen(vertical: 'food'), app);
      await tapPill(tester, 'Rating 4+');
      router.push('/map');
      await settle(tester);
      router.go('/map'); // the page is gone
      await settle(tester);
      final before = api.asked.length;

      api.shops = [shop('r-new', 'New Kitchen')];
      router.go('/');
      await tester.pump();
      await tester.pump();
      expect(
        find.text('Jollof Junction', skipOffstage: false),
        findsWidgets,
        reason: 'the shops from before show at once',
      );
      await settle(tester);
      expect([for (final again in api.asked.skip(before)) again.minRating], contains(4));
      expect(find.text('New Kitchen'), findsOneWidget);
      expect(find.text('Jollof Junction'), findsNothing);
      expect(app.read(shopFiltersProvider('food')).has(ShopChip.rated), isTrue);
      expect(app.read(shopFiltersProvider('pharmacy')).narrow, isFalse, reason: 'each service has its own');
    });

    testWidgets('nothing fits the filters: it says so and takes them away', (tester) async {
      final api = ShopsApi()
        ..finds = (asked) => asked.minRating == null ? [shop('r-jollof', 'Jollof Junction')] : const [];
      await pumpPage(tester, const VerticalScreen(vertical: 'food'), appWith(api));
      await tapPill(tester, 'Rating 4+');
      await tester.scrollUntilVisible(find.text('Clear filters'), 200, scrollable: down);
      expect(find.text('No shop fits these filters'), findsOneWidget);
      await findAndPress(tester, find.text('Clear filters'));
      expect(find.text('No shop fits these filters'), findsNothing);
      expect(find.widgetWithText(MerchantCard, 'Jollof Junction'), findsOneWidget);
    });

    testWidgets('a paused shop is not closed, and a closed one says when it opens', (tester) async {
      final soon = DateTime.now().toUtc().add(const Duration(minutes: 40));
      final api = ShopsApi()
        ..shops = [
          shop('r-paused', 'Paused Kitchen', {'is_accepting_orders': false, 'paused_until': soon.toIso8601String()}),
          shop('r-busy', 'Busy Kitchen', {'is_accepting_orders': false}),
          shop('r-closed', 'Closed Kitchen', {'is_open': false, 'next_opening_at': soon.toIso8601String()}),
          shop('r-old', 'Old Kitchen', {'is_open': false}), // an older answer: no times
        ];
      await pumpPage(tester, const VerticalScreen(vertical: 'food'), appWith(api), size: const Size(400, 3000));
      final time = formatLocalSoon(soon);
      Finder on(String name, String words) =>
          find.descendant(of: find.widgetWithText(MerchantCard, name), matching: find.text(words));
      expect(on('Paused Kitchen', 'Not taking orders right now, back at $time'), findsOneWidget);
      expect(on('Busy Kitchen', 'Not taking orders right now'), findsOneWidget);
      expect(on('Closed Kitchen', 'Closed · opens $time'), findsOneWidget);
      expect(on('Old Kitchen', 'Closed now'), findsOneWidget);
    });

    testWidgets('no connection: the words and "Try again", and later what was there stays', (tester) async {
      final api = ShopsApi()..fails = offline;
      await pumpPage(tester, const VerticalScreen(vertical: 'food'), appWith(api));
      await tester.scrollUntilVisible(find.text('Try again'), 200, scrollable: down);
      expect(find.text(offline.message), findsOneWidget);
      api.fails = null;
      await findAndPress(tester, find.text('Try again'));
      expect(find.widgetWithText(MerchantCard, 'Suya Lane'), findsOneWidget);

      api.fails = offline;
      final before = api.asked.length;
      await comeBack(tester);
      expect(api.asked.length, greaterThan(before), reason: 'read again when the app comes back');
      expect(find.widgetWithText(MerchantCard, 'Suya Lane'), findsOneWidget);
      expect(find.text(offline.message), findsNothing);
    });

    testWidgets('the search asks for the place and the city, and says what is sold out', (tester) async {
      final api = ShopsApi()
        ..items = [
          {
            'item': {'id': 'jj-1', 'name': 'Party Jollof', 'price_kobo': 550000, 'is_available': true},
            'restaurant_id': 'r-jollof',
            'restaurant_name': 'Jollof Junction',
            'vertical': 'food',
          },
          {
            'item': {'id': 'jj-2', 'name': 'Jollof Pack', 'price_kobo': 900000, 'is_available': false},
            'restaurant_id': 'r-jollof',
            'restaurant_name': 'Jollof Junction',
            'vertical': 'food',
          },
          {
            'item': {'name': 'Jollof Spice', 'price_kobo': 90000},
            'restaurant_id': 'r-jollof',
            'restaurant_name': 'Jollof Junction',
          }, // an older answer
        ];
      final router = await pumpPage(
        tester,
        const VerticalScreen(vertical: 'food'),
        appWith(api),
        size: const Size(400, 2000),
      );
      await tester.enterText(find.byType(TextField), 'jollof');
      await tester.pump(const Duration(milliseconds: 400));
      await settle(tester);
      expect(api.searched.single, (words: 'jollof', vertical: 'food', near: lekki, city: 'lagos'));
      expect(api.asked.last.query, 'jollof');
      expect(find.text('₦9,000\nSold out'), findsOneWidget);
      expect(find.text('Jollof Spice'), findsOneWidget);

      await tester.tap(find.text('Jollof Pack'));
      await settle(tester);
      expect(
        find.text('PAGE /restaurants/r-jollof'),
        findsOneWidget,
        reason: 'what is sold out does not open by itself',
      );
      router.pop();
      await settle(tester);
      await tester.tap(find.text('Party Jollof'));
      await settle(tester);
      expect(find.text('PAGE /restaurants/r-jollof?item=jj-1'), findsOneWidget);
    });

    testWidgets('no shop near: each service has its own word for one', (tester) async {
      final api = ShopsApi()..shops = const [];
      for (final (service, words) in [
        ('food', 'No restaurants near you yet'),
        ('pharmacy', 'No pharmacies near you yet'),
        ('grocery', 'No stores near you yet'),
      ]) {
        await pumpPage(
          tester,
          VerticalScreen(key: ValueKey(service), vertical: service),
          appWith(api),
          size: const Size(400, 1600),
        );
        expect(find.text(words), findsOneWidget);
        expect(find.textContaining('We are adding partners in Lagos'), findsOneWidget);
        if (service != 'food') expect(find.textContaining('estaurant'), findsNothing);
        await tester.pumpWidget(const SizedBox());
      }
    });
  });

  testWidgets('Home: the shops stay while they are read again, and another area starts afresh', (tester) async {
    final api = ShopsApi();
    final app = appWith(api);
    await pumpPage(tester, const HomeScreen(), app);
    expect(find.text('Jollof Junction'), findsWidgets);

    api.shops = [shop('r-new', 'New Kitchen')];
    final before = api.asked.length;
    goAwayAndBack(tester);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));
    expect(api.asked.length, greaterThan(before));
    expect(find.text('Jollof Junction'), findsWidgets);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    await settle(tester);
    expect(find.text('New Kitchen'), findsWidgets);
    api.fails = offline;
    await comeBack(tester);
    expect(find.text('New Kitchen'), findsWidgets, reason: 'without a connection, too');

    app.read(areaProvider.notifier).select(enuguAreas.first);
    await settle(tester);
    expect(find.text('New Kitchen'), findsNothing, reason: 'these are in Lagos');
    expect(find.text(offline.message), findsOneWidget);
    api.fails = null;
    await tester.tap(find.text('Try again'));
    await settle(tester);
    expect(find.text('New Kitchen'), findsWidgets);
    expect((api.asked.last.near, api.asked.last.city), (enuguAreas.first.location, 'enugu'));
  });

  testWidgets('the tiles on Home say why a shop takes no orders', (tester) async {
    final opens = DateTime.now().toUtc().add(const Duration(minutes: 40)).toIso8601String();
    final api = ShopsApi()
      ..shops = [
        shop('r-suya', 'Suya Lane', {'is_open': false, 'next_opening_at': opens}),
        shop('r-moi', 'Moi Moi House', {'is_accepting_orders': false}),
      ];
    await pumpPage(tester, const HomeScreen(), appWith(api), size: const Size(400, 1400));
    for (final (name, why) in [('Suya Lane', 'Closed · opens'), ('Moi Moi House', 'Not taking orders right now')]) {
      final tile = find.ancestor(of: find.text(name), matching: find.byType(BrandTile)).first;
      expect(find.descendant(of: tile, matching: find.textContaining(why)), findsOneWidget);
      expect(find.descendant(of: tile, matching: find.textContaining('₦800')), findsNothing);
      final picture = tester.widget<Opacity>(find.descendant(of: tile, matching: find.byType(Opacity)).first);
      expect(picture.opacity, .55);
    }
    await tester.pumpWidget(const SizedBox());

    // As soon as one of them does, only those that do are shown.
    api.shops = [...api.shops, shop('r-jollof', 'Jollof Junction')];
    await pumpPage(tester, const HomeScreen(), appWith(api), size: const Size(400, 1400));
    expect(find.text('Suya Lane'), findsNothing);
    final tile = find.ancestor(of: find.text('Jollof Junction'), matching: find.byType(BrandTile)).first;
    expect(find.descendant(of: tile, matching: find.text('₦800 delivery')), findsOneWidget);
    expect(find.descendant(of: tile, matching: find.textContaining('orders')), findsNothing);
  });

  test('without words or filters, a list is kept; what was typed is not', () async {
    TestWidgetsFlutterBinding.ensureInitialized();
    final api = ShopsApi();
    final app = appWith(api);
    const here = (near: lekki, city: 'lagos');
    for (final words in [null, 'jollof']) {
      final list = merchantsProvider(shopsNear(here, 'food', words: words));
      final watching = app.listen(list, (_, _) {});
      await app.read(list.future);
      watching.close();
      await app.pump();
      expect(app.read(list.exists), words == null, reason: '$words');
    }
  });

  testWidgets('without its photo, a shop has the drawing', (tester) async {
    final merchant = shop('r-1', 'Jollof Junction', {'cover_url': 'https://example.com/cover.jpg'});
    await pumpPage(
      tester,
      Scaffold(
        body: MerchantCard(merchant: merchant, onTap: () {}),
      ),
      appWith(ShopsApi()),
    );
    expect(find.text('JJ'), findsOneWidget); // no picture can be loaded in a test
  });

  group('Discover', () {
    DiscoverDish dish(String id, String name) => DiscoverDish(
      itemId: id,
      restaurantId: 'r-jollof',
      restaurantName: 'Jollof Junction',
      name: name,
      priceKobo: 550000,
    );

    testWidgets('"For you" comes first, and is not there when there is nothing to go by or it cannot be read', (
      tester,
    ) async {
      final api = ShopsApi()
        ..feed = DiscoverFeed(
          sections: [
            DiscoverSection(id: 'most_loved', title: 'Most loved dishes', dishes: [dish('a', 'Suya')]),
          ],
        )
        ..forYouDishes = DiscoverSection(
          id: 'for_you',
          title: 'For you',
          subtitle: 'From what you order and like',
          dishes: [dish('b', 'Party Jollof')],
        );
      await pumpPage(tester, const DiscoverScreen(), appWith(api));
      expect(tester.widgetList<FilterPill>(find.byType(FilterPill)).map((p) => p.label), ['For you', 'Most loved']);
      expect(find.text('From what you order and like'), findsOneWidget);
      expect(find.text('JOLLOF'), findsOneWidget); // under "PARTY"

      api.forYouDishes = const DiscoverSection(id: 'for_you', title: 'For you');
      await comeBack(tester);
      expect(find.widgetWithText(FilterPill, 'For you'), findsNothing);
      expect(find.text('Most loved dishes'), findsOneWidget);

      api.forYouDishes = null;
      await comeBack(tester);
      expect(find.text('Most loved dishes'), findsOneWidget, reason: 'the other dishes do not wait for it');
    });

    testWidgets('nobody signed in yet: no question about them', (tester) async {
      final api = ShopsApi()..forYouDishes = null;
      final app = appWith(api, auth: FakeAuthRepository());
      final feed = discoverFeedProvider((place: app.read(placeProvider), uid: null));
      app.listen(feed, (_, _) {});
      await tester.pump(const Duration(milliseconds: 60));
      expect(app.read(feed).value, isNotNull);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('shops that take orders now come first, the others say why not', (tester) async {
      final api = ShopsApi()
        ..shops = [
          shop('r-1', 'Big but paused', {'rating': 4.9, 'rating_count': 2000, 'is_accepting_orders': false}),
          shop('r-2', 'Small and open', {'rating': 4.1, 'rating_count': 3}),
        ];
      await pumpPage(tester, const DiscoverScreen(), appWith(api), size: const Size(400, 1600));
      expect(
        tester.getTopLeft(find.text('Small and open')).dy,
        lessThan(tester.getTopLeft(find.text('Big but paused')).dy),
      );
      expect(find.text('Not taking orders right now'), findsOneWidget);
      expect(find.textContaining('Closed'), findsNothing);
    });

    testWidgets('a search of everything names shops, dishes and products', (tester) async {
      final api = ShopsApi()
        ..items = [
          {
            'item': {'id': 'x', 'name': 'Rice 5 kg', 'price_kobo': 1250000, 'unit_label': 'bag'},
            'restaurant_id': 'g-1',
            'restaurant_name': 'FreshBasket',
            'vertical': 'grocery',
          },
        ];
      await pumpPage(tester, const DiscoverScreen(), appWith(api), size: const Size(400, 1600));
      await tester.enterText(find.byType(TextField), 'rice');
      await tester.pump(const Duration(milliseconds: 400));
      await settle(tester);
      expect(api.searched.single, (words: 'rice', vertical: null, near: lekki, city: 'lagos'));
      expect(find.text('Shops'), findsOneWidget);
      expect(find.text('Dishes and products'), findsOneWidget);
      expect(find.text('Rice 5 kg · bag'), findsOneWidget);

      api
        ..items = const []
        ..shops = const [];
      await tester.enterText(find.byType(TextField), 'xyz');
      await tester.pump(const Duration(milliseconds: 400));
      await settle(tester);
      expect(find.text('Nothing found for “xyz”'), findsOneWidget);
    });
  });

  group('large letters on a small phone', () {
    final soon = DateTime.now().toUtc().add(const Duration(days: 2));
    final long = [
      shop('r-1', 'Mama Nkechi’s Original Firewood Kitchen and Grill', {
        'is_accepting_orders': false,
        'paused_until': soon.toIso8601String(),
        'promotions': [
          {'code': 'A', 'label': '20% off at Mama Nkechi’s Original Firewood Kitchen (up to ₦2,000)'},
        ],
        'cuisines': ['Nigerian', 'Rice dishes'],
      }),
      shop('r-2', 'Suya Lane', {'is_open': false, 'next_opening_at': soon.toIso8601String()}),
    ];
    for (final (name, page) in [
      ('a service', const VerticalScreen(vertical: 'food')),
      ('Discover', const DiscoverScreen()),
      ('Home', const HomeScreen()),
      ('the map', const NearbyMapScreen()),
    ]) {
      testWidgets(name, (tester) async {
        final api = ShopsApi()
          ..shops = long
          ..places = [
            MapPlace(
              id: 'r-1',
              name: long.first.name,
              location: lekki,
              area: 'Lekki Phase 1',
              rating: 4.5,
              isOpen: true, //
              isAcceptingOrders: false,
              pausedUntil: soon,
              etaMinutes: 125,
              distanceKm: 12.4,
              deliversHere: false, //
              cuisines: const ['Nigerian', 'Rice dishes'],
            ),
            const MapPlace(
              id: 'r-2',
              name: 'Suya Lane',
              location: lekki,
              isOpen: true,
              etaMinutes: 30,
              distanceKm: 0.4,
            ),
          ]
          ..feed = DiscoverFeed(
            sections: [
              DiscoverSection(
                id: 'most_loved',
                title: 'Most loved dishes',
                dishes: [
                  DiscoverDish(
                    itemId: 'a',
                    restaurantId: 'r-1',
                    restaurantName: long.first.name,
                    name: 'Smoky Party Jollof Rice with Turkey',
                    priceKobo: 1550000,
                    isAcceptingOrders: false,
                  ),
                ],
              ),
            ],
          );
        final semantics = tester.ensureSemantics();
        await pumpPage(tester, page, appWith(api), size: const Size(360, 740), letters: 1.6);
        await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
        await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
        await readToTheEnd(tester);
        semantics.dispose();
      });
    }

    testWidgets('the services on Home are named with whole words', (tester) async {
      await pumpPage(tester, const HomeScreen(), appWith(ShopsApi()), size: const Size(360, 740), letters: 1.6);
      final names = find.descendant(of: find.byType(ServiceBubbleField), matching: find.byType(RichText));
      expect(names, findsNWidgets(6));
      for (final name in tester.renderObjectList<RenderParagraph>(names)) {
        final words = name.text.toPlainText();
        expect(name.didExceedMaxLines, isFalse, reason: words);
        for (final word in RegExp(r'\S+').allMatches(words)) {
          // A word that is broken has a box on each of its lines.
          expect(
            name.getBoxesForSelection(TextSelection(baseOffset: word.start, extentOffset: word.end)),
            hasLength(1),
            reason: words,
          );
        }
      }
    });

    testWidgets('an offer is whole and has its code, beside the heart and above why nobody can order', (tester) async {
      await pumpPage(
        tester,
        Scaffold(
          body: SingleChildScrollView(
            child: MerchantCard(merchant: long.first, onTap: () {}),
          ),
        ),
        appWith(ShopsApi()),
        size: const Size(360, 740),
        letters: 2,
      );
      final label = find.text(long.first.promotions.single.label);
      expect(tester.renderObject<RenderParagraph>(find.descendant(of: label, matching: find.byType(RichText))).didExceedMaxLines, isFalse);
      final (tag, heart, why) = (
        tester.getRect(find.byType(PromoTag)),
        tester.getRect(find.byType(FavouriteHeart)),
        tester.getRect(find.textContaining('Not taking orders')),
      );
      expect(find.descendant(of: find.byType(PromoTag), matching: find.text('Code: A')), findsOneWidget);
      expect(tag.overlaps(heart), isFalse);
      expect(tag.overlaps(why), isFalse);
      expect(why.bottom, lessThan(tester.getTopLeft(find.text(long.first.name)).dy), reason: 'on the picture');
    });

    testWidgets('no line of what shops are compared by starts with the dot', (tester) async {
      final merchant = shop('r-1', 'Jollof Junction', {
        'cuisines': ['Nigerian', 'Rice dishes'],
      });
      await pumpPage(
        tester,
        Scaffold(
          body: MerchantCard(merchant: merchant, onTap: () {}),
        ),
        appWith(ShopsApi()),
        size: const Size(360, 740),
        letters: 1.6,
      );
      final dots = find.text('·');
      expect(dots, findsNWidgets(3));
      for (var i = 0; i < 3; i++) {
        expect(tester.getTopLeft(dots.at(i)).dx, greaterThan(40));
      }
      expect(tester.getTopLeft(find.text('Nigerian, Rice dishes')).dx, 16, reason: 'it has a line of its own');
    });

    testWidgets('pills can be touched and heard', (tester) async {
      final semantics = tester.ensureSemantics();
      await pumpPage(tester, const VerticalScreen(vertical: 'food'), appWith(ShopsApi()), size: const Size(400, 2000));
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
      await tapPill(tester, 'Rating 4+');
      expect(
        tester.getSemantics(find.widgetWithText(FilterPill, 'Rating 4+')),
        matchesSemantics(
          label: 'Rating 4+',
          isButton: true,
          isSelected: true,
          hasSelectedState: true,
          hasTapAction: true,
          isFocusable: true,
          hasFocusAction: true,
        ),
      );
      expect(find.bySemanticsLabel('₦₦ average prices'), findsOneWidget);
      semantics.dispose();
    });
  });
}
