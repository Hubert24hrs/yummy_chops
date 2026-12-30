import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/auth/sign_in_screen.dart';
import 'package:gud_meal_customer/features/orders/order_screen.dart';
import 'package:gud_meal_customer/features/plus/plus_screen.dart';
import 'package:gud_meal_customer/features/profile/account_section.dart';
import 'package:gud_meal_customer/features/profile/profile_screen.dart';
import 'package:gud_meal_customer/features/profile/whatsapp_sheet.dart';
import 'package:gud_meal_customer/features/rewards/rewards_screen.dart';

import 'pages.dart';

/// Signing in, saving a guest's account, and the ways to sign in to one. How the code is typed and sent again, and every
/// word about an error, is tested in core (sign_in_parts_test.dart).

const guest = GmUser(uid: 'guest-7', isAnonymous: true);

/// As Firebase and Google's sign-in throw them: with a code.
class Refused implements Exception {
  const Refused(this.code);
  final String code;
}

class _Api extends TestApi {
  /// The service whose shop has a deal.
  String deal = 'food';

  /// What they have ordered: code and status.
  List<(String, String)> orders = const [];
  @override
  Future<List<Order>> myOrders() => answer(
    () => [
      for (final (code, status) in orders)
        Order(id: code, shortCode: code, status: status, restaurantName: 'Jollof Junction'),
    ],
  );

  /// The names that they were given, and the server's word against one.
  final names = <String?>[];
  @override
  Future<ProfileChoices> saveProfileChoices({String? ifUnavailable, Map<String, bool>? notices, String? name}) =>
      answer(() {
        names.add(name);
        return choices;
      });

  @override
  Future<Order> order(String id) => answer(
    () => Order.fromJson({
      'id': id,
      'short_code': 'ABC123',
      'status': 'completed',
      'restaurant_name': 'Jollof Junction',
      'payment': {'provider': 'paystack', 'status': 'paid'},
    }),
  );
  @override
  Future<List<OrderEvent>> orderEvents(String id) async => const [];
  @override
  Future<List<PersonalNotice>> notices(String app) async => const [];
  @override
  Future<List<CustomerRefund>> refunds(String orderId) async => const [];
  @override
  Future<List<MyTicket>> myTickets({String? role}) async => const [];
  WhatsAppStatus whatsApp = const WhatsAppStatus(enabled: true, businessNumber: '+234 800 000 0000');
  int looks = 0;
  @override
  Future<WhatsAppStatus> whatsAppStatus() {
    looks++;
    return answer(() => whatsApp);
  }

  @override
  Future<WhatsAppLinkCode> whatsAppLinkCode() => answer(
    () => WhatsAppLinkCode(
      code: '123456',
      waLink: 'https://wa.me/2348000000000?text=LINK%20123456',
      businessNumber: '+234 800 000 0000',
      expiresAt: DateTime.now().add(const Duration(minutes: 10)),
    ),
  );
  @override
  Future<RewardsOverview> rewards() => answer(
    () => const RewardsOverview(
      points: 1240,
      redeem: RewardsRedeem(stepPoints: 500, stepValueKobo: 50000, redeemablePoints: 1000, minSubtotalKobo: 200000),
      referral: RewardsReferral(code: 'ADAO7K2P', friendGetsKobo: 100000, youGetKobo: 100000),
    ),
  );
  @override
  Future<PlusOverview> plus() => answer(
    () => PlusOverview(
      plan: const PlusPlan(priceKobo: 150000),
      member: true,
      membership: PlusMembership(
        paidThrough: DateTime.utc(2099, 12, 15),
        paidThroughText: 'Tue 15 Dec 2099',
        daysLeft: 20,
      ),
    ),
  );
  @override
  Future<FoodPreferences> foodPreferences() => answer(() => const FoodPreferences(allergens: ['peanuts']));
  @override
  Future<Map<String, dynamic>> exportMyData() => answer(
    () => {
      'profile': {'display_name': 'Ada'},
      'orders': <Object>[],
    },
  );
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
      if (vertical == deal)
        const RestaurantCard(
          id: 'r-jollof',
          name: 'Jollof Junction',
          promotions: [PromoBadge(code: 'JOLLOF20', label: '20% off at Jollof Junction (up to ₦2,000)')],
        ),
    ],
  );
}

