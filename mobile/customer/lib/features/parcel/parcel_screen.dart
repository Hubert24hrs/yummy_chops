import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/components.dart';
import '../../ui/illustrations.dart';
import '../../ui/payment_picker.dart';
import '../../widgets.dart' show WholeText;
import '../cart/contact_phone.dart' show invalidPhoneMessage, riderContactPhone;
import '../location/address_fields.dart';
import '../location/address_picker.dart';
import '../orders/order_parts.dart' show ProblemText;
import 'waybill_screen.dart';

const _sizes = [
  ('small', 'Small', 'Documents, phone, shoes · up to 5 kg', Icons.mail_outline_rounded),
  ('medium', 'Medium', 'Shoebox to small carton · up to 10 kg', Icons.inventory_2_outlined),
  ('large', 'Large', 'Bulky but fits a bike · up to 20 kg', Icons.luggage_outlined),
];
const _categories = {
  'documents': 'Documents',
  'clothing': 'Clothing',
  'electronics': 'Electronics',
  'food': 'Food',
  'cosmetics': 'Cosmetics',
  'household': 'Household',
  'other': 'Other',
};

/// Package Delivery: price a bike delivery within Lagos or Enugu, now or scheduled, then book and pay.
class ParcelScreen extends ConsumerStatefulWidget {
  const ParcelScreen({super.key});

  @override
  ConsumerState<ParcelScreen> createState() => _ParcelScreenState();
}

class _StopFields {
  final line = TextEditingController();
  final name = TextEditingController();
  final phone = TextEditingController();
  final notes = TextEditingController();

  /// The rider could not call the number that is typed: its field says so until it is changed.
  bool wrongPhone = false;
  Area? area;

  /// The exact place, once the customer has found it. Without one, the price and the rider's map start from the
  /// middle of the [area].
  GeoPoint? pin;

  /// What the address chosen last has put into [notes] and [phone].
  String _itsNotes = '';
  String _itsPhone = '';

  /// Puts in an address that was found or saved, instead of the one before. A package has no fields of its own for the
  /// estate, the house and the gate: they go with the street and the instructions. What the customer typed stays.
  void take(DeliveryAddress a) {
    pin = a.location;
    line.text = _upTo(200, addressLine(a.copyWith(area: null))); // the area is a field of its own
    final typed = (notes.text.startsWith(_itsNotes) ? notes.text.substring(_itsNotes.length) : notes.text)
        .replaceFirst(RegExp(r'^[ ·]+'), '');
    _itsNotes = _upTo(300, [if (a.gate != null) 'Gate: ${a.gate}', ?a.instructions].join(' · '));
    notes.text = _upTo(300, [_itsNotes, typed].where((text) => text.isNotEmpty).join(' · '));
    if (phone.text.trim().isEmpty || phone.text == _itsPhone) {
      phone.text = _itsPhone = a.contactPhone ?? '';
      wrongPhone = false;
    }
  }

  /// The server takes no longer text.
  static String _upTo(int longest, String text) => text.length > longest ? text.substring(0, longest) : text;

  void dispose() {
    line.dispose();
    name.dispose();
    phone.dispose();
    notes.dispose();
  }
}

class _ParcelScreenState extends ConsumerState<ParcelScreen> {
  final _pickup = _StopFields();
  final _dropoff = _StopFields();
  final _what = TextEditingController();
  String _size = 'small';
  String _category = 'documents';
  DateTime? _when;
  ParcelQuote? _quote;
  String? _error;

  /// Why there is no price or no booking, from the server.
  ApiException? _problem;
  bool _busy = false;
  final _scroll = ScrollController();
  final _orderKey = IdempotencyKey('parcel');
  final _checkoutKey = IdempotencyKey('checkout');

  @override
  void initState() {
    super.initState();
    areasWhenOpened(ref);
    final user = ref.read(authStateProvider).value ?? ref.read(authRepositoryProvider).currentUser;
    _pickup.name.text = user?.name ?? '';
    _pickup.phone.text = user?.phone ?? '';
    _pickup.area = ref.read(areaProvider);
  }

  @override
  void dispose() {
    _pickup.dispose();
    _dropoff.dispose();
    _what.dispose();
    _scroll.dispose();
    super.dispose();
  }

  /// How often something changed that the price depends on. A price that was asked for before that is not shown.
  int _changes = 0;

  void _changed() => setState(() {
        _changes++;
        _quote = null;
      });

  String? _validate() {
    for (final s in [_pickup, _dropoff]) {
      s.wrongPhone = s.phone.text.trim().isNotEmpty && riderContactPhone(s.phone.text) == null;
    }
    for (final (label, s) in [('pickup', _pickup), ('drop-off', _dropoff)]) {
      if (s.area == null) return 'Choose the $label area';
      if (s.line.text.trim().length < 3) return 'Enter the $label street address';
      if (s.name.text.trim().length < 2) return 'Enter the ${label == 'pickup' ? 'sender' : 'recipient'}’s name';
      if (riderContactPhone(s.phone.text) == null) {
        s.wrongPhone = true;
        return 'Check the ${label == 'pickup' ? 'sender' : 'recipient'}’s phone number';
      }
    }
    if (_pickup.area!.city != _dropoff.area!.city) {
      return ref.read(interstateOpenProvider).value == true
          ? 'Pickup and drop-off must be in the same city. For another city, choose Interstate at the top of this screen.'
          : 'Pickup and drop-off must be in the same city. Interstate waybill is coming soon.';
    }
    return null;
  }

