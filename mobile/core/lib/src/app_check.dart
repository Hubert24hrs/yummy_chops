import 'dart:async';

import 'package:firebase_app_check/firebase_app_check.dart';
import 'package:flutter/foundation.dart';

/// Proof for our servers that a request comes from our own app on a real phone (Firebase App Check). Only the servers in
/// production ask for it.
///
/// The build says how a phone proves it (`--dart-define=APP_CHECK=…`, [AppConfig.appCheck]): `play` in the bundles for
/// Google Play (Play Integrity, which knows only apps that Google Play installed), `debug` in a test build whose debug
/// token is entered in the Firebase console, and nothing in every other build.
///
/// Whatever goes wrong here never stops the app or keeps somebody waiting for long: the request goes out without the
/// proof, and the server decides.
class AppCheck {
  AppCheck(
    this._ask, {
    this.wait = const Duration(seconds: 5),
    this.pause = const Duration(minutes: 1),
    DateTime Function()? now,
  }) : _now = now ?? DateTime.now;

  final Future<String?> Function() _ask;

  /// How long a request waits for the proof at most.
  final Duration wait;

  /// After a failure nobody asks again for so long: a phone without Google's services would wait at every request.
  final Duration pause;
  final DateTime Function() _now;
  DateTime? _notBefore;

  /// This phone's, once [start] has set it up; null in builds that prove nothing.
  static AppCheck? phone;

  /// Call it once, after `Firebase.initializeApp`.
  static Future<void> start(String kind) async {
    if (kIsWeb || (kind != 'play' && kind != 'debug')) return;
    try {
      await FirebaseAppCheck.instance.activate(
        providerAndroid: kind == 'play' ? const AndroidPlayIntegrityProvider() : const AndroidDebugProvider(),
        providerApple: kind == 'play'
            ? const AppleAppAttestWithDeviceCheckFallbackProvider()
            : const AppleDebugProvider(),
      );
      phone = AppCheck(() => FirebaseAppCheck.instance.getToken());
    } catch (e) {
      debugPrint('App Check could not start: $e');
    }
  }

  /// The proof to send with a request, or null.
  Future<String?> token() async {
    final notBefore = _notBefore;
    if (notBefore != null && _now().isBefore(notBefore)) return null;
    try {
      return await _ask().timeout(wait);
    } catch (e) {
      _notBefore = _now().add(pause);
      debugPrint('No App Check token: $e');
      return null;
    }
  }
}
