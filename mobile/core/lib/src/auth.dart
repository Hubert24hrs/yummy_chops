import 'dart:async';
import 'dart:convert';

import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:flutter/foundation.dart' show ValueNotifier, kIsWeb;
import 'package:flutter/widgets.dart';
import 'package:google_sign_in/google_sign_in.dart';

class GmUser {
  const GmUser({required this.uid, this.email, this.name, this.phone, this.isAnonymous = false});
  final String uid;
  final String? email;
  final String? name;
  final String? phone;

  /// A guest: the app signed in quietly (Firebase anonymous sign-in) so the customer can order without an account.
  /// Saving the account (Google or Apple in Profile) links this same user, so the uid and its orders stay.
  final bool isAnonymous;
}

/// What happened when a guest saved their account with Google, Apple or a phone number.
enum LinkOutcome {
  /// The guest became that account: same uid, so their orders stay.
  linked,

  /// That account already existed, so the phone signed in to it instead. The cart stays on the phone; orders made as
  /// the guest stay with the guest.
  signedInToExisting,
}

/// Authentication port. The Firebase implementation is used in the apps; tests use a fake.
abstract class AuthRepository {
  Stream<GmUser?> authStateChanges();
  GmUser? get currentUser;
  Future<String?> idToken();

  /// Gets a fresh sign-in token now, e.g. after the server gave the account a new role (a new rider).
  Future<void> refreshToken();

  /// Asks Firebase whether this phone's session still stands, after the server refused it (HTTP 401), and returns
  /// a new token when it does. When Firebase says the session is over (the password was changed elsewhere, the
  /// account was deleted or switched off), signs out, sets [sessionEnded] and returns null. Throws when Firebase
  /// cannot be reached: the session may well be fine, so nobody is signed out. Requests refused together share one
  /// check, and a token renewed in the last minute is not renewed again (see [SessionRecheck]).
  Future<String?> recheckSession();

  /// True once this phone was signed out because its session ended elsewhere, so the app can say why instead of
  /// just showing the sign-in screen (or, in the customer app, quietly turning the customer into a guest). Kept
  /// here rather than in a provider: the app's providers start afresh when someone leaves. Guests are not told.
  /// The screen that tells the user sets it back to false, and so does [signOut].
  ValueNotifier<bool> get sessionEnded;
  Future<void> signInWithEmail(String email, String password);
  Future<void> signUpWithEmail(String name, String email, String password);

  /// Emails a link to choose a new password. The screen says the same thing whether or not the address has an account.
  Future<void> sendPasswordReset(String email);

  /// Starts phone sign-in (Nigerian numbers in E.164, e.g. +2348012345678). Returns a verification id.
  Future<String> startPhoneSignIn(String phoneNumber);

  /// Checks the code from the text message. A guest keeps their uid (the number is added to them), so their orders,
  /// wallet and points stay theirs; when the number already has an account, signs in to that one instead.
  Future<LinkOutcome> confirmPhoneCode(String verificationId, String smsCode);

  /// Sign in with a Google account ("Continue with Google", as on the website).
  ///
  /// The local sign-in emulator has no Google account chooser, so on the test server the screen asks which
  /// Google address to use and passes it as [testEmail]; [googleAsksForTestEmail] says when that is needed.
  Future<void> signInWithGoogle({String? testEmail});
  bool get googleAsksForTestEmail;

  /// Signs in a guest (Firebase anonymous sign-in): the customer app does this when nobody is signed in.
  Future<void> signInAnonymously();

  /// Saves a guest's account with Google: links the guest to the Google account so the uid stays. When that Google
  /// account already exists, signs in to it instead. [testEmail] as for [signInWithGoogle].
  Future<LinkOutcome> linkWithGoogle({String? testEmail});

  /// As [linkWithGoogle], with an Apple ID.
  Future<LinkOutcome> linkWithApple();
  Future<void> signOut();

  /// Runs first when someone signs out, while the server still knows them (see `PhoneNotices.leaving`).
  Future<void> Function()? beforeSignOut;
}

