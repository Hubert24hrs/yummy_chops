import 'dart:async';

import 'package:flutter/material.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

class StatusChip extends StatelessWidget {
  const StatusChip(this.status, {super.key, this.label});
  final String status;

  /// Overrides the generic status wording (e.g. "Finding a rider" for a package).
  final String? label;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final tone = orderStatusLabels[status]?.$2 ?? StatusTone.neutral;
    final (bg, fg) = switch (tone) {
      StatusTone.success => (scheme.secondaryContainer, scheme.secondary),
      StatusTone.progress => (scheme.primaryContainer, scheme.onPrimaryContainer),
      StatusTone.warning => (scheme.tertiary.withValues(alpha: .2), scheme.onSurface),
      StatusTone.danger => (scheme.error.withValues(alpha: .12), scheme.error),
      _ => (scheme.surfaceContainerHighest, scheme.onSurfaceVariant),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(GmRadius.pill)),
      child: Text(label ?? statusLabel(status), style: TextStyle(color: fg, fontWeight: FontWeight.w700, fontSize: 12)),
    );
  }
}

/// One line that must be read to its end (a page's title, the name of a field): when it is too long it gets smaller
/// instead of being cut off.
class WholeText extends StatelessWidget {
  const WholeText(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => FittedBox(fit: BoxFit.scaleDown, child: Text(text));
}

class ErrorRetry extends StatelessWidget {
  const ErrorRetry({super.key, required this.error, required this.onRetry});
  final Object error;
  final FutureOr<void> Function() onRetry;

  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Icon(Icons.wifi_off_rounded, size: 40),
            const SizedBox(height: 12),
            Text('$error', textAlign: TextAlign.center),
            const SizedBox(height: 12),
            TryAgainButton(onRetry),
          ]),
        ),
      );
}

/// "Try again", greyed out until [onRetry] is done: a press shows that something happens, also when it fails again.
class TryAgainButton extends StatefulWidget {
  const TryAgainButton(this.onRetry, {super.key});
  final FutureOr<void> Function() onRetry;

  @override
  State<TryAgainButton> createState() => _TryAgainButtonState();
}

class _TryAgainButtonState extends State<TryAgainButton> {
  bool _busy = false;

  Future<void> _retry() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await widget.onRetry();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) =>
      OutlinedButton(onPressed: _busy ? null : _retry, child: Text(_busy ? 'Trying…' : 'Try again'));
}

/// For a page or a part of one whose answers get old: they are read again whenever it shows again, after another tab or
/// after a page on top of it, and when the app comes back to the front.
mixin ReadAgainWhenShown<T extends StatefulWidget> on State<T>, WidgetsBindingObserver {
  /// Whether it is on the screen: the tabs and the pages under others are kept, with their tickers off.
  bool? _shown;

  void readAgain();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final shown = TickerMode.valuesOf(context).enabled;
    // The first time it is read anyway.
    if (shown && _shown == false) {
      // Not while the tree is being built: what else shows these answers rebuilds with it.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) readAgain();
      });
    }
    _shown = shown;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _shown != false) readAgain();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}

/// Asks before something that can't be taken back. True only after a clear yes, with the page still there. [loses]: something
/// is lost by it, so the yes is red.
Future<bool> areYouSure(
  BuildContext context,
  String title, {
  String? body,
  required String yes,
  String no = 'Go back',
  bool loses = true,
}) async {
  if (ModalRoute.of(context)?.isCurrent == false) return false; // pressed twice: it asks already
  final scheme = Theme.of(context).colorScheme;
  final sure = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      scrollable: true,
      title: Text(title),
      content: body == null ? null : Text(body),
      actions: [
        TextButton(onPressed: () => closeSheet(context, false), child: Text(no)),
        FilledButton(
          key: const ValueKey('sure'),
          style: loses ? FilledButton.styleFrom(backgroundColor: scheme.error, foregroundColor: scheme.onError) : null,
          onPressed: () => closeSheet(context),
          child: Text(yes),
        ),
      ],
    ),
  );
  return (sure ?? false) && context.mounted;
}

/// Scrolls to [child] when it appears, and when [about] changes: what the server says has to be seen, also when it comes
/// below the button that was pressed or where the keyboard has left little room.
class BroughtIntoView extends StatefulWidget {
  const BroughtIntoView({super.key, required this.about, required this.child});
  final Object about;
  final Widget child;

  @override
  State<BroughtIntoView> createState() => _BroughtIntoViewState();
}

class _BroughtIntoViewState extends State<BroughtIntoView> {
  @override
  void initState() {
    super.initState();
    _show();
  }

  @override
  void didUpdateWidget(BroughtIntoView old) {
    super.didUpdateWidget(old);
    if (old.about != widget.about) _show();
  }

  /// Once it has its place on the page. When it is higher than the room there is, its beginning counts.
  void _show() => WidgetsBinding.instance.addPostFrameCallback((_) {
        for (final edge in const [ScrollPositionAlignmentPolicy.keepVisibleAtEnd, ScrollPositionAlignmentPolicy.keepVisibleAtStart]) {
          if (mounted) Scrollable.ensureVisible(context, alignmentPolicy: edge);
        }
      });

  @override
  Widget build(BuildContext context) => widget.child;
}
