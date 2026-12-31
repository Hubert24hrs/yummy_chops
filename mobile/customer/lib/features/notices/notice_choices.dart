import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart';
import '../orders/order_forms.dart' show OneAtATime, openSheet;
import '../orders/order_parts.dart' show ProblemText;

/// The ways besides the app that notices can take on this server.
final otherNoticeWaysProvider = FutureProvider<Set<String>>(
  retry: failAtOnce,
  (ref) => ref.watch(apiProvider).otherNoticeWays(),
);

/// Profile → "Notices".
class NoticesTile extends StatelessWidget {
  const NoticesTile({super.key});

  @override
  Widget build(BuildContext context) => Column(
    children: [
      ListTile(
        leading: const Icon(Icons.mark_email_unread_outlined),
        title: const Text('Notices', style: TextStyle(fontSize: 16)),
        subtitle: const Text('Choose what we send you'),
        trailing: const Icon(Icons.chevron_right_rounded),
        onTap: () => openSheet(context, const NoticeChoices()),
      ),
      const Divider(height: 1, indent: 16, endIndent: 16),
    ],
  );
}

/// What the customer wants to hear besides what always comes in the app, and by which way. A way that this server does not
/// have is not shown.
class NoticeChoices extends ConsumerStatefulWidget {
  const NoticeChoices({super.key});

  @override
  ConsumerState<NoticeChoices> createState() => _NoticeChoicesState();
}

class _NoticeChoicesState extends ConsumerState<NoticeChoices> with OneAtATime {
  /// What was switched here. What can't be saved goes back to what the server says.
  final _switched = <String, bool>{};

  /// Saved as soon as it is switched.
  void _switch(String what, bool on) => once(() async {
    final container = ProviderScope.containerOf(context, listen: false); // the sheet can be closed by then
    setState(() => _switched[what] = on);
    try {
      await container.read(apiProvider).saveProfileChoices(notices: {what: on});
    } on ApiException {
      if (mounted) setState(() => _switched.remove(what));
      rethrow;
    } finally {
      container.invalidate(profileChoicesProvider);
    }
  });

  Future<void> _reload() async {
    if (ref.read(profileChoicesProvider).hasError) ref.invalidate(profileChoicesProvider);
    if (ref.read(otherNoticeWaysProvider).hasError) ref.invalidate(otherNoticeWaysProvider);
    try {
      await (ref.read(profileChoicesProvider.future), ref.read(otherNoticeWaysProvider.future)).wait;
    } catch (_) {
      // It is on the screen.
    }
  }

  @override
  Widget build(BuildContext context) {
    final choices = ref.watch(profileChoicesProvider);
    final ways = ref.watch(otherNoticeWaysProvider);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Notices', style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
        const SizedBox(height: 4),
        const Text('News about an order, your money or an answer from us always reaches you in the app.'),
        const SizedBox(height: 8),
        if ((choices.of(ref.watch(signedInUidProvider)), ways.value) case (final chosen?, final here?)) ...[
          for (final (what, label, on) in [
            ('rewards', 'Points and Plus on this phone', chosen.rewards),
            ('email', 'E-mail', chosen.email),
            ('sms', 'Text messages (only for people without the app)', chosen.sms),
            ('whatsapp', 'WhatsApp', chosen.whatsapp),
          ])
            if (what == 'rewards' || here.contains(what))
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(label),
                subtitle: what == 'whatsapp' ? const _WhatsAppNote() : null,
                value: _switched[what] ?? on,
                onChanged: busy ? null : (on) => _switch(what, on),
              ),
        ] else if (choices.error ?? ways.error case final error?)
          ErrorRetry(error: error, onRetry: _reload)
        else
          const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: CircularProgressIndicator()),
          ),
        if (_switched.isNotEmpty && !busy && problem == null) Semantics(liveRegion: true, child: const Text('Saved')),
        ProblemText(problem),
      ],
    );
  }
}

/// Next to the switch for WhatsApp, while there is no number that we could write to.
class _WhatsAppNote extends ConsumerWidget {
  const _WhatsAppNote();

  @override
  Widget build(BuildContext context, WidgetRef ref) => ref.watch(whatsAppStatusProvider).value?.linked ?? true
      ? const SizedBox.shrink()
      : const Text('No WhatsApp number is connected yet. Connect it in Profile, under "Order on WhatsApp".');
}
