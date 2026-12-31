import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../providers.dart';
import '../location/address_fields.dart' show Door;
import '../location/address_picker.dart' show PickedAddress;

/// Where it goes. [byHand]: they typed or chose the address themselves; else it is the saved one that the order started with, and
/// only the way to its door is theirs. [choseIn]: the area they had chosen when they did (null: none yet). A street without a
/// place is in it, also when they look at the shops of another area since.
typedef OwnAddress = ({PickedAddress? picked, String line1, bool needsStreet, Door? door, String? instructions, bool byHand, Area? choseIn});

/// What somebody typed or chose at checkout and has not paid for yet. What is null in it checkout fills in by itself.
typedef CheckoutDraft = ({
  String wanted,
  DateTime? scheduledFor,
  String? allergies,
  String? ifSoldOut,
  String? phone,
  OwnAddress? address,
});

/// Kept while the app is open, and nowhere else: the cart, a shop and the payment page are a step away, and on the way back
/// the order must not go to another house.
class CheckoutDraftController extends Notifier<CheckoutDraft?> {
  String? _order;

  @override
  CheckoutDraft? build() {
    ref.watch(signedInUidProvider); // nothing of somebody else's: a rider must not go to the last customer's house
    _order = null;
    return null;
  }

  /// The order (its id) that it went with, as long as they have not changed anything since. Once that is paid, the next one
  /// starts anew.
  String? get order => _order;

  void keep(CheckoutDraft draft) {
    _order = null;
    state = draft;
  }

  void ordered(String id) {
    if (state != null) _order = id;
  }

  /// They have said since where things go ("Deliver here", or the answer to "Where should we deliver?"): the next order goes
  /// there, and not to the house they typed before. What else they typed stays.
  void forgetAddress() {
    if (state case final typed?) {
      state = (
        wanted: typed.wanted,
        scheduledFor: typed.scheduledFor,
        allergies: typed.allergies,
        ifSoldOut: typed.ifSoldOut,
        phone: typed.phone,
        address: null,
      );
    }
  }

  void forget() {
    _order = null;
    state = null;
  }
}

final checkoutDraftProvider = NotifierProvider<CheckoutDraftController, CheckoutDraft?>(CheckoutDraftController.new);
