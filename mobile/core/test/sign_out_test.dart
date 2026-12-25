
import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// Firebase, for one person whose account is gone: every renewal of the token says so.
class _User implements fb.User {
  @override
  String get uid => 'ada';
  @override
  bool get isAnonymous => false;
  @override
  Future<String?> getIdToken([bool forceRefresh = false]) async =>
      forceRefresh ? throw fb.FirebaseAuthException(code: 'user-not-found') : 'old-token';
  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

class _Firebase implements fb.FirebaseAuth {
  _User? user = _User();
  int signOuts = 0;
  @override
  fb.User? get currentUser => user;
  @override
  Future<void> signOut() async {
    signOuts++;
    user = null;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

void main() {
  // A customer who deletes their account is signed out next. The last word to the server (forget this phone) is then
  // refused, and asking Firebase about it finds the account gone: that is no news to them.
  test('signing out says nothing about a session that ended, also when the server refuses the last word', () async {
    final firebase = _Firebase();
    final auth = FirebaseAuthRepository(firebase);
    auth.beforeSignOut = () async => expect(await auth.recheckSession(), isNull);
    final told = <bool>[];
    auth.sessionEnded.addListener(() => told.add(auth.sessionEnded.value));
    await auth.signOut();
    expect(told, isEmpty);
    expect((firebase.signOuts, auth.currentUser), (1, null));
  });

  test('a session that ended by itself is still told', () async {
    final firebase = _Firebase();
    final auth = FirebaseAuthRepository(firebase)..beforeSignOut = () async => fail('they did not sign out');
    expect(await auth.recheckSession(), isNull);
    expect(auth.sessionEnded.value, isTrue);
    expect(auth.currentUser, isNull);
  });
}
