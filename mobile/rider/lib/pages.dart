import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'job_widgets.dart';
import 'providers.dart';

/// What the pages around the jobs share: help, notices, the rider's record and past deliveries.

/// For a page whose answers get old: they are read again when it opens, and when the app comes back to the front.
mixin ReadsAgain<T extends ConsumerStatefulWidget> on ConsumerState<T> {
  late final AppLifecycleListener _app;

  /// With [askAgain]: what is on its way already is not asked twice.
  void readAgain();

  @override
  void initState() {
    super.initState();
    _app = AppLifecycleListener(onResume: readAgain);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) readAgain();
    });
  }

  @override
  void dispose() {
    _app.dispose();
    super.dispose();
  }
}

/// What was read from the server. When that fails it says why, with "Try again", and what was read before stays.
class Loaded<T extends Object> extends StatelessWidget {
  const Loaded(this.answer, {super.key, required this.onRetry, required this.builder});
  final AsyncValue<T> answer;
  final Future<void> Function() onRetry;
  final Widget Function(T data) builder;

  @override
  Widget build(BuildContext context) {
    final data = answer.value;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (answer.hasError)
          LoadError(answer.error!, onRetry: onRetry)
        else if (data == null)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: CircularProgressIndicator()),
          ),
        if (data != null) builder(data),
      ],
    );
  }
}

/// Opens something outside the app, or says that nothing on this phone can.
Future<void> openLink(BuildContext context, WidgetRef ref, Uri uri) async {
  final tell = teller(context);
  if (!await ref.read(urlOpenerProvider)(uri)) tell('Could not open that on this phone');
}

/// The way to our team, wherever a rider can't go on.
class HelpButton extends StatelessWidget {
  const HelpButton({super.key});

  @override
  Widget build(BuildContext context) => OutlinedButton.icon(
    // Its red is easy to read on this, and not on every card.
    style: OutlinedButton.styleFrom(backgroundColor: Theme.of(context).colorScheme.surface),
    onPressed: () => context.push('/help'),
    icon: const Icon(Icons.support_agent_rounded),
    label: const Text('Get help'),
  );
}
