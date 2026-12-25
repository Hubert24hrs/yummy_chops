import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_customer/features/assistant/assistant_screen.dart';
import 'package:gud_meal_customer/features/cart/contact_phone.dart';
import 'package:gud_meal_customer/features/group/group_screens.dart';
import 'package:gud_meal_customer/features/parcel/parcel_screen.dart';
import 'package:gud_meal_customer/providers.dart';

/// Where things go and whom the rider calls: packages, group orders and Yummy use the customer's exact place and a
/// phone number, not the middle of the neighbourhood and nobody.

const _admiralty = GeoPoint(lat: 6.4478, lng: 3.4723);
const _herbert = GeoPoint(lat: 6.5061, lng: 3.3789);
const _home = DeliveryAddress(
  id: 'a-home',
  label: 'Home',
  line1: '5 Admiralty Way',
  area: 'Lekki Phase 1',
  location: _admiralty,
  contactPhone: '08035550000',
);

class _Api extends GudMealApi {
  _Api({this.saved = const []}) : super(baseUrl: 'http://fake', token: () async => 'tok');
  final List<DeliveryAddress> saved;
  final priced = <(ParcelStop, ParcelStop)>[];
  final groups = <DeliveryAddress?>[];

  @override
  Future<List<DeliveryAddress>> addresses() async => saved;
  @override
  Future<List<PlaceArea>> areas({String? city}) async => const [];
  @override
  Future<CashCollection> cashCollection() async => (maxKobo: 5000000, feeText: '2% of the amount');
  @override
  Future<bool?> waybillsBookable() async => false;
  @override
  Future<WalletOverview> wallet() async => const WalletOverview(balanceKobo: 0);

  @override
  Future<List<PlaceSuggestion>> placeSuggestions(String query, {required String session, GeoPoint? near, String? city}) async => [
        query.startsWith('Herbert')
            ? const PlaceSuggestion(placeId: 'herbert', title: '4 Herbert Macaulay Way', subtitle: 'Yaba, Lagos', source: 'google')
            : const PlaceSuggestion(placeId: 'admiralty', title: '5 Admiralty Way', subtitle: 'Lekki Phase 1, Lagos', source: 'google'),
      ];

  @override
  Future<PlaceLookup> placeDetails(String placeId, {String? session}) async => PlaceLookup(
        place: PlaceResult(
          placeId: placeId,
          formattedAddress: placeId == 'herbert' ? '4 Herbert Macaulay Way, Yaba' : '5 Admiralty Way, Lekki Phase 1',
          location: placeId == 'herbert' ? _herbert : _admiralty,
          area: placeId == 'herbert' ? 'Yaba' : 'Lekki Phase 1',
          city: 'lagos',
          precision: 'rooftop',
          source: 'google',
        ),
        serviceable: true,
        city: 'lagos',
      );

  @override
  Future<ParcelQuote> parcelQuote({
    required ParcelStop pickup,
    required ParcelStop dropoff,
    required String size,
    required String category,
    String description = '',
    DateTime? scheduledFor,
    int? codAmountKobo,
  }) async {
    priced.add((pickup, dropoff));
    return ParcelQuote(
      id: 'pq${priced.length}',
      details: ParcelDetails(pickup: pickup, dropoff: dropoff, size: size, category: category),
      breakdown: const PriceBreakdown(subtotalKobo: 0, deliveryFeeKobo: 200000, serviceFeeKobo: 10000, vatKobo: 15750, totalKobo: 225750),
      distanceKm: 5.2,
      etaMinutes: 48,
      estimatedDeliveryAt: DateTime.utc(2026, 12, 24, 13, 30),
      expiresAt: DateTime.utc(2026, 12, 24, 12, 45),
    );
  }

  @override
  Future<GroupOrder> createGroup({required String restaurantId, required String fulfillment, DeliveryAddress? address, String splitMode = 'each'}) async {
    groups.add(address);
    return const GroupOrder(id: 'g1', code: 'AB3K7P', status: 'open', hostName: 'Ada', restaurant: GroupRestaurant(id: 'r-jollof', name: 'Jollof Junction'));
  }
}

/// Asks for an approval, and does not hear the first answer.
class _DeafAgents extends _Agents {
  final decisions = <(String, bool)>[];
  @override
  Future<ChatResponse> chat(String message, {String? threadId, DeliveryAddress? address}) async => const ChatResponse(
        threadId: 't1',
        status: 'approval_required',
        approval: ChatApproval(tool: 'place_order', toolCallId: 'c1', preview: {'title': 'Place this order?'}),
      );
  @override
  Future<ChatResponse> decide(String threadId, {required bool approved, required String toolCallId}) async {
    decisions.add((toolCallId, approved));
    if (decisions.length == 1) throw ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    return const ChatResponse(threadId: 't1', status: 'ok', reply: 'Order placed.');
  }
}

