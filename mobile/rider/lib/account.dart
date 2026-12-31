import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'pages.dart' show openLink;
import 'providers.dart';

/// What Google Play asks of an app people sign up in and that follows where they are: the privacy policy, a way to ask
/// for the account to be closed, and saying why the location is needed before the phone asks for it.
Future<void> openPrivacyPolicy(BuildContext context, WidgetRef ref) => openLink(context, ref, privacyPolicyUrl);

/// "Close my account": customer care closes a rider's account by hand, because the earnings and the KYC files have to
/// be settled first (docs/adr/0035-account-deletion-and-privacy-policy.md). This sends them the request.
Future<void> closeMyAccount(BuildContext context, WidgetRef ref) async {
  final api = ref.read(apiProvider);
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (dialog) => AlertDialog(
      title: const Text('Close your account?'),
      content: const SingleChildScrollView(
        child: Text(
          'Customer care will contact you and pay you what you have earned.\n\n'
          'Then we erase your details: your name, phone, address, bank account and what you sent us to check who you '
          'are.\n\n'
          'The record of past deliveries and payments stays, because the law requires it.',
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Keep my account')),
        FilledButton(
          key: const ValueKey('confirm-close-account'),
          onPressed: () => Navigator.pop(dialog, true),
          child: const Text('Ask to close it'),
        ),
      ],
    ),
  );
  if (confirmed != true) return;
  String answer;
  try {
    await api.requestAccountClosure();
    answer = 'We have your request. Customer care will contact you about it.';
  } on ApiException catch (e) {
    answer = e.message;
  }
  if (!context.mounted) return;
  await showDialog<void>(
    context: context,
    builder: (dialog) => AlertDialog(
      content: Text(answer),
      actions: [TextButton(onPressed: () => Navigator.pop(dialog), child: const Text('OK'))],
    ),
  );
}

/// Why the app needs the location, shown before the phone's own question. True to go on.
Future<bool> explainLocation(BuildContext context) async {
  final agreed = await showDialog<bool>(
    context: context,
    barrierDismissible: false,
    builder: (dialog) => AlertDialog(
      icon: const Icon(Icons.my_location_rounded),
      title: const Text('Your location while you work'),
      content: const Text(
        'Yummy Chops Rider collects your location to offer you deliveries near you and to show customers where their '
        'order is, even when the app is closed or not in use.\n\n'
        'It does this only while you are online or have a delivery in hand.',
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Not now')),
        FilledButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Agree')),
      ],
    ),
  );
  return agreed == true;
}
