import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../phone_store.dart';
import '../../providers.dart';
import '../cart/contact_phone.dart';
import 'account_section.dart';

Future<void> openPrivacyPolicy() => launchUrl(privacyPolicyUrl, mode: LaunchMode.inAppBrowserView);

/// Profile → "Delete my account" (docs/adr/0035-account-deletion-and-privacy-policy.md): the customer reads what
/// goes and what stays and confirms; the API may refuse with a reason (an unfinished order or group order, a refund on
/// its way, a payment page that was just opened), shown as is, with the two places where something can be done about it.
/// On success the app signs out and starts afresh, and says there that the account is deleted.
Future<void> deleteMyAccount(BuildContext context, WidgetRef ref) async {
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (dialog) => AlertDialog(
      title: const Text('Delete your account?'),
      content: const SingleChildScrollView(
        child: Text(
          'This cannot be undone.\n\n'
          'We erase your name, phone, email, saved addresses, favourites, saved receipts, notifications, devices, '
          'what you wrote to our team with its photos, and your chats with Yummy.\n\n'
          'We keep the record of past orders and payments, without your name, phone or address, because the law '
          'requires it for accounts and tax.\n\n'
          'Orders, group orders and refunds that are not finished yet must be finished first.',
        ),
      ),
      actions: [
        TextButton(onPressed: () => closeSheet(dialog, false), child: const Text('Keep my account')),
        FilledButton(
          key: const ValueKey('confirm-delete-account'),
          style: FilledButton.styleFrom(
            backgroundColor: Theme.of(dialog).colorScheme.error,
            foregroundColor: Theme.of(dialog).colorScheme.onError,
          ),
          onPressed: () => closeSheet(dialog),
          child: const Text('Delete my account'),
        ),
      ],
    ),
  );
  if (confirmed != true || !context.mounted) return;

  // Read now: the app with this page can be gone before the last step.
  final (phone, number) = (ref.read(phoneStoreProvider), ref.read(contactPhoneStoreProvider));
  // Deleting can take several seconds on the server: show that it is working, and block a second tap.
  final navigator = Navigator.of(context, rootNavigator: true);
  final deleting = DialogRoute<void>(
    context: context,
    barrierDismissible: false,
    builder: (_) => const PopScope(canPop: false, child: _DeletingDialog()),
  );
  unawaited(navigator.push(deleting));
  // Only this message: a notice that was pressed meanwhile has opened its page on top of it.
  void stopSaying() {
    if (deleting.isActive) navigator.removeRoute(deleting);
  }

  try {
    // Asked first, so someone who has to keep the account for now keeps their chats too.
    try {
      await ref.read(apiProvider).checkAccountDeletion();
    } on ApiException catch (e) {
      if (e.status != 404) rethrow; // a server from before this check: deleting itself then says no
    }
    // Conversations with Yummy live in the assistant's own service. Without an answer from there it goes on: our server asks
    // for it as well, until it is done.
    try {
      await ref.read(agentsApiProvider).deleteAllThreads();
    } catch (_) {}
    await ref.read(apiProvider).deleteAccount();
  } catch (e) {
    stopSaying();
    if (!context.mounted) return;
    // A refusal carries the API's reason; anything else is most likely the connection.
    final reason = e is ApiException ? e.message : 'Check your internet connection and try again.';
    final refused = e is ApiException && e.status == 409;
    final next = await showDialog<String>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text("We couldn't delete your account"),
        content: SingleChildScrollView(child: Text(reason)),
        actions: [
          if (refused) ...[
            TextButton(onPressed: () => closeSheet(dialog, '/orders'), child: const Text('My orders')),
            TextButton(onPressed: () => closeSheet(dialog, '/support'), child: const Text('Write to us')),
          ],
          TextButton(onPressed: () => closeSheet(dialog, null), child: const Text('OK')),
        ],
      ),
    );
    if (next != null && context.mounted) context.go(next);
    return;
  }
  phone.toSay = 'Your account has been deleted.';
  try {
    await number.forget();
  } catch (_) {} // the account is gone all the same
  try {
    if (context.mounted) await signOutOfProfile(ref);
  } finally {
    stopSaying();
  }
}

class _DeletingDialog extends StatelessWidget {
  const _DeletingDialog();

  @override
  Widget build(BuildContext context) => const AlertDialog(
        content: Row(
          children: [
            SizedBox(width: 28, height: 28, child: CircularProgressIndicator(strokeWidth: 3)),
            SizedBox(width: 20),
            Expanded(child: Text('Deleting your account…')),
          ],
        ),
      );
}
