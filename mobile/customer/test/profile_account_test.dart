import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/app.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart';
import 'package:gud_meal_customer/features/location/address_picker.dart';
import 'package:gud_meal_customer/features/profile/profile_screen.dart';
import 'package:gud_meal_customer/features/security/app_lock.dart';
import 'package:gud_meal_customer/phone_store.dart';
import 'package:gud_meal_customer/providers.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'maps_test.dart' show FakeLocation, MapsApi, yaba;

/// Profile is the only place to sign in: a guest saves their account with Google (or Apple, when the build turns it
/// on), sets their home address with GPS, and a saved account can turn on "Unlock with fingerprint".
const _guest = GmUser(uid: 'guest-1', isAnonymous: true);
const _ada = GmUser(uid: 'u-ada', email: 'ada@example.com', name: 'Ada');

class _Api extends MapsApi {
  final saved = <DeliveryAddress>[];

  @override
  Future<List<DeliveryAddress>> addresses() async => List.of(saved);

  final updated = <String>[];

  @override
  Future<DeliveryAddress> saveAddress(DeliveryAddress a) async {
    saved.add(a.copyWith(id: 'a${saved.length + 1}'));
    return saved.last;
  }

  @override
  Future<void> updateAddress(String id, DeliveryAddress a) async {
    updated.add(id);
    saved[saved.indexWhere((s) => s.id == id)] = a.copyWith(id: id);
  }
}

/// The API's answer to DELETE /v1/me: null deletes, an exception refuses.
class _DeletingApi extends _Api {
  Object? refuse;
  Completer<void>? hold; // keeps the server "working" until the test completes it
  int deletes = 0;

  @override
  Future<void> checkAccountDeletion() async {
    if (refuse != null) throw refuse!;
  }

  @override
  Future<void> deleteAccount() async {
    deletes++;
    if (hold != null) await hold!.future;
    if (refuse != null) throw refuse!;
  }
}

class _Agents extends GudMealAgentsApi {
  _Agents() : super(baseUrl: 'http://fake', token: () async => null);
  int deletes = 0;

  @override
  Future<void> deleteAllThreads() async => deletes++;
}

class FakeBiometrics implements BiometricAuth {
  FakeBiometrics({this.available = true, this.passes = true});
  bool available;
  bool passes;
  int asked = 0;

  @override
  Future<bool> isAvailable() async => available;

  @override
  Future<bool> authenticate(String reason) async {
    asked++;
    return passes;
  }
}

AppConfig _config({bool apple = false}) => AppConfig(
      apiUrl: 'http://fake',
      agentsUrl: 'http://fake',
      useEmulators: false,
      firebaseApiKey: 'k',
      firebaseAppId: 'a',
      firebaseProjectId: 'p',
      firebaseMessagingSenderId: 's',
      appleSignIn: apple,
    );

void _phone(WidgetTester tester) {
  tester.view.physicalSize = const Size(1080, 2340);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.accessibilityFeaturesTestValue = const FakeAccessibilityFeatures(disableAnimations: true);
  addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
}

