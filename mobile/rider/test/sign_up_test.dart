import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/app.dart';
import 'package:gud_meal_rider/providers.dart';

import 'rider_test.dart' show FakeLocation;

/// A new rider's first minutes in the real app, routes and all (audit of 24 December 2026).
class _Api extends GudMealApi {
  _Api() : super(baseUrl: 'http://fake', token: () async => 't');
  final applications = <Map<String, dynamic>>[];
  Object? refuse;

  @override
  Future<void> applyAsRider(Map<String, dynamic> application) async {
    applications.add(application);
    if (refuse != null) throw refuse!;
  }

  @override
  Future<Map<String, dynamic>> riderKyc() async => {'status': 'draft', 'missing': <String>[], 'documents': <String, dynamic>{}};
  @override
  Future<RiderProfile> riderProfile() async => throw ApiException(403, 'permission_denied', 'This account is not a rider');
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
    await tester.tap(find.byKey(const ValueKey('become-a-rider')));
    await tester.pumpAndSettle();
    await _fillAndSignUp(tester);
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(api.applications.single['full_name'], 'Bayo Rider');
    expect(auth.tokenRefreshes, 1);
    expect(find.text('Your KYC'), findsOneWidget);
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
    expect(find.textContaining('If chidi@example.com has an account'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });
}
