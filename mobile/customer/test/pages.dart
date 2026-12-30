import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show Override;
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/phone_store.dart';
import 'package:gud_meal_customer/providers.dart';

/// What the tests about shops, addresses and the account share: a server that answers after a moment, one page in an app
/// with the ways out of it, and the app going to the back and to the front again.

const lekki = GeoPoint(lat: 6.4478, lng: 3.4723);
final offline = ApiException(0, 'network_error', "We can't reach Yummy Chops right now");

class TestApi extends GudMealApi {
  TestApi() : super(baseUrl: 'http://fake', token: () async => 'tok');

  /// Every question gets this instead of an answer.
  ApiException? fails;
  List<DeliveryAddress> book = const [];
  ProfileChoices choices = const ProfileChoices();

  Future<T> answer<T>(T Function() what) async {
    await Future<void>.delayed(const Duration(milliseconds: 50));
    if (fails case final problem?) throw problem;
    return what();
  }

  @override
  Future<int> unreadNotices(String app) async => 0;
  @override
  Future<List<PlaceArea>> areas({String? city}) async => const [];
  @override
  Future<List<DeliveryAddress>> addresses() => answer(() => book);
  @override
  Future<ProfileChoices> profileChoices() => answer(() => choices);
}

ProviderContainer appWith(GudMealApi api, {AuthRepository? auth, PhoneStore? phone, List<Override> more = const []}) {
  final app = ProviderContainer(
    overrides: [
      authRepositoryProvider.overrideWithValue(auth ?? FakeAuthRepository(const GmUser(uid: 'ada'))),
      apiProvider.overrideWithValue(api),
      if (phone != null) phoneStoreProvider.overrideWithValue(phone),
      ...more,
    ],
  );
  addTearDown(app.dispose);
  return app;
}

/// What was asked for is answered and shown, and what that asks for in turn.
Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 3; i++) {
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pumpAndSettle();
  }
}

/// Shows [page] at "/", and "PAGE <address>" for every other page.
Future<GoRouter> pumpPage(
  WidgetTester tester,
  Widget page,
  ProviderContainer app, {
  Size size = const Size(400, 900),
  double letters = 1,
}) async {
  tester.view
    ..physicalSize = size
    ..devicePixelRatio = 1;
  tester.platformDispatcher
    ..textScaleFactorTestValue = letters
    ..accessibilityFeaturesTestValue = const FakeAccessibilityFeatures(disableAnimations: true);
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);
  final router = GoRouter(
    routes: [GoRoute(path: '/', builder: (_, _) => page)],
    errorBuilder: (_, state) => Scaffold(appBar: AppBar(), body: Text('PAGE ${state.uri}')),
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    _Running(
      app,
      MaterialApp.router(theme: buildGudMealTheme(Brightness.light), routerConfig: router),
      key: ObjectKey(app),
    ),
  );
  await settle(tester);
  return router;
}

/// The app is closed with its page, so that none of its timers is left when a test ends.
class _Running extends StatefulWidget {
  const _Running(this.app, this.child, {super.key});
  final ProviderContainer app;
  final Widget child;

  @override
  State<_Running> createState() => _RunningState();
}

class _RunningState extends State<_Running> {
  @override
  void dispose() {
    widget.app.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => UncontrolledProviderScope(container: widget.app, child: widget.child);
}

/// The app goes to the back and comes to the front again.
Future<void> comeBack(WidgetTester tester) async {
  goAwayAndBack(tester);
  await settle(tester);
}

/// The same, without waiting for what it asks the server then.
void goAwayAndBack(WidgetTester tester) {
  for (final state in const [
    AppLifecycleState.inactive,
    AppLifecycleState.hidden,
    AppLifecycleState.paused,
    AppLifecycleState.hidden,
    AppLifecycleState.inactive,
    AppLifecycleState.resumed,
  ]) {
    tester.binding.handleAppLifecycleStateChanged(state);
  }
}

/// The page itself, which scrolls down (not the rows on it that scroll sideways).
Finder get down => find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down).first;

/// Scrolls the page until [what] is on the screen, and presses it.
Future<void> findAndPress(WidgetTester tester, Finder what, {double step = 200}) async {
  await tester.scrollUntilVisible(what, step, scrollable: down);
  await settle(tester);
  await tester.tap(what);
  await settle(tester);
}

/// Two presses before anything is drawn again: a quick finger, or a slow phone.
Future<void> pressTwice(WidgetTester tester, Finder button) async {
  final press = switch (tester.widget(button)) {
    final ButtonStyleButton it => it.onPressed!,
    final ListTile it => it.onTap!,
    final it => throw ArgumentError('$it has nothing to press'),
  };
  press();
  press();
  await settle(tester);
}

/// The names of fields that are too long for them and end in "…". (The letters of a test are nearly twice as wide as a
/// phone's.)
List<String> namesCutOff(WidgetTester tester) => [
  for (final name in tester.renderObjectList<RenderParagraph>(
    find.descendant(of: find.byType(InputDecorator), matching: find.byType(RichText)),
  ))
    if (name.maxLines == null && name.didExceedMaxLines) name.text.toPlainText(),
];

/// Nothing runs off the screen, from the top of the page to its end.
Future<void> readToTheEnd(WidgetTester tester) async {
  expect(tester.takeException(), isNull);
  for (var i = 0; i < 12; i++) {
    await tester.drag(down, const Offset(0, -400));
    await tester.pump();
    expect(tester.takeException(), isNull);
  }
  await tester.pumpAndSettle();
}