/// Connects [auth] to the local Firebase Auth emulator (local testing only).
///
/// Browser builds: while the app starts, the Firebase web SDK checks a remembered session with Google's servers,
/// and after that the emulator can no longer be attached. The app would then talk to production sign-in and
/// every sign-in would fail (found in the owner's browser preview: "Sign-in failed" after a page reload). So with
/// the emulator a browser build keeps its session for this page load only: reloading the page asks to sign in
/// again. A session remembered by an older build is dropped, and works again after one more reload.
Future<void> connectAuthEmulator(fb.FirebaseAuth auth, String host, {int port = 9099}) async {
  if (kIsWeb) {
    await auth.setPersistence(fb.Persistence.NONE);
    if (auth.currentUser != null) await auth.signOut();
  }
  // Exactly this address: the plugin would turn 127.0.0.1 into the Android emulator's 10.0.2.2, but on a phone with a
  // USB cable (`adb reverse`) it is this computer. `AppConfig` knows the emulator's address itself.
  await auth.useAuthEmulator(host, port, automaticHostMapping: false);
}

class FirebaseAuthRepository implements AuthRepository {
  FirebaseAuthRepository(this._auth, {this.usingEmulator = false, this.googleWebClientId = ''});
  final fb.FirebaseAuth _auth;

  /// See `AppConfig.googleWebClientId`: phones then use the native Google account picker.
  final String googleWebClientId;
  bool _googleReady = false;

  bool get _nativeGoogle => !kIsWeb && !usingEmulator && googleWebClientId.isNotEmpty;

  /// The phone's own Google account picker (Credential Manager): an ID token for Firebase, no browser page.
  Future<fb.AuthCredential> _nativeGoogleCredential() async {
    final google = GoogleSignIn.instance;
    if (!_googleReady) {
      await google.initialize(serverClientId: googleWebClientId);
      _googleReady = true;
    }
    final account = await google.authenticate();
    final idToken = account.authentication.idToken;
    if (idToken == null) {
      throw fb.FirebaseAuthException(code: 'missing-id-token', message: 'Google did not return a sign-in token');
    }
    return fb.GoogleAuthProvider.credential(idToken: idToken);
  }

  /// Connected to the local Auth emulator (local testing), not to Firebase.
  final bool usingEmulator;

  GmUser? _map(fb.User? u) {
    if (u == null) return null;
    // Right after a guest links Google or Apple, the name and email may only be on the provider's profile.
    String? fromProviders(String? Function(fb.UserInfo) field) {
      for (final info in u.providerData) {
        final value = field(info);
        if (value != null && value.isNotEmpty) return value;
      }
      return null;
    }

    return GmUser(
      uid: u.uid,
      email: u.email ?? fromProviders((i) => i.email),
      name: u.displayName ?? fromProviders((i) => i.displayName),
      phone: u.phoneNumber,
      isAnonymous: u.isAnonymous,
    );
  }

  @override
  Stream<GmUser?> authStateChanges() => _auth.idTokenChanges().map(_map);

  @override
  GmUser? get currentUser => _map(_auth.currentUser);

  @override
  Future<String?> idToken() async {
    final user = _auth.currentUser;
    if (user == null) return null;
    final signOuts = _signOuts;
    try {
      return await user.getIdToken();
    } on fb.FirebaseAuthException catch (e) {
      // The cached token ran out and Firebase would not renew it: the session ended elsewhere.
      if (!_sessionOver(e)) rethrow;
      await _ended(user, signOuts);
      return null;
    }
  }

  @override
  final sessionEnded = ValueNotifier<bool>(false);

  late final _recheck = SessionRecheck(_renewToken);

  /// Counts the user's own sign-outs: a session found over during or after one of them needs no explaining.
  int _signOuts = 0;
  bool _signingOut = false;

  @override
  Future<String?> recheckSession() => _recheck();

