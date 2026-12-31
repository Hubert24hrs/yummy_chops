import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../providers.dart';
import '../profile/account_section.dart' show homeAddress;

/// Shown at checkout while a delivery order has no phone number: the rider must be able to call the customer.
const missingPhoneMessage = 'Add a phone number so the rider can call you';

/// What the number of somebody who collects their order is for.
const collectorsPhoneNote = 'The shop calls it about the order. Most vouchers need it as well.';

/// Shown when the number typed is not a Nigerian phone number.
const invalidPhoneMessage = 'Enter a Nigerian phone number, like 0803 000 0000 or +234 803 000 0000';

/// The number the rider calls, in E.164 (+234…), or null when [input] is not a Nigerian phone number.
String? riderContactPhone(String? input) => input == null ? null : nigerianMobile(input);

/// The phone number used at the last checkout, kept on this phone so the next checkout is filled in. It belongs to
/// the customer who used it: after they sign out, the next person on the phone does not get their number (the rider
/// would call the wrong person).
abstract class ContactPhoneStore {
  /// The number [uid] used last, or null when the last checkout on this phone was someone else's.
  String? phoneFor(String? uid);
  Future<void> save(String phone, {String? uid});

  /// The account it belonged to is deleted.
  Future<void> forget();
}

/// In memory (tests, and when the phone's storage can't be read). A number given without [uid] is anyone's.
class MemoryContactPhoneStore implements ContactPhoneStore {
  MemoryContactPhoneStore([this.phone, this.uid]);
  String? phone;
  String? uid;

  @override
  String? phoneFor(String? uid) => this.uid == null || this.uid == uid ? phone : null;

  @override
  Future<void> save(String value, {String? uid}) async {
    phone = value;
    this.uid = uid;
  }

  @override
  Future<void> forget() async => phone = uid = null;
}

/// In the app's shared preferences, read once in `main()`.
class SharedPrefsContactPhoneStore implements ContactPhoneStore {
  SharedPrefsContactPhoneStore._(this._prefs);
  final SharedPreferences _prefs;
  static const _key = 'checkout_contact_phone';
  static const _uidKey = 'checkout_contact_phone_uid';

  /// The store, or one in memory when the phone's storage can't be read.
  static Future<ContactPhoneStore> open() async {
    try {
      return SharedPrefsContactPhoneStore._(await SharedPreferences.getInstance());
    } catch (_) {
      return MemoryContactPhoneStore();
    }
  }

  @override
  String? phoneFor(String? uid) {
    final owner = _prefs.getString(_uidKey);
    return owner == null || owner == uid ? _prefs.getString(_key) : null;
  }

  @override
  Future<void> save(String value, {String? uid}) async {
    await _prefs.setString(_key, value);
    if (uid == null) {
      await _prefs.remove(_uidKey);
    } else {
      await _prefs.setString(_uidKey, uid);
    }
  }

  @override
  Future<void> forget() async {
    await _prefs.remove(_key);
    await _prefs.remove(_uidKey);
  }
}

final contactPhoneStoreProvider = Provider<ContactPhoneStore>((ref) => MemoryContactPhoneStore());

/// The number checkout starts with: the address's own contact phone, else the one used last time on this phone,
/// else the Home address's, else the account's (phone sign-in).
String? initialContactPhone({DeliveryAddress? address, String? remembered, List<DeliveryAddress> saved = const [], String? account}) {
  for (final candidate in [address?.contactPhone, remembered, homeAddress(saved)?.contactPhone, account]) {
    if (candidate != null && candidate.trim().isNotEmpty) return candidate.trim();
  }
  return null;
}

/// Where a delivery goes when the customer has not said: the saved address that checkout starts with, too, else the delivery
/// area chosen on Home. With the number the rider calls, when one is known.
Future<DeliveryAddress> usualAddress(WidgetRef ref) async {
  final area = ref.read(areaProvider);
  final here = whereThingsGo(ref);
  final account = ref.read(authRepositoryProvider).currentUser;
  final remembered = ref.read(contactPhoneStoreProvider).phoneFor(account?.uid);
  var saved = const <DeliveryAddress>[];
  try {
    saved = await ref.read(addressesProvider.future).timeout(const Duration(seconds: 6));
  } catch (_) {
    // The address book can't be read right now: the delivery area still works.
  }
  final address = addressToStartWith(saved, here) ??
      DeliveryAddress(
        label: area.name,
        line1: '${area.name}, ${area.cityName}',
        area: area.name,
        city: area.cityName,
        state: area.cityName,
        location: area.location,
      );
  final phone = riderContactPhone(
    initialContactPhone(address: saved.isEmpty ? null : address, remembered: remembered, saved: saved, account: account?.phone),
  );
  return phone == null ? address : address.copyWith(contactPhone: phone);
}

/// After an order is placed: the number is kept on this phone, and on the saved address the order went to when that
/// one has no number yet, so the next checkout is filled in. A number already saved there is never replaced, and an
/// order sent to somebody else's place leaves the Home address alone. Never fails the order, and may finish after
/// checkout has gone (everything it needs is read straight away).
Future<void> rememberContactPhone(WidgetRef ref, String phone, {DeliveryAddress? deliveredTo}) async {
  final store = ref.read(contactPhoneStoreProvider);
  final uid = ref.read(authRepositoryProvider).currentUser?.uid;
  final api = ref.read(apiProvider);
  final addresses = ref.read(addressesProvider.future);
  void refresh() {
    try {
      ref.invalidate(addressesProvider);
    } catch (_) {} // checkout has gone: the list is read again next time anyway
  }

  try {
    await store.save(phone, uid: uid);
  } catch (_) {}
  try {
    final saved = await addresses;
    final id = deliveredTo?.id;
    if (id == null) return;
    final target = saved.where((a) => a.id == id).firstOrNull;
    if (target == null || riderContactPhone(target.contactPhone) != null) return;
    await api.updateAddress(id, target.copyWith(contactPhone: phone));
    refresh();
  } catch (_) {
    // The address book is a convenience: the order already has the number.
  }
}
