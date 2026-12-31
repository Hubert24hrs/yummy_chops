import 'dart:async';
import 'dart:convert';

import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:flutter/foundation.dart' show ValueNotifier, kIsWeb;
import 'package:flutter/widgets.dart';
import 'package:google_sign_in/google_sign_in.dart';

/// A way to sign in to an account. Somebody with two of them still gets in when one is lost.
enum SignInWay { email, phone, google, apple }

class GmUser {
  const GmUser({
    required this.uid,
    this.email,
    this.name,
    this.phone,
    this.isAnonymous = false,
    this.ways = const {},
    this.emailConfirmed = false,
  });
  final String uid;
  final String? email;
  final String? name;
  final String? phone;

  /// A guest: the app signed in quietly (Firebase anonymous sign-in) so the customer can order without an account.
  /// Saving the account (Google or Apple in Profile) links this same user, so the uid and its orders stay.
  final bool isAnonymous;

  /// How they can sign in to this account; none for a guest.
  final Set<SignInWay> ways;

  /// They opened the link that was sent to [email] (an address that comes from Google or Apple needs none).
  final bool emailConfirmed;
}

/// What happened when a guest saved their account with Google, Apple or a phone number.
enum LinkOutcome {
  /// The guest became that account: same uid, so their orders stay.
  linked,

  /// That account already existed, so the phone signed in to it instead. The cart stays on the phone; orders made as
  /// the guest stay with the guest.
  signedInToExisting,
}

/// Nobody has an account with this number or Google address yet (see [FirebaseAuthRepository.knownAccountsOnly]).
class NoSuchAccount implements Exception {
  const NoSuchAccount();

  /// Read by [signInProblem], like the codes of Firebase's own errors.
  String get code => 'no-such-account';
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

  /// Starts phone sign-in (Nigerian numbers in E.164, e.g. +2348012345678). Returns a verification id; an empty one when
  /// the phone read the message by itself and nobody has to type the code. Asked again for the same number, it sends the
  /// code again.
  Future<String> startPhoneSignIn(String phoneNumber);

  /// Checks the code from the text message. A guest keeps their uid (the number is added to them), so their orders
  /// and points stay theirs; when the number already has an account, signs in to that one instead.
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

  /// Adds another way to sign in to the account of whoever is signed in: they stay who they are. A number, a Google
  /// account or an address of somebody else's account is an error ([addWayProblem] has the words). For a number
  /// [startAddingPhone] sends the code (as [startPhoneSignIn] does) and [addPhone] checks it.
  Future<String> startAddingPhone(String phoneNumber);
  Future<void> addPhone(String verificationId, String smsCode);
  Future<void> addGoogle({String? testEmail});
  Future<void> addEmail(String email, String password);

  /// The name that shops, riders and the friends of a group order read. A guest can have one as well.
  Future<void> rename(String name);

  /// Emails a link to the account's own address: opening it confirms the address ([GmUser.emailConfirmed]).
  Future<void> sendEmailConfirmation();

  /// Asks Firebase what the account looks like now, for example after they opened that link.
  Future<void> reloadAccount();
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
  FirebaseAuthRepository(
    this._auth, {
    this.usingEmulator = false,
    this.googleWebClientId = '',
    this.knownAccountsOnly = false,
  });
  final fb.FirebaseAuth _auth;