  Future<String?> _renewToken({required bool force}) async {
    final user = _auth.currentUser;
    if (user == null) return null;
    final signOuts = _signOuts;
    try {
      return await user.getIdToken(force);
    } on fb.FirebaseAuthException catch (e) {
      if (!_sessionOver(e)) rethrow; // no connection, too many requests...: the session may be fine
      await _ended(user, signOuts);
      return null;
    }
  }

  /// What Firebase answers when this phone's session is over for good: after a password change elsewhere, or when
  /// the account was deleted or switched off.
  static bool _sessionOver(fb.FirebaseAuthException e) =>
      const {'user-token-expired', 'invalid-user-token', 'user-not-found', 'user-disabled'}.contains(e.code);

  Future<void> _ended(fb.User user, int signOuts) async {
    if (signOuts != _signOuts || _signingOut) return; // they signed out themselves meanwhile
    if (!user.isAnonymous) sessionEnded.value = true; // first, so the screens shown after the sign-out find it
    if (_auth.currentUser?.uid == user.uid) await _auth.signOut(); // Firebase has usually done it already
  }

  @override
  Future<void> refreshToken() async => _auth.currentUser?.getIdToken(true);

  @override
  Future<void> signInWithEmail(String email, String password) => _auth.signInWithEmailAndPassword(email: email, password: password);

  @override
  Future<void> signUpWithEmail(String name, String email, String password) async {
    final guest = _auth.currentUser;
    if (guest != null && guest.isAnonymous) {
      // A guest creating an account keeps their uid, so the orders they placed as a guest stay theirs.
      final cred = await guest.linkWithCredential(fb.EmailAuthProvider.credential(email: email, password: password));
      await cred.user?.updateDisplayName(name);
      await cred.user?.getIdToken(true);
      return;
    }
    final cred = await _auth.createUserWithEmailAndPassword(email: email, password: password);
    await cred.user?.updateDisplayName(name);
  }

  @override
  Future<void> sendPasswordReset(String email) async {
    try {
      await _auth.sendPasswordResetEmail(email: email);
    } on fb.FirebaseAuthException catch (e) {
      if (e.code != 'user-not-found') rethrow; // whether an address has an account is not for the asker to know
    }
  }

  @override
  Future<String> startPhoneSignIn(String phoneNumber) {
    final completer = Completer<String>();
    _auth.verifyPhoneNumber(
      phoneNumber: phoneNumber,
      verificationCompleted: (credential) async {
        // Android read the message by itself, perhaps while the customer was still typing the code.
        try {
          await _linkCredential(credential);
          if (!completer.isCompleted) completer.complete('');
        } catch (e, stack) {
          if (!completer.isCompleted) completer.completeError(e, stack); // otherwise the code can still be typed
        }
      },
      verificationFailed: (e) {
        if (!completer.isCompleted) completer.completeError(e);
      },
      codeSent: (verificationId, _) {
        if (!completer.isCompleted) completer.complete(verificationId);
      },
      codeAutoRetrievalTimeout: (_) {},
    );
    return completer.future;
  }

  @override
  Future<LinkOutcome> confirmPhoneCode(String verificationId, String smsCode) =>
      _linkCredential(fb.PhoneAuthProvider.credential(verificationId: verificationId, smsCode: smsCode));

  @override
  bool get googleAsksForTestEmail => usingEmulator;

  /// The emulator accepts an unsigned ID token: the stand-in for Google's account chooser on the test server, on
  /// phones and in a browser alike (the emulator's own pop-up cannot open inside an embedded preview).
  static fb.AuthCredential _testGoogleCredential(String? testEmail) {
    final email = (testEmail ?? '').trim().toLowerCase();
    if (!email.contains('@')) throw ArgumentError.value(testEmail, 'testEmail', 'Enter a Google address');
    final token = jsonEncode({'sub': 'test-$email', 'email': email, 'email_verified': true, 'name': email.split('@').first});
    return fb.GoogleAuthProvider.credential(idToken: token);
  }

