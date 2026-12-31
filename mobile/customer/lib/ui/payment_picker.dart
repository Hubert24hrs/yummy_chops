import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../features/orders/payment_watch.dart';
import '../providers.dart';
import '../widgets.dart' show BroughtIntoView;

/// Opens the provider's page to pay on, over the app: card details never touch the app. False when this phone can't, for
/// example without a browser: [payPageDidNotOpen] says so.
Future<bool> openPayPage(String url) async {
  try {
    return await launchUrl(Uri.parse(url), mode: LaunchMode.inAppBrowserView);
  } catch (_) {
    return false;
  }
}

const payPageDidNotOpen = "The payment page didn't open. Please try again.";

/// For a screen that sends the customer to the provider's payment page and stays under it (Plus, a share of a group
/// order). Once they come back to the app, the server is asked to check the payment with the provider (the redirect is
/// never trusted) until it is settled, the way the order screen does, and the screen shows what changed.
mixin PaymentReturn<W extends ConsumerStatefulWidget> on ConsumerState<W>, WidgetsBindingObserver {
  PaymentWatcher? _watcher;

  /// What the server said about the payment that was started here last. Null: nothing yet.
  PaymentCheck? payment;

  /// Opens the page of a payment. It is checked when they come back: there is nothing to check before they have paid.
  /// When this phone can't open the page, it is told like a "no" of the server.
  Future<void> openPaymentPage(StartedPayment started) async {
    final api = ref.read(apiProvider);
    _watcher?.stop();
    late final PaymentWatcher watcher;
    watcher = PaymentWatcher(
      verify: () => api.verifyPayment(started.reference),
      onSettled: (result) {
        if (!mounted || !identical(watcher, _watcher)) return;
        setState(() => payment = result);
        paymentChecked();
      },
      timing: ref.read(paymentWatchTimingProvider),
    );
    _watcher = watcher;
    if (mounted) setState(() => payment = null);
    if (!await openPayPage(started.authorizationUrl)) throw ApiException(0, 'payment_page', payPageDidNotOpen);
  }

  /// The payment went through, or it is over: read again what it changes (the membership, the group).
  void paymentChecked();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _watcher?.stop();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final watcher = _watcher;
    if (state != AppLifecycleState.resumed || watcher == null || watcher.settled) return;
    watcher.start(); // a bank transfer can still arrive
    watcher.check().then((result) {
      if (result == null || !mounted || !identical(watcher, _watcher)) return;
      setState(() => payment = result);
    });
  }
}

/// A package is booked: opens the page to pay on, and under it the booking's own page, which watches the payment. When
/// paying can't start now, that page offers it again. The form does not stay: a change in it would be a second booking,
/// and leave this one behind, unpaid.
Future<void> payForBooking(BuildContext context, Order order, Future<CheckoutResult> Function() checkout) async {
  final (router, messenger) = (GoRouter.of(context), ScaffoldMessenger.of(context));
  var page = '/orders/${order.id}';
  String? problem;
  try {
    final started = await checkout();
    page = '$page?ref=${started.reference}';
    if (!await openPayPage(started.authorizationUrl)) problem = payPageDidNotOpen;
  } on ApiException catch (e) {
    problem = e.message;
  }
  if (problem != null) messenger.showSnackBar(SnackBar(content: Text(problem)));
  if (context.mounted) router.go(page);
}

/// What there is to say about a payment ([PaymentReturn.payment]) that did not go through, or not yet.
class PaymentNote extends StatelessWidget {
  const PaymentNote(this.payment, {super.key});
  final PaymentCheck? payment;

  @override
  Widget build(BuildContext context) {
    final (words, color) = switch (payment) {
      PaymentCheck.failed => ('The payment did not go through. Please try again.', Theme.of(context).colorScheme.error),
      PaymentCheck.notFinished || PaymentCheck.pending => (
        'The payment is not finished yet. If you paid, this page updates by itself.',
        null,
      ),
      PaymentCheck.succeeded || null => (null, null),
    };
    if (words == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Semantics(
        liveRegion: true,
        child: Text(words, style: TextStyle(color: color, fontWeight: FontWeight.w600)),
      ),
    );
  }
}

/// Whether the cart has to change before the order can be made: something in it is sold out, a choice is gone, or the
/// shop takes no orders now.
bool isAboutTheCart(ApiException problem) =>
    problem.isNoLongerAvailable ||
    problem.code == 'item_unavailable' ||
    const ['item_id', 'group_id', 'choice_id'].any(problem.details.containsKey);

/// Why an order can't be priced, placed or paid, in the server's words, with the way on: back to the cart when it has to
/// change, to our team when this account can't order. Nothing without a [problem].
class PayProblem extends StatelessWidget {
  const PayProblem(this.problem, {super.key, this.toCart, this.withoutVoucher, this.busy = false});
  final ApiException? problem;

  /// Back to the cart the order came from. Null when there is none.
  final VoidCallback? toCart;

  /// Takes off the voucher that was refused. Some are refused with the price, and some only when the order is made: with the
  /// phone number on it, or used up.
  final VoidCallback? withoutVoucher;
  final bool busy;

  @override
  Widget build(BuildContext context) {
    final problem = this.problem;
    if (problem == null) return const SizedBox.shrink();
    final (String, VoidCallback)? wayOn = switch (toCart) {
      _ when problem.isAccountBlocked => ('Write to Support', () => context.go('/support')),
      _ when problem.code == 'voucher_invalid' && withoutVoucher != null => ('Continue without it', withoutVoucher!),
      final toCart? when isAboutTheCart(problem) => ('Back to the cart', toCart),
      _ => null,
    };
    return BroughtIntoView(
      about: problem,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          WhyNot(problem.message),
          if (wayOn case (final label, final go))
            Padding(padding: const EdgeInsets.only(top: 10), child: OutlinedButton(onPressed: busy ? null : go, child: Text(label))),
        ]),
      ),
    );
  }
}

/// Why something does not go on now. With large letters on a small phone a long message scrolls: the page above it, and the way
/// on, stay in sight.
class WhyNot extends StatelessWidget {
  const WhyNot(this.words, {super.key, this.sayIt = true});
  final String words;

  /// A screen reader says it as soon as it is there: not when the page says it somewhere else, too.
  final bool sayIt;

  @override
  Widget build(BuildContext context) => ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(context).height * 0.3),
        child: SingleChildScrollView(
          child: Semantics(
            liveRegion: sayIt,
            child: Text(words, style: TextStyle(color: Theme.of(context).colorScheme.error, fontWeight: FontWeight.w600)),
          ),
        ),
      );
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
