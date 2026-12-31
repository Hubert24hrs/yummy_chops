import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// Signing in by phone while using the app as a guest: the number is added to the guest, whose orders and points stay
/// theirs. (It used to sign in to a new, empty account and leave them all behind.)

class _Credential extends Fake implements fb.UserCredential {
  _Credential([this.user, bool isNew = false]) : additionalUserInfo = fb.AdditionalUserInfo(isNewUser: isNew);
  @override
  final fb.User? user;
  @override
  final fb.AdditionalUserInfo additionalUserInfo;
}

class _User extends Fake implements fb.User {
  _User(this.uid, {this.isAnonymous = false});
  @override
  final String uid;
  @override
  bool isAnonymous;
  @override
  final String? email = null;
  @override
  final String? displayName = null;
  @override
  final String? phoneNumber = null;
  @override
  bool emailVerified = false;
  @override
  List<fb.UserInfo> providerData = const [];
  final linked = <fb.AuthCredential>[];
  fb.FirebaseAuthException? linkError;
  int deleted = 0, confirmations = 0;
  Object? deleteError;

  @override
  Future<fb.UserCredential> linkWithCredential(fb.AuthCredential credential) async {
    linked.add(credential);
    final error = linkError;
    if (error != null) throw error;
    isAnonymous = false;
    return _Credential();
  }

  @override
  Future<void> delete() async {
    final error = deleteError;
    if (error != null) throw error;
    deleted++;
  }

  @override
  Future<void> sendEmailVerification([fb.ActionCodeSettings? settings]) async => confirmations++;
  @override
  Future<void> reload() async {}
  @override
  Future<String> getIdToken([bool forceRefresh = false]) async => 'token';
}

class _Auth extends Fake implements fb.FirebaseAuth {
  _Auth(this.currentUser);
  @override
  _User? currentUser;
  final signedIn = <fb.AuthCredential>[];

  /// The phone reads the text message by itself (Android), before the code is typed.
  bool readsTheMessage = false;

  /// Nobody has the number yet: Firebase makes an account for it.
  bool makesAnAccount = false;
  Object? deleteError;
  int signOuts = 0;
  Completer<void>? slow;
  final _changes = StreamController<fb.User?>.broadcast(sync: true);

  /// What each message was asked for with: null the first time.
  final asked = <int?>[];
  fb.PhoneVerificationCompleted? readsLater;

  @override
  Stream<fb.User?> idTokenChanges() async* {
    yield currentUser;
    yield* _changes.stream;
  }

  @override
  Future<fb.UserCredential> signInWithCredential(fb.AuthCredential credential) async {
    signedIn.add(credential);
    currentUser = _User(makesAnAccount ? 'new' : 'existing')..deleteError = deleteError;
    _changes.add(currentUser);
    await slow?.future;
    return _Credential(currentUser, makesAnAccount);
  }

  @override
  Future<void> signOut() async {
    signOuts++;
    currentUser = null;
    _changes.add(null);
  }

  @override
  Future<void> verifyPhoneNumber({
    String? phoneNumber,
    fb.PhoneMultiFactorInfo? multiFactorInfo,
    required fb.PhoneVerificationCompleted verificationCompleted,
    required fb.PhoneVerificationFailed verificationFailed,
    required fb.PhoneCodeSent codeSent,
    required fb.PhoneCodeAutoRetrievalTimeout codeAutoRetrievalTimeout,
    String? autoRetrievedSmsCodeForTesting,
    Duration timeout = const Duration(seconds: 30),
    int? forceResendingToken,
    fb.MultiFactorSession? multiFactorSession,
  }) async {
    asked.add(forceResendingToken);
    readsLater = verificationCompleted;
    if (readsTheMessage) {
      verificationCompleted(fb.PhoneAuthProvider.credential(verificationId: 'v1', smsCode: '123456'));
    } else {
      codeSent('v${asked.length}', 70 + asked.length);
    }
  }
}

