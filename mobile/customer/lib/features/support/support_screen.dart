import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../providers.dart';
import '../../ui/components.dart';
import '../../ui/gudy.dart';
import '../../widgets.dart';
import 'request_screen.dart' show requestTitle;

const _faqs = [
  ('How do refunds work?',
      'If a shop rejects your order, or you cancel before it is accepted (or before a rider is assigned to your package), you get all your money back by itself. '
          "For anything else, press Report a problem on the order's page. Our team looks into it and answers here in the app."),
  ('How do I pay?', 'By card, bank transfer or USSD on a secure payment page. Yummy Chops never sees your card details.'),
  ('What is the delivery code?',
      'A 4-digit code in your order. Only give it to the rider once you have your order. For packages, share it with the person receiving it.'),
  ('Where do you deliver?', 'Lagos and Enugu for now. Choose your area at the top of Home; more cities are coming.'),
  (
    'Can I schedule a delivery?',
    'Yes. At checkout, tap Schedule and choose a time up to 7 days ahead when the shop is open. '
        'Package pickups can be scheduled too, between 7am and 9pm.',
  ),
  ('Is Yummy a real person?',
      'Yummy is Yummy Chops’ AI assistant. It always asks you to approve before placing an order or creating a payment, and you can ask for a person at any time. '
          'It can make mistakes: if an answer is wrong or offensive, tap Report under it.'),
];

class SupportScreen extends ConsumerWidget {
  const SupportScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final read = ref.watch(supportContactsProvider);
    final contacts = read.value;
    return Scaffold(
      appBar: AppBar(title: Text('Support', style: theme.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900))),
      body: ListView(padding: const EdgeInsets.only(bottom: 96), children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
          child: Text('How can we help?', style: TextStyle(color: theme.colorScheme.onSurfaceVariant, fontSize: 16)),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: Material(
            color: const Color(0xFFFEF1DA),
            borderRadius: BorderRadius.circular(GmRadius.lg),
            child: InkWell(
              borderRadius: BorderRadius.circular(GmRadius.lg),
              onTap: () => context.push('/assistant'),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Row(children: [
                  const GudyAvatar(size: 56, pulse: true),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text('Chat with Yummy', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800, color: const Color(0xFF3A0D05))),
                      const SizedBox(height: 2),
                      const Text('Instant answers in English, Pidgin, Igbo, Yoruba or Hausa', style: TextStyle(color: Color(0xFF6B4A3A))),
                    ]),
                  ),
                  const Icon(Icons.chevron_right_rounded, color: Color(0xFF3A0D05)),
                ]),
              ),
            ),
          ),
        ),
        const SizedBox(height: 12),
        ListTile(
          leading: CircleAvatar(backgroundColor: theme.colorScheme.primaryContainer, child: Icon(Icons.support_agent_rounded, color: brandRed)),
          title: const Text('Talk to a person', style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: const Text('Write to our team; they answer here in the app'),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => context.push('/support/new'),
        ),
        const _Requests(),
        const Divider(indent: 16, endIndent: 16),
        // A contact that is not set up yet comes back empty and shows as "coming soon".
        if (contacts != null) ...[
          _ContactTile(
            icon: Icons.chat_rounded,
            color: const Color(0xFF2E8B1E),
            title: 'WhatsApp',
            value: contacts.whatsapp,
            uri: contacts.whatsapp.isEmpty ? null : Uri.parse('https://wa.me/${contacts.whatsapp.replaceAll(RegExp(r'[^0-9]'), '')}'),
          ),
          _ContactTile(
            icon: Icons.call_rounded,
            color: brandRed,
            title: 'Call us',
            value: contacts.phone,
            uri: contacts.phone.isEmpty ? null : Uri(scheme: 'tel', path: contacts.phone.replaceAll(' ', '')),
          ),
          _ContactTile(
            icon: Icons.mail_rounded,
            color: const Color(0xFF2D6AA6),
            title: 'Email',
            value: contacts.email,
            uri: contacts.email.isEmpty ? null : Uri(scheme: 'mailto', path: contacts.email),
          ),
          if (contacts.hours.isNotEmpty)
            Padding(padding: const EdgeInsets.fromLTRB(72, 0, 16, 8), child: Text(contacts.hours, style: theme.textTheme.bodySmall)),
        ] else if (read.hasError)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Our phone number, WhatsApp and email are not here yet. ${read.error}'),
              const SizedBox(height: 8),
              TryAgainButton(() => ref.refresh(supportContactsProvider.future).then((_) {}, onError: (_) {})),
            ]),
          )
        else
          const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())),
        const SectionTitle('Frequently asked'),
        for (final (q, a) in _faqs)
          ExpansionTile(
            title: Text(q, style: const TextStyle(fontWeight: FontWeight.w600)),
            childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
            children: [Text(a)],
          ),
      ]),
    );
  }

}