  ParcelStop _stop(_StopFields s) => ParcelStop(
        name: s.name.text.trim(),
        phone: riderContactPhone(s.phone.text) ?? s.phone.text.trim(),
        line1: s.line.text.trim(),
        area: s.area!.name,
        city: s.area!.cityName,
        location: s.pin ?? s.area!.location,
        instructions: s.notes.text.trim().isEmpty ? null : s.notes.text.trim(),
      );

  /// The exact place of a stop: the address search, this phone's GPS, the map or a saved address.
  Future<void> _find(_StopFields s, String title) async {
    final picked = await pickDeliveryAddress(context, title: title);
    if (picked == null || !mounted) return;
    final areas = ref.read(areasProvider).value ?? builtInAreas;
    final a = picked.address;
    s.take(a);
    s.area = areas.where((x) => x.name == a.area && x.cityName == a.city).firstOrNull ?? nearestArea(a.location, areas) ?? s.area;
    _error = null;
    _problem = null;
    _changed();
  }

  Future<void> _price() async {
    if (_busy) return;
    final missing = _validate();
    setState(() {
      _busy = missing == null;
      _error = missing;
      _problem = null;
    });
    if (missing != null) return;
    final asked = _changes;
    try {
      final q = await ref.read(apiProvider).parcelQuote(
            pickup: _stop(_pickup),
            dropoff: _stop(_dropoff),
            size: _size,
            category: _category,
            description: _what.text.trim(),
            scheduledFor: _when,
          );
      if (!mounted || asked != _changes) return; // they ask again: it would be booked as it was then
      setState(() {
        _quote = q;
        // A new price is a new booking: it never goes out with the keys of the last one.
        _orderKey.renew();
        _checkoutKey.renew();
      });
      // Bring the price breakdown into view.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scroll.hasClients) {
          _scroll.animateTo(_scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 350), curve: Curves.easeOut);
        }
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
      final order = await _orderKey.send(quote.id, (key) => api.createParcel(quote.id, key));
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