Future<void> _pumpProfile(
  WidgetTester tester,
  FakeAuthRepository auth, {
  _Api? api,
  bool apple = false,
  FakeBiometrics? biometrics,
  CustomerLocation? location,
  AppLockStore? lockStore,
  _Agents? agents,
  Brightness brightness = Brightness.light,
}) async {
  _phone(tester);
  final router = GoRouter(routes: [
    for (final path in ['/', '/account']) GoRoute(path: path, builder: (_, _) => const ProfileScreen()),
    for (final p in ['/sign-in', '/orders', '/support', '/receipts', '/plus', '/rewards', '/group', '/track', '/partner-with-us', '/ride', '/help'])
      GoRoute(path: p, builder: (_, _) => Scaffold(body: Text('PAGE $p'))),
  ]);
  await tester.pumpWidget(ProviderScope(
    key: UniqueKey(), // a fresh app each time a test pumps it again
    overrides: [
      authRepositoryProvider.overrideWithValue(auth),
      apiProvider.overrideWithValue(api ?? _Api()),
      agentsApiProvider.overrideWithValue(agents ?? _Agents()),
      configProvider.overrideWithValue(_config(apple: apple)),
      biometricAuthProvider.overrideWithValue(biometrics ?? FakeBiometrics(available: false)),
      if (location != null) customerLocationProvider.overrideWithValue(location),
      if (lockStore != null) appLockStoreProvider.overrideWithValue(lockStore),
    ],
    child: MaterialApp.router(theme: buildGudMealTheme(brightness), routerConfig: router),
  ));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('a guest sees Save your account with Google, and no Apple unless the build turns it on', (tester) async {
    await _pumpProfile(tester, FakeAuthRepository(_guest));
    expect(find.text('Save your account'), findsOneWidget);
    expect(find.byKey(const ValueKey('link-google')), findsOneWidget);
    expect(find.byKey(const ValueKey('link-apple')), findsNothing);
    expect(find.text('You keep your orders, addresses and points, and you have them on any phone.'), findsOneWidget);
    expect(find.text('Other ways to sign in'), findsOneWidget); // another thing than saving this one
    expect(find.text('Sign in to an account you already have. Orders you placed as a guest stay with the guest.'), findsOneWidget);
    expect(find.text('Sign out'), findsNothing); // a guest has nothing to sign out of
    expect(find.text('Sign in or create account'), findsNothing);
  });

  testWidgets('with APPLE_SIGN_IN on, Continue with Apple shows too and links the guest', (tester) async {
    final auth = FakeAuthRepository(_guest);
    await _pumpProfile(tester, auth, apple: true);
    expect(find.byKey(const ValueKey('link-apple')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('link-apple')));
    await tester.pumpAndSettle();
    expect(auth.currentUser?.uid, 'guest-1');
    expect(auth.currentUser?.isAnonymous, isFalse);
  });

  testWidgets('Continue with Google links the guest: same uid, so the orders stay', (tester) async {
    final auth = FakeAuthRepository(_guest);
    await _pumpProfile(tester, auth);
    await tester.tap(find.byKey(const ValueKey('link-google')));
    await tester.pumpAndSettle();

    expect(auth.currentUser?.uid, 'guest-1');
    expect(auth.currentUser?.isAnonymous, isFalse);
    expect(auth.currentUser?.email, 'google.user@example.com');
    expect(find.text('Your account is saved. Your orders stay with it.'), findsOneWidget);
    expect(find.text('Save your account'), findsNothing);
    expect(find.text('google.user@example.com'), findsOneWidget);
  });

  testWidgets('a Google account that already exists is signed in to instead, and says what stays where', (tester) async {
    final auth = FakeAuthRepository(_guest)..existingAccounts.add('google.user@example.com');
    await _pumpProfile(tester, auth);
    await tester.tap(find.byKey(const ValueKey('link-google')));
    await tester.pumpAndSettle();

    expect(auth.currentUser?.uid, 'u-google.user@example.com');
    expect(find.textContaining('Your cart stays on this phone'), findsOneWidget);
  });

  testWidgets('Home address: Use my location saves the GPS address as Home, then shows it with Change', (tester) async {
    final api = _Api();
    final location = FakeLocation(yaba);
    await _pumpProfile(tester, FakeAuthRepository(_guest), api: api, location: location);
    expect(find.text('Use my location'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('home-address')));
    await tester.pumpAndSettle();
    expect(location.asked, 1); // the picker finds the phone's position straight away
    expect(api.reversed.single, yaba);
    await tester.enterText(find.widgetWithText(TextField, 'Street and house number'), '12 Herbert Macaulay Way');
    await tester.tap(find.text('Use this address'));
    await tester.pumpAndSettle();

    final saved = api.saved.single;
    expect(saved.label, 'Home');
    expect(saved.location, yaba);
    expect(find.textContaining('12 Herbert Macaulay Way'), findsOneWidget);
    expect(find.byKey(const ValueKey('home-address-change')), findsOneWidget);
    expect(find.text('Use my location'), findsNothing);

    // Change replaces the Home address (found in review: a second "Home" was added, and the address book's order
    // by id decided which one showed and which one checkout used).
    await tester.tap(find.byKey(const ValueKey('home-address-change')));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Street and house number'), '3 Commercial Avenue');
    await tester.tap(find.text('Use this address'));
    await tester.pumpAndSettle();
    expect(api.updated, ['a1']);
    expect(api.saved.single.line1, '3 Commercial Avenue');
    expect(api.saved.single.label, 'Home');
    expect(find.textContaining('3 Commercial Avenue'), findsOneWidget);
  });

  group('Delete my account', () {
    Future<void> openDelete(WidgetTester tester) async {
      final page = find.byType(Scrollable).first;
      await tester.scrollUntilVisible(find.text('Delete my account'), 200, scrollable: page);
      await tester.ensureVisible(find.text('Delete my account'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Delete my account'));
      await tester.pumpAndSettle();
    }

    testWidgets('a guest has no account to delete, but sees the privacy policy', (tester) async {
      await _pumpProfile(tester, FakeAuthRepository(_guest));
      final page = find.byType(Scrollable).first;
      await tester.scrollUntilVisible(find.text('Privacy policy'), 200, scrollable: page);
      expect(find.text('Privacy policy'), findsOneWidget);
      expect(find.text('Delete my account'), findsNothing);
    });

    testWidgets('asks first, then deletes the chats and the account and signs out', (tester) async {
      final auth = FakeAuthRepository(_ada);
      final api = _DeletingApi();
      final agents = _Agents();
      await _pumpProfile(tester, auth, api: api, agents: agents);
      await openDelete(tester);
      expect(find.text('Delete your account?'), findsOneWidget);
      expect(find.textContaining('We keep the record of past orders and payments'), findsOneWidget);
      expect(find.textContaining('Orders, group orders and refunds that are not finished yet must be finished first.'), findsOneWidget);

      await tester.tap(find.text('Keep my account')); // called off: nothing happens
      await tester.pumpAndSettle();
      expect(api.deletes, 0);
      expect(auth.currentUser?.uid, 'u-ada');

      await openDelete(tester);
      await tester.tap(find.byKey(const ValueKey('confirm-delete-account')));
      await tester.pumpAndSettle();
      expect(agents.deletes, 1);
      expect(api.deletes, 1);
      expect(auth.currentUser?.uid, isNot('u-ada'));
      expect(find.text('Deleting your account…'), findsNothing);
    });

    testWidgets('the app starts afresh, says once that the account is deleted, and has forgotten its number', (tester) async {
      _phone(tester);
      SharedPreferences.setMockInitialValues({});
      final number = await SharedPrefsContactPhoneStore.open();
      await number.save('+2348031234567', uid: 'u-ada');
      final (auth, phone, api) = (FakeAuthRepository(_ada), PhoneStore(), _DeletingApi());
      await tester.pumpWidget(PerUserScope(
        auth: auth,
        child: ProviderScope(
          overrides: [
            authRepositoryProvider.overrideWithValue(auth),
            apiProvider.overrideWithValue(api),
            agentsApiProvider.overrideWithValue(_Agents()),
            configProvider.overrideWithValue(_config()),
            biometricAuthProvider.overrideWithValue(FakeBiometrics(available: false)),
            contactPhoneStoreProvider.overrideWithValue(number),
            phoneStoreProvider.overrideWithValue(phone),
            forYouProvider.overrideWith((ref) async => const <RestaurantCard>[]),
            myOrdersProvider.overrideWith((ref) async => const <Order>[]),
          ],
          child: const GudMealApp(),
        ),
      ));
      await tester.pumpAndSettle();
      final before = tester.element(find.byType(GudMealApp));
      await tester.tap(find.text('Profile'));
      await tester.pumpAndSettle();
      await openDelete(tester);
      await tester.tap(find.byKey(const ValueKey('confirm-delete-account')));
      await tester.pumpAndSettle();

      expect(api.deletes, 1);
      expect(before.mounted, isFalse, reason: 'the app of the one who left is gone');
      expect(auth.currentUser?.isAnonymous, isTrue);
      // The new guest is asked where to deliver at the same moment; the words show there too.
      expect(find.text('Your account has been deleted.'), findsOneWidget);
      expect(phone.toSay, isNull);
      expect((await SharedPreferences.getInstance()).getKeys(), isEmpty, reason: 'their number is not kept on the phone');
    });

    testWidgets('says it is deleting while the server works, and a second tap cannot start another', (tester) async {
      final auth = FakeAuthRepository(_ada);
      final api = _DeletingApi()..hold = Completer<void>();
      await _pumpProfile(tester, auth, api: api, agents: _Agents());
      await openDelete(tester);
      await tester.tap(find.byKey(const ValueKey('confirm-delete-account')));
      await tester.pump();
      await tester.pump();
      expect(find.text('Deleting your account…'), findsOneWidget);
      await tester.tap(find.text('Deleting your account…'), warnIfMissed: false); // the barrier swallows taps
      await tester.pump();
      expect(find.text('Deleting your account…'), findsOneWidget);
      expect(api.deletes, 1);

      api.hold!.complete();
      await tester.pumpAndSettle();
      expect(find.text('Deleting your account…'), findsNothing);
      expect(auth.currentUser?.uid, isNot('u-ada'));
    });

    testWidgets('a page that opens over the message stays when the message goes', (tester) async {
      final api = _DeletingApi()..hold = Completer<void>();
      await _pumpProfile(tester, FakeAuthRepository(_ada), api: api, agents: _Agents());
      await openDelete(tester);
      await tester.tap(find.byKey(const ValueKey('confirm-delete-account')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.text('Deleting your account…'), findsOneWidget);
      unawaited(GoRouter.of(tester.element(find.byType(ProfileScreen))).push('/orders')); // they press a notice
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      api.hold!.complete();
      await tester.pumpAndSettle();
      expect(find.text('PAGE /orders'), findsOneWidget);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.byType(ProfileScreen), findsOneWidget);
      expect(find.text('Deleting your account…'), findsNothing);
    });

    testWidgets('a question that is answered twice closes only itself', (tester) async {
      final api = _DeletingApi()..refuse = ApiException(409, 'conflict', 'Your refund is on its way.');
      await _pumpProfile(tester, FakeAuthRepository(_ada), api: api);
      final router = GoRouter.of(tester.element(find.byType(ProfileScreen)));
      unawaited(router.push('/account')); // on top of another page, so that a page too many would be missed
      await tester.pumpAndSettle();

      Future<void> twice(Finder button) async {
        final press = tester.widget<ButtonStyleButton>(button).onPressed!;
        press();
        press();
        await tester.pumpAndSettle();
        expect(find.byType(ProfileScreen), findsOneWidget);
        expect(router.canPop(), isTrue);
      }

      await openDelete(tester);
      await twice(find.widgetWithText(TextButton, 'Keep my account'));
      await openDelete(tester);
      await twice(find.byKey(const ValueKey('confirm-delete-account')));
      expect(find.text('Your refund is on its way.'), findsOneWidget);
      await twice(find.widgetWithText(TextButton, 'OK'));
      expect(find.text('Your refund is on its way.'), findsNothing);
      expect(api.deletes, 0);
    });

    testWidgets('a lost connection closes the message and asks to try again', (tester) async {
      final auth = FakeAuthRepository(_ada);
      final api = _DeletingApi()..refuse = Exception('no route to host');
      await _pumpProfile(tester, auth, api: api);
      await openDelete(tester);
      await tester.tap(find.byKey(const ValueKey('confirm-delete-account')));
      await tester.pumpAndSettle();
      expect(find.text('Deleting your account…'), findsNothing);
      expect(find.textContaining('Check your internet connection'), findsOneWidget);
      expect(find.text('My orders'), findsNothing); // nothing to see to there: only the connection failed
      expect(auth.currentUser?.uid, 'u-ada');
    });

    testWidgets("shows the API's reason when it refuses, and stays signed in", (tester) async {
      final auth = FakeAuthRepository(_ada);
      final api = _DeletingApi()
        ..refuse = ApiException(
          409,
          'conflict',
          'You have an order that is not finished yet (order GM12AB). Please wait until it is delivered, completed or cancelled, then delete your account.',
        );
      final agents = _Agents();
      await _pumpProfile(tester, auth, api: api, agents: agents);
      await openDelete(tester);
      await tester.tap(find.byKey(const ValueKey('confirm-delete-account')));
      await tester.pumpAndSettle();
      expect(find.text("We couldn't delete your account"), findsOneWidget);
      expect(find.textContaining('an order that is not finished yet (order GM12AB)'), findsOneWidget);
      expect(auth.currentUser?.uid, 'u-ada');
      expect(agents.deletes, 0, reason: 'they keep the account, so they keep their chats with Yummy');
    });

    testWidgets('a refund on its way keeps the account for now, and the orders are one press away', (tester) async {
      const reason = "Your refund of ₦4,500 for order GM12AB needs your bank details. Please add your bank account on the order's page. "
          'Once the money is there you can delete your account.';
      final api = _DeletingApi()..refuse = ApiException(409, 'conflict', reason);
      await _pumpProfile(tester, FakeAuthRepository(_ada), api: api);
      await openDelete(tester);
      await tester.tap(find.byKey(const ValueKey('confirm-delete-account')));
      await tester.pumpAndSettle();
      expect(find.text(reason), findsOneWidget);
      expect(find.text('Write to us'), findsOneWidget);
      await tester.tap(find.text('My orders'));
      await tester.pumpAndSettle();
      expect(find.text('PAGE /orders'), findsOneWidget);
      expect(api.deletes, 0);
    });

    testWidgets('the questions can be read in the light and in the dark, and fit a small phone with large letters', (tester) async {
      final semantics = tester.ensureSemantics();
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      for (final brightness in Brightness.values) {
        final api = _DeletingApi()..refuse = ApiException(409, 'conflict', 'Your refund is on its way.');
        await _pumpProfile(tester, FakeAuthRepository(_ada), api: api, brightness: brightness);
        await openDelete(tester);
        final button = find.byKey(const ValueKey('confirm-delete-account'));
        final style = tester.widget<FilledButton>(button).style!;
        expect(style.backgroundColor!.resolve({}), Theme.of(tester.element(button)).colorScheme.error);
        Future<void> check(String what) async {
          for (final rule in [androidTapTargetGuideline, labeledTapTargetGuideline, textContrastGuideline]) {
            await expectLater(tester, meetsGuideline(rule), reason: '$what, $brightness');
          }
          tester.view
            ..physicalSize = const Size(360, 640)
            ..devicePixelRatio = 1;
          tester.platformDispatcher.textScaleFactorTestValue = 1.6;
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull, reason: what); // nothing overflows
          _phone(tester);
          tester.platformDispatcher.textScaleFactorTestValue = 1;
          await tester.pumpAndSettle();
        }

        await check('the question');
        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(find.text('Your refund is on its way.'), findsOneWidget);
        await check('a refusal');
        await tester.tap(find.text('OK'));
        await tester.pumpAndSettle();
      }
      semantics.dispose();
    });
  });

  testWidgets('Unlock with fingerprint is offered only to a saved account on a phone that can check it', (tester) async {
    await _pumpProfile(tester, FakeAuthRepository(_guest), biometrics: FakeBiometrics());
    expect(find.byKey(const ValueKey('fingerprint-switch')), findsNothing, reason: 'not for a guest');

    await _pumpProfile(tester, FakeAuthRepository(_ada), biometrics: FakeBiometrics(available: false));
    expect(find.byKey(const ValueKey('fingerprint-switch')), findsNothing, reason: 'the phone cannot check one');

    final biometrics = FakeBiometrics();
    final store = MemoryAppLockStore();
    await _pumpProfile(tester, FakeAuthRepository(_ada), biometrics: biometrics, lockStore: store);
    expect(find.byKey(const ValueKey('fingerprint-switch')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('fingerprint-switch')));
    await tester.pumpAndSettle();
    expect(biometrics.asked, 1); // checked once before it is turned on
    expect(store.enabled, isTrue);
  });

  group('the fingerprint lock', () {
    Future<ProviderContainer> pumpLocked(WidgetTester tester, FakeAuthRepository auth, FakeBiometrics biometrics,
        {required bool on, DateTime Function()? now}) async {
      _phone(tester);
      final container = ProviderContainer(overrides: [
        authRepositoryProvider.overrideWithValue(auth),
        biometricAuthProvider.overrideWithValue(biometrics),
        appLockStoreProvider.overrideWithValue(MemoryAppLockStore(enabled: on)),
      ]);
      addTearDown(container.dispose);
      await tester.pumpWidget(UncontrolledProviderScope(
        container: container,
        child: MaterialApp(
          theme: buildGudMealTheme(Brightness.light),
          builder: (context, child) => AppLockGate(now: now ?? DateTime.now, child: child!),
          home: const Scaffold(body: Text('inside the app')),
        ),
      ));
      await tester.pumpAndSettle();
      return container;
    }

    testWidgets('asks for the fingerprint when the app opens, and unlocks when it passes', (tester) async {
      final biometrics = FakeBiometrics(passes: false);
      await pumpLocked(tester, FakeAuthRepository(_ada), biometrics, on: true);
      expect(find.byKey(const ValueKey('app-lock')), findsOneWidget);
      expect(biometrics.asked, 1); // asked straight away
      expect(find.text('inside the app'), findsNothing);
      expect(find.text('Use phone PIN'), findsOneWidget);

      biometrics.passes = true;
      await tester.tap(find.byKey(const ValueKey('app-unlock')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('app-lock')), findsNothing);
      expect(find.text('inside the app'), findsOneWidget);
    });

    testWidgets('locks again after more than five minutes in the background', (tester) async {
      var clock = DateTime(2026, 11, 26, 12);
      final biometrics = FakeBiometrics();
      await pumpLocked(tester, FakeAuthRepository(_ada), biometrics, on: true, now: () => clock);
      expect(find.text('inside the app'), findsOneWidget); // unlocked by the fake at once

      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      clock = clock.add(const Duration(minutes: 2));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(biometrics.asked, 1, reason: 'two minutes away: no new check');

      biometrics.passes = false;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      clock = clock.add(const Duration(minutes: 6));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('app-lock')), findsOneWidget);
      expect(biometrics.asked, 2);
    });

    testWidgets('Sign out on the lock screen turns the lock off and signs out', (tester) async {
      final auth = FakeAuthRepository(_ada);
      final container = await pumpLocked(tester, auth, FakeBiometrics(passes: false), on: true);
      await tester.tap(find.byKey(const ValueKey('app-lock-sign-out')));
      await tester.pumpAndSettle();
      expect(auth.currentUser, isNull);
      expect(container.read(appLockProvider), isFalse);
      expect(container.read(appLockStoreProvider).enabled, isFalse);
      expect(find.byKey(const ValueKey('app-lock')), findsNothing);
    });

    testWidgets('it stays locked until they are signed out, also for who closes the app meanwhile', (tester) async {
      final lastWord = Completer<void>(); // the server is told first that this phone gets no more notices
      final auth = FakeAuthRepository(_ada)..beforeSignOut = () => lastWord.future;
      final container = await pumpLocked(tester, auth, FakeBiometrics(passes: false), on: true);
      final store = container.read(appLockStoreProvider);
      await tester.tap(find.byKey(const ValueKey('app-lock-sign-out')));
      await tester.pump(const Duration(seconds: 1));
      expect(find.byKey(const ValueKey('app-lock')), findsOneWidget);
      expect(find.text('inside the app'), findsNothing);
      expect(find.text('Signing out…'), findsOneWidget);
      for (final key in ['app-unlock', 'app-unlock-pin', 'app-lock-sign-out']) {
        expect(tester.widget<ButtonStyleButton>(find.byKey(ValueKey(key))).enabled, isFalse, reason: key);
      }
      expect(store.enabled, isTrue);

      // Swiped away now, and opened again: still signed in, so still locked.
      await tester.pumpWidget(const SizedBox());
      final again = ProviderContainer(overrides: [
        authRepositoryProvider.overrideWithValue(auth),
        biometricAuthProvider.overrideWithValue(FakeBiometrics(passes: false)),
        appLockStoreProvider.overrideWithValue(store),
      ]);
      addTearDown(again.dispose);
      await tester.pumpWidget(UncontrolledProviderScope(
        container: again,
        child: MaterialApp(
          builder: (context, child) => AppLockGate(child: child!),
          home: const Scaffold(body: Text('inside the app')),
        ),
      ));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('app-lock')), findsOneWidget);
      expect(find.text('inside the app'), findsNothing);
    });

    testWidgets('signed out from the lock, the app starts afresh for the next one, without a lock', (tester) async {
      _phone(tester);
      final (auth, store) = (FakeAuthRepository(_ada), MemoryAppLockStore(enabled: true));
      await tester.pumpWidget(PerUserScope(
        auth: auth,
        child: ProviderScope(
          overrides: [
            authRepositoryProvider.overrideWithValue(auth),
            apiProvider.overrideWithValue(_Api()),
            configProvider.overrideWithValue(_config()),
            biometricAuthProvider.overrideWithValue(FakeBiometrics(passes: false)),
            appLockStoreProvider.overrideWithValue(store),
            forYouProvider.overrideWith((ref) async => const <RestaurantCard>[]),
            myOrdersProvider.overrideWith((ref) async => const <Order>[]),
          ],
          child: const GudMealApp(),
        ),
      ));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('app-lock')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('app-lock-sign-out')));
      await tester.pumpAndSettle();
      expect(auth.currentUser?.isAnonymous, isTrue);
      expect(find.byKey(const ValueKey('app-lock')), findsNothing);
      expect(store.enabled, isFalse);

      await auth.signInWithEmail('bola@example.com', 'a-test-password');
      await tester.pumpAndSettle();
      final now = ProviderScope.containerOf(tester.element(find.byType(GudMealApp)));
      expect(now.read(appLockProvider), isFalse, reason: 'it was turned off with the one who left');
    });

    testWidgets('never locks a guest, nor when it is off', (tester) async {
      await pumpLocked(tester, FakeAuthRepository(_guest), FakeBiometrics(), on: true);
      expect(find.byKey(const ValueKey('app-lock')), findsNothing);
      await pumpLocked(tester, FakeAuthRepository(_ada), FakeBiometrics(), on: false);
      expect(find.byKey(const ValueKey('app-lock')), findsNothing);
    });
  });
}
