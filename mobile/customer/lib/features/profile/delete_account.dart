import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../providers.dart';
import 'account_section.dart';

Future<void> openPrivacyPolicy() => launchUrl(privacyPolicyUrl, mode: LaunchMode.inAppBrowserView);

/// Profile → "Delete my account" (docs/adr/0035-account-deletion-and-privacy-policy.md): the customer reads what
/// goes and what stays and confirms; the API may refuse with a reason (an unfinished order, money in the wallet),
/// shown as is. On success the app signs out.
Future<void> deleteMyAccount(BuildContext context, WidgetRef ref) async {
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (dialog) => AlertDialog(
      title: const Text('Delete your account?'),
      content: const SingleChildScrollView(
        child: Text(
          'This cannot be undone.\n\n'
          'We erase your name, phone, email, saved addresses, favourites, saved receipts, notifications, devices '
          'and your chats with Yummy.\n\n'
          'We keep the record of past orders and payments, without your name, phone or address, because the law '
          'requires it for accounts and tax.\n\n'
          'Orders still on the way, or money in your wallet, must be settled first.',
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Keep my account')),
        FilledButton(
          key: const ValueKey('confirm-delete-account'),
          style: FilledButton.styleFrom(backgroundColor: Theme.of(dialog).colorScheme.error),
          onPressed: () => Navigator.pop(dialog, true),
          child: const Text('Delete my account'),
        ),
      ],
    ),
  );
  if (confirmed != true || !context.mounted) return;

  final messenger = ScaffoldMessenger.of(context);
  // Deleting can take several seconds on the server: show that it is working, and block a second tap.
  final navigator = Navigator.of(context, rootNavigator: true);
  unawaited(showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (_) => const PopScope(canPop: false, child: _DeletingDialog()),
  ));
  try {
    // Asked first, so someone who has to keep the account for now keeps their chats too.
    try {
      await ref.read(apiProvider).checkAccountDeletion();
    } on ApiException catch (e) {
      if (e.status != 404) rethrow; // a server from before this check: deleting itself then says no
    }
    // Conversations with Yummy live in the assistant's own service; a failure there must not block the rest.
    try {
      await ref.read(agentsApiProvider).deleteAllThreads();
    } catch (_) {}
    await ref.read(apiProvider).deleteAccount();
  } catch (e) {
    navigator.pop(); // the "Deleting…" message
    if (!context.mounted) return;
    // A refusal carries the API's reason; anything else is most likely the connection.
    final reason = e is ApiException ? e.message : 'Check your internet connection and try again.';
    await showDialog<void>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text("We couldn't delete your account"),
        content: Text(reason),
        actions: [TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('OK'))],
      ),
    );
    return;
  }
  navigator.pop(); // the "Deleting…" message
  await signOutOfProfile(ref);
  messenger.showSnackBar(const SnackBar(content: Text('Your account has been deleted.')));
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
