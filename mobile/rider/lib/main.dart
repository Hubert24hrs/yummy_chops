import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'app.dart';
import 'providers.dart';
import 'saved_steps.dart';
import 'step_store.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  var config = AppConfig.fromEnvironment();
  // A phone test build first finds the computer that runs the test server: its address changes with the Wi-Fi it
  // joins, and the sign-in emulator below can be given an address only once.
  if (config.findTestServer) config = await locateTestServer(config, appName: 'Yummy Chops Rider');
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
  final auth = FirebaseAuthRepository(
    FirebaseAuth.instance,
    usingEmulator: config.useEmulators,
    googleWebClientId: config.googleWebClientId,
    knownAccountsOnly: true, // a new rider signs up with everything we need to know, not by a phone number alone
  );
  final notices = PhoneNotices.of(PhoneApp.rider, auth: auth, config: config);
  unawaited(notices.start());
  // What the app keeps in memory belongs to the signed-in rider: it all starts afresh when they sign out.
  runApp(PerUserScope(
    auth: auth,
    child: ProviderScope(
      overrides: [
        configProvider.overrideWithValue(config),
        authRepositoryProvider.overrideWithValue(auth),
        phoneNoticesProvider.overrideWithValue(notices),
        stepStoreProvider.overrideWithValue(phoneStepStore()),
      ],
      child: const RiderApp(),
    ),
  ));
}
