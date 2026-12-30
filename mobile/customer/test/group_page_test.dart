import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/group/group_screens.dart';

import 'pages.dart';

/// A group order before it is placed: the name that the others read, what is asked before it is called off or left, and what
/// it says about an allergy. How it is placed and paid is in group_checkout_test.dart and growth_test.dart.

/// As Ada reads it. Bayo is the other one in it.
GroupOrder _group({bool host = true}) => GroupOrder(
  id: 'g1',
  code: 'AB3K7P',
  status: 'open',
  isHost: host,
  hostName: host ? 'Ada' : 'Bayo',
  restaurant: const GroupRestaurant(id: 'r-jollof', name: 'Jollof Junction'),
  members: [
    GroupMemberView(uid: 'ada', name: 'Ada', me: true, isHost: host, items: 1, itemsKobo: 150000),
    GroupMemberView(uid: 'bayo', name: 'Bayo', isHost: !host),
  ],
  lines: const [
    GroupLineView(
      id: 'l1',
      memberUid: 'ada',
      member: 'Ada',
      itemId: 'moi-moi',
      name: 'Moi Moi',
      quantity: 1,
      lineTotalKobo: 150000,
      allergies: ['eggs'],
    ),
  ],
);

class _Api extends TestApi {
  _Api(this.now);
  GroupOrder now;
  final started = <String?>[];
  final joined = <(String code, String? name)>[];
  final left = <String>[];
  int cancelled = 0;

  @override
  Future<GroupOrder> group(String id) => answer(() => now);
  @override
  Future<List<GroupOrder>> myGroups() => answer(() => const []);

  @override
  Future<GroupOrder> createGroup({
    required String restaurantId,
    required String fulfillment,
    DeliveryAddress? address,
    String splitMode = 'each',
    String? name,
  }) => answer(() {
    started.add(name);
    return now;
  });

  @override
  Future<GroupOrder> joinGroup(String code, {String? name}) => answer(() {
    joined.add((code, name));
    return now;
  });

  @override
  Future<GroupOrder> cancelGroup(String id) => answer(() {
    cancelled++;
    return now = now.copyWith(status: 'cancelled');
  });

  @override
  Future<void> leaveGroup(String id, String uid) => answer(() => left.add(uid));
}

const _page = GroupScreen(id: 'g1');
const _invitation = GroupHubScreen(initialCode: 'AB3K7P');
const _guest = GmUser(uid: 'guest-7', isAnonymous: true);
const _tall = Size(400, 1800);

/// A shop's page with its button for a group.
final _shop = Scaffold(
  body: Builder(
    builder: (context) => TextButton(
      onPressed: () => showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        builder: (_) => const StartGroupSheet(
          shop: RestaurantCard(id: 'r-jollof', name: 'Jollof Junction'),
        ),
      ),
      child: const Text('SHOP'),
    ),
  ),
);

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.tap(what);
  await settle(tester);
}

final _name = find.byKey(const ValueKey('group-name'));
final _start = find.byKey(const ValueKey('start-group'));

