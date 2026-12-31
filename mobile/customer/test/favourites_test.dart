import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/favourites.dart';
import 'package:gud_meal_customer/features/profile/favourites_screen.dart';
import 'package:gud_meal_customer/phone_store.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:gud_meal_customer/ui/components.dart';

import 'pages.dart';

/// Hearts: they live with the account (a guest's too), so they are there after a restart and on another phone.

RestaurantCard shop(String id, String name) =>
    RestaurantCard(id: id, name: name, rating: 4.5, ratingCount: 10, isOpen: true, deliveryFeeKobo: 80000);

const guest = GmUser(uid: 'guest-7', isAnonymous: true);

/// The server, with the hearts of everybody: the newest first, as it keeps them.
class _Server extends TestApi {
  _Server(this.auth);
  final FakeAuthRepository auth;
  final hearts = <String, List<String>>{};
  final sent = <String>[];

  /// Shops the server does not have (any more).
  final unknown = <String>{};
  final far = <String>{};

  @override
  Future<ProfileChoices> profileChoices() {
    final who = auth.currentUser!.uid;
    return answer(() => ProfileChoices(favourites: [...?hearts[who]]));
  }

  @override
  Future<ProfileChoices> setFavourite(String restaurantId, bool favourite) {
    final who = auth.currentUser!.uid;
    sent.add('$who ${favourite ? '+' : '-'}$restaurantId');
    return answer(() {
      if (unknown.contains(restaurantId)) throw ApiException(404, 'not_found', "We don't know this shop");
      final before = [...?hearts[who]]..remove(restaurantId);
      return ProfileChoices(favourites: hearts[who] = [if (favourite) restaurantId, ...before]);
    });
  }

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
  }) => answer(
    () => [
      for (final id in ids ?? const <String>[])
        if (!unknown.contains(id) && !(near != null && far.contains(id))) shop(id, 'Shop $id'),
    ],
  );
}

Future<void> pumpCard(WidgetTester tester, ProviderContainer app) async {
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: app,
      child: MaterialApp(
        home: Scaffold(
          body: MerchantCard(merchant: shop('r-suya', 'Suya Lane'), onTap: () {}),
        ),
      ),
    ),
  );
  await settle(tester);
}

final add = find.byTooltip('Add Suya Lane to favourites');
final takeAway = find.byTooltip('Remove Suya Lane from favourites');

