import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../job_widgets.dart';
import '../pages.dart';
import '../providers.dart';

/// What a rider writes to us about, in the words the server has for it too.
const requestKinds = {
  'payment': 'Pay and payouts',
  'account': 'My account',
  'shop': 'A shop',
  'other': 'Something else',
};

String requestTitle(MyTicket request) =>
    request.categoryLabel.isNotEmpty ? request.categoryLabel : requestKinds[request.category] ?? 'Your request';

/// A new request to our team: what it is about, one of the rider's last jobs if they want, and a few words. Photos are added
/// on its page once it is there.
class NewRequestScreen extends ConsumerStatefulWidget {
  const NewRequestScreen({super.key, this.jobId});

  /// The job it is about, when the rider comes from there.
  final String? jobId;

  @override
  ConsumerState<NewRequestScreen> createState() => _NewRequestScreenState();
}

class _NewRequestScreenState extends ConsumerState<NewRequestScreen> with OneAtATime {
  String? _kind;
  late String? _jobId = widget.jobId;
  final _words = TextEditingController();
  bool _noKind = false;
  bool _tooShort = false;

  @override
  void dispose() {
    _words.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final kind = _kind, words = _words.text.trim();
    setState(() {
      _noKind = kind == null;
      _tooShort = words.length < 5; // as the server counts it
    });
    if (kind == null || _tooShort) return;
    final app = ProviderScope.containerOf(context, listen: false);
    final tell = teller(context);
    await once(null, tell: tell, (api) async {
      final request = await api.openSupportTicket(category: kind, description: words, orderId: _jobId, role: 'rider');
      app.invalidate(myRequestsProvider);
      if (!mounted) return;
      if (request.reference.isNotEmpty) tell('Sent. Your number is ${request.reference}');
      context.pushReplacement('/help/${request.id}');
    });
  }

  Future<void> _chooseJob() async {
    final chosen = await openSheet<_Chosen>(context, _LastJobs(chosen: _jobId));
    if (chosen != null && mounted) setState(() => _jobId = chosen.jobId);
  }

  @override
  Widget build(BuildContext context) {
    final error = TextStyle(color: Theme.of(context).colorScheme.error);
    return Scaffold(
      appBar: AppBar(title: const Text('Write to our team')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Heading('What is it about?'),
            RadioGroup<String>(
              groupValue: _kind,
              onChanged: (kind) => setState(() {
                _kind = kind;
                _noKind = false;
              }),
              child: Column(
                children: [
                  for (final MapEntry(key: kind, value: label) in requestKinds.entries)
                    RadioListTile(value: kind, title: Text(label), contentPadding: EdgeInsets.zero),
                ],
              ),
            ),
            if (_noKind) Semantics(liveRegion: true, child: Text('Choose what it is about', style: error)),
            const SizedBox(height: 16),
            _ChosenJob(_jobId, onChange: busy ? null : _chooseJob),
            const SizedBox(height: 16),
            TextField(
              controller: _words,
              readOnly: busy, // more words would not get there
              minLines: 4,
              maxLines: 10,
              maxLength: 2000,
              textCapitalization: TextCapitalization.sentences,
              onChanged: (_) {
                if (_tooShort) setState(() => _tooShort = false);
              },
              decoration: InputDecoration(
                labelText: 'What happened?',
                alignLabelWithHint: true,
                errorText: _tooShort ? 'Tell us in a few words what happened' : null,
                errorMaxLines: 3,
              ),
            ),
            const SizedBox(height: 8),
            FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : 'Send to our team')),
            if (problem case final text?) ProblemNote(text),
            const SizedBox(height: 8),
            Text(
              'You can add photos once it is sent.',
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
      ),
    );
  }
}

/// How a job is named in a list: the shop, or the kind of job.
String _nameOf(Order job) => '${job.restaurantName} · #${job.shortCode}';

/// The delivery that the request is about, or that it is about none.
class _ChosenJob extends ConsumerWidget {
  const _ChosenJob(this.jobId, {required this.onChange});
  final String? jobId;
  final VoidCallback? onChange;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    // The lists may not be there (yet): the request can go out all the same.
    final job = jobId == null
        ? null
        : [
            ...?ref.watch(activeDeliveriesProvider).value,
            ...?ref.watch(lastJobsProvider).value,
          ].where((job) => job.id == jobId).firstOrNull;
    return Card(
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      child: ListTile(
        leading: const Icon(Icons.delivery_dining_rounded),
        title: Text(
          jobId == null
              ? 'Is it about a delivery?'
              : job == null
              ? 'About the delivery you chose'
              : 'About ${_nameOf(job)}',
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
        subtitle: Text(jobId == null ? 'Choose it here' : 'Tap to change it'),
        trailing: const Icon(Icons.chevron_right_rounded),
        onTap: onChange,
      ),
    );
  }
}

/// The answer to "Which delivery is it about?": one of them, or none.
typedef _Chosen = ({String? jobId});

class _LastJobs extends ConsumerWidget {
  const _LastJobs({required this.chosen});
  final String? chosen;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    Widget line(String? jobId, String title, [String? subtitle]) => ListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: subtitle == null ? null : Text(subtitle),
      trailing: jobId == chosen ? const Icon(Icons.check_rounded, semanticLabel: 'Chosen') : null,
      onTap: () => Navigator.pop<_Chosen>(context, (jobId: jobId)),
    );
    Widget about(Order job) => line(
      job.id,
      _nameOf(job),
      [if (job.deliveredAt != null) formatLocalWhen(job.deliveredAt), statusLabel(job.status)].join(' · '),
    );
    final now = ref.watch(activeDeliveriesProvider).value ?? const <Order>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Heading('Which delivery is it about?'),
        line(null, 'It is not about a delivery'),
        for (final job in now) about(job),
        Loaded(
          ref.watch(lastJobsProvider),
          onRetry: () => ref.refresh(lastJobsProvider.future).then((_) {}, onError: (_) {}),
          builder: (jobs) {
            // An older server has what is in hand here too.
            final past = jobs.where((job) => now.every((other) => other.id != job.id));
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (now.isEmpty && past.isEmpty) const Text('You have no deliveries yet.'),
                for (final job in past) about(job),
              ],
            );
          },
        ),
      ],
    );
  }
}