class _Agents extends GudMealAgentsApi {
  _Agents() : super(baseUrl: 'http://fake', token: () async => 'tok');
  final sent = <(String?, DeliveryAddress?)>[];

  @override
  Future<ChatResponse> chat(String message, {String? threadId, DeliveryAddress? address}) async {
    sent.add((threadId, address));
    return const ChatResponse(threadId: 't1', status: 'completed', reply: 'Here you go');
  }
}

Future<void> _pump(WidgetTester tester, Widget home, _Api api, {GmUser user = const GmUser(uid: 'u1', name: 'Ada Obi'), MemoryContactPhoneStore? phones, _Agents? agents}) async {
  tester.view.physicalSize = const Size(1080, 6400);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  final router = GoRouter(routes: [
    GoRoute(path: '/', builder: (_, _) => home),
    GoRoute(path: '/group/:id', builder: (_, s) => Scaffold(body: Text('GROUP ${s.pathParameters['id']}'))),
  ]);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(user)),
      apiProvider.overrideWithValue(api),
      if (agents != null) agentsApiProvider.overrideWithValue(agents),
      contactPhoneStoreProvider.overrideWithValue(phones ?? MemoryContactPhoneStore()),
    ],
    child: MaterialApp.router(theme: buildGudMealTheme(Brightness.light), routerConfig: router),
  ));
  // Yummy's face blinks for as long as it is on screen, so that screen never settles.
  await (agents == null ? tester.pumpAndSettle() : tester.pump(const Duration(milliseconds: 300)));
}

/// Opens the address search from [button], picks the first match for [query] and confirms it.
Future<void> _find(WidgetTester tester, Finder button, String query, String title) async {
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  await tester.tap(button);
  await tester.pumpAndSettle();
  await tester.enterText(find.widgetWithText(TextField, 'Search street, estate or landmark'), query);
  await tester.pump(const Duration(milliseconds: 400));
  await tester.pumpAndSettle();
  await tester.tap(find.text(title));
  await tester.pumpAndSettle();
  await tester.tap(find.text('Use this address'));
  await tester.pumpAndSettle();
}

