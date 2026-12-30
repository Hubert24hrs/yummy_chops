import 'package:flutter/material.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../../ui/payment_picker.dart';
import '../../../widgets.dart' show TryAgainButton;
import 'cart_widgets.dart';

/// The grey "Summary" at the end of checkout: what each shop's order costs (from the server's quotes), the total
/// to pay, and what the customer saves. While a price is being asked for it shows placeholders.
class OrderSummaryPanel extends StatelessWidget {
  const OrderSummaryPanel({
    super.key,
    required this.quotes,
    this.loading = false,
    this.message,
    this.problem,
    this.toCart,
    this.withoutVoucher,
    this.again,
    this.smallOrderBelowKobo,
  });

  /// Shop name and its quote, in the cart's shop order. Null when there is no price yet.
  final List<(String, Quote)>? quotes;
  final bool loading;

  /// Why there is no price yet ("Add your delivery address…").
  final String? message;

  /// Why the server gives none, and the way back to the cart when something in it is sold out.
  final ApiException? problem;
  final VoidCallback? toCart;

  /// Takes off the voucher that was refused.
  final VoidCallback? withoutVoucher;

  /// Asks once more, when no answer came: nothing else on the page would do it.
  final Future<void> Function()? again;

  /// For [FeeRows].
  final int? smallOrderBelowKobo;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final quotes = this.quotes;
    final many = (quotes?.length ?? 0) > 1;
    final total = (quotes ?? const <(String, Quote)>[]).fold(0, (n, q) => n + q.$2.breakdown.totalKobo);
    final saved = (quotes ?? const <(String, Quote)>[]).fold(0, (n, q) => n + q.$2.breakdown.discountKobo + q.$2.breakdown.plusSavingsKobo);
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: scheme.surfaceContainerHighest,
        borderRadius: const BorderRadius.vertical(top: Radius.circular(28)),
      ),
      padding: const EdgeInsets.fromLTRB(20, 24, 20, 24),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('Summary', style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w900)),
        const SizedBox(height: 12),
        PayProblem(problem, toCart: toCart, withoutVoucher: withoutVoucher),
        if (again case final again? when !(problem?.isFinalAnswer ?? true)) TryAgainButton(again),
        if (loading && quotes == null)
          const _Placeholders()
        else if (quotes == null) ...[
          if (problem == null)
            Text(message ?? 'The price shows here once checkout has what it needs.', style: TextStyle(color: scheme.onSurfaceVariant)),
        ] else ...[
          for (final (name, q) in quotes) ...[
            if (many)
              Padding(
                padding: const EdgeInsets.only(top: 8, bottom: 4),
                child: Row(children: [
                  Icon(Icons.storefront_rounded, size: 18, color: scheme.primary),
                  const SizedBox(width: 6),
                  Expanded(child: Text(name, style: const TextStyle(fontWeight: FontWeight.w800))),
                ]),
              ),
            FeeRows(breakdown: q.breakdown, delivery: q.fulfillment == 'delivery', smallOrderBelowKobo: smallOrderBelowKobo),
            if (many) ...[
              _row('Shop total', Text(formatNaira(q.breakdown.totalKobo), style: const TextStyle(fontWeight: FontWeight.w800)), bold: true),
              Text('${q.fulfillment == 'pickup' ? 'Ready' : 'Arrives'} around ${formatLagosWhen(q.estimatedDeliveryAt)}', style: theme.textTheme.bodySmall),
              const Divider(height: 24),
            ],
          ],
          if (!many) const Divider(height: 24),
          // The amount goes under its name when there is no room next to it.
          Wrap(alignment: WrapAlignment.spaceBetween, spacing: 12, children: [
            Text('Total to pay', style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w900)),
            Text(formatNaira(total), key: const ValueKey('total-to-pay'), style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w900)),
          ]),
          const SizedBox(height: 4),
          Text(
            many
                ? '${quotes.length} orders, one payment · price held until '
                    '${formatLagosTime(quotes.map((q) => q.$2.expiresAt).reduce((a, b) => a.isBefore(b) ? a : b))}'
                : '${quotes.single.$2.fulfillment == 'pickup' ? 'Ready' : 'Arrives'} around ${formatLagosWhen(quotes.single.$2.estimatedDeliveryAt)}'
                    ' · price held until ${formatLagosTime(quotes.single.$2.expiresAt)}',
            style: theme.textTheme.bodySmall,
          ),
          if (loading) const Padding(padding: EdgeInsets.only(top: 8), child: LinearProgressIndicator(minHeight: 2)),
          if ([for (final (_, q) in quotes) ...q.allergyWarnings] case final warnings when warnings.isNotEmpty) ...[
            const SizedBox(height: 16),
            SoftBanner(
              icon: Icons.no_food_outlined,
              color: scheme.error,
              child: Text.rich(TextSpan(children: [
                TextSpan(text: 'Check your allergies\n', style: TextStyle(color: scheme.error, fontWeight: FontWeight.w900)),
                for (final w in warnings) TextSpan(text: '${w.item} may contain ${_and(w.allergies)}.\n'),
                const TextSpan(
                  text: 'Your profile says you are allergic to this. Take it out of your cart unless you are sure you can have it. '
                      'The shop reads what you write under “Any allergies?”.',
                ),
              ])),
            ),
          ],
          if (saved > 0) ...[
            const SizedBox(height: 16),
            SoftBanner(
              icon: Icons.savings_rounded,
              color: successColor(context),
              child: Text.rich(TextSpan(children: [
                const TextSpan(text: "You're saving "),
                TextSpan(text: formatNaira(saved), style: const TextStyle(fontWeight: FontWeight.w900)),
                const TextSpan(text: ' on this order'),
              ])),
            ),
          ],
        ],
      ]),
    );
  }

}

