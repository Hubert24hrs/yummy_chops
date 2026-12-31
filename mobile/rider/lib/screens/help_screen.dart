import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../job_widgets.dart' show Heading;
import '../notices.dart' show requestsWithNewsProvider;
import '../pages.dart';
import '../providers.dart';
import 'delivery_screen.dart' show dialUri, whatsAppUri;
import 'new_request_screen.dart' show requestTitle;

/// The way to our team (docs/adr/0042-support-requests.md): writing to them, what was asked before, and how to reach them
/// otherwise. A rider who may not ride (yet) needs it most, so it asks for nothing but the sign-in.
class HelpScreen extends ConsumerStatefulWidget {
  const HelpScreen({super.key});

  @override
  ConsumerState<HelpScreen> createState() => _HelpScreenState();
}

class _HelpScreenState extends ConsumerState<HelpScreen> with ReadsAgain {
  @override
  void readAgain() {
    askAgain(ref, myRequestsProvider);
    askAgain(ref, noticesProvider); // they say which requests have an answer that was not read yet
  }

  Future<void> _reload() async {
    ref
      ..invalidate(noticesProvider)
      ..invalidate(supportContactsProvider);
    await _readRequests();
  }

  Future<void> _readRequests() => ref.refresh(myRequestsProvider.future).then((_) {}, onError: (_) {});

  @override
  Widget build(BuildContext context) {
    // The server takes requests of this app only from riders.
    final noRider = isNoRider(ref.watch(riderProfileProvider));
    return Scaffold(
      appBar: AppBar(title: const Text('Help')),
      body: RefreshIndicator(
        onRefresh: _reload,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
          children: [
            if (noRider)
              const Text('Once you have signed up as a rider, you can write to our team here.')
            else ...[
              const Text('Tell our team what is wrong. They answer here in the app.'),
              const SizedBox(height: 12),
              FilledButton.icon(
                onPressed: () => context.push('/help/new'),
                icon: const Icon(Icons.support_agent_rounded),
                label: const Text('Write to our team'),
              ),
              const SizedBox(height: 24),
              const Heading('Your requests'),
              Loaded(
                ref.watch(myRequestsProvider),
                onRetry: _readRequests,
                builder: (requests) => _Requests(requests, news: ref.watch(requestsWithNewsProvider)),
              ),
            ],
            const SizedBox(height: 24),
            Loaded(
              ref.watch(supportContactsProvider),
              onRetry: () => ref.refresh(supportContactsProvider.future).then((_) {}, onError: (_) {}),
              builder: (contacts) => _Contacts(contacts, open: (uri) => openLink(context, ref, uri)),
            ),
          ],
        ),
      ),
    );
  }
}

class _Requests extends StatefulWidget {
  const _Requests(this.requests, {required this.news});
  final List<MyTicket> requests;

  /// The requests with a notice that was not read yet: an answer, or only that we have the request.
  final Set<String> news;

  @override
  State<_Requests> createState() => _RequestsState();
}

class _RequestsState extends State<_Requests> {
  static const _few = 3;
  bool _all = false;

  bool _hasNews(MyTicket request) => request.isAnswered && widget.news.contains(request.id);

  @override
  Widget build(BuildContext context) {
    final requests = widget.requests;
    if (requests.isEmpty) {
      return const Text('Nothing yet. When you write to our team, you can follow their answer here.');
    }
    _all = _all || requests.skip(_few).any(_hasNews); // an answer that waits is never behind "Show all"
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final request in _all ? requests : requests.take(_few)) _RequestRow(request, hasNews: _hasNews(request)),
        if (requests.length > _few && !_all)
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: TextButton(onPressed: () => setState(() => _all = true), child: Text('Show all ${requests.length}')),
          ),
      ],
    );
  }
}

class _RequestRow extends StatelessWidget {
  const _RequestRow(this.request, {required this.hasNews});
  final MyTicket request;
  final bool hasNews;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final t = request;
    final bold = TextStyle(fontWeight: hasNews ? FontWeight.w900 : FontWeight.w600);
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      clipBehavior: Clip.antiAlias,
      child: ListTile(
        title: Text(requestTitle(t), style: bold),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (hasNews)
              Row(
                children: [
                  Icon(Icons.circle, size: 10, color: scheme.primary),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      'New answer',
                      style: TextStyle(color: scheme.primary, fontWeight: FontWeight.w900),
                    ),
                  ),
                ],
              ),
            Text(t.statusLabel, style: bold.copyWith(color: scheme.onSurface)),
            Text(
              [
                if (t.reference.isNotEmpty) t.reference,
                if (t.orderCode != null) '#${t.orderCode}',
                if (t.createdAt != null) formatLocalWhen(t.createdAt),
              ].join(' · '),
            ),
          ],
        ),
        trailing: const Icon(Icons.chevron_right_rounded),
        onTap: () => context.push('/help/${t.id}'),
      ),
    );
  }
}

/// What is set up: a number that is not there yet has no line.
class _Contacts extends StatelessWidget {
  const _Contacts(this.contacts, {required this.open});
  final SupportContacts contacts;
  final ValueChanged<Uri> open;

  @override
  Widget build(BuildContext context) {
    final c = contacts;
    final ways = [
      if (c.whatsapp.isNotEmpty) (Icons.chat_rounded, 'WhatsApp', c.whatsapp, whatsAppUri(c.whatsapp)),
      if (c.phone.isNotEmpty) (Icons.call_rounded, 'Call us', c.phone, dialUri(c.phone)),
      if (c.email.isNotEmpty) (Icons.mail_rounded, 'Email', c.email, Uri(scheme: 'mailto', path: c.email)),
    ];
    if (ways.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Heading('Other ways to reach us'),
        for (final (icon, name, value, uri) in ways)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: Icon(icon),
            title: Text(name, style: const TextStyle(fontWeight: FontWeight.w700)),
            subtitle: Text(value),
            trailing: const Icon(Icons.open_in_new_rounded, size: 20),
            onTap: () => open(uri),
          ),
        if (c.hours.isNotEmpty) Text(c.hours, style: Theme.of(context).textTheme.bodySmall),
      ],
    );
  }
}
