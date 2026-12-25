import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../providers.dart';

/// For a screen that sends the customer to the provider's payment page (Plus, a share of a group order).
/// When they come back to the app, the server is asked to check the payment with the provider (the redirect is
/// never trusted), the way the order screen does, and the screen shows what changed.
mixin PaymentReturn<W extends ConsumerStatefulWidget> on ConsumerState<W>, WidgetsBindingObserver {
  String? _reference;

  /// Call when the payment page for [reference] has been opened.
  void paymentPageOpened(String reference) => _reference = reference;

  /// The payment was checked: read again what it changes (the membership, the group).
  void paymentChecked();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final reference = _reference;
    if (state != AppLifecycleState.resumed || reference == null) return;
    ref.read(apiProvider).verifyPayment(reference).then((status) {
      // Paid: nothing left to check. Not paid yet: the next return to the app checks again.
      if (status == 'succeeded' && _reference == reference) _reference = null;
    }, onError: (_) {}).whenComplete(() {
      if (mounted) paymentChecked();
    });
  }
}

/// How customers pay, in a line.
class HowToPay extends StatelessWidget {
  const HowToPay({super.key});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Row(children: [
          const Icon(Icons.credit_card_rounded),
          const SizedBox(width: 16),
          Expanded(
            child: Text(
              'Card, bank transfer or USSD on a secure payment page',
              style: Theme.of(context).textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
        ]),
      );
}
