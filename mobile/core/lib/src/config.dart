import 'package:flutter/foundation.dart';

/// The public privacy policy on the website; both apps open it, and Google Play links to it.
final privacyPolicyUrl = Uri.parse('https://yummy247.com/privacy');

/// Build-time configuration via `--dart-define` (no secrets: these values ship in the app binary).
class AppConfig {
  const AppConfig({
    required this.apiUrl,
    required this.agentsUrl,
    required this.useEmulators,
    required this.firebaseApiKey,
    required this.firebaseAppId,
    required this.firebaseProjectId,
    required this.firebaseMessagingSenderId,
    this.findTestServer = false,
    this.testServerHosts = const [],
    this.foundHost,
    this.appleSignIn = false,
    this.googleWebClientId = '',
    this.appCheck = '',
  });

  final String apiUrl;
  final String agentsUrl;
  final bool useEmulators;
  final String firebaseApiKey;
  final String firebaseAppId;
  final String firebaseProjectId;
  final String firebaseMessagingSenderId;

  /// Phone test builds only (`scripts/build-test-apk.mjs`): at startup the app looks for the computer that runs the
  /// test server on the phone's Wi-Fi, because that computer's address changes with the Wi-Fi it joins
  /// (`test_server.dart`, docs/adr/0020-test-apps-find-the-test-server.md).
  final bool findTestServer;

  /// Addresses that computer had when earlier test builds were made: tried before the app searches the Wi-Fi.
  final List<String> testServerHosts;

  /// Where a phone test found the computer that runs the test server; null in every other build.
  final String? foundHost;

  /// Shows "Continue with Apple" in the customer app's Profile (`--dart-define=APPLE_SIGN_IN=true`). Off by default:
  /// it needs the Apple provider set up in the Firebase project first.
  final bool appleSignIn;

  /// The Firebase project's Google sign-in web client (`--dart-define=GOOGLE_WEB_CLIENT_ID=…`, public). With it,
  /// phones sign in with Google through Android's own account picker instead of a browser page, which could fail
  /// with "missing initial state" when the browser drops its storage.
  final String googleWebClientId;

  /// How this build proves to our servers that it is genuine (`--dart-define=APP_CHECK=play` or `debug`; see `AppCheck`).
  final String appCheck;

  /// Android emulators reach the host machine at 10.0.2.2.
  static String get _host => !kIsWeb && defaultTargetPlatform == TargetPlatform.android ? '10.0.2.2' : 'localhost';

  /// A release build that was not told its server or its Firebase project would open on this computer's address and a
  /// made-up project, where nothing works and nothing says why. `scripts/build-play-bundle.mjs` gives both; the test
  /// builds use the sign-in emulator and find their server themselves.
  static void checkRelease({required bool release, required bool emulators, required String apiUrl, required String project}) {
    if (!release || emulators) return;
    if (apiUrl.isEmpty || project.isEmpty) {
      throw StateError('This release build has no ${apiUrl.isEmpty ? 'API_URL' : 'FIREBASE_PROJECT_ID'}. '
          'Make it with scripts/build-play-bundle.mjs (docs/DEPLOYMENT.md, section 6).');
    }
  }

  factory AppConfig.fromEnvironment() {
    checkRelease(
      release: kReleaseMode,
      emulators: const bool.fromEnvironment('USE_FIREBASE_EMULATORS', defaultValue: kDebugMode),
      apiUrl: const String.fromEnvironment('API_URL'),
      project: const String.fromEnvironment('FIREBASE_PROJECT_ID'),
    );
    return AppConfig._fromEnvironment();
  }

