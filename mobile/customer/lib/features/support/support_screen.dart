import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../providers.dart';
import '../auth/guest_session.dart';
import '../../ui/components.dart';
import '../../ui/gudy.dart';

const _faqs = [
  ('How do refunds work?',
      'If a store rejects your order, or you cancel before it is accepted (or before a rider is assigned to your package), you get a full refund automatically. For anything else, open a ticket and our team reviews it within 24 hours.'),
  ('How do I pay?',
      'Card, bank transfer or USSD on a secure payment page (Yummy Chops never sees your card details), from your Yummy Chops wallet in one tap, or in cash on delivery once you have completed an order.'),
  ('What is the delivery code?',
      'A 4-digit code in your order. Only give it to the rider once you have your order. For packages, share it with the person receiving it.'),
  ('Where do you deliver?', 'Lagos and Enugu for now. Choose your area at the top of Home; more cities are coming.'),
  (
    'Can I schedule a delivery?',
    'Yes. At checkout, tap Schedule and choose a time up to 7 days ahead when the shop is open; scheduled orders are paid online. '
        'Package pickups can be scheduled too, between 7am and 9pm.',
  ),
  ('Is Yummy a real person?',
      'Yummy is Yummy Chops’ AI assistant. It always asks you to approve before placing an order or creating a payment, and you can ask for a person at any time. '
          'It can make mistakes: if an answer is wrong or offensive, tap Report under it.'),
];

const ticketCategories = {
  'missing_item': 'Missing item',
  'wrong_order': 'Wrong order',
  'late_delivery': 'Late delivery',
  'payment': 'Payment',
  'quality': 'Food or product quality',
  'rider': 'Rider',
  'account': 'Account',
  'ai_answer': 'An answer from Yummy',
  'other': 'Something else',
};

class SupportScreen extends ConsumerWidget {
  const SupportScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final contacts = ref.watch(supportContactsProvider).value;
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
          subtitle: const Text('Open a ticket; our team replies in the app'),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => showTicketForm(context, ref),
        ),
        const _MyTickets(),
        const Divider(indent: 16, endIndent: 16),
        // A contact that is not set up yet comes back empty and shows as "coming soon".
        _ContactTile(
          icon: Icons.chat_rounded,
          color: const Color(0xFF2E8B1E),
          title: 'WhatsApp',
          value: contacts?.whatsapp,
          uri: (contacts?.whatsapp ?? '').isEmpty ? null : Uri.parse('https://wa.me/${contacts!.whatsapp.replaceAll(RegExp(r'[^0-9]'), '')}'),
        ),
        _ContactTile(
          icon: Icons.call_rounded,
          color: brandRed,
          title: 'Call us',
          value: contacts?.phone,
          uri: (contacts?.phone ?? '').isEmpty ? null : Uri(scheme: 'tel', path: contacts!.phone.replaceAll(' ', '')),
        ),
        _ContactTile(
          icon: Icons.mail_rounded,
          color: const Color(0xFF2D6AA6),
          title: 'Email',
          value: contacts?.email,
          uri: (contacts?.email ?? '').isEmpty ? null : Uri(scheme: 'mailto', path: contacts!.email),
        ),
        if (contacts != null && contacts.hours.isNotEmpty)
          Padding(padding: const EdgeInsets.fromLTRB(72, 0, 16, 8), child: Text(contacts.hours, style: theme.textTheme.bodySmall)),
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

/// Writes to our team: from Support, or from an order ("Report a problem"), which the ticket is then [about].
Future<void> showTicketForm(BuildContext context, WidgetRef ref, {Order? about}) async {
  // Guest mode: the app signs in a guest by itself. In the moment before that is done, try it again and say so.
  if (ref.read(signedInUidProvider) == null) {
    ref.read(guestSessionProvider.notifier).retry();
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Just a moment, getting things ready…')));
    return;
  }
  final sent = await showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) => _TicketForm(about: about),
  );
  if (sent == true && context.mounted) {
    ref.invalidate(myTicketsProvider);
    ScaffoldMessenger.of(context)
        .showSnackBar(const SnackBar(content: Text('Sent to our team. You will see their answer in Support, under Your tickets.')));
  }
}

/// The customer's tickets and what the team answered. Read again whenever the tab shows and when the app comes back
/// to the front, like the Orders tab.
class _MyTickets extends ConsumerStatefulWidget {
  const _MyTickets();

  @override
  ConsumerState<_MyTickets> createState() => _MyTicketsState();
}

