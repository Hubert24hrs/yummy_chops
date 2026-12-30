import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/payment_picker.dart';
import '../../widgets.dart' show TryAgainButton, WholeText;
import '../cart/contact_phone.dart' show invalidPhoneMessage, riderContactPhone;
import '../orders/order_parts.dart' show ProblemText;

final waybillOriginsProvider = FutureProvider<List<WaybillOrigin>>((ref) => ref.watch(apiProvider).waybillOrigins());
final waybillDestinationsProvider = FutureProvider.family<WaybillDestinations, String>(
    retry: failAtOnce, (ref, origin) => ref.watch(apiProvider).waybillDestinations(origin));

/// Whether interstate waybills can be booked (null until known, and from a server that does not say: it could book
/// every route it listed, so the screens show as before).
final interstateOpenProvider = FutureProvider<bool?>((ref) => ref.watch(apiProvider).waybillsBookable());

/// What the app says while no interstate route can be booked (every hub or carrier is still sample data).
const interstateComingSoon = 'Interstate waybills are coming soon: we’re still signing up the hubs and carriers between cities.';

const _sizes = [('small', 'Small', 'Up to 5 kg'), ('medium', 'Medium', 'Up to 10 kg'), ('large', 'Large', 'Up to 20 kg')];
const _categories = {
  'documents': 'Documents',
  'clothing': 'Clothing',
  'electronics': 'Electronics',
  'food': 'Food',
  'cosmetics': 'Cosmetics',
  'household': 'Household',
  'other': 'Other',
};

class _Person {
  final name = TextEditingController();
  final phone = TextEditingController();
  final line = TextEditingController();
  Area? area;

  /// The rider could not call the number that is typed: its field says so until it is changed.
  bool wrongPhone = false;

  void dispose() {
    name.dispose();
    phone.dispose();
    line.dispose();
  }
}

/// Interstate waybill booking: route, pickup or hub drop-off, door delivery or hub collection, package, price, pay.
class WaybillScreen extends ConsumerStatefulWidget {
  const WaybillScreen({super.key});

  @override
  ConsumerState<WaybillScreen> createState() => _WaybillScreenState();
}

class _WaybillScreenState extends ConsumerState<WaybillScreen> {
  String _chosenOrigin = 'lagos';
  String? _destination;
  String _firstMile = 'pickup';

  /// The hub they chose, by its id. Null: none yet, and the first one of the list counts ([_hub]).
  String? _originHub, _destHub;
  String _lastMile = 'door';
  final _sender = _Person();
  final _recipient = _Person();
  String _size = 'small';
  final _weight = TextEditingController(text: '1');
  String _category = 'clothing';
  final _what = TextEditingController();
  WaybillQuote? _quote;
  String? _error;

  /// Why there is no price or no booking, from the server.
  ApiException? _problem;
  bool _busy = false;
  final _orderKey = IdempotencyKey('waybill');
  final _checkoutKey = IdempotencyKey('checkout');

  @override
  void initState() {
    super.initState();
    areasWhenOpened(ref);
    final user = ref.read(authStateProvider).value ?? ref.read(authRepositoryProvider).currentUser;
    _sender.name.text = user?.name ?? '';
    _sender.phone.text = user?.phone ?? '';
  }

  @override
  void dispose() {
    _sender.dispose();
    _recipient.dispose();
    _weight.dispose();
    _what.dispose();
    super.dispose();
  }

  /// The sending city: the chosen one, or the first open city when nothing can be sent from the chosen one.
  String get _origin {
    final open = ref.read(waybillOriginsProvider).value ?? const <WaybillOrigin>[];
    return open.isEmpty || open.any((o) => o.id == _chosenOrigin) ? _chosenOrigin : open.first.id;
  }

  /// The hub that a package is brought to or collected at: what shows as chosen is what is sent, the first one until they
  /// choose another.
  static WaybillHub? _hub(List<WaybillHub> hubs, String? chosen) => hubs.where((h) => h.id == chosen).firstOrNull ?? hubs.firstOrNull;

  /// The nearest to them first, when they are in the city of these hubs.
  static List<WaybillHub> _nearestFirst(List<WaybillHub> hubs, Place here) {
    if (!hubs.every((h) => h.city == here.city && h.location != null)) return hubs;
    double away(WaybillHub hub) => kmBetween(here.near, hub.location!);
    return [...hubs]..sort((a, b) => away(a).compareTo(away(b)));
  }

  /// How often something changed that the price depends on. A price that was asked for before that is not shown.
  int _changes = 0;

  void _changed() => setState(() {
        _changes++;
        _quote = null;
      });

  WaybillParty _party(_Person p, {required bool withAddress}) => WaybillParty(
        name: p.name.text.trim(),
        phone: riderContactPhone(p.phone.text) ?? p.phone.text.trim(),
        line1: withAddress ? p.line.text.trim() : null,
        area: withAddress ? p.area?.name : null,
        location: withAddress ? p.area?.location : null,
      );