void main() {
  group('packages', () {
    Future<void> type(WidgetTester tester, String label, String text, {int index = 0}) =>
        tester.enterText(find.widgetWithText(TextField, label).at(index), text);

    Future<void> people(WidgetTester tester) async {
      await type(tester, 'Sender phone', '+2348011111111');
      await type(tester, 'Recipient name', 'Ngozi');
      await type(tester, 'Recipient phone', '+2348055555555');
    }

    testWidgets('go between the exact places that were found, not the middle of two neighbourhoods', (tester) async {
      final api = _Api();
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
      await people(tester);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      final (pickup, dropoff) = api.priced.single;
      expect(pickup.location, _admiralty);
      expect(pickup.line1, '5 Admiralty Way, Lekki Phase 1');
      expect(pickup.area, 'Lekki Phase 1');
      expect(dropoff.location, _herbert);
      expect(dropoff.area, 'Yaba');
      expect(find.text('Exact place set · change'), findsNWidgets(2));
    });

    testWidgets('choosing another area afterwards leaves the exact place behind', (tester) async {
      final api = _Api();
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
      await tester.tap(find.byType(DropdownButtonFormField<Area>).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Surulere, Lagos').last);
      await tester.pumpAndSettle();
      await people(tester);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      final dropoff = api.priced.single.$2;
      expect(dropoff.area, 'Surulere');
      expect(dropoff.location, lagosAreas.firstWhere((a) => a.name == 'Surulere').location);
    });

    testWidgets('instructions typed after the price are not lost: the price is asked for again with them', (tester) async {
      final api = _Api();
      await _pump(tester, const ParcelScreen(), api);
      await _find(tester, find.byKey(const ValueKey('find-address-Sender')), 'Admiralty', '5 Admiralty Way');
      await _find(tester, find.byKey(const ValueKey('find-address-Recipient')), 'Herbert', '4 Herbert Macaulay Way');
      await people(tester);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      expect(find.text('Book & pay ₦2,257.50'), findsOneWidget);
      await type(tester, 'Instructions for the rider (optional)', 'Leave it with the gateman', index: 1);
      await tester.pumpAndSettle();
      expect(find.text('See price'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('parcel-primary')));
      await tester.pumpAndSettle();
      expect(api.priced.last.$2.instructions, 'Leave it with the gateman');
    });
  });

  group('starting a group order', () {
    Future<void> start(WidgetTester tester) async {
      await tester.tap(find.byKey(const ValueKey('start-group')));
      await tester.pumpAndSettle();
    }

    final opener = Scaffold(
      body: Builder(
        builder: (context) => FilledButton(
          onPressed: () => showModalBottomSheet<void>(context: context, isScrollControlled: true, builder: (_) => const StartGroupSheet(restaurantId: 'r-jollof')),
          child: const Text('open'),
        ),
      ),
    );

    Future<void> open(WidgetTester tester, _Api api, {GmUser user = const GmUser(uid: 'u1', name: 'Ada Obi'), MemoryContactPhoneStore? phones}) async {
      await _pump(tester, opener, api, user: user, phones: phones);
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
    }

    testWidgets('asks a guest for the number the rider calls, and sends it with the address', (tester) async {
      final api = _Api();
      final phones = MemoryContactPhoneStore();
      await open(tester, api, user: const GmUser(uid: 'g1', isAnonymous: true), phones: phones);
      await tester.enterText(find.widgetWithText(TextField, 'Street address'), '12 Admiralty Way');
      await start(tester);
      expect(find.text(missingPhoneMessage), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '12345');
      await start(tester);
      expect(find.text(invalidPhoneMessage), findsOneWidget);
      expect(api.groups, isEmpty);

      await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '0803 123 4567');
      await start(tester);
      expect(api.groups.single?.contactPhone, '+2348031234567');
      expect(api.groups.single?.line1, '12 Admiralty Way');
      expect(phones.phone, '+2348031234567', reason: 'the next checkout is filled in');
      expect(find.text('GROUP g1'), findsOneWidget);
    });

    testWidgets('a pickup needs no number', (tester) async {
      final api = _Api();
      await open(tester, api);
      await tester.tap(find.text('Pickup'));
      await tester.pumpAndSettle();
      expect(find.widgetWithText(TextField, 'Phone number'), findsNothing);
      await start(tester);
      expect(api.groups, [null]);
    });

    testWidgets('starts with the first saved address and its number, as checkout does', (tester) async {
      final api = _Api(saved: const [_home]);
      await open(tester, api);
      expect(find.text('5 Admiralty Way'), findsOneWidget);
      await start(tester);
      final address = api.groups.single!;
      expect(address.location, _admiralty);
      expect(address.contactPhone, '+2348035550000');
    });

    testWidgets('goes to the exact place found by the address search', (tester) async {
      final api = _Api();
      await open(tester, api, phones: MemoryContactPhoneStore('08031234567'));
      await _find(tester, find.byKey(const ValueKey('group-find-address')), 'Herbert', '4 Herbert Macaulay Way');
      await start(tester);
      expect(api.groups.single?.location, _herbert);
      expect(api.groups.single?.area, 'Yaba');
      expect(api.groups.single?.contactPhone, '+2348031234567');
    });
  });

  group('Yummy', () {
    Future<void> say(WidgetTester tester, String text) async {
      await tester.enterText(find.byType(TextField), text);
      await tester.testTextInput.receiveAction(TextInputAction.send);
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
    }

    testWidgets('delivers to the first saved address, with its number', (tester) async {
      final agents = _Agents();
      await _pump(tester, const AssistantScreen(), _Api(saved: const [_home]), agents: agents);
      await say(tester, 'jollof for two');
      expect(agents.sent.single.$2?.line1, '5 Admiralty Way');
      expect(agents.sent.single.$2?.location, _admiralty);
      expect(agents.sent.single.$2?.contactPhone, '+2348035550000');
    });

    testWidgets('with nothing saved, uses the delivery area and the number on this phone', (tester) async {
      final agents = _Agents();
      await _pump(tester, const AssistantScreen(), _Api(), agents: agents, phones: MemoryContactPhoneStore('08031234567'));
      await say(tester, 'jollof for two');
      expect(agents.sent.single.$2?.location, lagosAreas.first.location);
      expect(agents.sent.single.$2?.contactPhone, '+2348031234567');
    });

    testWidgets('an approval that did not get through can be given again', (tester) async {
      final agents = _DeafAgents();
      await _pump(tester, const AssistantScreen(), _Api(saved: const [_home]), agents: agents);
      await say(tester, 'order it');
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text("We couldn't reach Yummy Chops."), findsOneWidget);
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(agents.decisions, [('c1', true), ('c1', true)]);
      expect(find.text('Order placed.', findRichText: true), findsOneWidget);
      expect(find.text('Approve'), findsNothing);
    });
  });
}