  Future<void> _signInWithProvider(fb.AuthProvider provider) async {
    if (kIsWeb) {
      await _auth.signInWithPopup(provider); // the provider's account chooser
    } else {
      await _auth.signInWithProvider(provider);
    }
  }

  @override
  Future<void> signInWithGoogle({String? testEmail}) async {
    if (usingEmulator) {
      await _auth.signInWithCredential(_testGoogleCredential(testEmail));
    } else if (_nativeGoogle) {
      await _auth.signInWithCredential(await _nativeGoogleCredential());
    } else {
      await _signInWithProvider(fb.GoogleAuthProvider());
    }
  }

  @override
  Future<void> signInAnonymously() => _auth.signInAnonymously();

  @override
  Future<LinkOutcome> linkWithGoogle({String? testEmail}) async {
    if (usingEmulator) return _linkCredential(_testGoogleCredential(testEmail));
    if (_nativeGoogle) return _linkCredential(await _nativeGoogleCredential());
    return _linkProvider(fb.GoogleAuthProvider());
  }

  @override
  Future<LinkOutcome> linkWithApple() => _linkProvider(fb.AppleAuthProvider());

  /// The provider account (or phone number) already belongs to another Yummy Chops user.
  static bool _alreadyInUse(fb.FirebaseAuthException e) =>
      e.code == 'credential-already-in-use' || e.code == 'email-already-in-use';

  Future<LinkOutcome> _linkCredential(fb.AuthCredential credential) async {
    final guest = _auth.currentUser;
    if (guest == null || !guest.isAnonymous) {
      await _auth.signInWithCredential(credential);
      return LinkOutcome.signedInToExisting;
    }
    try {
      await guest.linkWithCredential(credential);
    } on fb.FirebaseAuthException catch (e) {
      if (!_alreadyInUse(e)) rethrow;
      await _auth.signInWithCredential(e.credential ?? credential);
      return LinkOutcome.signedInToExisting;
    }
    await _linked();
    return LinkOutcome.linked;
  }

  Future<LinkOutcome> _linkProvider(fb.AuthProvider provider) async {
    final guest = _auth.currentUser;
    if (guest == null || !guest.isAnonymous) {
      await _signInWithProvider(provider);
      return LinkOutcome.signedInToExisting;
    }
    try {
      if (kIsWeb) {
        await guest.linkWithPopup(provider);
      } else {
        await guest.linkWithProvider(provider);
      }
    } on fb.FirebaseAuthException catch (e) {
      if (!_alreadyInUse(e)) rethrow;
      final credential = e.credential;
      if (credential != null) {
        await _auth.signInWithCredential(credential);
      } else {
        await _signInWithProvider(provider);
      }
      return LinkOutcome.signedInToExisting;
    }
    await _linked();
    return LinkOutcome.linked;
  }

  /// A fresh token after linking: the app hears about the new name and email (and the API sees the provider).
  Future<void> _linked() async {
    await _auth.currentUser?.reload();
    await _auth.currentUser?.getIdToken(true);
  }

  @override
  Future<void> Function()? beforeSignOut;

  @override
  Future<void> signOut() async {
    _signOuts++;
    _signingOut = true; // the server may refuse the last word to it: a customer who just deleted their account
    sessionEnded.value = false;
    try {
      await beforeSignOut?.call();
    } finally {
      _signingOut = false;
    }
    await _auth.signOut();
  }
}

/// One check of the session for all the requests the server refused together (a rider's home screen asks three
/// things every five seconds, and the customer app has two API clients), and no renewal of a token renewed in the
/// last minute: when the server refuses a brand-new token, a newer one will not help, so the token is just read
/// again. [renew] gets a token, a new one from Firebase when `force` is true; [clock] is for tests.
class SessionRecheck {
  SessionRecheck(this._renew, {DateTime Function()? clock}) : _now = clock ?? DateTime.now;
  final Future<String?> Function({required bool force}) _renew;
  final DateTime Function() _now;
  Future<String?>? _running;
  DateTime? _renewedAt;

  Future<String?> call() => _running ??= _check().whenComplete(() => _running = null);

