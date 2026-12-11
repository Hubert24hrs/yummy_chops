import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../providers.dart';
import 'account_section.dart';

/// The public privacy policy on the website (Google Play links to it too).
final privacyPolicyUrl = Uri.parse('https://yummy247.com/privacy');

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
  try {
    // Conversations with Yummy live in the assistant's own service; a failure there must not block the rest.
    try {
      await ref.read(agentsApiProvider).deleteAllThreads();
    } catch (_) {}
    await ref.read(apiProvider).deleteAccount();
  } on ApiException catch (e) {
    if (!context.mounted) return;
    await showDialog<void>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text("We couldn't delete your account"),
        content: Text(e.message),
        actions: [TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('OK'))],
      ),
    );
    return;
  }
  await signOutOfProfile(ref);
  messenger.showSnackBar(const SnackBar(content: Text('Your account has been deleted.')));
}
