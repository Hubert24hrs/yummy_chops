import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/app.dart';
import 'package:gud_meal_rider/providers.dart';

import 'fake_server.dart' show cutOff;
import 'rider_test.dart' show FakeLocation;

/// A new rider's first minutes in the real app, routes and all (audit of 24 December 2026).
class _Api extends GudMealApi {
  _Api({this.rider = false}) : super(baseUrl: 'http://fake', token: () async => 't');
  final applications = <Map<String, dynamic>>[];
  Object? refuse;

  /// Whether the account is a rider's: from the sign-up on.
  bool rider;

  @override
  Future<void> applyAsRider(Map<String, dynamic> application) async {
    applications.add(application);
    rider = true;
    if (refuse != null) throw refuse!;
  }

  T _forRiders<T>(T answer) => rider ? answer : throw ApiException(403, 'permission_denied', 'This account is not a rider');

  @override
  Future<Map<String, dynamic>> riderKyc() async => _forRiders({
        'status': 'draft',
        'editable': true,
        'full_name': 'Bayo Rider',
        'id_type': null,
        'id_types': [
          {'key': 'national_id', 'label': 'National ID card or NIN slip'},
          {'key': 'passport', 'label': 'International passport'},
        ],
        'documents': {
          'id_card': {'label': 'Photo of the ID', 'uploaded': false, 'content_type': null, 'uploaded_at': null},
        },
        'missing': ['the kind of ID', 'a photo of the ID'],
      });
  @override
  Future<RiderProfile> riderProfile() async => _forRiders(const RiderProfile(uid: 'r1', name: 'Bayo Rider', status: 'pending'));
  @override
  Future<Earnings> earnings() async => _forRiders(const Earnings(
      balanceKobo: 0, pendingPayoutsKobo: 0, availableKobo: 0, deliveriesCompleted: 0, earnedLast7DaysKobo: 0));
  @override
  Future<List<DeliveryOffer>> offers() async => const [];
  @override
  Future<List<Order>> activeDeliveries() async => const [];
  @override
  Future<List<RiderTrip>> riderTrips() async => const [];
}

/// As Firebase does it: the app hears that someone is signed in while the name is still being saved.
class _SlowAuth extends FakeAuthRepository {
  @override
  Future<void> signUpWithEmail(String name, String email, String password) async {
    await super.signUpWithEmail(name, email, password);
    await Future<void>.delayed(const Duration(milliseconds: 300));
  }
}

class _NoLinks extends FakeAuthRepository {
  @override
  Future<void> sendEmailConfirmation() async => throw StateError('no connection');
}

Future<void> _open(WidgetTester tester, FakeAuthRepository auth, _Api api) async {
  tester.view.physicalSize = const Size(1080, 3200);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(PerUserScope(
    auth: auth,
    child: ProviderScope(
      overrides: [
        authRepositoryProvider.overrideWithValue(auth),
        apiProvider.overrideWithValue(api),
        locationSourceProvider.overrideWithValue(FakeLocation()),
      ],
      child: const RiderApp(),
    ),
  ));
  await tester.pumpAndSettle();
}