class _Way extends Fake implements fb.UserInfo {
  _Way(this.providerId);
  @override
  final String providerId;
  @override
  final String? email = null;
  @override
  final String? displayName = null;
}

fb.AuthCredential _sms() => fb.PhoneAuthProvider.credential(verificationId: 'v1', smsCode: '123456');

void main() {
  test('a guest keeps their account: the number is added to it', () async {
    final auth = _Auth(_User('guest-1', isAnonymous: true));
    final repo = FirebaseAuthRepository(auth);
    final id = await repo.startPhoneSignIn('+2348030000000');
    final outcome = await repo.confirmPhoneCode(id, '123456');
    expect(auth.signedIn, isEmpty);
    expect(auth.currentUser?.uid, 'guest-1');
    expect(auth.currentUser?.linked, hasLength(1));
    expect(outcome, LinkOutcome.linked);
  });

  test('so does one whose phone reads the message by itself', () async {
    final auth = _Auth(_User('guest-1', isAnonymous: true))..readsTheMessage = true;
    expect(await FirebaseAuthRepository(auth).startPhoneSignIn('+2348030000000'), '');
    expect(auth.signedIn, isEmpty);
    expect(auth.currentUser?.linked, hasLength(1));
  });

  test('a number that already has an account signs in to that account', () async {
    final again = fb.PhoneAuthProvider.credential(verificationId: 'v2', smsCode: '654321');
    final guest = _User('guest-1', isAnonymous: true)
      ..linkError = fb.FirebaseAuthException(code: 'credential-already-in-use', credential: again);
    final auth = _Auth(guest);
    final outcome = await FirebaseAuthRepository(auth).confirmPhoneCode('v1', '123456');
    expect(auth.signedIn, [again], reason: 'a code from a message works once: Firebase hands back a new credential');
    expect(outcome, LinkOutcome.signedInToExisting);
  });

  test('a wrong code is an error, and the guest stays a guest', () async {
    final guest = _User('guest-1', isAnonymous: true)..linkError = fb.FirebaseAuthException(code: 'invalid-verification-code');
    final auth = _Auth(guest);
    await expectLater(FirebaseAuthRepository(auth).confirmPhoneCode('v1', '000000'), throwsA(isA<fb.FirebaseAuthException>()));
    expect(auth.signedIn, isEmpty);
    expect(auth.currentUser?.uid, 'guest-1');
  });

  test('with nobody signed in, it signs in', () async {
    final auth = _Auth(null);
    await FirebaseAuthRepository(auth).confirmPhoneCode('v1', '123456');
    expect(auth.signedIn, hasLength(1));
  });

  test('the code is really sent again to the same number, and to another one as if for the first time', () async {
    final auth = _Auth(null);
    final repo = FirebaseAuthRepository(auth);
    expect(await repo.startPhoneSignIn('+2348030000000'), 'v1');
    expect(await repo.startPhoneSignIn('+2348030000000'), 'v2');
    await repo.startPhoneSignIn('+2348039999999');
    expect(auth.asked, [null, 71, null], reason: 'without what Android gave us the first time it sends nothing');
  });

  test('a message that the phone reads later does not move somebody who has signed in another way since', () async {
    final auth = _Auth(null);
    await FirebaseAuthRepository(auth).startPhoneSignIn('+2348030000000');
    auth.currentUser = _User('ada'); // with an email and a password meanwhile
    auth.readsLater!(fb.PhoneAuthProvider.credential(verificationId: 'v1', smsCode: '123456'));
    await pumpEventQueue();
    expect(auth.signedIn, isEmpty);

    final guest = _User('guest-1', isAnonymous: true);
    auth.currentUser = guest;
    await FirebaseAuthRepository(auth).startPhoneSignIn('+2348030000000');
    guest.isAnonymous = false; // saved with Google meanwhile
    auth.readsLater!(fb.PhoneAuthProvider.credential(verificationId: 'v1', smsCode: '123456'));
    await pumpEventQueue();
    expect((auth.signedIn.length, guest.linked.length), (0, 0));
  });

  group('known accounts only (the rider app)', () {
    test('a number nobody has: the account Firebase made for it goes at once, and the app never sees it', () async {
      final auth = _Auth(null)..makesAnAccount = true;
      final repo = FirebaseAuthRepository(auth, knownAccountsOnly: true);
      final seen = <String?>[];
      final sub = repo.authStateChanges().listen((user) => seen.add(user?.uid));
      addTearDown(sub.cancel);
      await pumpEventQueue();
      auth.slow = Completer();
      final signIn = repo.confirmPhoneCode('v1', '123456');
      final refused = expectLater(signIn, throwsA(isA<NoSuchAccount>()));
      await pumpEventQueue();
      final made = auth.currentUser!;
      expect(repo.currentUser, isNull, reason: 'nobody is signed in before we know that this account is theirs');
      auth.slow!.complete();
      await refused;
      await pumpEventQueue();
      expect((made.deleted, auth.signOuts, repo.currentUser), (1, 1, null));
      expect(seen, everyElement(isNull));
      expect(repo.sessionEnded.value, isFalse, reason: 'nothing of theirs ended');
    });

    test('also when the phone reads the message by itself, and when the account could not be deleted', () async {
      final auth = _Auth(null)
        ..makesAnAccount = true
        ..deleteError = fb.FirebaseAuthException(code: 'network-request-failed')
        ..readsTheMessage = true;
      await expectLater(
        FirebaseAuthRepository(auth, knownAccountsOnly: true).startPhoneSignIn('+2348030000000'),
        throwsA(isA<NoSuchAccount>()),
      );
      expect(auth.signOuts, 1);
    });

    test('Google as well', () async {
      final auth = _Auth(null)..makesAnAccount = true;
      final repo = FirebaseAuthRepository(auth, usingEmulator: true, knownAccountsOnly: true);
      await expectLater(repo.signInWithGoogle(testEmail: 'ada@gmail.com'), throwsA(isA<NoSuchAccount>()));
      expect(auth.currentUser, isNull);
    });

    test('a number somebody has signs in, and the app hears of it', () async {
      final auth = _Auth(null);
      final repo = FirebaseAuthRepository(auth, knownAccountsOnly: true);
      final seen = <String?>[];
      final sub = repo.authStateChanges().listen((user) => seen.add(user?.uid));
      addTearDown(sub.cancel);
      await pumpEventQueue();
      expect(await repo.confirmPhoneCode('v1', '123456'), LinkOutcome.signedInToExisting);
      await pumpEventQueue();
      expect(repo.currentUser?.uid, 'existing');
      expect(seen, [null, 'existing']);
    });

    test('a wrong code leaves everything as it was', () async {
      final auth = _FailingAuth();
      final repo = FirebaseAuthRepository(auth, knownAccountsOnly: true);
      await expectLater(repo.confirmPhoneCode('v1', '000000'), throwsA(isA<fb.FirebaseAuthException>()));
      expect(auth.signOuts, 0);
      auth.currentUser = _User('ada');
      expect(repo.currentUser?.uid, 'ada', reason: 'the check is over');
    });
  });

  group('another way to sign in', () {
    test('is added to the account they are in, never a sign-in to another one', () async {
      final ada = _User('ada');
      final auth = _Auth(ada);
      final repo = FirebaseAuthRepository(auth, usingEmulator: true, knownAccountsOnly: true);
      await repo.addPhone(await repo.startAddingPhone('+2348030000000'), '123456');
      await repo.addGoogle(testEmail: 'ada@gmail.com');
      await repo.addEmail('ada@example.com', 'secret-123');
      await repo.sendEmailConfirmation();
      expect(ada.linked.map((c) => c.providerId), ['phone', 'google.com', 'password']);
      expect((auth.signedIn.length, auth.currentUser?.uid, ada.confirmations), (0, 'ada', 1));
    });

    test('a number of another account is an error: they stay who they are', () async {
      final ada = _User('ada')
        ..linkError = fb.FirebaseAuthException(code: 'credential-already-in-use', credential: _sms());
      final auth = _Auth(ada)..readsTheMessage = true;
      await expectLater(
        FirebaseAuthRepository(auth).startAddingPhone('+2348030000000'),
        throwsA(isA<fb.FirebaseAuthException>()),
      );
      expect((auth.signedIn.length, auth.currentUser?.uid), (0, 'ada'));
    });

    test('an account says which ways it has, and whether its address is confirmed', () {
      final ada = _User('ada')
        ..emailVerified = true
        ..providerData = [_Way('password'), _Way('google.com'), _Way('something.new')];
      final user = FirebaseAuthRepository(_Auth(ada)).currentUser!;
      expect(user.ways, {SignInWay.email, SignInWay.google});
      expect(user.emailConfirmed, isTrue);
    });
  });

  group('in words', () {
    String words(String code, [SignInWay way = SignInWay.email]) =>
        signInProblem(fb.FirebaseAuthException(code: code), way: way);

    test('every error of Firebase says what to do', () {
      expect(words('invalid-verification-code'), "That code isn't right. Check the text message and try again.");
      expect(words('session-expired'), 'That code has expired. Ask for a new one.');
      expect(words('too-many-requests'), 'Too many tries. Wait a few minutes, then try again.');
      expect(words('network-request-failed'), 'No internet connection. Check it and try again.');
      expect(words('invalid-phone-number', SignInWay.phone), 'Enter a valid Nigerian mobile number');
      expect(words('quota-exceeded', SignInWay.phone), startsWith("We can't send more text messages right now."));
      for (final code in ['wrong-password', 'user-not-found', 'invalid-credential', 'invalid-login-credentials']) {
        expect(words(code), "The email or the password isn't right. Check both and try again.");
      }
      expect(words('invalid-credential', SignInWay.google), startsWith("Signing in with Google didn't work."));
      expect(words('something-new'), 'Sign-in failed. Please check your details and try again.');
      expect(signInProblem(Exception('no code')), 'Sign-in failed. Please check your details and try again.');
      expect(signInProblem(const NoSuchAccount(), way: SignInWay.phone), startsWith('No account has this phone number yet.'));
    });

    test('adding a way has its own words', () {
      final taken = fb.FirebaseAuthException(code: 'credential-already-in-use');
      expect(addWayProblem(taken, SignInWay.phone),
          'This phone number already belongs to another Yummy Chops account. Use another number.');
      expect(addWayProblem(fb.FirebaseAuthException(code: 'email-already-in-use'), SignInWay.email),
          'This email already belongs to another Yummy Chops account. Use another one.');
      expect(addWayProblem(fb.FirebaseAuthException(code: 'invalid-verification-code'), SignInWay.phone),
          "That code isn't right. Check the text message and try again.");
      expect(addWayProblem(Exception('?'), SignInWay.google), "We couldn't add it. Please try again.");
    });

    test("closing Google's list is not an error", () {
      expect(signInCancelled(const GoogleSignInException(code: GoogleSignInExceptionCode.canceled)), isTrue);
      expect(signInCancelled(fb.FirebaseAuthException(code: 'web-context-canceled')), isTrue);
      expect(signInCancelled(PlatformException(code: 'sign_in_canceled')), isTrue);
      expect(signInCancelled(const GoogleSignInException(code: GoogleSignInExceptionCode.uiUnavailable)), isFalse);
      expect(signInCancelled(Exception('?')), isFalse);
    });
  });
}

class _FailingAuth extends _Auth {
  _FailingAuth() : super(null);
  @override
  Future<fb.UserCredential> signInWithCredential(fb.AuthCredential credential) async =>
      throw fb.FirebaseAuthException(code: 'invalid-verification-code');
}