  factory AppConfig._fromEnvironment() => AppConfig(
        apiUrl: const String.fromEnvironment('API_URL').isNotEmpty
            ? const String.fromEnvironment('API_URL')
            : 'http://$_host:8000',
        agentsUrl: const String.fromEnvironment('AGENTS_URL').isNotEmpty
            ? const String.fromEnvironment('AGENTS_URL')
            : 'http://$_host:8100',
        // The sign-in emulator is the default only in a debug run (`flutter run` against the local stack). A release
        // build uses it only when the build says so (`USE_FIREBASE_EMULATORS=true`, as the test builds do), so a
        // store build that forgets the setting cannot point sign-in at a test server.
        useEmulators: const bool.fromEnvironment('USE_FIREBASE_EMULATORS', defaultValue: kDebugMode),
        firebaseApiKey: const String.fromEnvironment('FIREBASE_API_KEY', defaultValue: 'demo-api-key'),
        firebaseAppId: const String.fromEnvironment('FIREBASE_APP_ID', defaultValue: '1:000000000000:android:demo'),
        firebaseProjectId: const String.fromEnvironment('FIREBASE_PROJECT_ID', defaultValue: 'demo-gudmeal'),
        firebaseMessagingSenderId: const String.fromEnvironment('FIREBASE_SENDER_ID', defaultValue: '000000000000'),
        // Never in a store build: the search needs the emulators, which only test builds use. Not in a browser either
        // (a web page cannot open connections to the addresses around it).
        findTestServer: !kIsWeb &&
            const bool.fromEnvironment('FIND_TEST_SERVER') &&
            const bool.fromEnvironment('USE_FIREBASE_EMULATORS', defaultValue: kDebugMode),
        testServerHosts: splitHosts(const String.fromEnvironment('TEST_SERVER_HOSTS')),
        appleSignIn: const bool.fromEnvironment('APPLE_SIGN_IN'),
        googleWebClientId: const String.fromEnvironment('GOOGLE_WEB_CLIENT_ID'),
        appCheck: const String.fromEnvironment('APP_CHECK'),
      );

  /// A list of hosts from one build setting: separated by `+`, commas, semicolons or spaces.
  static List<String> splitHosts(String value) =>
      value.split(RegExp(r'[+,;\s]+')).where((host) => host.isNotEmpty).toList();

  /// The host of the API. In a local or phone test this is the computer that runs every local service.
  String get serverHost => Uri.tryParse(apiUrl)?.host ?? '';

  /// Where the Firebase Auth emulator runs: where a phone test found the computer, else AUTH_EMULATOR_HOST if given,
  /// else the API's host when API_URL is set (a phone on the same Wi-Fi as the laptop running the stack), else the
  /// emulator/simulator default.
  String get emulatorHost {
    final found = foundHost;
    if (found != null) return found;
    const explicit = String.fromEnvironment('AUTH_EMULATOR_HOST');
    if (explicit.isNotEmpty) return explicit;
    const api = String.fromEnvironment('API_URL');
    final apiHost = api.isEmpty ? '' : (Uri.tryParse(api)?.host ?? '');
    return apiHost.isNotEmpty ? apiHost : _host;
  }

  /// The Auth emulator's port: 9099 on the computer running the phone test, or AUTH_EMULATOR_PORT when the build
  /// reaches the emulator another way (80 through the public test link, docs/adr/0024-public-test-link.md).
  int get emulatorPort =>
      foundHost != null ? 9099 : const int.fromEnvironment('AUTH_EMULATOR_PORT', defaultValue: 9099);

  /// The same settings with the API, Yummy and the sign-in emulator on [host]: where a phone test found the computer
  /// that runs them.
  AppConfig onHost(String host) => AppConfig(
        apiUrl: _moved(apiUrl, host),
        agentsUrl: _moved(agentsUrl, host),
        useEmulators: useEmulators,
        firebaseApiKey: firebaseApiKey,
        firebaseAppId: firebaseAppId,
        firebaseProjectId: firebaseProjectId,
        firebaseMessagingSenderId: firebaseMessagingSenderId,
        findTestServer: findTestServer,
        testServerHosts: testServerHosts,
        foundHost: host,
        appleSignIn: appleSignIn,
        googleWebClientId: googleWebClientId,
      );

  static String _moved(String url, String host) => Uri.parse(url).replace(host: host).toString();
}