Finder field(String label) => find.widgetWithText(TextField, label);

/// The sign-in page, opened from another one.
Future<ProviderContainer> openSignIn(
  WidgetTester tester,
  FakeAuthRepository auth, {
  TestApi? api,
  String tab = 'Phone',
  Size size = const Size(400, 900),
  double letters = 1,
}) async {
  final app = appWith(api ?? _Api(), auth: auth);
  tester.view
    ..physicalSize = size
    ..devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = letters;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);
  final router = GoRouter(
    routes: [
      GoRoute(
        path: '/',
        builder: (_, _) => const Scaffold(body: Text('BEFORE')),
      ),
      GoRoute(path: '/sign-in', builder: (_, _) => const SignInScreen()),
      GoRoute(
        path: '/profile',
        builder: (_, _) => const Scaffold(body: Text('PROFILE')),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: app,
      child: MaterialApp.router(theme: buildGudMealTheme(Brightness.light), routerConfig: router),
    ),
  );
  router.push('/sign-in');
  await settle(tester);
  await tester.tap(find.text(tab));
  await settle(tester);
  return app;
}

void main() {
  group('the sign-in page', () {
    testWidgets("a guest's order on its way does not come along to another account, which is said before", (
      tester,
    ) async {
      final api = _Api();
      for (final (orders, words) in [
        (
          [('AB12CD', 'preparing'), ('OLD111', 'completed')],
          "You have an order as a guest: #AB12CD. If you sign in to another account, you won't see it or its code there. "
              'Save your account instead to keep it.',
        ),
        (
          [('AB12CD', 'pending_payment'), ('EF34GH', 'in_transit')],
          "You have orders as a guest: #AB12CD, #EF34GH. If you sign in to another account, you won't see them or their "
              'codes there. Save your account instead to keep them.',
        ),
        ([('OLD111', 'completed')], null),
      ]) {
        api.orders = orders;
        for (final tab in ['Phone', 'Email']) {
          final app = await openSignIn(
            tester,
            FakeAuthRepository(guest),
            api: api,
            tab: tab,
            size: const Size(360, 1200),
            letters: 1.6,
          );
          expect(tester.takeException(), isNull);
          if (words == null) {
            expect(find.textContaining('as a guest'), findsNothing);
          } else {
            expect(find.text(words), findsOneWidget);
            await tester.tap(find.text('Save your account'));
            await settle(tester);
            expect(find.text('PROFILE'), findsOneWidget);
          }
          await tester.pumpWidget(const SizedBox());
          app.dispose();
        }
      }
    });

    testWidgets('the code can be sent again after 30 seconds, and stays typed while the other tab shows', (
      tester,
    ) async {
      final auth = FakeAuthRepository(guest);
      await openSignIn(tester, auth);
      await tester.enterText(field('Phone number'), '0803 123 4567');
      await tester.tap(find.text('Send code'));
      await settle(tester);
      expect(find.text('We sent a code to 0803 123 4567.'), findsOneWidget);
      expect(find.textContaining('Send the code again in 0:'), findsOneWidget);
      await tester.enterText(field('6-digit code'), '1234');
      await tester.tap(find.text('Email'));
      await settle(tester);
      await tester.tap(find.text('Phone'));
      await settle(tester);
      expect(tester.widget<TextField>(field('6-digit code')).controller!.text, '1234');

      for (var second = 0; second < 30; second++) {
        await tester.pump(const Duration(seconds: 1));
      }
      await tester.tap(find.text('Send the code again'));
      await tester.pump();
      expect(auth.codesSent, ['+2348031234567', '+2348031234567']);
      auth.signInError = const Refused('invalid-verification-code');
      await tester.tap(find.text('Verify & continue'));
      await tester.pump();
      expect(find.text("That code isn't right. Check the text message and try again."), findsOneWidget);
    });

    testWidgets('a wrong password is said next to the form, and what was typed stays', (tester) async {
      final auth = FakeAuthRepository(guest)..signInError = const Refused('invalid-credential');
      await openSignIn(tester, auth, tab: 'Email');
      await tester.enterText(field('Email'), 'ada@example.com');
      await tester.enterText(field('Password'), 'a-test-password');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await settle(tester);
      final words = find.text("The email or the password isn't right. Check both and try again.");
      expect(
        tester.getTopLeft(words).dy,
        lessThan(tester.getTopLeft(find.byKey(const ValueKey('google-sign-in'))).dy - 100),
      );
      expect(tester.widget<TextField>(field('Email')).controller!.text, 'ada@example.com');
    });

    testWidgets("closing Google's list of accounts says nothing; another error says what to do", (tester) async {
      final auth = FakeAuthRepository(guest)..signInError = const Refused('canceled');
      await openSignIn(tester, auth);
      await tester.tap(find.text('Continue with Google'));
      await settle(tester);
      expect(find.textContaining("didn't work"), findsNothing);
      expect(find.textContaining('failed'), findsNothing);
      expect(find.byType(SignInScreen), findsOneWidget);

      auth.signInError = const Refused('network-request-failed');
      await tester.tap(find.text('Continue with Google'));
      await settle(tester);
      expect(find.text('No internet connection. Check it and try again.'), findsOneWidget);
      auth.signInError = null;
      await tester.tap(find.text('Continue with Google'));
      await settle(tester);
      expect(find.text('BEFORE'), findsOneWidget);
      expect(auth.currentUser?.uid, 'guest-7', reason: 'the guest has an account now, with the same orders');
    });

    testWidgets('a new account gets the e-mail that confirms its address, and works without it, too', (tester) async {
      for (final works in [true, false]) {
        final auth = _NoMail(guest, works: works);
        await openSignIn(tester, auth, tab: 'Email');
        await tester.tap(find.text('Create an account'));
        await settle(tester);
        await tester.enterText(field('Your name'), 'Ada Obi');
        await tester.enterText(field('Email'), 'ada@example.com');
        await tester.enterText(field('Password'), 'a-test-password');
        await tester.tap(find.widgetWithText(FilledButton, 'Create account'));
        await settle(tester);
        expect(auth.confirmationsSent, works ? 1 : 0);
        expect(find.textContaining('We sent an e-mail to ada@example.com.'), works ? findsOneWidget : findsNothing);
        expect(auth.currentUser?.name, 'Ada Obi');
        expect(find.byType(SignInScreen), findsNothing);
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets('the phone reads the code by itself: the page closes once, and a guest hears of the account they had', (
      tester,
    ) async {
      final auth = FakeAuthRepository(guest)..existingAccounts.add('+2348031234567');
      await openSignIn(tester, auth);
      await tester.enterText(field('Phone number'), '0803 123 4567');
      await tester.tap(find.text('Send code'));
      await tester.pump();
      await auth.confirmPhoneCode('verification-+2348031234567', '123456'); // Android, not the customer
      await settle(tester);
      expect(find.text(existingAccountNotice), findsOneWidget);
      expect(find.text('BEFORE'), findsOneWidget);
    });

    testWidgets('large letters on a small phone', (tester) async {
      final semantics = tester.ensureSemantics();
      final auth = FakeAuthRepository(guest)..signInError = const Refused('too-many-requests');
      await openSignIn(tester, auth, tab: 'Email', size: const Size(360, 640), letters: 1.6);
      await findAndPress(tester, find.text('Create an account'), step: 100);
      await tester.tap(find.text('Continue with Google'));
      await settle(tester);
      expect(find.text('Too many tries. Wait a few minutes, then try again.'), findsOneWidget);
      expect(tester.takeException(), isNull);
      expect(namesCutOff(tester), isEmpty);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      semantics.dispose();
    });
  });

  group('"Save your account"', () {
    testWidgets('on Profile: closing the list says nothing, an error has words, and it works then', (tester) async {
      final auth = FakeAuthRepository(guest)..signInError = const Refused('canceled');
      await pumpPage(
        tester,
        const Scaffold(body: SingleChildScrollView(child: SaveAccountCard())),
        appWith(_Api(), auth: auth),
      );
      await tester.tap(find.byKey(const ValueKey('link-google')));
      await settle(tester);
      expect(find.textContaining('canceled'), findsNothing);
      expect(find.textContaining("didn't work"), findsNothing);
      auth.signInError = const Refused('unknown');
      await tester.tap(find.byKey(const ValueKey('link-google')));
      await settle(tester);
      expect(find.text("Signing in with Google didn't work. Try again, or sign in another way."), findsOneWidget);
      auth.signInError = null;
      await tester.tap(find.byKey(const ValueKey('link-google')));
      await settle(tester);
      expect(find.text('Your account is saved. Your orders stay with it.'), findsOneWidget);
      expect(auth.currentUser?.uid, 'guest-7');
    });

    testWidgets("only on Profile: a guest's finished order offers no sign-in (ADR-0032)", (tester) async {
      await pumpPage(
        tester,
        const OrderScreen(id: 'o1'),
        appWith(_Api(), auth: FakeAuthRepository(guest)),
        size: const Size(400, 2600),
      );
      expect(find.textContaining('ABC123'), findsWidgets);
      expect(find.byType(SaveAccountCard), findsNothing);
      expect(find.textContaining(RegExp('sign in|google', caseSensitive: false)), findsNothing);
    });
  });

  group('their name', () {
    final change = find.byKey(const ValueKey('change-name'));

    testWidgets('can be changed: for our team, and where shops, riders and friends read it', (tester) async {
      final api = _Api();
      final auth = FakeAuthRepository(const GmUser(uid: 'ada', name: 'Ada Obi', email: 'ada@example.com'));
      await pumpPage(tester, const ProfileScreen(), appWith(api, auth: auth), size: const Size(400, 2600));
      await tester.tap(find.text('Change'));
      await settle(tester);
      expect(tester.widget<TextField>(field('Your name')).controller!.text, 'Ada Obi');
      await tester.enterText(field('Your name'), '  Ada   Nwosu ${'x' * 80}');
      expect(tester.widget<TextField>(field('Your name')).controller!.text.length, 60);
      await tester.enterText(field('Your name'), '  Ada   Nwosu ');

      api.fails = ApiException(422, 'validation_error', 'Please write your name.');
      await tester.tap(find.text('Save'));
      await settle(tester);
      expect(find.text('Please write your name.'), findsOneWidget);
      expect(auth.currentUser?.name, 'Ada Obi', reason: 'the server looks at it first');

      api.fails = null;
      await pressTwice(tester, find.byKey(const ValueKey('save-name')));
      expect(api.names, ['Ada Nwosu']);
      expect(auth.currentUser?.name, 'Ada Nwosu');
      expect(find.text('Ada Nwosu'), findsOneWidget, reason: 'the page shows it at once');
      expect(find.text('Your name is saved'), findsOneWidget);
      expect(field('Your name'), findsNothing);
    });

    testWidgets('a guest can add one, and is asked again when it did not arrive everywhere', (tester) async {
      final api = _Api();
      final auth = FakeAuthRepository(guest);
      await pumpPage(tester, const ProfileScreen(), appWith(api, auth: auth), size: const Size(400, 2600));
      await tester.tap(find.text('Add your name'));
      await settle(tester);
      await tester.tap(find.text('Save'));
      await settle(tester);
      expect(find.text('Enter your name'), findsOneWidget);
      expect(api.names, isEmpty);

      auth.signInError = const Refused('network-request-failed'); // our team has it, the sign-in not
      await tester.enterText(field('Your name'), '😀 Ngozi');
      await tester.tap(find.text('Save'));
      await settle(tester);
      expect(find.text('Shops and riders can\'t read your new name yet. Press "Save" again.'), findsOneWidget);
      expect(tester.widget<TextField>(field('Your name')).controller!.text, '😀 Ngozi');
      auth.signInError = null;
      await tester.tap(find.text('Save'));
      await settle(tester);
      expect(api.names, ['😀 Ngozi', '😀 Ngozi']);
      expect(find.text('😀 Ngozi'), findsOneWidget);
      expect(find.text('Change'), findsOneWidget);
      expect(find.text('Save your account'), findsOneWidget, reason: 'still a guest');
    });

    testWidgets('a new one is not lost by a touch beside the window', (tester) async {
      final auth = FakeAuthRepository(const GmUser(uid: 'ada', name: 'Ada Obi', email: 'ada@example.com'));
      await pumpPage(tester, const ProfileScreen(), appWith(_Api(), auth: auth));
      await tester.tap(find.text('Account'));
      await settle(tester);
      await tester.tap(change.last); // beside the name in this window
      await settle(tester);
      await tester.enterText(field('Your name'), 'Ada Nwosu');
      await tester.tapAt(const Offset(200, 20));
      await settle(tester);
      expect(find.text('Leave without saving?'), findsOneWidget);
      await tester.tap(find.text('Stay here'));
      await settle(tester);
      await tester.tap(find.text('Save'));
      await settle(tester);
      expect(find.text('How you can sign in'), findsOneWidget);
      expect(find.text('Ada Nwosu'), findsNWidgets(2), reason: 'on the page and in this window');
    });
  });

  group('Profile → Account', () {
    Future<void> openAccount(WidgetTester tester, FakeAuthRepository auth) async {
      await pumpPage(tester, const ProfileScreen(), appWith(_Api(), auth: auth), size: const Size(400, 2600));
      await tester.tap(find.text('Account'));
      await settle(tester);
    }

    testWidgets('a second way to sign in can be added, and a notice says so', (tester) async {
      final auth = FakeAuthRepository(
        const GmUser(
          uid: 'ada',
          name: 'Ada Obi',
          email: 'ada@example.com',
          ways: {SignInWay.email},
          emailConfirmed: true,
        ),
      );
      await openAccount(tester, auth);
      expect(find.text('How you can sign in'), findsOneWidget);
      auth.signInError = const Refused('canceled');
      await tester.tap(find.text('Connect Google'));
      await settle(tester);
      expect(find.textContaining("couldn't add"), findsNothing);
      auth.signInError = null;
      await tester.tap(find.text('Connect Google'));
      await settle(tester);
      expect(find.text('Added. You can sign in with it from now on.'), findsOneWidget);
      expect(find.text('Connected'), findsOneWidget);

      await tester.tap(find.text('Add your phone number'));
      await settle(tester);
      await tester.enterText(field('Phone number'), '08031234567');
      await tester.tap(find.text('Send code'));
      await tester.pump();
      await tester.enterText(field('6-digit code'), '123456');
      await tester.tap(find.text('Verify & continue'));
      await settle(tester);
      expect(find.text('0803 123 4567'), findsOneWidget);
      expect(auth.currentUser?.ways, {SignInWay.email, SignInWay.google, SignInWay.phone});
    });

    testWidgets('a number that is being added is not lost by a touch beside the window', (tester) async {
      const ada = GmUser(uid: 'ada', name: 'Ada Obi', email: 'ada@example.com', ways: {SignInWay.email});
      final auth = FakeAuthRepository(ada);
      await openAccount(tester, auth);
      Future<void> press(String words) async {
        await tester.tap(find.text(words));
        await settle(tester);
      }

      Future<void> touchBeside() async {
        await tester.tapAt(const Offset(200, 20));
        await settle(tester);
      }

      await press('Add your phone number');
      await tester.enterText(field('Phone number'), '08031234567');
      await touchBeside();
      expect(find.text('Leave without saving?'), findsOneWidget);
      await press('Stay here');
      await press('Send code');
      await touchBeside(); // the field for the code is empty, but the message with it is on its way
      expect(find.text('Leave without saving?'), findsOneWidget);
      await press('Stay here');
      await tester.enterText(field('6-digit code'), '123456');
      await press('Verify & continue');
      expect(auth.currentUser?.ways, {SignInWay.email, SignInWay.phone});
      await touchBeside();
      expect(find.text('Leave without saving?'), findsNothing, reason: 'it is added');
      expect(find.text('How you can sign in'), findsNothing);
    });

    testWidgets('an address that was not confirmed: Profile says so, and the e-mail can be sent again', (tester) async {
      final auth = FakeAuthRepository(const GmUser(uid: 'ada', email: 'ada@example.com', ways: {SignInWay.email}));
      await openAccount(tester, auth);
      expect(find.text('Confirm your address'), findsNWidgets(2), reason: 'next to "Account" and in it');
      await tester.tap(find.text('Send the e-mail again'));
      await settle(tester);
      expect(auth.confirmationsSent, 1);
      auth.linkOpened = true;
      await comeBack(tester); // from the e-mail
      expect(find.text('Confirm your address'), findsNothing);
    });
  });

  group('Rewards, Plus and WhatsApp', () {
    const linked = WhatsAppStatus(
      enabled: true,
      linked: true,
      number: '+234 801 ••• 1111',
      businessNumber: '+234 800 000 0000',
    );
    const sheet = Scaffold(body: SingleChildScrollView(child: WhatsAppSheet()));

    testWidgets('what is about the guest does not show in the account they sign in to', (tester) async {
      for (final (page, words) in [
        (const RewardsScreen(), '1240'),
        (const PlusScreen(), 'Member until Tue 15 Dec 2099'),
        (sheet, '1111'),
      ]) {
        final auth = FakeAuthRepository(guest)..existingAccounts.add('ada@example.com');
        final api = _Api()..whatsApp = linked;
        await pumpPage(tester, page, appWith(api, auth: auth), size: const Size(400, 1600));
        expect(find.textContaining(words), findsOneWidget);
        api.fails = offline;
        await comeBack(tester);
        expect(find.textContaining(words), findsOneWidget, reason: 'theirs stays without a connection');

        await auth.linkWithGoogle(testEmail: 'ada@example.com');
        await settle(tester);
        expect(find.textContaining(words), findsNothing);
        expect(find.text(offline.message), findsOneWidget);
        api.fails = null;
        await tester.tap(find.text('Try again'));
        await settle(tester);
        expect(find.textContaining(words), findsOneWidget);
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets(
      'the code for WhatsApp stays without a connection; the server is asked until it is used or the window closed',
      (tester) async {
        final api = _Api();
        final router = await pumpPage(tester, sheet, appWith(api));
        await tester.tap(find.text('Connect WhatsApp'));
        await settle(tester);
        expect(find.text('123456'), findsOneWidget);
        api.fails = offline;
        await tester.pump(const Duration(seconds: 5));
        await settle(tester);
        expect(find.text('123456'), findsOneWidget);
        api
          ..fails = null
          ..whatsApp = linked;
        await tester.pump(const Duration(seconds: 5));
        await settle(tester);
        expect(find.textContaining('1111'), findsOneWidget);
        var looks = api.looks;
        await tester.pump(const Duration(seconds: 20));
        expect(api.looks, looks, reason: 'connected: nothing more to wait for');

        api.whatsApp = const WhatsAppStatus(enabled: true);
        router.go('/elsewhere');
        await settle(tester);
        router.go('/');
        await settle(tester);
        await tester.tap(find.text('Connect WhatsApp'));
        await settle(tester);
        router.go('/elsewhere');
        await settle(tester);
        looks = api.looks;
        await tester.pump(const Duration(seconds: 20));
        expect(api.looks, looks, reason: 'the window is closed');
      },
    );

    testWidgets('fit with large letters on a small phone', (tester) async {
      for (final page in [const RewardsScreen(), const PlusScreen()]) {
        await pumpPage(tester, page, appWith(_Api()), size: const Size(360, 640), letters: 1.6);
        await readToTheEnd(tester);
        expect(namesCutOff(tester), isEmpty);
        await tester.pumpWidget(const SizedBox());
      }
    });
  });

  group('the windows of Profile fit with large letters on a small phone:', () {
    for (final (tile, words) in [
      ('Change', 'Shops, riders and the friends in a group order see it.'),
      ('Account', 'How you can sign in'),
      ('Food preferences', 'Save preferences'),
      ('Promo codes', 'Jollof Junction\nCode: JOLLOF20'),
      ('Payments', 'They go back the way you paid.'),
      ('Order on WhatsApp', 'Connect WhatsApp'),
      ('App settings', 'Delivery area'),
      ('Download my data', 'Copy my data'),
    ]) {
      testWidgets(tile, (tester) async {
        final auth = FakeAuthRepository(
          const GmUser(uid: 'ada', name: 'Ada Obi', email: 'ada@example.com', ways: {SignInWay.email}),
        );
        await pumpPage(
          tester,
          const ProfileScreen(),
          appWith(_Api(), auth: auth),
          size: const Size(360, 640),
          letters: 1.6,
        );
        await findAndPress(tester, find.text(tile));
        expect(find.text(words, skipOffstage: false), findsOneWidget);
        expect(tester.takeException(), isNull);
        expect(namesCutOff(tester), isEmpty);
      });
    }

    testWidgets('the deals are those of the shops of every service', (tester) async {
      await pumpPage(tester, const ProfileScreen(), appWith(_Api()..deal = 'grocery'), size: const Size(400, 2600));
      await tester.tap(find.text('Promo codes'));
      await settle(tester);
      expect(find.text('Jollof Junction\nCode: JOLLOF20'), findsOneWidget);
    });

    testWidgets('without a connection each of them has "Try again"', (tester) async {
      for (final (tile, words) in [
        ('Food preferences', 'Save preferences'),
        ('Promo codes', 'Jollof Junction\nCode: JOLLOF20'),
        ('Order on WhatsApp', 'Connect WhatsApp'),
        ('Download my data', 'Copy my data'),
      ]) {
        final api = _Api()..fails = offline;
        await pumpPage(tester, const ProfileScreen(), appWith(api), size: const Size(400, 2600));
        await tester.pump(const Duration(seconds: 3)); // the address book tries twice more by itself
        await tester.tap(find.text(tile));
        await settle(tester);
        expect(find.text(offline.message), findsOneWidget, reason: tile);
        api.fails = null;
        await tester.tap(find.text('Try again'));
        await settle(tester);
        expect(find.text(words, skipOffstage: false), findsOneWidget, reason: tile);
        await tester.pumpWidget(const SizedBox());
      }
    });
  });
}

/// With or without a way to send e-mails.
class _NoMail extends FakeAuthRepository {
  _NoMail(super.user, {required this.works});
  final bool works;

  @override
  Future<void> sendEmailConfirmation() =>
      works ? super.sendEmailConfirmation() : Future.error(const Refused('too-many-requests'));
}
