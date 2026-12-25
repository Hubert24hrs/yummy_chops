import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'providers.dart';

/// "Emergency" on the dashboard and on every delivery: 112 first, then an alert to the Yummy Chops team. The alert goes
/// out at once with the position the phone already has and how old it is; where the rider is now follows as soon as
/// the phone knows. It is always sent, and always answered on screen: a rider in trouble may type little or nothing.
Future<void> raiseEmergency(BuildContext context, WidgetRef ref) async {
  // Read before anything is awaited: the screen may be gone by the time the phone has found itself.
  final api = ref.read(apiProvider);
  final reporter = ref.read(locationReporterProvider);
  final source = ref.read(locationSourceProvider);
  final open = ref.read(urlOpenerProvider);
  final messenger = ScaffoldMessenger.of(context);
  var typed = '';
  final send = await showDialog<bool>(
    context: context,
    builder: (dialog) => AlertDialog(
      title: const Text('Emergency'),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const Text('In danger or hurt? Call 112 first.'),
          const SizedBox(height: 8),
          FilledButton.icon(
            key: const ValueKey('call-112'),
            style: FilledButton.styleFrom(backgroundColor: Theme.of(dialog).colorScheme.error, foregroundColor: Theme.of(dialog).colorScheme.onError),
            onPressed: () => open(Uri(scheme: 'tel', path: '112')),
            icon: const Icon(Icons.call_rounded),
            label: const Text('Call 112'),
          ),
          const SizedBox(height: 16),
          const Text('Then tell the Yummy Chops team. They get your number and where you are.'),
          const SizedBox(height: 8),
          TextField(
            onChanged: (text) => typed = text.trim(),
            decoration: const InputDecoration(hintText: 'What is happening? (you can leave this empty)'),
            maxLines: 3,
          ),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Cancel')),
        FilledButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Send to Yummy Chops')),
      ],
    ),
  );
  if (send != true) return;
  final age = reporter.lastAge;
  final String alert;
  try {
    alert = await api.emergency(typed.length >= 3 ? typed : 'Emergency (the rider did not say more)', reporter.last, age: age);
  } catch (_) {
    messenger.hideCurrentSnackBar(); // an earlier message must not hold this one back
    messenger.showSnackBar(const SnackBar(
      duration: Duration(seconds: 10),
      content: Text('We could not send your alert. Call 112 now if you are in danger, then try again.'),
    ));
    return;
  }
  messenger.showSnackBar(const SnackBar(
    duration: Duration(seconds: 8),
    content: Text('Our operations team has been alerted. If you are in danger, call 112.'),
  ));
  if (age != null && age < const Duration(seconds: 20)) return;
  final fix = await source.current();
  if (fix == null) return;
  try {
    await api.emergencyLocation(alert, fix.$1);
  } catch (_) {
    // The team has the alert and the rider's number; only the newer position is missing.
  }
}

/// The emergency button of a delivery screen's title bar.
class EmergencyButton extends ConsumerWidget {
  const EmergencyButton({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) => IconButton(
        tooltip: 'Emergency',
        color: Theme.of(context).colorScheme.error,
        onPressed: () => raiseEmergency(context, ref),
        icon: const Icon(Icons.sos_rounded),
      );
}