  String? _validate(WaybillDestination? dest, bool pickup, bool door) {
    for (final p in [_sender, _recipient]) {
      p.wrongPhone = p.phone.text.trim().isNotEmpty && riderContactPhone(p.phone.text) == null;
    }
    if (dest == null) return 'Choose where the package is going';
    for (final (who, p, withAddress) in [('sender', _sender, pickup), ('recipient', _recipient, door)]) {
      if (p.name.text.trim().length < 2) return 'Enter the $who’s name';
      if (riderContactPhone(p.phone.text) == null) {
        p.wrongPhone = true;
        return 'Check the $who’s phone number';
      }
      if (withAddress && p.area == null) return 'Choose the ${who == 'sender' ? 'pickup' : 'delivery'} area';
      if (withAddress && p.line.text.trim().length < 3) return 'Enter the ${who == 'sender' ? 'pickup' : 'delivery'} street address';
    }
    if ((double.tryParse(_weight.text) ?? 0) <= 0) return 'Enter the weight in kg';
    return null;
  }

  /// [from], [to]: where it is dropped off and collected. Null for a rider who picks it up, or delivers it.
  Future<void> _price(WaybillDestination? dest, {required bool pickup, required bool door, WaybillHub? from, WaybillHub? to}) async {
    if (_busy) return;
    final missing = _validate(dest, pickup, door);
    setState(() {
      _busy = missing == null;
      _error = missing;
      _problem = null;
      // The price is for these: they stay chosen, also when another one is nearer to an address that is used since.
      _originHub = from?.id ?? _originHub;
      _destHub = to?.id ?? _destHub;
    });
    if (missing != null) return;
    final asked = _changes;
    try {
      final q = await ref.read(apiProvider).waybillQuote(
            originCity: _origin,
            destinationCity: _destination!,
            firstMile: pickup ? 'pickup' : 'dropoff',
            lastMile: door ? 'door' : 'collect',
            originHubId: from?.id,
            destinationHubId: to?.id,
            sender: _party(_sender, withAddress: pickup),
            recipient: _party(_recipient, withAddress: door),
            size: _size,
            weightKg: double.parse(_weight.text),
            category: _category,
            description: _what.text.trim(),
          );
      if (!mounted || asked != _changes) return; // they ask again: it would be booked as it was then
      setState(() {
        _quote = q;
        // A new price is a new booking: it never goes out with the keys of the last one.
        _orderKey.renew();
        _checkoutKey.renew();
      });
    } on ApiException catch (e) {
      if (mounted && asked == _changes) setState(() => _problem = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _book() async {
    final quote = _quote;
    if (_busy || quote == null) return;
    setState(() {
      _busy = true;
      _problem = null;
    });
    try {
      final api = ref.read(apiProvider);
      final order = await _orderKey.send(quote.id, (key) => api.bookWaybill(quote.id, key));
      if (mounted) await payForBooking(context, order, () => _checkoutKey.send(order.id, (key) => api.checkout(order.id, key)));
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _problem = e;
        // The price is no longer held: the button goes back to asking for a new one.
        if (e.needsNewQuote) _quote = null;
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// No route can be booked yet (the server would refuse every quote): say so instead of a form that cannot work.
  Widget _comingSoon(ThemeData theme) => Scaffold(
        appBar: AppBar(title: const Text('Interstate waybill')),
        body: ListView(key: const ValueKey('interstate-coming-soon'), padding: const EdgeInsets.all(24), children: [
          Icon(Icons.local_shipping_outlined, size: 56, color: theme.colorScheme.primary),
          const SizedBox(height: 12),
          Text('Coming soon', textAlign: TextAlign.center, style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800)),
          const SizedBox(height: 8),
          const Text('$interstateComingSoon Within Lagos or Enugu, you can send a package today.', textAlign: TextAlign.center),
          const SizedBox(height: 20),
          FilledButton(onPressed: () => context.go('/send'), child: const Text('Send within the city')),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (ref.watch(interstateOpenProvider).value == false) return _comingSoon(theme);
    final origins = ref.watch(waybillOriginsProvider).value ?? const <WaybillOrigin>[];
    final cities = waybillDestinationsProvider(_origin);
    final read = ref.watch(cities);
    final routes = read.value;
    final areas = ref.watch(areasProvider).value ?? builtInAreas;
    final originInfo = origins.where((o) => o.id == _origin).firstOrNull;
    final dest = routes?.destinations.where((d) => d.city == _destination).firstOrNull;
    final pickup = _firstMile == 'pickup' && (originInfo?.homePickup ?? true);
    final door = _lastMile == 'door' && (dest?.doorDelivery ?? true);
    final here = ref.watch(placeProvider);
    final dropoffHubs = _nearestFirst(routes?.dropoffHubs ?? const [], here);
    final collectionHubs = _nearestFirst(dest?.collectionHubs ?? const [], here);
    final from = pickup ? null : _hub(dropoffHubs, _originHub);
    final to = door ? null : _hub(collectionHubs, _destHub);
    final b = _quote?.breakdown;

    Widget section(String title) => Padding(
          padding: const EdgeInsets.fromLTRB(0, 20, 0, 8),
          child: Text(title, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
        );

    Widget person(_Person p, String who, String city, bool withAddress) => Column(children: [
          const SizedBox(height: 12), // the field's label reaches above its edge
          TextField(controller: p.name, decoration: InputDecoration(labelText: '$who name'), onChanged: (_) => _changed()),
          const SizedBox(height: 8),
          TextField(
            controller: p.phone,
            keyboardType: TextInputType.phone,
            decoration: InputDecoration(labelText: '$who phone', errorText: p.wrongPhone ? invalidPhoneMessage : null, errorMaxLines: 6),
            onChanged: (_) {
              p.wrongPhone = false;
              _changed();
            },
          ),
          if (withAddress) ...[
            const SizedBox(height: 8),
            DropdownButtonFormField<Area>(
              key: ValueKey('$who-area-$city'),
              initialValue: p.area != null && p.area!.city == city ? p.area : null,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Area'),
              items: [for (final a in areas.where((a) => a.city == city)) DropdownMenuItem(value: a, child: WholeText(a.name))],
              onChanged: (a) {
                p.area = a;
                _changed();
              },
            ),
            const SizedBox(height: 8),
            TextField(
              controller: p.line,
              maxLength: 200,
              decoration: const InputDecoration(label: WholeText('Street address and landmark'), hintText: 'With the house and the estate', counterText: ''),
              onChanged: (_) => _changed(),
            ),
          ],
        ]);

    Widget hubsToChoose(String title, List<WaybillHub> hubs, WaybillHub chosen, void Function(String id) choose) => Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(padding: const EdgeInsets.only(top: 4), child: Text(title, style: const TextStyle(fontWeight: FontWeight.w700))),
            RadioGroup<String>(
              groupValue: chosen.id,
              onChanged: (id) {
                if (id != null) choose(id);
                _changed();
              },
              child: Column(children: [
                for (final hub in hubs)
                  RadioListTile(
                    value: hub.id,
                    contentPadding: EdgeInsets.zero,
                    title: Text(hub.name),
                    subtitle: switch ([hub.address, hub.hours].where((words) => words.isNotEmpty).join('\n')) {
                      '' => null,
                      final where => Text(where),
                    },
                  ),
              ]),
            ),
          ],
        );

    return Scaffold(
      appBar: AppBar(title: const Text('Interstate waybill')),
      body: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: [
        SegmentedButton<bool>(
          segments: const [
            ButtonSegment(value: false, label: Text('Within the city')),
            ButtonSegment(value: true, label: Text('Interstate')),
          ],
          selected: const {true},
          onSelectionChanged: (s) {
            if (!s.first) context.go('/send');
          },
        ),
        section('Route'),
        DropdownButtonFormField<String>(
          key: const ValueKey('wb-from'),
          initialValue: _origin,
          decoration: const InputDecoration(labelText: 'From'),
          items: [
            for (final o in origins.isEmpty ? const [WaybillOrigin(id: 'lagos', name: 'Lagos'), WaybillOrigin(id: 'enugu', name: 'Enugu')] : origins)
              DropdownMenuItem(value: o.id, child: Text(o.name)),
          ],
          onChanged: (v) {
            _chosenOrigin = v ?? 'lagos';
            _destination = null;
            _originHub = null;
            _changed();
          },
        ),
        const SizedBox(height: 8),
        DropdownButtonFormField<String>(
          key: ValueKey('wb-to-$_origin'),
          initialValue: _destination,
          isExpanded: true,
          decoration: const InputDecoration(labelText: 'To'),
          items: [
            for (final d in routes?.destinations ?? const <WaybillDestination>[])
              DropdownMenuItem(
                value: d.city,
                child: WholeText(
                  '${d.name}: from ${formatNaira(d.fromKobo)}, '
                  '${d.transitDays.first == d.transitDays.last ? '${d.transitDays.first} day' : '${d.transitDays.first}–${d.transitDays.last} days'}',
                ),
              ),
          ],
          onChanged: (v) {
            _destination = v;
            _destHub = null;
            _changed();
          },
        ),
        if (routes == null && read.hasError) ...[
          ProblemText('${read.error}'),
          const SizedBox(height: 8),
          TryAgainButton(() => ref.refresh(cities.future).then((_) {}, onError: (_) {})),
        ],
        section('How does it start?'),
        RadioGroup<String>(
          groupValue: pickup ? 'pickup' : 'dropoff',
          onChanged: (v) {
            _firstMile = v ?? 'pickup';
            _changed();
          },
          child: Column(children: [
            RadioListTile(
              value: 'pickup',
              enabled: originInfo?.homePickup ?? true,
              contentPadding: EdgeInsets.zero,
              title: const Text('A rider picks it up'),
              subtitle: const Text('From your address, taken to our hub'),
            ),
            const RadioListTile(
              value: 'dropoff',
              contentPadding: EdgeInsets.zero,
              title: Text('I’ll drop it at a hub'),
              subtitle: Text('No pickup fee'),
            ),
          ]),
        ),
        if (from != null) hubsToChoose('Drop-off hub', dropoffHubs, from, (id) => _originHub = id),
        person(_sender, 'Sender', _origin, pickup),
        section('How does it end?'),
        RadioGroup<String>(
          groupValue: door ? 'door' : 'collect',
          onChanged: (v) {
            _lastMile = v ?? 'door';
            _changed();
          },
          child: Column(children: [
            RadioListTile(
              value: 'door',
              enabled: dest?.doorDelivery ?? true,
              contentPadding: EdgeInsets.zero,
              title: const Text('Door delivery'),
              subtitle: Text(dest == null || dest.doorDelivery ? 'A rider delivers to the recipient' : 'Not available in this city yet'),
            ),
            const RadioListTile(
              value: 'collect',
              contentPadding: EdgeInsets.zero,
              title: Text('Collect at a hub'),
              subtitle: Text('The recipient shows a collection code'),
            ),
          ]),
        ),
        if (to != null) hubsToChoose('Collection point', collectionHubs, to, (id) => _destHub = id),
        person(_recipient, 'Recipient', _destination ?? '', door),
        section('The package'),
        Wrap(spacing: 8, runSpacing: 4, children: [
          for (final (id, label, hint) in _sizes)
            ChoiceChip(
              label: Text('$label · $hint'),
              selected: _size == id,
              onSelected: (_) {
                _size = id;
                _changed();
              },
            ),
        ]),
        const SizedBox(height: 8),
        TextField(
          key: const ValueKey('wb-weight'),
          controller: _weight,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: const InputDecoration(labelText: 'Weight (kg)'),
          onChanged: (_) => _changed(),
        ),
        const SizedBox(height: 8),
        Wrap(spacing: 8, runSpacing: 4, children: [
          for (final e in _categories.entries)
            ChoiceChip(
              label: Text(e.value),
              selected: _category == e.key,
              onSelected: (_) {
                _category = e.key;
                _changed();
              },
            ),
        ]),
        const SizedBox(height: 8),
        TextField(controller: _what, maxLength: 200, decoration: const InputDecoration(label: WholeText('What is it? (optional)')), onChanged: (_) => _changed()),
        if (b != null) ...[
          const SizedBox(height: 16),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                _row('${_quote!.details.originCityName} → ${_quote!.details.destinationCityName} (${_quote!.details.weightKg.toStringAsFixed(1)} kg)', b.linehaulFeeKobo),
                if (b.pickupFeeKobo > 0) _row('Rider pickup', b.pickupFeeKobo),
                if (b.deliveryFeeKobo > 0) _row('Door delivery', b.deliveryFeeKobo),
                _row('Booking fee', b.serviceFeeKobo),
                _row('VAT on fees', b.vatKobo),
                const Divider(),
                _row('Total', b.totalKobo, bold: true),
                const SizedBox(height: 6),
                Text('Expected ${_quote!.etaText}', style: const TextStyle(fontWeight: FontWeight.w700)),
                Text(
                  'Carried by ${_quote!.details.carrierName}.',
                  style: theme.textTheme.bodySmall,
                ),
              ]),
            ),
          ),
          const SizedBox(height: 8),
          const HowToPay(),
        ],
      ]),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (_error != null) Padding(padding: const EdgeInsets.only(bottom: 8), child: ProblemText(_error)),
            PayProblem(_problem, busy: _busy),
            FilledButton(
              key: const ValueKey('waybill-primary'),
              onPressed: _busy ? null : (_quote == null ? () => _price(dest, pickup: pickup, door: door, from: from, to: to) : _book),
              child: Text(_busy
                  ? 'Please wait…'
                  : _quote == null
                      ? 'See price'
                      : 'Book & pay ${formatNaira(_quote!.breakdown.totalKobo)}'),
            ),
          ]),
        ),
      ),
    );
  }

  Widget _row(String label, int kobo, {bool bold = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(children: [
          Expanded(child: Text(label, style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w400))),
          Text(formatNaira(kobo), style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w400)),
        ]),
      );
}