  Future<String?> _check() async {
    final renewedAt = _renewedAt;
    final recent = renewedAt != null && _now().difference(renewedAt) < const Duration(minutes: 1);
    final token = await _renew(force: !recent);
    if (!recent && token != null) _renewedAt = _now();
    return token;
  }
}

/// Starts everything under it afresh when the signed-in user leaves: they sign out, or another account takes their
/// place. What the app keeps in memory (orders, addresses, wallet, cart, a rider's earnings and KYC) belongs to that
/// user and must not be shown to the next person on the same phone. Signing in keeps what a visitor already chose,
/// and so does a guest (anonymous user) signing in to an account: the guest's cart stays on the phone.
///
/// It goes above the app's `ProviderScope` in `main()`.
class PerUserScope extends StatefulWidget {
  const PerUserScope({super.key, required this.auth, required this.child});
  final AuthRepository auth;
  final Widget child;

  @override
  State<PerUserScope> createState() => _PerUserScopeState();
}

class _PerUserScopeState extends State<PerUserScope> {
  late final StreamSubscription<GmUser?> _changes;
  String? _uid;
  bool _guest = false;

  /// How many users have left since the app started: a new number is a new start for [PerUserScope.child].
  int _left = 0;

  @override
  void initState() {
    super.initState();
    _uid = widget.auth.currentUser?.uid;
    _guest = widget.auth.currentUser?.isAnonymous ?? false;
    _changes = widget.auth.authStateChanges().listen((user) {
      final left = _uid != null && _uid != user?.uid && !(_guest && user != null);
      _uid = user?.uid;
      _guest = user?.isAnonymous ?? false;
      if (left) setState(() => _left++);
    });
  }

  @override
  void dispose() {
    _changes.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => KeyedSubtree(key: ValueKey(_left), child: widget.child);
}

/// Why signing in or creating an account did not work, in words the person can act on.
String signInProblem(Object error) {
  var code = '';
  try {
    code = '${(error as dynamic).code}';
  } catch (_) {} // not one of Firebase's errors
  return switch (code) {
    'email-already-in-use' => 'That email already has an account. Sign in with it instead.',
    'weak-password' => 'Use a password of at least 6 characters.',
    'invalid-email' => 'Enter a valid email address.',
    'invalid-verification-code' => "That code isn't right. Check the text message and try again.",
    'session-expired' || 'code-expired' => 'That code has expired. Ask for a new one.',
    'too-many-requests' => 'Too many tries. Wait a few minutes, then try again.',
    'network-request-failed' => 'No internet connection. Check it and try again.',
    'user-disabled' => 'This account is switched off. Contact customer care.',
    _ => 'Sign-in failed. Please check your details and try again.',
  };
}

/// In-memory auth for tests and screenshots.
class FakeAuthRepository implements AuthRepository {
  FakeAuthRepository([GmUser? user]) : _user = user;
  GmUser? _user;
  final _controller = StreamController<GmUser?>.broadcast();

  /// The current user first, then every change. Subscribes to the changes at once, so a change made right after the
  /// first event (the app signing in a guest) is not missed.
  @override
  Stream<GmUser?> authStateChanges() {
    StreamSubscription<GmUser?>? changes;
    late final StreamController<GmUser?> out;
    out = StreamController<GmUser?>(
      sync: true,
      // Like Firebase, the first event comes a moment after listening; the changes follow without a gap.
      onListen: () => scheduleMicrotask(() {
        if (out.isClosed || !out.hasListener) return;
        changes = _controller.stream.listen(out.add);
        out.add(_user);
      }),
      onCancel: () => changes?.cancel(),
    );
    return out.stream;
  }

  @override
  GmUser? get currentUser => _user;

  @override
  Future<String?> idToken() async =>
      _user == null ? null : 'fake-token-${_user!.uid}${_renewed.contains(_user!.uid) ? '-renewed' : ''}';

  int tokenRefreshes = 0;