  /// Signing in with a number or with Google makes no account: it is a [NoSuchAccount] error. For the rider app, where
  /// people sign up first. Firebase makes an account for every number it does not know, and that empty account would keep
  /// the number: its owner could never add it to their real one. So it is deleted at once, before the app hears of it.
  final bool knownAccountsOnly;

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
      ways: {for (final info in u.providerData) ?_ways[info.providerId]},
      emailConfirmed: u.emailVerified,
    );
  }

  static const _ways = {
    'password': SignInWay.email,
    'phone': SignInWay.phone,
    'google.com': SignInWay.google,
    'apple.com': SignInWay.apple,
  };

  @override
  Stream<GmUser?> authStateChanges() => knownAccountsOnly
      ? _auth.idTokenChanges().asyncMap((_) async {
          await _checking;
          return currentUser;
        })
      : _auth.idTokenChanges().map(_map);

  @override
  GmUser? get currentUser => _checking == null ? _map(_auth.currentUser) : null;

  /// Runs while [_signIn] finds out whether somebody has this account: until then nobody is signed in.
  Future<void>? _checking;

  Future<void> _signIn(Future<fb.UserCredential> Function() signIn) async {
    if (!knownAccountsOnly) {
      await signIn();
      return;
    }
    while (_checking != null) {
      await _checking; // the phone read the message just as the code was typed
    }
    final checked = Completer<void>();
    _checking = checked.future;
    try {
      final credential = await signIn();
      if (credential.additionalUserInfo?.isNewUser ?? false) {
        try {
          await credential.user?.delete();
        } catch (_) {
          // The connection was lost just now: the empty account stays.
        }
        await _auth.signOut();
        throw const NoSuchAccount();
      }
    } finally {
      _checking = null;
      checked.complete();
    }
  }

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
  Future<String> startPhoneSignIn(String phoneNumber) => _sendCode(phoneNumber, _linkCredential);

  /// By number, what Android wants to see before it sends a message to the same number again.
  final _sendAgain = <String, int>{};

  Future<String> _sendCode(String phoneNumber, Future<void> Function(fb.AuthCredential credential) use) {
    final completer = Completer<String>();
    final before = _auth.currentUser;
    final guest = before?.isAnonymous ?? false;
    _auth.verifyPhoneNumber(
      phoneNumber: phoneNumber,
      forceResendingToken: _sendAgain[phoneNumber],
      verificationCompleted: (credential) async {
        // Android read the message by itself, perhaps while the customer was still typing the code. Whoever has signed in
        // another way since stays there.
        final now = _auth.currentUser;
        if (now?.uid != before?.uid || (guest && !now!.isAnonymous)) return;
        try {
          await use(credential);
          if (!completer.isCompleted) completer.complete('');
        } catch (e, stack) {
          if (!completer.isCompleted) completer.completeError(e, stack); // otherwise the code can still be typed
        }
      },
      verificationFailed: (e) {
        if (!completer.isCompleted) completer.completeError(e);
      },
      codeSent: (verificationId, again) {
        if (again != null) _sendAgain[phoneNumber] = again;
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

  Future<fb.UserCredential> _signInWithProvider(fb.AuthProvider provider) => kIsWeb
      ? _auth.signInWithPopup(provider) // the provider's account chooser
      : _auth.signInWithProvider(provider);

  @override
  Future<void> signInWithGoogle({String? testEmail}) async {
    if (usingEmulator || _nativeGoogle) {
      final credential = await _googleCredential(testEmail);
      await _signIn(() => _auth.signInWithCredential(credential));
    } else {
      await _signIn(() => _signInWithProvider(fb.GoogleAuthProvider()));
    }
  }

  Future<fb.AuthCredential> _googleCredential(String? testEmail) async =>
      usingEmulator ? _testGoogleCredential(testEmail) : await _nativeGoogleCredential();

  @override
  Future<void> signInAnonymously() => _auth.signInAnonymously();

  @override
  Future<LinkOutcome> linkWithGoogle({String? testEmail}) async {
    if (usingEmulator || _nativeGoogle) return _linkCredential(await _googleCredential(testEmail));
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
      await _signIn(() => _auth.signInWithCredential(credential));
      return LinkOutcome.signedInToExisting;
    }
    try {
      await guest.linkWithCredential(credential);
    } on fb.FirebaseAuthException catch (e) {
      if (!_alreadyInUse(e)) rethrow;
      await _auth.signInWithCredential(e.credential ?? credential);
      return LinkOutcome.signedInToExisting;
    }
    await reloadAccount();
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
    await reloadAccount();
    return LinkOutcome.linked;
  }

  /// With a fresh token: after linking, the app hears about the new name and email (and the API sees the provider).
  @override
  Future<void> reloadAccount() async {
    await _auth.currentUser?.reload();
    await _auth.currentUser?.getIdToken(true);
  }

  @override
  Future<String> startAddingPhone(String phoneNumber) => _sendCode(phoneNumber, _add);

  @override
  Future<void> addPhone(String verificationId, String smsCode) =>
      _add(fb.PhoneAuthProvider.credential(verificationId: verificationId, smsCode: smsCode));

  @override
  Future<void> addGoogle({String? testEmail}) async {
    if (usingEmulator || _nativeGoogle) return _add(await _googleCredential(testEmail));
    final user = _auth.currentUser;
    final provider = fb.GoogleAuthProvider();
    await (kIsWeb ? user?.linkWithPopup(provider) : user?.linkWithProvider(provider));
    await reloadAccount();
  }

  @override
  Future<void> addEmail(String email, String password) =>
      _add(fb.EmailAuthProvider.credential(email: email, password: password));

  Future<void> _add(fb.AuthCredential credential) async {
    await _auth.currentUser?.linkWithCredential(credential);
    await reloadAccount();
  }

  @override
  Future<void> rename(String name) async {
    await _auth.currentUser?.updateDisplayName(name);
    await reloadAccount();
  }

  @override
  Future<void> sendEmailConfirmation() async => _auth.currentUser?.sendEmailVerification();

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
/// place. What the app keeps in memory (orders, addresses, cart, a rider's earnings and KYC) belongs to that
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

String _problemCode(Object error) {
  try {
    final code = (error as dynamic).code;
    return code is Enum ? code.name : '$code';
  } catch (_) {
    return ''; // not one of Firebase's or Google's errors
  }
}

/// They closed Google's list of accounts, or the page of the sign-in, themselves: nothing went wrong, so nothing is said.
bool signInCancelled(Object error) => const {
      'canceled', 'cancelled', 'web-context-canceled', 'web-context-cancelled', 'popup-closed-by-user', //
      'cancelled-popup-request', 'user-cancelled', 'sign_in_canceled',
    }.contains(_problemCode(error));

/// Why signing in or creating an account did not work, in words the person can act on. [way]: what they tried.
String signInProblem(Object error, {SignInWay way = SignInWay.email}) =>
    _problem(error, way) ??
    (way == SignInWay.google
        ? "Signing in with Google didn't work. Try again, or sign in another way."
        : 'Sign-in failed. Please check your details and try again.');

/// Why another way to sign in could not be added to their account.
String addWayProblem(Object error, SignInWay way) => switch (_problemCode(error)) {
      'credential-already-in-use' || 'email-already-in-use' || 'account-exists-with-different-credential' => switch (way) {
          SignInWay.phone => 'This phone number already belongs to another Yummy Chops account. Use another number.',
          SignInWay.google => 'This Google account already belongs to another Yummy Chops account. Choose another one.',
          SignInWay.apple => 'This Apple ID already belongs to another Yummy Chops account. Choose another one.',
          SignInWay.email => 'This email already belongs to another Yummy Chops account. Use another one.',
        },
      'provider-already-linked' => 'You can already sign in this way.',
      'requires-recent-login' => 'To keep your account safe: sign out, sign in again and then add it.',
      _ => _problem(error, way) ?? "We couldn't add it. Please try again.",
    };

String? _problem(Object error, SignInWay way) => switch (_problemCode(error)) {
      'email-already-in-use' => 'That email already has an account. Sign in with it instead.',
      'account-exists-with-different-credential' => 'That email already has an account. Sign in the way you did before.',
      'weak-password' => 'Use a password of at least 6 characters.',
      'invalid-email' => 'Enter a valid email address.',
      'wrong-password' || 'user-not-found' || 'invalid-login-credentials' => _wrongPassword,
      'invalid-credential' when way == SignInWay.email => _wrongPassword,
      'invalid-phone-number' || 'missing-phone-number' => 'Enter a valid Nigerian mobile number',
      'invalid-verification-code' ||
      'missing-verification-code' =>
        "That code isn't right. Check the text message and try again.",
      'session-expired' ||
      'code-expired' ||
      'invalid-verification-id' ||
      'missing-verification-id' =>
        'That code has expired. Ask for a new one.',
      'too-many-requests' => 'Too many tries. Wait a few minutes, then try again.',
      'quota-exceeded' => "We can't send more text messages right now. Try again later, or sign in another way.",
      'app-not-authorized' ||
      'captcha-check-failed' ||
      'invalid-app-credential' ||
      'missing-client-identifier' =>
        "We couldn't send a text message to this phone. Please sign in another way.",
      'operation-not-allowed' => 'This way to sign in is not open yet. Please use another one.',
      'network-request-failed' => 'No internet connection. Check it and try again.',
      'user-disabled' => 'This account is switched off. Contact customer care.',
      'no-such-account' => switch (way) {
          SignInWay.phone => 'No account has this phone number yet. Sign in the way you did before, then add your number.',
          SignInWay.google => 'No account has this Google address yet. Sign in the way you did before, then add Google.',
          _ => 'There is no account like this yet. Sign in the way you did before.',
        },
      _ => null,
    };

const _wrongPassword = "The email or the password isn't right. Check both and try again.";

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

  /// Signing in, sending a code and adding a way fail with this as long as it is set.
  Object? signInError;
  void _mayFail() {
    final error = signInError;
    if (error != null) throw error;
  }

  @override
  Future<void> signInWithEmail(String email, String password) async {
    _mayFail();
    if (password.length < 6) throw Exception('Invalid credentials');
    _user = GmUser(uid: 'u-$email', email: email, ways: const {SignInWay.email});
    _controller.add(_user);
  }

  @override
  Future<void> signUpWithEmail(String name, String email, String password) async {
    if (password.length < 6) throw Exception('Weak password');
    final guest = _user;
    _user = GmUser(
      uid: guest != null && guest.isAnonymous ? guest.uid : 'u-$email',
      email: email,
      name: name,
      ways: const {SignInWay.email},
    );
    _controller.add(_user);
  }

  /// Addresses a password link was asked for.
  final passwordResets = <String>[];

  @override
  Future<void> sendPasswordReset(String email) async => passwordResets.add(email);

  @override
  bool googleAsksForTestEmail = false;

  /// As [FirebaseAuthRepository.knownAccountsOnly]: with a number or Google only [existingAccounts] can sign in.
  bool knownAccountsOnly = false;

  @override
  Future<void> signInWithGoogle({String? testEmail}) async {
    _mayFail();
    final email = testEmail ?? 'google.user@example.com';
    if (knownAccountsOnly && !existingAccounts.contains(email)) throw const NoSuchAccount();
    _user = _google('u-$email', email);
    _controller.add(_user);
  }

  static GmUser _google(String uid, String email) => GmUser(
        uid: uid,
        email: email,
        name: email.split('@').first,
        ways: const {SignInWay.google},
        emailConfirmed: true,
      );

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
    _mayFail();
    final guest = _user;
    if (guest != null && guest.isAnonymous && !existingAccounts.contains(email)) {
      _user = _google(guest.uid, email);
      _controller.add(_user);
      return LinkOutcome.linked;
    }
    _user = _google('u-$email', email);
    _controller.add(_user);
    return LinkOutcome.signedInToExisting;
  }

  @override
  Future<LinkOutcome> linkWithGoogle({String? testEmail}) => _link(testEmail ?? 'google.user@example.com');

  @override
  Future<LinkOutcome> linkWithApple() => _link('apple.user@privaterelay.appleid.com');

  /// The numbers a code was sent to: one entry for each message.
  final codesSent = <String>[];

  @override
  Future<String> startPhoneSignIn(String phoneNumber) async {
    _mayFail();
    codesSent.add(phoneNumber);
    return 'verification-$phoneNumber';
  }

  @override
  Future<LinkOutcome> confirmPhoneCode(String verificationId, String smsCode) async {
    _mayFail();
    final phone = verificationId.split('-').last;
    if (knownAccountsOnly && !existingAccounts.contains(phone)) throw const NoSuchAccount();
    final guest = _user;
    final keeps = guest != null && guest.isAnonymous && !existingAccounts.contains(phone);
    _user = GmUser(uid: keeps ? guest.uid : 'u-$phone', phone: phone, ways: const {SignInWay.phone});
    _controller.add(_user);
    return keeps ? LinkOutcome.linked : LinkOutcome.signedInToExisting;
  }

  void _add(SignInWay way, String what) {
    _mayFail();
    if (existingAccounts.contains(what)) throw fb.FirebaseAuthException(code: 'credential-already-in-use');
    final user = _user!;
    _user = GmUser(
      uid: user.uid,
      email: way == SignInWay.phone ? user.email : user.email ?? what,
      name: user.name,
      phone: way == SignInWay.phone ? what : user.phone,
      ways: {...user.ways, way},
      emailConfirmed: user.emailConfirmed || way == SignInWay.google,
    );
    _controller.add(_user);
  }

  @override
  Future<String> startAddingPhone(String phoneNumber) => startPhoneSignIn(phoneNumber);

  @override
  Future<void> addPhone(String verificationId, String smsCode) async =>
      _add(SignInWay.phone, verificationId.split('-').last);

  @override
  Future<void> addGoogle({String? testEmail}) async => _add(SignInWay.google, testEmail ?? 'google.user@example.com');

  @override
  Future<void> addEmail(String email, String password) async => _add(SignInWay.email, email);

  @override
  Future<void> rename(String name) async {
    _mayFail();
    final user = _user;
    if (user == null) return;
    _user = GmUser(
      uid: user.uid,
      email: user.email,
      name: name,
      phone: user.phone,
      isAnonymous: user.isAnonymous,
      ways: user.ways,
      emailConfirmed: user.emailConfirmed,
    );
    _controller.add(_user);
  }

  int confirmationsSent = 0;

  /// They opened the link of [sendEmailConfirmation]: [reloadAccount] finds the address confirmed.
  bool linkOpened = false;

  @override
  Future<void> sendEmailConfirmation() async {
    _mayFail();
    confirmationsSent++;
  }

  @override
  Future<void> reloadAccount() async {
    final user = _user;
    if (user == null || !linkOpened) return;
    _user = GmUser(
      uid: user.uid,
      email: user.email,
      name: user.name,
      phone: user.phone,
      ways: user.ways,
      emailConfirmed: true,
    );
    _controller.add(_user);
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
