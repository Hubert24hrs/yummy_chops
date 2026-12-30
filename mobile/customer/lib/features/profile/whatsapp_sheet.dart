import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../providers.dart';
import '../../widgets.dart' show ErrorRetry;
import '../orders/order_forms.dart' show OneAtATime;
import '../orders/order_parts.dart' show ProblemText;

/// Connect WhatsApp: a one-time code the customer sends to Yummy Chops on WhatsApp, then chat with Yummy there.
class WhatsAppSheet extends ConsumerStatefulWidget {
  const WhatsAppSheet({super.key});

  @override
  ConsumerState<WhatsAppSheet> createState() => _WhatsAppSheetState();
}

class _WhatsAppSheetState extends ConsumerState<WhatsAppSheet> with OneAtATime {
  WhatsAppLinkCode? _code;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    againWhenOpened(ref, whatsAppStatusProvider);
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<void> _connect() => once(() async {
        final code = await ref.read(apiProvider).whatsAppLinkCode();
        if (!mounted) return;
        setState(() => _code = code);
        // Watch for the customer sending the code from WhatsApp.
        _poll?.cancel();
        _poll = Timer.periodic(const Duration(seconds: 4), (_) => ref.invalidate(whatsAppStatusProvider));
      });

  Future<void> _disconnect() => once(() async {
        await ref.read(apiProvider).disconnectWhatsApp();
        if (!mounted) return;
        _code = null;
        ref.invalidate(whatsAppStatusProvider);
      });

  @override
  Widget build(BuildContext context) {
    final status = ref.watch(whatsAppStatusProvider).only(ref.watch(signedInUidProvider));
    final theme = Theme.of(context);
    final linked = status.value?.linked ?? false;
    if (linked && _poll != null) {
      _poll?.cancel();
      _poll = null;
    }
    return status.when(
      // A code stays on the screen while the phone is without a connection for a moment.
      skipError: true,
      skipLoadingOnReload: true,
      loading: () => const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      error: (e, _) => ErrorRetry(error: e, onRetry: () => ref.refresh(whatsAppStatusProvider.future).then((_) {}, onError: (_) {})),
      data: (s) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Text('Order on WhatsApp', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
        const SizedBox(height: 6),
        if (!s.enabled)
          const Text('Chatting with Yummy on WhatsApp is coming soon.')
        else if (s.linked) ...[
          Text('Yummy knows your WhatsApp number ${s.number}. Order, track and get help in a chat; you still approve '
              'every order and pay on the secure page.'),
          const SizedBox(height: 12),
          if (s.chatLink != null)
            FilledButton.icon(
              onPressed: () => launchUrl(Uri.parse(s.chatLink!), mode: LaunchMode.externalApplication),
              icon: const Icon(Icons.chat_rounded),
              label: const Text('Chat with Yummy'),
            ),
          OutlinedButton(key: const ValueKey('whatsapp-disconnect'), onPressed: busy ? null : _disconnect, child: const Text('Disconnect')),
        ] else if (_code case final code?) ...[
          Text('Send this code to Yummy Chops on WhatsApp (${code.businessNumber}) before ${formatLocalSoon(code.expiresAt)}:'),
          const SizedBox(height: 8),
          SelectableText(code.code,
              key: const ValueKey('whatsapp-code'),
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 34, fontWeight: FontWeight.w900, letterSpacing: 8)),
          const SizedBox(height: 8),
          FilledButton.icon(
            onPressed: () => launchUrl(Uri.parse(code.waLink), mode: LaunchMode.externalApplication),
            icon: const Icon(Icons.open_in_new_rounded),
            label: const Text('Open WhatsApp'),
          ),
          const SizedBox(height: 6),
          Text('WhatsApp opens with the message ready: just tap send.', style: theme.textTheme.bodySmall),
          TextButton(onPressed: busy ? null : _connect, child: const Text('Get a new code')),
        ] else ...[
          const Text('Order food, groceries, foodstuff, beauty products and packages, track orders and get help by chatting with Yummy on WhatsApp.'),
          const SizedBox(height: 12),
          FilledButton(key: const ValueKey('whatsapp-connect'), onPressed: busy ? null : _connect, child: const Text('Connect WhatsApp')),
        ],
        ProblemText(problem),
      ]),
    );
  }
}
