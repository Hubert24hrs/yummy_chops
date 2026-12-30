import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'app.dart';
import 'features/cart/contact_phone.dart';
import 'features/notices/notices.dart';
import 'features/security/app_lock.dart';
import 'maps_loader.dart';
import 'phone_store.dart';
import 'providers.dart';
import 'ui/gm_map.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  var config = AppConfig.fromEnvironment();
  // A phone test build first finds the computer that runs the test server: its address changes with the Wi-Fi it
  // joins, and the sign-in emulator below can be given an address only once.
  if (config.findTestServer) config = await locateTestServer(config, appName: 'Yummy Chops');
  await Firebase.initializeApp(
    options: FirebaseOptions(
      apiKey: config.firebaseApiKey,
      appId: config.firebaseAppId,
      messagingSenderId: config.firebaseMessagingSenderId,
      projectId: config.firebaseProjectId,
    ),
  );
  if (config.useEmulators) {
    await connectAuthEmulator(FirebaseAuth.instance, config.emulatorHost, port: config.emulatorPort);
  }
  // Before the first request: the servers in production answer only our own apps.
  await AppCheck.start(config.appCheck);
  if (mapsEnabled && kIsWeb) {
    googleMapsReady = await loadGoogleMapsScript(const String.fromEnvironment('MAPS_BROWSER_KEY'));
  }
  final auth = FirebaseAuthRepository(
    FirebaseAuth.instance,
    usingEmulator: config.useEmulators,
    googleWebClientId: config.googleWebClientId,
  );
  // Read before the first frame, so "Unlock with fingerprint" covers the app before anything shows.
  final appLock = await SharedPrefsAppLockStore.open();
  // The phone number used at the last checkout fills in the next one.
  final contactPhone = await SharedPrefsContactPhoneStore.open();
  // The delivery area chosen last: the app opens with the shops around it.
  final area = await SharedPrefsAreaStore.open();
  // The address in use, and what a guest takes along to an account.
  final phone = await PhoneStore.open();
  // Whether they were asked for notices before.
  final noticesAsked = await NoticesAskedStore.open();
  final notices = PhoneNotices.of(PhoneApp.customer, auth: auth, config: config);
  unawaited(notices.start());
  // What the app keeps in memory belongs to the signed-in customer: it all starts afresh when they sign out.
  runApp(PerUserScope(
    auth: auth,
    child: ProviderScope(
      overrides: [
        configProvider.overrideWithValue(config),
        authRepositoryProvider.overrideWithValue(auth),
        appLockStoreProvider.overrideWithValue(appLock),
        contactPhoneStoreProvider.overrideWithValue(contactPhone),
        areaStoreProvider.overrideWithValue(area),
        phoneStoreProvider.overrideWithValue(phone),
        noticesAskedStoreProvider.overrideWithValue(noticesAsked),
        phoneNoticesProvider.overrideWithValue(notices),
      ],
      child: const GudMealApp(),
    ),
  ));
}