void main() {
  group('the name that the others read', () {
    testWidgets('is asked from somebody whose account has none, and goes along when they join', (tester) async {
      // Also with an account: one made with a phone number has no name.
      for (final who in [_guest, const GmUser(uid: 'ada', phone: '+2348031234567', name: ' ')]) {
        final api = _Api(_group(host: false));
        await pumpPage(tester, _invitation, appWith(api, auth: FakeAuthRepository(who)));
        expect(find.text('So the others know which dishes are yours.'), findsOneWidget);
        await tester.enterText(_name, ' Ngozi ${'x' * 60}');
        await _tap(tester, find.text('Join'));
        final (code, name) = api.joined.single;
        expect(code, 'AB3K7P');
        expect(name, startsWith('Ngozi x'));
        expect(name!.length, lessThanOrEqualTo(40));
        expect(find.text('PAGE /group/g1'), findsOneWidget);
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets('goes along when they start a group, and nobody starts or joins one without it', (tester) async {
      final api = _Api(_group());
      Future<void> asked(Finder button) async {
        await tester.enterText(_name, '  ');
        FocusManager.instance.primaryFocus?.unfocus();
        await _tap(tester, button);
        expect(find.text('Enter your name'), findsOneWidget);
        expect(tester.widget<TextField>(_name).focusNode!.hasFocus, isTrue);
        await tester.enterText(_name, 'Ngozi');
        await settle(tester);
        expect(find.text('Enter your name'), findsNothing);
      }

      await pumpPage(tester, _shop, appWith(api, auth: FakeAuthRepository(_guest)), size: _tall);
      await _tap(tester, find.text('SHOP'));
      await _tap(tester, find.text('Pickup'));
      await asked(_start);
      expect(api.started, isEmpty);
      api.fails = offline;
      await _tap(tester, _start);
      expect(find.text(offline.message), findsOneWidget);
      expect(tester.widget<TextField>(_name).controller!.text, 'Ngozi', reason: 'what was typed stays');
      api.fails = null;
      await _tap(tester, _start);
      expect(api.started, ['Ngozi']);
      expect(find.text('PAGE /group/g1'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());

      await pumpPage(tester, _invitation, appWith(api, auth: FakeAuthRepository(_guest)));
      await asked(find.text('Join'));
      expect(api.joined, isEmpty);
      await _tap(tester, find.text('Join'));
      expect(api.joined, [('AB3K7P', 'Ngozi')]);
    });

    testWidgets('is the one of the account when it has one: nothing is asked', (tester) async {
      const ada = GmUser(uid: 'ada', name: 'Ada Obi', email: 'ada@example.com');
      final api = _Api(_group(host: false));
      await pumpPage(tester, _shop, appWith(api, auth: FakeAuthRepository(ada)), size: _tall);
      await _tap(tester, find.text('SHOP'));
      expect(_start, findsOneWidget);
      expect(_name, findsNothing);
      await tester.pumpWidget(const SizedBox());

      await pumpPage(tester, _invitation, appWith(api, auth: FakeAuthRepository(ada)));
      expect(_name, findsNothing);
      await _tap(tester, find.text('Join'));
      expect(api.joined, [('AB3K7P', null)]);
    });
  });

  testWidgets('the host is asked before the group is cancelled for everybody', (tester) async {
    final api = _Api(_group());
    await pumpPage(tester, _page, appWith(api), size: _tall);
    final (place, cancel) = (
      find.byKey(const ValueKey('place-group-order')),
      find.byKey(const ValueKey('cancel-group-order')),
    );
    expect(tester.getTopLeft(cancel).dy, greaterThan(tester.getBottomLeft(place).dy + 16), reason: 'not beside it');

    await pressTwice(tester, cancel);
    expect(find.text('Cancel it for everybody?'), findsOneWidget);
    expect(find.text('What they chose is lost.'), findsOneWidget);
    await _tap(tester, find.text('Keep it'));
    expect(find.text('Cancel it for everybody?'), findsNothing);
    expect(api.cancelled, 0);

    await _tap(tester, cancel);
    await _tap(tester, find.text('Yes, cancel it'));
    expect(api.cancelled, 1);
    expect(cancel, findsNothing);
  });

  testWidgets('who leaves a group is asked first', (tester) async {
    final api = _Api(_group(host: false));
    await pumpPage(tester, _page, appWith(api), size: _tall);
    for (final answer in ['Stay', 'Yes, leave']) {
      expect(api.left, isEmpty);
      await _tap(tester, find.text('Leave this group order'));
      expect(find.text('What you chose is taken out of it.'), findsOneWidget);
      await _tap(tester, find.text(answer));
    }
    expect(api.left, ['ada']);
    expect(find.text('PAGE /group'), findsOneWidget);
  });

  testWidgets('something they are allergic to: take it out unless they are sure', (tester) async {
    await pumpPage(tester, _page, appWith(_Api(_group())), size: _tall);
    expect(find.text('Contains or may contain: eggs'), findsOneWidget);
    expect(
      find.text('Your profile says you are allergic to this. Take it out unless you are sure you can have it.'),
      findsOneWidget,
    );
  });

  testWidgets('fits a small phone with large letters', (tester) async {
    final semantics = tester.ensureSemantics();
    for (final page in [_page, _invitation, _shop]) {
      final app = appWith(_Api(_group()), auth: FakeAuthRepository(_guest));
      await pumpPage(tester, page, app, size: const Size(360, 640), letters: 1.6);
      if (page == _shop) await _tap(tester, find.text('SHOP'));
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await readToTheEnd(tester);
      expect(namesCutOff(tester), isEmpty);
      if (page == _page) {
        await _tap(tester, find.byKey(const ValueKey('cancel-group-order')));
        expect(find.text('Yes, cancel it').hitTestable(), findsOneWidget);
        expect(tester.takeException(), isNull);
      }
      await tester.pumpWidget(const SizedBox());
    }
    semantics.dispose();
  });
}
