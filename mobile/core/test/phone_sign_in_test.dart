import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// Signing in by phone while using the app as a guest: the number is added to the guest, whose orders, wallet money
/// and points stay theirs. (It used to sign in to a new, empty account and leave them all behind.)

class _Credential extends Fake implements fb.UserCredential {}

class _User extends Fake implements fb.User {
  _User(this.uid, {this.isAnonymous = false});
  @override
  final String uid;
  @override
  bool isAnonymous;
  final linked = <fb.AuthCredential>[];
  fb.FirebaseAuthException? linkError;

  @override
  Future<fb.UserCredential> linkWithCredential(fb.AuthCredential credential) async {
    linked.add(credential);
    final error = linkError;
    if (error != null) throw error;
    isAnonymous = false;
    return _Credential();
  }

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

  @override
  Future<fb.UserCredential> signInWithCredential(fb.AuthCredential credential) async {
    signedIn.add(credential);
    currentUser = _User('existing');
    return _Credential();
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
    if (readsTheMessage) {
      verificationCompleted(fb.PhoneAuthProvider.credential(verificationId: 'v1', smsCode: '123456'));
    } else {
      codeSent('v1', null);
    }
  }
}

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
}
