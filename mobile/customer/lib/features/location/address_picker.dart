import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/gm_map.dart';
import '../../widgets.dart' show WholeText;
import '../cart/contact_phone.dart';
import '../orders/order_parts.dart' show ProblemText;
import 'address_fields.dart';

/// The device's position, behind a port so tests can fake it. Only asked when the customer taps
/// "Use my current location"; the position is sent once to the API to find the address and is not tracked.
abstract class CustomerLocation {
  /// The current fix, or throws [LocationUnavailable] with a message to show.
  Future<GeoPoint> current();
}

class LocationUnavailable implements Exception {
  const LocationUnavailable(this.message);
  final String message;
  @override
  String toString() => message;
}

class GeolocatorCustomerLocation implements CustomerLocation {
  @override
  Future<GeoPoint> current() async {
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        throw const LocationUnavailable('Turn on location services, or search for your address instead.');
      }
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) permission = await Geolocator.requestPermission();
      if (permission == LocationPermission.denied || permission == LocationPermission.deniedForever) {
        throw const LocationUnavailable('Location permission is off. Search for your address instead.');
      }
      final p = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 12)),
      );
      return GeoPoint(lat: p.latitude, lng: p.longitude);
    } on LocationUnavailable {
      rethrow;
    } on TimeoutException {
      throw const LocationUnavailable("We couldn't get a GPS fix. Try again outside, or search for your address.");
    } catch (_) {
      // Switched off while it was looked for, the question about it is open already, or the phone can't say.
      throw const LocationUnavailable("We couldn't find where you are. Try again, or search for your address.");
    }
  }
}

final customerLocationProvider = Provider<CustomerLocation>((ref) => GeolocatorCustomerLocation());

/// Where the phone is, only when the customer has already allowed location (this never asks): checkout uses it
/// to say when the delivery address is far from them. Null when it is not known.
final knownPositionProvider = FutureProvider.autoDispose<GeoPoint?>((ref) async {
  try {
    final permission = await Geolocator.checkPermission();
    if (permission != LocationPermission.always && permission != LocationPermission.whileInUse) return null;
    final last = await Geolocator.getLastKnownPosition().catchError((_) => null);
    final p = last ??
        await Geolocator.getCurrentPosition(
          locationSettings: const LocationSettings(accuracy: LocationAccuracy.medium, timeLimit: Duration(seconds: 10)),
        );
    return GeoPoint(lat: p.latitude, lng: p.longitude);
  } catch (_) {
    return null; // no permission yet, no location services, no fix: nothing to compare with
  }
});

/// What the picker returns: the address details plus the pin the customer confirmed.
class PickedAddress {
  const PickedAddress({required this.address, required this.serviceable, this.precise = false, this.placeId});
  final DeliveryAddress address;
  final bool serviceable;
  final bool precise;
  final String? placeId;
}

/// How the picker opens: on the search box, finding the phone's position at once, or on the map with a pin to move.
enum AddressStart { search, myLocation, map }

/// Opens the address picker. Search goes through the Yummy Chops API (Google Places behind it when configured,
/// the neighbourhood list otherwise), so no Google key is in the app for this. "Choose on the map" needs Google map
/// tiles (a build with MAPS_ENABLED and the app's Maps key); without them the picker offers search and GPS only.
///
/// [save] is for an address of the address book. The picker stays open until it is saved, so nothing that was typed is
/// lost when that fails, and it asks for the number the rider calls: orders placed without checkout (Yummy, WhatsApp) have
/// one then, too. With [askName] it also asks what they call it. [change]: the address to start from.
Future<PickedAddress?> pickDeliveryAddress(
  BuildContext context, {
  String title = 'Delivery address',
  AddressStart start = AddressStart.search,
  Future<void> Function(DeliveryAddress address)? save,
  bool askName = false,
  DeliveryAddress? change,
}) =>
    // Root navigator: a focused full-screen step above the tab bar and the assistant button.
    Navigator.of(context, rootNavigator: true).push<PickedAddress>(
      MaterialPageRoute(
        fullscreenDialog: true,
        builder: (_) => AddressPickerScreen(title: title, start: start, save: save, askName: askName, change: change),
      ),
    );