/// What makes up a price: the things, the delivery, every fee, VAT and a discount, each in a row of its own.
class FeeRows extends StatelessWidget {
  const FeeRows({super.key, required this.breakdown, required this.delivery, this.smallOrderBelowKobo});
  final PriceBreakdown breakdown;

  /// It is brought to them, not collected.
  final bool delivery;

  /// Which orders pay the small order fee (`smallOrderBelowProvider`). Null: not known, and the row is without it.
  final int? smallOrderBelowKobo;

  @override
  Widget build(BuildContext context) {
    final b = breakdown;
    final scheme = Theme.of(context).colorScheme;
    // Plus made delivery free: say so instead of showing ₦0.
    final freeDelivery = delivery && b.deliveryFeeKobo == 0 && b.plusSavingsKobo > 0;
    final below = smallOrderBelowKobo;
    return Column(children: [
      _row('Products', Text(formatNaira(b.subtotalKobo))),
      if (delivery)
        _row(
          'Delivery',
          freeDelivery
              ? Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                  decoration: BoxDecoration(color: scheme.primary, borderRadius: BorderRadius.circular(6)),
                  child: Text('FREE', style: TextStyle(color: scheme.onPrimary, fontWeight: FontWeight.w900, fontSize: 12)),
                )
              : Text(formatNaira(b.deliveryFeeKobo)),
        ),
      _row('Service fee', Text(formatNaira(b.serviceFeeKobo))),
      if (b.smallOrderFeeKobo > 0)
        _row(below == null ? 'Small order fee' : 'Small order fee (orders under ${formatNaira(below)})', Text(formatNaira(b.smallOrderFeeKobo))),
      _row('VAT on fees', Text(formatNaira(b.vatKobo))),
      if (b.discountKobo > 0)
        _row(b.voucherCode == null ? 'Discount' : 'Discount (${b.voucherCode})',
            Text(formatNaira(-b.discountKobo), style: TextStyle(color: successColor(context), fontWeight: FontWeight.w700))),
      if (b.plusSavingsKobo > 0)
        _row('Yummy Chops Plus saved you', Text(formatNaira(b.plusSavingsKobo), style: TextStyle(color: successColor(context)))),
    ]);
  }
}

Widget _row(String label, Widget value, {bool bold = false}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Row(children: [
        Expanded(child: Text(label, style: TextStyle(fontSize: 15, fontWeight: bold ? FontWeight.w800 : FontWeight.w400))),
        DefaultTextStyle.merge(style: const TextStyle(fontSize: 15), child: value),
      ]),
    );

class _Placeholders extends StatelessWidget {
  const _Placeholders();

  @override
  Widget build(BuildContext context) {
    final c = Theme.of(context).colorScheme.onSurface.withValues(alpha: 0.08);
    Widget bar(double w) => Container(width: w, height: 14, decoration: BoxDecoration(color: c, borderRadius: BorderRadius.circular(7)));
    return Semantics(
      label: 'Getting the price',
      child: Column(children: [
        for (final w in const [90.0, 70.0, 100.0, 60.0])
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Row(children: [bar(w), const Spacer(), bar(70)]),
          ),
        const Divider(height: 24),
        Row(children: [bar(130), const Spacer(), bar(100)]),
      ]),
    );
  }
}

String _and(List<String> words) => words.length < 2 ? words.join() : '${words.take(words.length - 1).join(', ')} and ${words.last}';