  Future<void> _schedule() async {
    final now = DateTime.now();
    final day = await showDatePicker(context: context, firstDate: now, lastDate: now.add(const Duration(days: 6)), initialDate: now);
    if (day == null || !mounted) return;
    final time = await showTimePicker(context: context, initialTime: const TimeOfDay(hour: 10, minute: 0), helpText: 'Pickup time (7am – 9pm)');
    if (time == null || !mounted) return;
    _when = DateTime(day.year, day.month, day.day, time.hour, time.minute);
    _changed();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final areas = ref.watch(areasProvider).value ?? builtInAreas;
    final b = _quote?.breakdown;
    return Scaffold(
      appBar: AppBar(title: const Text('Package Delivery')),
      body: ListView(controller: _scroll, padding: const EdgeInsets.fromLTRB(16, 0, 16, 24), children: [
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(color: theme.colorScheme.secondaryContainer, borderRadius: BorderRadius.circular(GmRadius.lg)),
          child: const Row(children: [
            SizedBox(width: 84, height: 70, child: CustomPaint(painter: ParcelIllustration())),
            SizedBox(width: 12),
            Expanded(child: Text('Send anything that fits on a bike, across Lagos or Enugu. You see the exact price before you pay.')),
          ]),
        ),
        _section(context, 'Pickup', Icons.trip_origin_rounded),
        _stopForm(_pickup, areas, who: 'Sender'),
        _section(context, 'Drop-off', Icons.location_on_rounded),
        _stopForm(_dropoff, areas, who: 'Recipient'),
        _section(context, 'What are you sending?', Icons.inventory_2_outlined),
        for (final (id, label, hint, icon) in _sizes)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Material(
              color: _size == id ? theme.colorScheme.primaryContainer : theme.colorScheme.surface,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(GmRadius.md),
                side: BorderSide(color: _size == id ? brandRed : theme.colorScheme.outline, width: _size == id ? 2 : 1),
              ),
              child: ListTile(
                leading: Icon(icon),
                title: Text(label, style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text(hint),
                trailing: _size == id ? Icon(Icons.check_circle_rounded, color: brandRed) : null,
                onTap: () {
                  _size = id;
                  _changed();
                },
              ),
            ),
          ),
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
        TextField(controller: _what, maxLength: 200, decoration: const InputDecoration(label: WholeText('Short description (optional)')), onChanged: (_) => _changed()),
        _section(context, 'When?', Icons.schedule_rounded),
        SegmentedButton<bool>(
          segments: const [
            ButtonSegment(value: false, label: Text('Now'), icon: Icon(Icons.bolt_rounded)),
            ButtonSegment(value: true, label: Text('Schedule'), icon: Icon(Icons.event_rounded)),
          ],
          selected: {_when != null},
          onSelectionChanged: (s) {
            if (s.first) {
              _schedule();
            } else {
              _when = null;
              _changed();
            }
          },
        ),
        if (_when != null)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text('Pickup ${MaterialLocalizations.of(context).formatMediumDate(_when!)} at ${TimeOfDay.fromDateTime(_when!).format(context)}',
                style: theme.textTheme.bodySmall),
          ),
        const SizedBox(height: 16),
        Card(
          margin: EdgeInsets.zero,
          child: ref.watch(interstateOpenProvider).value == false
              ? const ListTile(
                  key: ValueKey('interstate-coming-soon'),
                  leading: Icon(Icons.local_shipping_outlined),
                  title: Text('Sending to another city?', style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text(interstateComingSoon),
                )
              : ListTile(
                  key: const ValueKey('interstate-link'),
                  leading: const Icon(Icons.local_shipping_outlined),
                  title: const Text('Sending to another city?', style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: const Text('Book an interstate waybill: a rider picks it up, or you drop it at a hub.'),
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: () => context.go('/send?mode=interstate'),
                ),
        ),
        if (b != null) ...[
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(children: [
                _row('Delivery (${_quote!.distanceKm.toStringAsFixed(1)} km, $_size)', b.deliveryFeeKobo),
                _row('Booking fee', b.serviceFeeKobo),
                _row('VAT on fees', b.vatKobo),
                const Divider(),
                _row('Total', b.totalKobo, bold: true),
                const SizedBox(height: 6),
                Text(
                  '${_quote!.scheduledFor != null ? 'Scheduled pickup' : 'Rider assigned after payment'} · delivered around ${formatLagosWhen(_quote!.estimatedDeliveryAt)} · price held until ${formatLagosTime(_quote!.expiresAt)}',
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
              key: const ValueKey('parcel-primary'),
              onPressed: _busy ? null : (_quote == null ? _price : _book),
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

  Widget _stopForm(_StopFields s, List<Area> areas, {required String who}) {
    return Column(children: [
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(
          key: ValueKey('find-address-$who'),
          onPressed: _busy ? null : () => _find(s, who == 'Sender' ? 'Pickup address' : 'Drop-off address'),
          icon: Icon(s.pin == null ? Icons.search_rounded : Icons.check_circle_rounded),
          label: Text(s.pin == null ? 'Find the exact address' : 'Exact place set · change'),
        ),
      ),
      DropdownButtonFormField<Area>(
        // A new field when the address search changes the area: a form field keeps its first value otherwise.
        key: ValueKey('area-$who-${s.area?.name}-${s.pin}'),
        initialValue: s.area != null && areas.contains(s.area) ? s.area : null,
        isExpanded: true,
        decoration: const InputDecoration(labelText: 'Area'),
        items: [
          for (final a in areas) DropdownMenuItem(value: a, child: WholeText('${a.name}, ${a.cityName}')),
        ],
        onChanged: (a) {
          s.area = a;
          s.pin = null; // the exact place was somewhere else
          _changed();
        },
      ),
      const SizedBox(height: 8),
      TextField(
        controller: s.line,
        maxLength: 200,
        decoration: const InputDecoration(label: WholeText('Street address and landmark'), hintText: 'With the house and the estate', counterText: ''),
        onChanged: (_) => _changed(),
      ),
      const SizedBox(height: 8),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(child: TextField(controller: s.name, decoration: InputDecoration(label: WholeText('$who name')), onChanged: (_) => _changed())),
        const SizedBox(width: 8),
        Expanded(
          child: TextField(
            controller: s.phone,
            keyboardType: TextInputType.phone,
            decoration: InputDecoration(
              label: WholeText('$who phone'),
              errorText: s.wrongPhone ? invalidPhoneMessage : null,
              errorMaxLines: 12, // it is a narrow field
            ),
            onChanged: (_) {
              s.wrongPhone = false;
              _changed();
            },
          ),
        ),
      ]),
      const SizedBox(height: 8),
      TextField(
        controller: s.notes,
        maxLength: 300,
        decoration: const InputDecoration(label: WholeText('Instructions for the rider (optional)'), hintText: 'e.g. second gate, by the pharmacy', counterText: ''),
        onChanged: (_) => _changed(), // they are part of what is priced and booked
      ),
    ]);
  }

  Widget _section(BuildContext context, String title, IconData icon) => Padding(
        padding: const EdgeInsets.fromLTRB(0, 20, 0, 10),
        child: Row(children: [
          Icon(icon, size: 20, color: brandRed),
          const SizedBox(width: 8),
          Expanded(child: Text(title, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800))),
        ]),
      );

  Widget _row(String label, int kobo, {bool bold = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(children: [
          Expanded(child: Text(label, style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w400))),
          Text(formatNaira(kobo), style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w400)),
        ]),
      );
}