/// The customer's requests to our team.
class _Requests extends ConsumerStatefulWidget {
  const _Requests();

  @override
  ConsumerState<_Requests> createState() => _RequestsState();
}

class _RequestsState extends ConsumerState<_Requests> with WidgetsBindingObserver, ReadAgainWhenShown {
  bool _all = false;

  @override
  void readAgain() {
    ref.invalidate(myTicketsProvider);
    ref.invalidate(myNoticesProvider); // they say which requests have an answer that was not read yet
    if (!ref.read(supportContactsProvider).hasValue) ref.invalidate(supportContactsProvider);
  }

  @override
  Widget build(BuildContext context) {
    final read = ref.watch(myTicketsProvider);
    final requests = read.value;
    final withNews = ref.watch(requestsWithNewsProvider);
    bool hasNews(MyTicket t) => t.isAnswered && withNews.contains(t.id);
    // The newest are on top: an answer that waits further down is never behind "Show all".
    _all = _all || (requests ?? const []).skip(3).any(hasNews);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const SectionTitle('Your requests'),
      if (read.hasError)
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${read.error}'),
            const SizedBox(height: 8),
            TryAgainButton(() => ref.refresh(myTicketsProvider.future).then((_) {}, onError: (_) {})),
          ]),
        ),
      if (requests == null) ...[
        if (!read.hasError) const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())),
      ] else if (requests.isEmpty)
        const Padding(
          padding: EdgeInsets.fromLTRB(16, 0, 16, 12),
          child: Text('Nothing yet. When you write to our team, you can follow their answer here.'),
        )
      else ...[
        for (final t in _all ? requests : requests.take(3)) _RequestRow(t, hasNews: hasNews(t)),
        if (requests.length > 3 && !_all)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8),
            child: Align(
              alignment: Alignment.centerLeft,
              child: TextButton(onPressed: () => setState(() => _all = true), child: Text('Show all ${requests.length}')),
            ),
          ),
      ],
    ]);
  }
}

class _RequestRow extends StatelessWidget {
  const _RequestRow(this.request, {required this.hasNews});
  final MyTicket request;

  /// Something was written or decided that they have not read yet.
  final bool hasNews;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final t = request;
    final bold = TextStyle(fontWeight: hasNews ? FontWeight.w900 : FontWeight.w600);
    return Card(
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 8),
      clipBehavior: Clip.antiAlias,
      child: ListTile(
        minTileHeight: 56,
        title: Text(requestTitle(t), style: bold),
        subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (hasNews)
            Row(children: [
              Icon(Icons.circle, size: 10, color: scheme.primary),
              const SizedBox(width: 6),
              Expanded(child: Text('New answer', style: TextStyle(color: scheme.primary, fontWeight: FontWeight.w900))),
            ]),
          Text(t.statusLabel, style: bold.copyWith(color: scheme.onSurface)),
          Text([
            if (t.reference.isNotEmpty) t.reference,
            if (t.orderCode != null) 'Order #${t.orderCode}',
            if (t.createdAt != null) formatLocalWhen(t.createdAt),
          ].join(' · ')),
        ]),
        trailing: const Icon(Icons.chevron_right_rounded),
        onTap: () => context.push('/support/${t.id}'),
      ),
    );
  }
}

class _ContactTile extends StatelessWidget {
  const _ContactTile({required this.icon, required this.color, required this.title, required this.value, required this.uri});
  final IconData icon;
  final Color color;
  final String title;
  final String value;

  /// Null while the contact is not set up yet: the tile then says "coming soon".
  final Uri? uri;

  @override
  Widget build(BuildContext context) {
    final live = uri != null;
    return ListTile(
      enabled: live,
      leading: CircleAvatar(backgroundColor: color.withValues(alpha: .14), child: Icon(icon, color: color)),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: Text(live ? value : 'Coming soon. Ask Yummy or write to our team for now.'),
      trailing: live ? const Icon(Icons.open_in_new_rounded, size: 20) : null,
      onTap: live ? () => launchUrl(uri!, mode: LaunchMode.externalApplication) : null,
    );
  }
}
