import 'package:flutter/material.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'cart_widgets.dart';

/// One of their own vouchers at checkout, in plain sight: many would not look for it behind "Got a promo code?". The website
/// says the same words.
class VoucherLine extends StatelessWidget {
  const VoucherLine(
    this.voucher, {
    super.key,
    required this.goodsKobo,
    this.shop,
    this.gift = false,
    this.applied = false,
    required this.onUse,
    required this.onTakeOff,
  });
  final RewardVoucher voucher;

  /// What it counts for: the things of the shop that it goes with, before delivery and fees.
  final int goodsKobo;

  /// The name of that shop, when there are several.
  final String? shop;

  /// They have just got it for a friend's invitation.
  final bool gift;
  final bool applied;

  /// Null while nothing can be changed.
  final VoidCallback? onUse, onTakeOff;

  @override
  Widget build(BuildContext context) {
    final off = '${formatNaira(voucher.valueKobo)} off';
    final least = voucher.minSubtotalKobo;
    final more = least > goodsKobo ? 'Add ${formatNaira(least - goodsKobo)} more${shop == null ? '' : ' from $shop'}' : null;
    final words = Text(
      switch (more) {
        _ when gift => "$off from your friend's invitation${more == null ? '' : '. $more to use it.'}",
        _ when applied => '$off this order${shop == null ? '' : ' from $shop'}',
        final more? => '$more to use your $off.',
        _ => '$off${shop == null ? '' : ' at $shop'}${least > 0 ? ' · orders from ${formatNaira(least)}' : ''}',
      },
      style: const TextStyle(fontWeight: FontWeight.w600),
    );
    final button = applied
        ? SoftPillButton(label: 'Take it off', spoken: 'Take it off: $off', onPressed: onTakeOff)
        : more == null
            ? SoftPillButton(label: 'Use it', spoken: 'Use it: $off', onPressed: onUse)
            : null;
    // With large letters the button has no room next to the words.
    final large = MediaQuery.textScalerOf(context).scale(14) > 18;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 6),
      child: Row(children: [
        Icon(Icons.redeem_rounded, size: 26, color: successColor(context)),
        const SizedBox(width: 16),
        Expanded(
          child: large
              ? Column(crossAxisAlignment: CrossAxisAlignment.start, spacing: 6, children: [_said(words), ?button])
              : Row(spacing: 12, children: [Expanded(child: _said(words)), ?button]),
        ),
      ]),
    );
  }

  /// Nobody pressed anything here for a gift: a screen reader says that it came.
  Widget _said(Widget words) => gift ? Semantics(liveRegion: true, child: words) : words;
}
