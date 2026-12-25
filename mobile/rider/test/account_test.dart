import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/screens/home_screen.dart';
import 'package:gud_meal_rider/screens/sign_up_screen.dart';

/// What Google Play asks of an app people sign up in and that follows where they are (audit of 24 December 2026).
class _Phone implements LocationSource {
  _Phone({this.granted = true, this.allows = true});
  bool granted;
  final bool allows; // what the rider answers when the phone asks for the location
  int asked = 0;
  final events = <String>[];

  @override
  Future<bool> hasPermission() async => granted;
  @override
  Future<bool> ensurePermission() async {
    asked++;
    return granted = allows;
  }

  @override
  Stream<(GeoPoint, double)> positions() {
    events.add('shares');
    return const Stream.empty();
  }

  @override
  Future<(GeoPoint, double)?> current() async => null;
}

/// Notes when the phone's question about notices comes, next to what the location does.
class _NoticePhone extends FakeNoticePhone {
  _NoticePhone(this._events) : super(on: false);
  final List<String>? _events;

  @override
  Future<bool> ask() {
    _events?.add('asks for notices');
    return super.ask();
  }
}

class _Api extends GudMealApi {
  _Api({this.online = false}) : super(baseUrl: 'http://fake', token: () async => 't');
  bool online;
  int closing = 0;
  Object? closeError;

  @override
  Future<RiderProfile> riderProfile() async => RiderProfile(uid: 'r1', name: 'Chidi Okafor', status: 'active', isOnline: online);
  @override
  Future<RiderProfile> setOnline(bool value) async {
    online = value;
    return riderProfile();
  }

  @override
  Future<List<DeliveryOffer>> offers() async => const [];
  @override
  Future<List<Order>> activeDeliveries() async => const [];
  @override
  Future<List<RiderTrip>> riderTrips() async => const [];
  @override
  Future<Map<String, dynamic>> riderKyc() async => {'status': 'verified'};
  @override
  Future<Earnings> earnings() async => const Earnings(balanceKobo: 0, pendingPayoutsKobo: 0, availableKobo: 0, deliveriesCompleted: 0, earnedLast7DaysKobo: 0);
  @override
  Future<void> sendLocation(GeoPoint p, {double? accuracyM}) async {}
  @override
  Future<void> requestAccountClosure() async {
    if (closeError != null) throw closeError!;
    closing++;
  }
}

Future<void> _open(WidgetTester tester, _Api api, {_Phone? phone, List<Uri>? opened, Widget home = const RiderHomeScreen()}) async {
  final auth = FakeAuthRepository(const GmUser(uid: 'r1'));
  final notices = PhoneNotices(app: PhoneApp.rider, auth: auth, api: api, phone: _NoticePhone(phone?.events));
  addTearDown(notices.dispose);
  await notices.start();
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(auth),
      apiProvider.overrideWithValue(api),
      locationSourceProvider.overrideWithValue(phone ?? _Phone()),
      phoneNoticesProvider.overrideWithValue(notices),
      urlOpenerProvider.overrideWithValue((uri) async {
        opened?.add(uri);
        return true;
      }),
    ],
    child: MaterialApp(theme: buildGudMealTheme(Brightness.light), home: home),
  ));
  await tester.pumpAndSettle();
}

Future<void> _choose(WidgetTester tester, String item) async {
  await tester.tap(find.byTooltip('Your account'));
  await tester.pumpAndSettle();
  await tester.tap(find.text(item));
  await tester.pumpAndSettle();
}

const _why = 'Your location while you work';

void main() {
  testWidgets('the privacy policy, and asking for the account to be closed, are in the app', (tester) async {
    final opened = <Uri>[];
    final api = _Api();
    await _open(tester, api, opened: opened);
    await _choose(tester, 'Privacy policy');
    expect(opened.single, Uri.parse('https://yummy247.com/privacy'));

    await _choose(tester, 'Close my account');
    expect(find.textContaining('contact you and pay you what you have earned.'), findsOneWidget);
    expect(find.textContaining('your name, phone, address, bank account and what you sent us to check who you are.'),
        findsOneWidget);
    await tester.tap(find.text('Keep my account'));
    await tester.pumpAndSettle();
    expect(api.closing, 0);

    api.closeError = ApiException(0, 'network_error', 'No connection. Try again.');
    await _choose(tester, 'Close my account');
    await tester.tap(find.byKey(const ValueKey('confirm-close-account')));
    await tester.pumpAndSettle();
    expect(find.text('No connection. Try again.'), findsOneWidget);
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();

    api.closeError = null;
    await _choose(tester, 'Close my account');
    await tester.tap(find.byKey(const ValueKey('confirm-close-account')));
    await tester.pumpAndSettle();
    expect(api.closing, 1);
    expect(find.textContaining('We have your request'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('says why it needs the location before the phone asks for it', (tester) async {
    final api = _Api();
    final phone = _Phone(granted: false);
    await _open(tester, api, phone: phone);
    expect(find.text(_why), findsNothing); // not before it is needed
    await tester.tap(find.byType(Switch));
    await tester.pumpAndSettle();
    expect(find.text(_why), findsOneWidget);
    expect(find.textContaining('even when the app is closed or not in use'), findsOneWidget);
    expect(phone.asked, 0);
    await tester.tap(find.text('Not now'));
    await tester.pumpAndSettle();
    expect((phone.asked, api.online), (0, false));

    await tester.tap(find.byType(Switch));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Agree'));
    await tester.pumpAndSettle();
    expect(phone.asked, greaterThan(0));
    expect(api.online, isTrue);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('also on a new phone, for a rider who is already online', (tester) async {
    final phone = _Phone(granted: false);
    await _open(tester, _Api(online: true), phone: phone);
    expect(find.text(_why), findsOneWidget);
    expect(phone.asked, 0);
    await tester.tap(find.text('Not now'));
    await tester.pumpAndSettle();
    expect(find.textContaining("not sharing your location"), findsOneWidget); // and what that means
    await tester.pumpWidget(const SizedBox());
  });

  // Android 13 and later hide every notice of an app that never asked, so riders did not see "You're online for
  // deliveries", which says that their location is shared.
  testWidgets('asks to show its notices once the location is allowed, before the first position is shared', (tester) async {
    final phone = _Phone();
    await _open(tester, _Api(), phone: phone);
    expect(phone.events, isEmpty); // not before it is needed
    await tester.tap(find.byType(Switch));
    await tester.pumpAndSettle();
    expect(phone.events, ['asks for notices', 'shares']);
    await tester.tap(find.byType(Switch));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(Switch));
    await tester.pumpAndSettle();
    expect(phone.events, ['asks for notices', 'shares', 'shares']); // once each time the app is opened
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('asks when a rider who is online opens the app, and not at all without the location', (tester) async {
    final online = _Phone();
    await _open(tester, _Api(online: true), phone: online);
    expect(online.events, ['asks for notices', 'shares']);
    await tester.pumpWidget(const SizedBox());

    final refused = _Phone(granted: false, allows: false);
    final api = _Api();
    await _open(tester, api, phone: refused);
    await tester.tap(find.byType(Switch));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Agree'));
    await tester.pumpAndSettle();
    expect(refused.events, isEmpty);
    expect(api.online, isFalse);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('signing up links the privacy policy', (tester) async {
    final opened = <Uri>[];
    await _open(tester, _Api(), opened: opened, home: const RiderSignUpScreen());
    await tester.scrollUntilVisible(find.text('Privacy policy'), 200, scrollable: find.byType(Scrollable).first);
    await tester.tap(find.text('Privacy policy'));
    expect(opened.single.path, '/privacy');
  });
}