Future<void> _fillAndSignUp(WidgetTester tester) async {
  for (final (key, text) in [
    ('name', 'Bayo Rider'), ('phone', '+2348033333333'), ('email', 'bayo@example.com'), ('password', 'secret123'), ('address', '4 Ogui Road'),
  ]) {
    await tester.enterText(find.byKey(ValueKey(key)), text);
  }
  await tester.tap(find.byKey(const ValueKey('sign-up')));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('from "Become our rider" straight on to the KYC: the application is sent and nothing breaks', (tester) async {
    final auth = _SlowAuth();
    final api = _Api();
    await _open(tester, auth, api);
    expect(find.textContaining('New riders sign up first, then send a photo of their ID card here.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('become-a-rider')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Sign up, then send a photo of one valid ID card:'), findsOneWidget);
    expect(find.text('At least 6 characters'), findsOneWidget);
    expect(cutOff(tester, find.byKey(const ValueKey('password'))), isEmpty);
    await _fillAndSignUp(tester);
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(api.applications.single['full_name'], 'Bayo Rider');
    expect(auth.tokenRefreshes, 1);
    expect(auth.confirmationsSent, 1, reason: 'the link that confirms the e-mail address');
    expect(find.text('Your KYC'), findsOneWidget);
    expect(find.text('International passport'), findsOneWidget); // the ID card can be sent straight away
    await tester.pageBack(); // or later: the dashboard is one step back
    await tester.pumpAndSettle();
    expect(find.text('Hi, Bayo'), findsOneWidget);
    expect(find.text('You can go online once we have checked your ID card'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('signed in but not a rider yet: the dashboard leads to the sign-up', (tester) async {
    await _open(tester, FakeAuthRepository(const GmUser(uid: 'c1', email: 'bayo@example.com')), _Api());
    expect(find.byKey(const ValueKey('kyc-status')), findsNothing);
    expect(find.text('Sign up as a rider, then send a photo of your ID card.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('not-a-rider')));
    await tester.pumpAndSettle();
    expect(find.text('Become our rider'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('the dashboard says what the KYC still needs, and opens it', (tester) async {
    await _open(tester, FakeAuthRepository(const GmUser(uid: 'r1')), _Api(rider: true));
    expect(find.text('Complete your KYC'), findsOneWidget);
    expect(find.text('2 things still to do: the kind of ID, a photo of the ID.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('kyc-status')));
    await tester.pumpAndSettle();
    expect(find.text('Your KYC'), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('Hi, Bayo'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('the city is the one they ride in, not always Lagos', (tester) async {
    final api = _Api();
    await _open(tester, FakeAuthRepository(), api);
    await tester.tap(find.byKey(const ValueKey('become-a-rider')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('city')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Enugu').last);
    await tester.pumpAndSettle();
    await _fillAndSignUp(tester);
    expect(api.applications.single['city'], 'Enugu');
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('trying again after a lost answer carries on: the first try had got through', (tester) async {
    final auth = FakeAuthRepository();
    final api = _Api()..refuse = ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    await _open(tester, auth, api);
    await tester.tap(find.byKey(const ValueKey('become-a-rider')));
    await tester.pumpAndSettle();
    await _fillAndSignUp(tester);
    expect(find.text("We couldn't reach Yummy Chops."), findsOneWidget);
    api.refuse = ApiException(409, 'conflict', 'You already have an application under review');
    await tester.tap(find.byKey(const ValueKey('sign-up')));
    await tester.pumpAndSettle();
    expect(find.text('Your KYC'), findsOneWidget);
    expect(auth.confirmationsSent, 1, reason: 'the account is made once');
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a link that could not be sent stops nobody', (tester) async {
    final auth = _NoLinks();
    final api = _Api();
    await _open(tester, auth, api);
    await tester.tap(find.byKey(const ValueKey('become-a-rider')));
    await tester.pumpAndSettle();
    await _fillAndSignUp(tester);
    expect(tester.takeException(), isNull);
    expect(api.applications, hasLength(1));
    expect(find.text('Your KYC'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('going back from the sign-up leads to the sign-in page', (tester) async {
    await _open(tester, FakeAuthRepository(), _Api());
    await tester.tap(find.byKey(const ValueKey('become-a-rider')));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(BackButton));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('become-a-rider')), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a forgotten password: a link by email, and the same words whoever asks', (tester) async {
    final auth = FakeAuthRepository();
    await _open(tester, auth, _Api());
    await tester.tap(find.byKey(const ValueKey('forgot-password')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Type your email address first'), findsOneWidget);
    await tester.enterText(find.widgetWithText(TextField, 'Email'), 'chidi@example.com');
    await tester.tap(find.byKey(const ValueKey('forgot-password')));
    await tester.pumpAndSettle();
    expect(auth.passwordResets, ['chidi@example.com']);
    final note = find.textContaining('If chidi@example.com has an account');
    expect(note, findsOneWidget);
    final saidAloud = find.byWidgetPredicate((widget) => widget is Semantics && widget.properties.liveRegion == true);
    expect(find.ancestor(of: note, matching: saidAloud), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });
}