class _MyTicketsState extends ConsumerState<_MyTickets> with WidgetsBindingObserver {
  bool? _shown;
  bool _all = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final shown = TickerMode.valuesOf(context).enabled;
    if (shown && _shown == false) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) ref.invalidate(myTicketsProvider);
      });
    }
    _shown = shown;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _shown != false) ref.invalidate(myTicketsProvider);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final tickets = ref.watch(myTicketsProvider).value ?? const <MyTicket>[];
    if (tickets.isEmpty) return const SizedBox.shrink();
    final theme = Theme.of(context);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SectionTitle('Your tickets'),
      for (final t in _all ? tickets : tickets.take(3))
        Card(
          margin: const EdgeInsets.fromLTRB(16, 0, 16, 8),
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Row(children: [
                Expanded(
                  child: Text(ticketCategories[t.category] ?? 'Support', style: const TextStyle(fontWeight: FontWeight.w800)),
                ),
                Text(t.statusLabel,
                    style: theme.textTheme.labelMedium
                        ?.copyWith(color: t.isDone ? theme.colorScheme.secondary : theme.colorScheme.primary, fontWeight: FontWeight.w700)),
              ]),
              const SizedBox(height: 4),
              Text(t.description, maxLines: 3, overflow: TextOverflow.ellipsis),
              if ((t.resolution ?? '').isNotEmpty) ...[
                const SizedBox(height: 8),
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: theme.colorScheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(GmRadius.md),
                  ),
                  child: Text(t.resolution!),
                ),
              ],
              if (t.createdAt != null)
                Padding(padding: const EdgeInsets.only(top: 6), child: Text(formatLagosDateTime(t.createdAt), style: theme.textTheme.bodySmall)),
            ]),
          ),
        ),
      if (tickets.length > 3 && !_all)
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 8),
          child: TextButton(onPressed: () => setState(() => _all = true), child: Text('Show all ${tickets.length}')),
        ),
    ]);
  }
}

class _ContactTile extends StatelessWidget {
  const _ContactTile({required this.icon, required this.color, required this.title, required this.value, required this.uri});
  final IconData icon;
  final Color color;
  final String title;
  final String? value;

  /// Null while the contact is not set up yet (or still loading): the tile then says "coming soon".
  final Uri? uri;

  @override
  Widget build(BuildContext context) {
    final live = uri != null;
    return ListTile(
      enabled: live,
      leading: CircleAvatar(backgroundColor: color.withValues(alpha: .14), child: Icon(icon, color: color)),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: Text(live ? (value ?? '') : 'Coming soon. Use Yummy or open a ticket for now.'),
      trailing: live ? const Icon(Icons.open_in_new_rounded, size: 20) : null,
      onTap: live ? () => launchUrl(uri!, mode: LaunchMode.externalApplication) : null,
    );
  }
}

class _TicketForm extends ConsumerStatefulWidget {
  const _TicketForm({this.about});

  /// The order it is about, when opened from that order.
  final Order? about;

  @override
  ConsumerState<_TicketForm> createState() => _TicketFormState();
}

class _TicketFormState extends ConsumerState<_TicketForm> {
  late String _category = widget.about == null ? 'other' : 'missing_item';
  late String? _orderId = widget.about?.id;
  final _text = TextEditingController();
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    if (_text.text.trim().length < 5) {
      setState(() => _error = 'Tell us a little more (at least 5 characters)');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(apiProvider).openSupportTicket(category: _category, description: _text.text.trim(), orderId: _orderId);
      if (mounted) Navigator.pop(context, true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final about = widget.about;
    final orders = about != null ? const <Order>[] : ref.watch(myOrdersProvider).value ?? const <Order>[];
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 0, 16, MediaQuery.viewInsetsOf(context).bottom + 16),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(about == null ? 'Talk to a person' : 'Report a problem', style: Theme.of(context).textTheme.titleLarge),
        if (about != null)
          Padding(padding: const EdgeInsets.only(top: 4), child: Text('About order #${about.shortCode} · ${about.restaurantName}')),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          initialValue: _category,
          isExpanded: true, // long categories fit with large text too
          decoration: const InputDecoration(labelText: 'What is it about?'),
          items: [for (final e in ticketCategories.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
          onChanged: (v) => setState(() => _category = v ?? 'other'),
        ),
        if (orders.isNotEmpty) ...[
          const SizedBox(height: 8),
          DropdownButtonFormField<String?>(
            initialValue: _orderId,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Which order? (optional)'),
            items: [
              const DropdownMenuItem(value: null, child: Text('Not about an order')),
              for (final o in orders.take(10)) DropdownMenuItem(value: o.id, child: Text('#${o.shortCode} · ${o.restaurantName}')),
            ],
            onChanged: (v) => setState(() => _orderId = v),
          ),
        ],
        const SizedBox(height: 8),
        TextField(controller: _text, minLines: 3, maxLines: 6, maxLength: 1500, decoration: const InputDecoration(labelText: 'What happened?')),
        if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
        const SizedBox(height: 8),
        FilledButton(onPressed: _busy ? null : _send, child: Text(_busy ? 'Sending…' : 'Send to support')),
      ]),
    );
  }
}