class AddressPickerScreen extends ConsumerStatefulWidget {
  const AddressPickerScreen({
    super.key,
    this.title = 'Delivery address',
    this.start = AddressStart.search,
    this.save,
    this.askName = false,
    this.change,
  });
  final String title;
  final AddressStart start;
  final Future<void> Function(DeliveryAddress address)? save;
  final bool askName;
  final DeliveryAddress? change;

  @override
  ConsumerState<AddressPickerScreen> createState() => _AddressPickerScreenState();
}

class _AddressPickerScreenState extends ConsumerState<AddressPickerScreen> {
  final _query = TextEditingController();
  final _name = TextEditingController();
  final _line1 = TextEditingController();
  final _door = DoorText();
  final _landmark = TextEditingController();
  final _phone = TextEditingController();
  String _session = newPlacesSession();
  Timer? _debounce;
  int _searchId = 0;
  List<PlaceSuggestion> _suggestions = const [];
  bool _searching = false;
  bool _saving = false;

  /// How a place is being looked up, and how many were asked for: only the answer to the last one counts.
  AddressStart? _looking;
  int _lookups = 0;
  String? _error;

  /// The place of the address that is being changed, and whether another one was looked at since.
  PlaceLookup? _before;
  bool _looked = false;
  PlaceLookup? _chosen;
  GeoPoint? _pin;

  /// "Choose on the map": the pin the customer is moving, before the API turns it into an address.
  bool _onMap = false;
  GeoPoint? _mapPin;