  /// What [recheckSession] finds: a renewed token by default (the same one each time, as within a minute of a
  /// renewal); with [sessionOver] the session ended elsewhere, so this fake signs out as Firebase does; with
  /// [recheckError] Firebase cannot be reached.
  bool sessionOver = false;
  Object? recheckError;
  int rechecks = 0;
  final _renewed = <String>{};

  @override
  final sessionEnded = ValueNotifier<bool>(false);

  @override
  Future<String?> recheckSession() async {
    rechecks++;
    final error = recheckError;
    if (error != null) throw error;
    final user = _user;
    if (user == null) return null;
    if (sessionOver) {
      if (!user.isAnonymous) sessionEnded.value = true;
      _user = null;
      _controller.add(null);
      return null;
    }
    _renewed.add(user.uid);
    return idToken();
  }

  @override
  Future<void> refreshToken() async => tokenRefreshes++;

  @override
  Future<void> signInWithEmail(String email, String password) async {
    if (password.length < 6) throw Exception('Invalid credentials');
    _user = GmUser(uid: 'u-$email', email: email);
    _controller.add(_user);
  }

  @override
  Future<void> signUpWithEmail(String name, String email, String password) async {
    if (password.length < 6) throw Exception('Weak password');
    final guest = _user;
    _user = GmUser(uid: guest != null && guest.isAnonymous ? guest.uid : 'u-$email', email: email, name: name);
    _controller.add(_user);
  }

  /// Addresses a password link was asked for.
  final passwordResets = <String>[];

  @override
  Future<void> sendPasswordReset(String email) async => passwordResets.add(email);

  @override
  bool googleAsksForTestEmail = false;

  @override
  Future<void> signInWithGoogle({String? testEmail}) async {
    final email = testEmail ?? 'google.user@example.com';
    _user = GmUser(uid: 'u-$email', email: email, name: email.split('@').first);
    _controller.add(_user);
  }

  /// Set to make [signInAnonymously] fail (no network), as a test needs.
  Object? anonymousSignInError;
  int anonymousSignIns = 0;

  /// Google/Apple addresses and phone numbers that already have an account: linking a guest to one signs in to it
  /// instead.
  final Set<String> existingAccounts = {};

  @override
  Future<void> signInAnonymously() async {
    final error = anonymousSignInError;
    if (error != null) throw error;
    anonymousSignIns++;
    _user = GmUser(uid: 'guest-$anonymousSignIns', isAnonymous: true);
    _controller.add(_user);
  }

  Future<LinkOutcome> _link(String email) async {
    final guest = _user;
    final name = email.split('@').first;
    if (guest != null && guest.isAnonymous && !existingAccounts.contains(email)) {
      _user = GmUser(uid: guest.uid, email: email, name: name);
      _controller.add(_user);
      return LinkOutcome.linked;
    }
    _user = GmUser(uid: 'u-$email', email: email, name: name);
    _controller.add(_user);
    return LinkOutcome.signedInToExisting;
  }

  @override
  Future<LinkOutcome> linkWithGoogle({String? testEmail}) => _link(testEmail ?? 'google.user@example.com');

  @override
  Future<LinkOutcome> linkWithApple() => _link('apple.user@privaterelay.appleid.com');

  @override
  Future<String> startPhoneSignIn(String phoneNumber) async => 'verification-$phoneNumber';

  @override
  Future<LinkOutcome> confirmPhoneCode(String verificationId, String smsCode) async {
    final phone = verificationId.split('-').last;
    final guest = _user;
    final keeps = guest != null && guest.isAnonymous && !existingAccounts.contains(phone);
    _user = GmUser(uid: keeps ? guest.uid : 'u-$phone', phone: phone);
    _controller.add(_user);
    return keeps ? LinkOutcome.linked : LinkOutcome.signedInToExisting;
  }

  @override
  Future<void> Function()? beforeSignOut;

  @override
  Future<void> signOut() async {
    sessionEnded.value = false;
    final last = beforeSignOut;
    if (last != null) await last();
    _user = null;
    _controller.add(null);
  }
}