void main() {
  group('a heart', () {
    testWidgets('shows at once, is sent once, and is there after a restart', (tester) async {
      final server = _Server(FakeAuthRepository(const GmUser(uid: 'ada')));
      await pumpCard(tester, appWith(server, auth: server.auth));
      await tester.tap(add);
      await tester.tap(add); // twice, before anything is drawn
      await tester.pump();
      expect(takeAway, findsOneWidget, reason: 'nobody waits for the server');
      await settle(tester);
      expect(server.sent, ['ada +r-suya']);
      expect(takeAway, findsOneWidget);

      await tester.pumpWidget(const SizedBox());
      await pumpCard(tester, appWith(server, auth: server.auth)); // the app starts again
      expect(takeAway, findsOneWidget);
      await tester.tap(takeAway);
      await settle(tester);
      expect(server.sent, ['ada +r-suya', 'ada -r-suya']);
      expect(server.hearts['ada'], isEmpty);
      expect(add, findsOneWidget);
    });

    testWidgets("when it can't be saved it is as it was, with the server's words; the others stay", (tester) async {
      final server = _Server(FakeAuthRepository(const GmUser(uid: 'ada')))
        ..hearts['ada'] = ['r-jollof']
        ..unknown.add('r-suya');
      final app = appWith(server, auth: server.auth);
      await pumpCard(tester, app);
      await tester.tap(add);
      await tester.pump();
      expect(app.read(favouritesProvider), ['r-suya', 'r-jollof']);
      await settle(tester);
      expect(find.text("We don't know this shop"), findsOneWidget);
      expect(add, findsOneWidget);
      expect(app.read(favouritesProvider), ['r-jollof']);
    });

    testWidgets('is not there while nobody knows which shops have one', (tester) async {
      final server = _Server(FakeAuthRepository(const GmUser(uid: 'ada')))
        ..hearts['ada'] = ['r-suya']
        ..fails = offline;
      final app = appWith(server, auth: server.auth);
      await pumpCard(tester, app);
      expect(find.byType(IconButton), findsNothing);

      // The server answers again: a list of shops that could be read asks for them, too.
      server.fails = null;
      app.listen(merchantsProvider(shopsNear(app.read(placeProvider), 'food')), (_, _) {});
      await settle(tester);
      expect(takeAway, findsOneWidget);
    });

    testWidgets('many hearts, one after another: no answer brings an older state back', (tester) async {
      final server = _Server(FakeAuthRepository(const GmUser(uid: 'ada')));
      final app = appWith(server, auth: server.auth);
      app.listen(favouritesProvider, (_, _) {});
      await tester.pumpAndSettle(const Duration(milliseconds: 60));
      final hearts = app.read(heartsProvider.notifier);
      final all = Future.wait([hearts.set('a', true), hearts.set('b', true), hearts.set('c', true)]);
      for (var i = 0; i < 4; i++) {
        await tester.pump(const Duration(milliseconds: 50));
        expect(app.read(favouritesProvider), unorderedEquals(['a', 'b', 'c']));
      }
      await settle(tester);
      await all;
      expect(app.read(favouritesProvider), ['c', 'b', 'a']);
      expect(app.read(heartsProvider), isEmpty);
    });
  });

  group('a guest', () {
    /// [server] has the guest's hearts; the phone remembers them.
    Future<(_Server, PhoneStore)> withHearts(WidgetTester tester, List<String> shops) async {
      final server = _Server(FakeAuthRepository(guest));
      final phone = PhoneStore();
      final app = appWith(server, auth: server.auth, phone: phone);
      app.listen(favouritesProvider, (_, _) {});
      await tester.pumpAndSettle(const Duration(milliseconds: 60));
      for (final shop in shops) {
        final done = app.read(heartsProvider.notifier).set(shop, true);
        await tester.pump(const Duration(milliseconds: 60));
        await done;
      }
      expect(phone.read('guest_favourites'), {'uid': 'guest-7', 'ids': shops.reversed.toList()});
      server.sent.clear();
      return (server, phone);
    }

    testWidgets('takes the hearts along to an account they already had, in the same order', (tester) async {
      final (server, phone) = await withHearts(tester, ['a', 'b', 'c']);
      server.hearts['u-ada@example.com'] = ['old', 'a'];
      server.auth.existingAccounts.add('ada@example.com');
      await server.auth.linkWithGoogle(testEmail: 'ada@example.com');
      await tester.pump();
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 60));
      }
      expect(server.hearts['u-ada@example.com'], ['c', 'b', 'a', 'old']);
      expect(phone.read('guest_favourites'), isNull);
      expect(server.hearts['guest-7'], ['c', 'b', 'a'], reason: 'the guest keeps theirs');
    });

    testWidgets(
      'without a connection just then they come along at the next start, and one that is gone stops nothing',
      (tester) async {
        final (server, phone) = await withHearts(tester, ['a', 'gone', 'c']);
        server
          ..fails = offline
          ..unknown.add('gone');
        server.auth.existingAccounts.add('ada@example.com');
        await server.auth.linkWithGoogle(testEmail: 'ada@example.com');
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 200));
        expect(server.hearts['u-ada@example.com'], isNull);
        expect(phone.read('guest_favourites'), {
          'uid': 'guest-7',
          'to': 'u-ada@example.com',
          'ids': ['c', 'gone', 'a'],
        });

        server.fails = null;
        final app = appWith(server, auth: server.auth, phone: phone); // the app starts again
        app.listen(favouritesProvider, (_, _) {});
        for (var i = 0; i < 6; i++) {
          await tester.pump(const Duration(milliseconds: 60));
        }
        expect(server.hearts['u-ada@example.com'], ['c', 'a']);
        expect(phone.read('guest_favourites'), isNull);
      },
    );

    testWidgets('who saves their account stays who they are: nothing has to be sent', (tester) async {
      final (server, phone) = await withHearts(tester, ['a']);
      await server.auth.linkWithGoogle(testEmail: 'ada@example.com');
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));
      expect(server.auth.currentUser?.uid, 'guest-7');
      expect(server.sent, isEmpty);
      expect(phone.read('guest_favourites'), isNull);
    });

    testWidgets("somebody else's hearts never show", (tester) async {
      final server = _Server(FakeAuthRepository(guest))..hearts['guest-7'] = ['r-suya'];
      final app = appWith(server, auth: server.auth);
      app.listen(favouritesProvider, (_, _) {});
      await tester.pumpAndSettle(const Duration(milliseconds: 60));
      expect(app.read(favouritesProvider), ['r-suya']);
      server.auth.existingAccounts.add('ada@example.com');
      await server.auth.linkWithGoogle(testEmail: 'ada@example.com');
      await tester.pump();
      expect(app.read(favouritesProvider), isNull, reason: 'not known yet');
      await tester.pump(const Duration(milliseconds: 60));
      expect(app.read(favouritesProvider), isEmpty);
    });
  });

  group('the page "Favourites"', () {
    testWidgets('near first, then what is too far; one taken away by mistake can be put back', (tester) async {
      final server = _Server(FakeAuthRepository(const GmUser(uid: 'ada')))
        ..hearts['ada'] = ['enugu', 'near', 'gone']
        ..far.add('enugu')
        ..unknown.add('gone');
      final router = await pumpPage(tester, const FavouritesScreen(), appWith(server, auth: server.auth));
      expect(tester.widgetList<MerchantCard>(find.byType(MerchantCard)).map((c) => c.merchant.id), ['near', 'enugu']);
      expect(find.text('Too far from Lekki Phase 1'), findsOneWidget);

      await tester.tap(find.byTooltip('Remove Shop near from favourites'));
      await settle(tester);
      expect(server.hearts['ada'], ['enugu', 'gone']);
      await tester.tap(find.byTooltip('Add Shop near to favourites'));
      await settle(tester);
      expect(server.hearts['ada'], ['near', 'enugu', 'gone']);

      await tester.tap(find.text('Shop near'));
      await settle(tester);
      expect(find.text('PAGE /restaurants/near'), findsOneWidget);
      router.pop();
      await settle(tester);
    });

    testWidgets('none yet, none that is here now, and no connection', (tester) async {
      final server = _Server(FakeAuthRepository(const GmUser(uid: 'ada')));
      await pumpPage(tester, const FavouritesScreen(), appWith(server, auth: server.auth));
      expect(find.text('No favourites yet'), findsOneWidget);
      await tester.tap(find.text('Find a shop'));
      await settle(tester);
      expect(find.text('PAGE /discover'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());

      server
        ..hearts['ada'] = ['gone']
        ..unknown.add('gone');
      await pumpPage(tester, const FavouritesScreen(), appWith(server, auth: server.auth));
      expect(find.text('None of your favourites is here right now'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());

      server
        ..hearts['ada'] = ['near']
        ..fails = offline;
      await pumpPage(tester, const FavouritesScreen(), appWith(server, auth: server.auth));
      expect(find.text(offline.message), findsOneWidget);
      server.fails = null;
      await tester.tap(find.text('Try again'));
      await settle(tester);
      expect(find.text('Shop near'), findsOneWidget);
      server.fails = offline;
      await comeBack(tester);
      expect(find.text('Shop near'), findsOneWidget, reason: 'what was there stays');
    });

    testWidgets('large letters on a small phone', (tester) async {
      final semantics = tester.ensureSemantics();
      final server = _Server(FakeAuthRepository(const GmUser(uid: 'ada')))
        ..hearts['ada'] = ['a', 'b', 'c']
        ..far.add('c');
      await pumpPage(
        tester,
        const FavouritesScreen(),
        appWith(server, auth: server.auth),
        size: const Size(360, 740),
        letters: 1.6,
      );
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
      await readToTheEnd(tester);
      semantics.dispose();
    });
  });
}