  @override
  void initState() {
    super.initState();
    if (widget.change case final address?) {
      _before = PlaceLookup(
        serviceable: true,
        city: address.city.toLowerCase(),
        // Its pin was confirmed when it was saved.
        place: PlaceResult(formattedAddress: addressLine(address), location: address.location, area: address.area, precision: 'street'),
      );
      _name.text = address.label ?? '';
      _phone.text = address.contactPhone ?? '';
      _asItWas(address);
      return;
    }
    if (widget.save != null) {
      final user = ref.read(authRepositoryProvider).currentUser;
      _phone.text = initialContactPhone(
            remembered: ref.read(contactPhoneStoreProvider).phoneFor(user?.uid),
            saved: ref.read(addressesProvider).of(user?.uid) ?? const [],
            account: user?.phone,
          ) ??
          '';
    }
    if (widget.start == AddressStart.myLocation) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _useMyLocation());
    } else if (widget.start == AddressStart.map && googleMapsReady) {
      _onMap = true;
      _mapPin = ref.read(placeProvider).near;
    }
  }

  void _asItWas(DeliveryAddress address) {
    _chosen = _before;
    _looked = false;
    _pin = address.location;
    _line1.text = address.line1;
    _door.door = address.door;
    _landmark.text = address.instructions ?? '';
  }

  /// One step back, or null at the first one: then the picker closes.
  VoidCallback? get _back {
    if (_onMap || (_chosen != null && !identical(_chosen, _before))) {
      return () => _go(() {
            _chosen = null;
            _onMap = false;
          });
    }
    if (_chosen != null || _before == null) return null;
    // To the address that is being changed, with what was typed there, unless another place took its room.
    return () => _go(() {
          _chosen = _before;
          if (_looked) _asItWas(widget.change!);
        });
  }

  /// To another step. A place that is still being looked up does not come along.
  void _go(VoidCallback step) => setState(() {
        _lookups++;
        _looking = null;
        _error = null;
        step();
      });

  void _openMap() => _go(() {
        _onMap = true;
        _mapPin ??= ref.read(placeProvider).near;
      });

  /// Shows the place that [ask] finds, unless another one was asked for since.
  Future<void> _lookUp(AddressStart how, Future<PlaceLookup> Function() ask, {GeoPoint? pin}) async {
    final mine = ++_lookups;
    bool counts() => mounted && mine == _lookups;
    setState(() {
      _looking = how;
      _error = null;
    });
    try {
      final found = await ask();
      if (counts()) _show(found, pin: pin);
    } on LocationUnavailable catch (e) {
      if (counts()) setState(() => _error = e.message);
    } on ApiException catch (e) {
      if (counts()) setState(() => _error = e.message);
    } finally {
      if (counts()) setState(() => _looking = null);
    }
  }

  /// The spot the customer chose on the map, as an address the rider can find (the API looks it up).
  Future<void> _useMapSpot() async {
    final spot = _mapPin;
    if (spot == null) return;
    // With the exact spot, not the looked-up centre.
    await _lookUp(AddressStart.map, () => ref.read(apiProvider).reverseGeocode(spot), pin: spot);
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _query.dispose();
    _name.dispose();
    _line1.dispose();
    _door.dispose();
    _landmark.dispose();
    _phone.dispose();
    super.dispose();
  }

  void _onQuery(String text) {
    _debounce?.cancel();
    final q = text.trim();
    if (q.length < 3) {
      setState(() => _suggestions = const []);
      return;
    }
    _debounce = Timer(const Duration(milliseconds: 350), () => _search(q));
  }

  /// Where they are, as far as the app knows: the search then says how far a place is, and what is near comes first. The area
  /// that the app only starts with says nothing about it: without anything else the server looks in every city.
  ({GeoPoint? near, String? city}) get _here {
    if (ref.read(areaProvider.notifier).chosen != null) return ref.read(placeProvider);
    final phone = ref.read(knownPositionProvider).value;
    return (near: phone, city: phone == null ? null : nearestArea(phone, ref.read(areasProvider).value ?? builtInAreas)?.city);
  }

  Future<void> _search(String q) async {
    final id = ++_searchId;
    setState(() {
      _searching = true;
      _error = null;
    });
    try {
      final (:near, :city) = _here;
      final found = await ref.read(apiProvider).placeSuggestions(q, session: _session, near: near, city: city);
      if (mounted && id == _searchId) setState(() => _suggestions = found);
    } on ApiException catch (e) {
      if (mounted && id == _searchId) setState(() => _error = e.message);
    } finally {
      if (mounted && id == _searchId) setState(() => _searching = false);
    }
  }

  Future<void> _choose(PlaceSuggestion s) => _lookUp(AddressStart.search, () async {
        final found = await ref.read(apiProvider).placeDetails(s.placeId, session: _session);
        _session = newPlacesSession(); // the pick ends this search session
        return found;
      });

  Future<void> _useMyLocation() => _lookUp(AddressStart.myLocation, () async {
        final api = ref.read(apiProvider);
        return api.reverseGeocode(await ref.read(customerLocationProvider).current());
      });

  void _show(PlaceLookup lookup, {GeoPoint? pin}) {
    setState(() {
      _looked = true;
      _chosen = lookup;
      _onMap = false;
      _pin = pin ?? lookup.place.location;
      _line1.text = lookup.place.isPrecise ? lookup.place.formattedAddress : '';
      _door.door = (estate: null, building: null, gate: null); // another place has another door
      _landmark.clear();
      _error = null;
    });
  }

  Future<void> _confirm() async {
    final chosen = _chosen!;
    final line1 = _line1.text.trim();
    if (line1.length < 3) {
      setState(() => _error = 'Add your street and house number so the rider can find you');
      return;
    }
    final phone = riderContactPhone(_phone.text);
    if (phone == null && _phone.text.trim().isNotEmpty) {
      setState(() => _error = invalidPhoneMessage);
      return;
    }
    final name = _name.text.trim();
    final landmark = _landmark.text.trim();
    final address = chosen
        .toAddress(
          label: name.isEmpty ? null : name,
          line1: line1,
          instructions: landmark.isEmpty ? null : landmark,
          pin: _pin,
          contactPhone: phone,
        )
        .withDoor(_door.door);
    if (widget.save case final save?) {
      if (_saving) return;
      setState(() {
        _saving = true;
        _error = null;
      });
      try {
        await save(address);
      } on ApiException catch (e) {
        if (mounted) setState(() => _error = e.message);
        return;
      } finally {
        if (mounted) setState(() => _saving = false);
      }
      if (!mounted) return; // closed meanwhile
    }
    closeSheet(
      context,
      PickedAddress(
        address: address,
        serviceable: chosen.serviceable,
        precise: chosen.place.isPrecise,
        placeId: chosen.place.placeId,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final back = _back;
    final page = Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        leading: back == null
            ? null
            : IconButton(
                tooltip: _chosen == null && !_onMap ? 'Back to the address' : 'Back to search',
                icon: const Icon(Icons.arrow_back_rounded),
                onPressed: back,
              ),
      ),
      body: _chosen != null
          ? _confirmView(context, _chosen!)
          : _onMap
              ? _mapView(context)
              : _searchView(context),
      bottomNavigationBar: _chosen == null
          ? (_onMap ? _mapBar(context) : null)
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  if (_error != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: Semantics(
                        liveRegion: true,
                        child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error, fontWeight: FontWeight.w600)),
                      ),
                    ),
                  FilledButton(
                    onPressed: _chosen!.serviceable && !_saving ? _confirm : null,
                    child: Text(_saving ? 'Saving…' : widget.askName ? 'Save address' : 'Use this address'),
                  ),
                  if (!_chosen!.serviceable)
                    TextButton(onPressed: () => setState(() => _chosen = null), child: const Text('Choose another address')),
                ]),
              ),
            ),
    );
    // The phone's own "back" goes the same steps: it does not throw away what was typed.
    return PopScope(
      canPop: back == null,
      onPopInvokedWithResult: (left, _) => left ? null : back?.call(),
      child: page,
    );
  }

  Widget _searchView(BuildContext context) {
    final theme = Theme.of(context);
    ref.watch(knownPositionProvider); // there when they search
    // Not for one that is going to be saved: it would be there twice.
    final saved = widget.save != null
        ? const <DeliveryAddress>[]
        : ref.watch(addressesProvider).of(ref.watch(signedInUidProvider)) ?? const <DeliveryAddress>[];
    return ListView(padding: const EdgeInsets.all(16), children: [
      TextField(
        controller: _query,
        autofocus: true,
        textInputAction: TextInputAction.search,
        decoration: InputDecoration(
          label: const WholeText('Search street, estate or landmark'),
          prefixIcon: const Icon(Icons.search_rounded),
          suffixIcon: _searching || _looking == AddressStart.search ? const Padding(padding: EdgeInsets.all(14), child: SizedBox.square(dimension: 18, child: CircularProgressIndicator(strokeWidth: 2))) : null,
        ),
        onChanged: _onQuery,
        onSubmitted: (q) => q.trim().length >= 3 ? _search(q.trim()) : null,
      ),
      const SizedBox(height: 8),
      ListTile(
        contentPadding: EdgeInsets.zero,
        leading: _looking == AddressStart.myLocation
            ? const SizedBox.square(dimension: 24, child: CircularProgressIndicator(strokeWidth: 2.5))
            : Icon(Icons.my_location_rounded, color: theme.colorScheme.primary),
        title: const Text('Use my current location', style: TextStyle(fontWeight: FontWeight.w700)),
        subtitle: const Text('Asked once to find your address; Yummy Chops does not track you'),
        onTap: _looking == AddressStart.myLocation ? null : _useMyLocation,
      ),
      if (googleMapsReady)
        ListTile(
          key: const ValueKey('choose-on-map'),
          contentPadding: EdgeInsets.zero,
          leading: Icon(Icons.map_rounded, color: theme.colorScheme.primary),
          title: const Text('Choose on the map', style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: const Text('Move the pin to your gate'),
          onTap: _openMap,
        ),
      ProblemText(_error),
      for (final s in _suggestions)
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: Icon(s.source == 'google' ? Icons.place_rounded : Icons.location_city_rounded),
          title: Text(s.title),
          subtitle: Text([
            if (s.subtitle.isNotEmpty) s.subtitle,
            if (s.source != 'google') 'Neighbourhood',
            if (s.distanceM != null) _distance(s.distanceM!),
          ].join(' · ')),
          onTap: () => _choose(s),
        ),
      if (_query.text.trim().length >= 3 && !_searching && _suggestions.isEmpty && _error == null)
        const Padding(padding: EdgeInsets.symmetric(vertical: 12), child: Text('No matches yet. Try the estate, street or a nearby landmark.')),
      if (saved.isNotEmpty && _suggestions.isEmpty) ...[
        const SizedBox(height: 12),
        Text('Saved addresses', style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
        for (final a in saved)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.bookmark_rounded),
            title: AddressText(a),
            onTap: () => closeSheet(context, PickedAddress(address: a, serviceable: true)),
          ),
      ],
    ]);
  }

  /// "Choose on the map": a Google map with one pin the customer drags to their gate.
  Widget _mapView(BuildContext context) {
    final theme = Theme.of(context);
    final pin = _mapPin ?? ref.read(placeProvider).near;
    return ListView(padding: const EdgeInsets.all(16), children: [
      Text('Drag the pin to where the rider should stop, then tap "Use this spot".', style: theme.textTheme.bodyMedium),
      const SizedBox(height: 12),
      GmMap(
        height: 380,
        pins: [MapPin(pin, PinKind.home, label: 'Deliver here')],
        onPinMoved: (p) => setState(() => _mapPin = p),
      ),
      ProblemText(_error),
    ]);
  }

  Widget _mapBar(BuildContext context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
          child: FilledButton.icon(
            key: const ValueKey('use-map-spot'),
            onPressed: _looking == null ? _useMapSpot : null,
            icon: _looking == AddressStart.map
                ? const SizedBox.square(dimension: 18, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.check_rounded),
            label: const Text('Use this spot'),
          ),
        ),
      );

  Widget _confirmView(BuildContext context, PlaceLookup chosen) {
    final theme = Theme.of(context);
    final place = chosen.place;
    final unmoved = identical(chosen, _before);
    return ListView(padding: const EdgeInsets.all(16), children: [
      GmMap(
        height: 190,
        pins: [MapPin(_pin ?? place.location, PinKind.home, label: place.area ?? 'Your address')],
        onPinMoved: (p) => setState(() => _pin = p),
      ),
      if (googleMapsReady)
        Padding(padding: const EdgeInsets.only(top: 6), child: Text('Drag the pin to your exact gate if it is off.', style: theme.textTheme.bodySmall)),
      const SizedBox(height: 12),
      if (unmoved)
        Card(
          child: ListTile(
            leading: const Icon(Icons.wrong_location_outlined),
            title: const Text('Is it another place now?', style: TextStyle(fontWeight: FontWeight.w800)),
            subtitle: const Text('Find it here'),
            trailing: const Icon(Icons.chevron_right_rounded),
            onTap: () => setState(() => _chosen = null),
          ),
        )
      else
        Card(
          color: chosen.serviceable ? theme.colorScheme.secondaryContainer : theme.colorScheme.errorContainer,
          child: ListTile(
            leading: Icon(chosen.serviceable ? Icons.check_circle_rounded : Icons.block_rounded),
            title: Text(chosen.serviceable ? 'Yummy Chops delivers here' : 'Outside our delivery area for now',
                style: const TextStyle(fontWeight: FontWeight.w800)),
            subtitle: Text(place.formattedAddress),
          ),
        ),
      if (!place.isPrecise)
        Padding(
          padding: const EdgeInsets.only(top: 4),
          child: Text(
            place.source == 'google'
                ? 'This pin is approximate. Add your street, house number and a landmark below.'
                : 'This is the neighbourhood centre. Add your street, house number and a landmark below.',
            style: theme.textTheme.bodySmall,
          ),
        ),
      const SizedBox(height: 12),
      if (widget.askName) ...[
        TextField(
          controller: _name,
          maxLength: 40,
          textCapitalization: TextCapitalization.sentences,
          decoration: const InputDecoration(label: WholeText('Name (optional)'), hintText: "Home, work, Mum's place", counterText: ''),
        ),
        const SizedBox(height: 12),
      ],
      TextField(
        controller: _line1,
        maxLength: 200,
        decoration: InputDecoration(
          label: const WholeText('Street and house number'),
          helperText: unmoved ? 'For another street, find the place above, so that the pin moves too.' : null,
          helperMaxLines: 3,
          counterText: '',
        ),
      ),
      SizedBox(height: unmoved ? 20 : 12), // the words under the field are not about the next one
      DoorFields(_door),
      TextField(
        controller: _landmark,
        maxLength: 300,
        maxLines: null,
        decoration: const InputDecoration(label: WholeText('Landmark or directions (optional)'), counterText: ''),
      ),
      if (widget.save != null) ...[
        const SizedBox(height: 8),
        TextField(
          controller: _phone,
          keyboardType: TextInputType.phone,
          decoration: const InputDecoration(label: WholeText('Phone number'), helperText: 'The rider calls this number'),
        ),
      ],
    ]);
  }
}

String _distance(int metres) => metres < 1000 ? '$metres m' : '${(metres / 1000).toStringAsFixed(1)} km';
