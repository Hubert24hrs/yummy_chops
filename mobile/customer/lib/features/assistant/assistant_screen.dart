import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:speech_to_text/speech_to_text.dart';

import '../../providers.dart';
import '../../ui/components.dart';
import '../../ui/gudy.dart';
import '../../ui/illustrations.dart';
import '../../ui/payment_picker.dart' show openPayPage, payPageDidNotOpen;
import '../cart/contact_phone.dart' show usualAddress;

class _Turn {
  _Turn(this.fromUser, this.text, {this.cards = const [], this.approval, this.written = false, this.question});
  final bool fromUser;
  final String text;
  final List<Map<String, dynamic>> cards;
  ChatApproval? approval;

  /// The AI wrote this text (not one of our own messages), as an answer to [question]: it can be reported.
  final bool written;
  final String? question;
  bool reported = false;
}

const _suggestions = [
  'What do you offer?',
  'How much have I spent?',
  'I have ₦10,000. Best meal for two?',
  'Find me a good sunscreen',
  'Send a package',
  'Talk to a person',
];

const _noAnswer = 'I have no answer to that. Please ask me in other words.';

/// Route for a screen Yummy points to (from an `open_screen` card).
String? routeForScreen(String screen, Map<String, dynamic> params) => switch (screen) {
      'home' => '/',
      'food' => params['category'] != null ? '/food?category=${params['category']}' : '/food',
      'beauty' || 'grocery' || 'pharmacy' || 'market' =>
        '${serviceCopy(screen).route}${params['category'] != null ? '?category=${params['category']}' : ''}',
      'parcel' => '/send',
      'discover' => '/discover',
      'orders' => '/orders',
      'support' => '/support',
      'profile' => '/profile',
      'waybill' => '/send?mode=interstate',
      'plus' => '/plus',
      'rewards' => '/rewards',
      'group' => '/group',
      'merchant' => params['merchant_id'] != null ? '/restaurants/${params['merchant_id']}' : null,
      'order' => params['order_id'] != null ? '/orders/${params['order_id']}' : '/orders',
      _ => null,
    };

/// Yummy, the AI assistant (LangGraph agents service). Spending actions arrive as approval cards.
class AssistantScreen extends ConsumerStatefulWidget {
  const AssistantScreen({super.key, this.initial});
  final String? initial;

  @override
  ConsumerState<AssistantScreen> createState() => _AssistantScreenState();
}

class _AssistantScreenState extends ConsumerState<AssistantScreen> {
  final _turns = <_Turn>[];
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final _speech = SpeechToText();
  String? _threadId;
  bool _busy = false;
  bool _listening = false;

  @override
  void initState() {
    super.initState();
    if (widget.initial != null) WidgetsBinding.instance.addPostFrameCallback((_) => _send(widget.initial!));
  }

  @override
  void dispose() {
    _speech.cancel(); // leaving while Yummy listens: the microphone stops with the screen
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _toBottom() => WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scroll.hasClients) {
          _scroll.animateTo(_scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
        }
      });

  void _apply(ChatResponse res) {
    // What was shown already does not come again, and once in a while Yummy says nothing with it: no empty bubble then.
    final nothing = (res.reply ?? '').trim().isEmpty && res.cards.isEmpty && res.approval == null;
    setState(() {
      _threadId = res.threadId;
      // A question that was not answered yet can come again (its first answer got lost, say): only the newest card asks it.
      for (final turn in _turns) {
        if (turn.approval != null && turn.approval!.toolCallId == res.approval?.toolCallId) turn.approval = null;
      }
      _turns.add(_Turn(false, res.status == 'approval_required' ? (res.reply ?? 'Please review and approve:') : (nothing ? _noAnswer : res.reply ?? ''),
          cards: res.cards,
          approval: res.approval,
          written: res.approval == null && (res.reply ?? '').trim().isNotEmpty,
          question: _turns.where((t) => t.fromUser).lastOrNull?.text));
    });
    _toBottom();
  }

  Future<void> _send(String text) async {
    if (text.trim().isEmpty || _busy) return;
    setState(() {
      _turns.add(_Turn(true, text.trim()));
      _busy = true;
    });
    _input.clear();
    _toBottom();
    try {
      // Sent with every message: an address or a number added meanwhile counts for the next order.
      final agents = ref.read(agentsApiProvider);
      final address = await usualAddress(ref);
      final res = await agents.chat(text.trim(), threadId: _threadId, address: address);
      if (mounted) _apply(res);
    } on ApiException catch (e) {
      if (mounted) setState(() => _turns.add(_Turn(false, e.message)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _decide(_Turn turn, bool approved) async {
    final approval = turn.approval;
    if (approval == null || _busy) return; // pressed twice
    setState(() {
      turn.approval = null;
      _busy = true;
    });
    try {
      final res = await ref.read(agentsApiProvider).decide(_threadId!, approved: approved, toolCallId: approval.toolCallId);
      if (mounted) _apply(res);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        // It did not get through: they can decide again. Unless Yummy has their answer already, and only hers got lost.
        if (e.status != 409) turn.approval = approval;
        _turns.add(_Turn(false, e.message));
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _listen() async {
    final start = !_listening;
    setState(() => _listening = start);
    if (!start) return _speech.stop();
    String problem;
    try {
      if (await _speech.initialize()) {
        if (!mounted || !_listening) return; // left, or pressed again, while the phone asked for the microphone
        // The phone stops by itself when nobody says anything (more).
        _speech.statusListener = (status) {
          if (mounted) setState(() => _listening = status == SpeechToText.listeningStatus);
        };
        await _speech.listen(onResult: (r) {
          if (mounted) _input.text = r.recognizedWords;
        }, listenOptions: SpeechListenOptions(localeId: 'en_NG'));
        return;
      }
      problem = 'Yummy can’t hear you. Allow the microphone for Yummy Chops in your phone’s settings, or type your message.';
    } on Exception {
      problem = 'This phone can’t turn what you say into words. Please type your message.';
    }
    if (!mounted) return;
    setState(() {
      _listening = false;
      _turns.add(_Turn(false, problem));
    });
    _toBottom();
  }

  void _open(String route) {
    if (route == '/' || route == '/discover' || route == '/orders' || route == '/support' || route == '/profile') {
      context.go(route);
    } else {
      context.push(route);
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final name = ref.watch(authStateProvider).value?.name?.split(' ').first;
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 0,
        title: Row(children: [
          const GudyAvatar(size: 38),
          const SizedBox(width: 10),
          // Flexible: with large text set on the phone the line is cut short instead of running off the bar.
          Flexible(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('Yummy', style: TextStyle(fontWeight: FontWeight.w800)),
              Text('AI assistant · replies in your language',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
            ]),
          ),
        ]),
      ),
      body: Column(children: [
        Expanded(
          child: ListView(controller: _scroll, padding: const EdgeInsets.all(16), children: [
            _GudyBubble(
              text: 'Hi${name == null ? '' : ' $name'}! I’m Yummy. I can find food, groceries, foodstuff and beauty products, plan a meal within your budget, '
                  'send packages across Lagos and Enugu, track orders and tell you how much you’ve spent. '
                  'You can write in English, Pidgin, Igbo, Yoruba or Hausa.',
            ),
            if (!_turns.any((t) => t.fromUser))
              Padding(
                padding: const EdgeInsets.only(top: 8, left: 44),
                child: Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final s in _suggestions) ActionChip(label: Text(s), onPressed: () => _send(s)),
                ]),
              ),
            for (final t in _turns)
              t.fromUser
                  ? Align(
                      alignment: Alignment.centerRight,
                      child: Container(
                        constraints: const BoxConstraints(maxWidth: 320),
                        margin: const EdgeInsets.symmetric(vertical: 6),
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                        decoration: BoxDecoration(color: brandRed, borderRadius: BorderRadius.circular(18).copyWith(bottomRight: const Radius.circular(4))),
                        child: Text(t.text, style: const TextStyle(color: Colors.white)),
                      ),
                    )
                  : _GudyBubble(
                      text: t.text,
                      children: [
                        for (final card in t.cards) _CardView(card: card, onOpen: _open, onSay: _send),
                        if (t.approval != null) _ApprovalView(approval: t.approval!, onDecide: _busy ? null : (ok) => _decide(t, ok)),
                        if (t.written)
                          ReportAnswer(
                            answer: t.text,
                            question: t.question,
                            reported: t.reported,
                            onReported: () => setState(() => t.reported = true),
                          ),
                      ],
                    ),
            if (_busy)
              const Padding(
                padding: EdgeInsets.only(left: 44, top: 8),
                child: Row(children: [SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)), SizedBox(width: 8), Text('Yummy is thinking…')]),
              ),
          ]),
        ),
        SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 4, 12, 12),
            child: Row(children: [
              IconButton(tooltip: _listening ? 'Stop' : 'Speak', onPressed: _listen, icon: Icon(_listening ? Icons.mic_rounded : Icons.mic_none_rounded)),
              Expanded(
                child: TextField(
                  controller: _input,
                  textInputAction: TextInputAction.send,
                  onSubmitted: _send,
                  decoration: InputDecoration(
                    hintText: 'Ask Yummy anything…',
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(999)),
                    enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(999), borderSide: BorderSide(color: scheme.outline)),
                  ),
                ),
              ),
              const SizedBox(width: 6),
              IconButton.filled(
                tooltip: 'Send',
                style: IconButton.styleFrom(backgroundColor: RobotPainter.body),
                onPressed: _busy ? null : () => _send(_input.text),
                icon: const Icon(Icons.send_rounded),
              ),
            ]),
          ),
        ),
      ]),
    );
  }
}

/// Yummy's reply with the little Markdown the model writes (**bold**, "* " or "- " lists, "# " headings) shown as
/// formatting instead of asterisks, as on the website. The text only ever becomes text spans.
class GudyReplyText extends StatelessWidget {
  const GudyReplyText(this.text, {super.key});
  final String text;

  static final _item = RegExp(r'^\s*[*•-]\s+(.*)$');
  static final _heading = RegExp(r'^\s*#{1,6}\s+(.*)$');
  static final _bold = RegExp(r'\*\*(.+?)\*\*');
  static const _strong = TextStyle(fontWeight: FontWeight.w700);

  /// "a **b** c" → "a ", "b" in bold, " c"; an unclosed "**" stays as it is.
  static List<TextSpan> boldSpans(String text) {
    final spans = <TextSpan>[];
    var at = 0;
    for (final m in _bold.allMatches(text)) {
      if (m.start > at) spans.add(TextSpan(text: text.substring(at, m.start)));
      spans.add(TextSpan(text: m.group(1), style: _strong));
      at = m.end;
    }
    if (at < text.length) spans.add(TextSpan(text: text.substring(at)));
    return spans;
  }

  @override
  Widget build(BuildContext context) {
    final blocks = <Widget>[];
    final paragraph = <String>[];
    void endParagraph() {
      if (paragraph.isEmpty) return;
      blocks.add(Text.rich(TextSpan(children: boldSpans(paragraph.join('\n')))));
      paragraph.clear();
    }

    for (final line in text.split('\n')) {
      final item = _item.firstMatch(line);
      final heading = _heading.firstMatch(line);
      if (item != null) {
        endParagraph();
        blocks.add(Text.rich(TextSpan(children: [const TextSpan(text: '•  '), ...boldSpans(item.group(1)!)])));
      } else if (heading != null) {
        endParagraph();
        blocks.add(Text.rich(TextSpan(children: boldSpans(heading.group(1)!)), style: _strong));
      } else if (line.trim().isEmpty) {
        endParagraph();
      } else {
        paragraph.add(line);
      }
    }
    endParagraph();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      for (var i = 0; i < blocks.length; i++) ...[if (i > 0) const SizedBox(height: 4), blocks[i]],
    ]);
  }
}

/// Why a customer reports one of Yummy's answers.
const answerReportReasons = {
  'offensive': 'It is offensive or unsafe',
  'wrong': 'It is wrong',
  'other': 'Something else',
};

/// Under each answer the AI wrote: what the customer reports goes to a person on the team. Google Play asks every app
/// with AI answers for a way to report one without leaving the app.
class ReportAnswer extends ConsumerStatefulWidget {
  const ReportAnswer({super.key, required this.answer, this.question, required this.reported, required this.onReported});
  final String answer;
  final String? question;

  /// Kept by the chat: the list forgets a row's own state once it is scrolled away.
  final bool reported;
  final VoidCallback onReported;

  @override
  ConsumerState<ReportAnswer> createState() => _ReportAnswerState();
}

class _ReportAnswerState extends ConsumerState<ReportAnswer> {
  bool _sending = false;

  Future<void> _report() async {
    final messenger = ScaffoldMessenger.of(context);
    final api = ref.read(apiProvider);
    final reason = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('What is wrong with this answer?', style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 4),
              const Text('Our team gets the answer and your question.'),
            ]),
          ),
          for (final reason in answerReportReasons.entries)
            ListTile(title: Text(reason.value), onTap: () => closeSheet(context, reason.key)),
        ]),
      ),
    );
    if (reason == null || !mounted) return;
    setState(() => _sending = true);
    try {
      await api.reportAnswer(reason: reason, answer: widget.answer, question: widget.question);
      if (mounted) widget.onReported();
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final quiet = theme.colorScheme.onSurfaceVariant;
    if (widget.reported) {
      return Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Text('Thank you. Our team will look at this answer.', style: theme.textTheme.bodySmall?.copyWith(color: quiet)),
      );
    }
    return Align(
      alignment: Alignment.centerRight,
      child: TextButton.icon(
        // Small to look at, and all of 48 px to press.
        style: TextButton.styleFrom(
          foregroundColor: quiet,
          textStyle: theme.textTheme.bodySmall,
          minimumSize: const Size(0, 36),
          padding: const EdgeInsets.symmetric(horizontal: 8),
          tapTargetSize: MaterialTapTargetSize.padded,
        ),
        onPressed: _sending ? null : _report,
        icon: const Icon(Icons.flag_outlined, size: 16),
        label: const Text('Report', semanticsLabel: 'Report this answer'),
      ),
    );
  }
}

class _GudyBubble extends StatelessWidget {
  const _GudyBubble({required this.text, this.children = const []});
  final String text;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
        const GudyAvatar(size: 34),
        const SizedBox(width: 10),
        Flexible(
          child: Container(
            constraints: const BoxConstraints(maxWidth: 340),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: scheme.surface,
              borderRadius: BorderRadius.circular(18).copyWith(bottomLeft: const Radius.circular(4)),
              border: Border.all(color: scheme.outline),
            ),
            // So that a shop that is pressed shows it on the bubble, not hidden behind its colour.
            child: Material(
              type: MaterialType.transparency,
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                if (text.isNotEmpty) GudyReplyText(text),
                ...children,
              ]),
            ),
          ),
        ),
      ]),
    );
  }
}

class _CardView extends StatelessWidget {
  const _CardView({required this.card, required this.onOpen, required this.onSay});
  final Map<String, dynamic> card;
  final ValueChanged<String> onOpen;
  final ValueChanged<String> onSay;

  static final _serviceRoutes = {for (final s in merchantServices) s.id: s.route, 'parcel': '/send'};

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    switch (card['type']) {
      case 'services':
        return Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Wrap(spacing: 8, runSpacing: 8, children: [
            for (final s in (card['services'] as List).cast<Map>())
              ActionChip(
                avatar: Icon(s['id'] == 'parcel' ? Icons.local_shipping_rounded : serviceCopy('${s['id']}').icon, size: 18),
                label: Text('${s['name']}'),
                onPressed: () => onOpen(_serviceRoutes['${s['id']}'] ?? '/'),
              ),
          ]),
        );
      case 'navigate':
        final route = routeForScreen('${card['screen']}', Map<String, dynamic>.from(card['params'] as Map? ?? const {}));
        if (route == null) return const SizedBox.shrink();
        return Padding(
          padding: const EdgeInsets.only(top: 8),
          child: FilledButton.tonalIcon(onPressed: () => onOpen(route), icon: const Icon(Icons.open_in_new_rounded, size: 18), label: Text('${card['label']}')),
        );
      case 'waybill_options':
        final rows = (card['destinations'] as List? ?? const []).cast<Map>();
        return Card(
          margin: const EdgeInsets.only(top: 8),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('From ${card['from']}', style: const TextStyle(fontWeight: FontWeight.w800)),
              for (final d in rows)
                Text('${d['to']}: from ${d['price_from']} · ${d['transit']} · '
                    '${d['door_delivery'] == true ? 'door delivery' : 'collect at ${(d['collection_points'] as List? ?? const []).join(', ')}'}'),
              const SizedBox(height: 6),
              FilledButton.tonal(onPressed: () => onOpen('/send?mode=interstate'), child: const Text('Send to another city')),
            ]),
          ),
        );
      case 'waybill_tracking':
        final history = (card['history'] as List? ?? const []).cast<String>();
        return Card(
          margin: const EdgeInsets.only(top: 8),
          child: ListTile(
            leading: const Icon(Icons.local_shipping_rounded),
            title: Text('${card['status']}', style: const TextStyle(fontWeight: FontWeight.w800)),
            subtitle: Text(['${card['tracking_code']} · ${card['route']}', if (card['delivered'] != true && card['status'] != 'Cancelled') 'Expected ${card['expected']}', if (history.isNotEmpty) history.join(' → ')].join('\n')),
          ),
        );
      case 'plus':
        final benefits = (card['benefits'] as List? ?? const []).cast<String>();
        return Card(
          margin: const EdgeInsets.only(top: 8),
          child: ListTile(
            leading: const Icon(Icons.workspace_premium_rounded),
            title: Text(card['member'] == true ? 'Plus member until ${card['member_until']}' : 'Yummy Chops Plus · ${card['price']}',
                style: const TextStyle(fontWeight: FontWeight.w800)),
            subtitle: Text(card['member'] == true ? 'Saved ${card['saved']} so far' : benefits.join('\n')),
            onTap: () => onOpen('/plus'),
          ),
        );
      case 'rewards':
        final vouchers = (card['vouchers'] as List? ?? const []).cast<Map>();
        return Card(
          margin: const EdgeInsets.only(top: 8),
          child: ListTile(
            leading: const Icon(Icons.card_giftcard_rounded),
            title: Text('${card['points']} Yummy points', style: const TextStyle(fontWeight: FontWeight.w800)),
            subtitle: Text([
              'Referral code ${card['referral_code']}',
              for (final v in vouchers) '${v['worth']} off · ${v['code']}',
            ].join('\n')),
            onTap: () => onOpen('/rewards'),
          ),
        );
      case 'group_orders':
        final groups = (card['groups'] as List? ?? const []).cast<Map>();
        return Card(
          margin: const EdgeInsets.only(top: 8),
          child: Column(children: [
            for (final g in groups)
              ListTile(
                leading: const Icon(Icons.groups_rounded),
                title: Text('${g['store']}', style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text([
                  '${g['status']}',
                  if (g['join_code'] != null) 'code ${g['join_code']}',
                  if (g['your_share'] != null) 'your share ${g['your_share']}',
                ].join(' · ')),
                onTap: () => onOpen('/group/${g['group_order_id']}'),
              ),
            TextButton(onPressed: () => onOpen('/group'), child: const Text('Open group orders')),
          ]),
        );
      case 'order_totals':
        final byService = Map<String, dynamic>.from(card['by_service'] as Map? ?? const {});
        return Container(
          margin: const EdgeInsets.only(top: 8),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(gradient: brandGradient, borderRadius: BorderRadius.circular(GmRadius.md)),
          child: DefaultTextStyle(
            style: const TextStyle(color: Colors.white),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${card['total_spent']}', style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w900)),
              Text('${card['paid_orders']} paid ${card['paid_orders'] == 1 ? 'order' : 'orders'} · ${card['spent_this_month']} this month'),
              for (final e in byService.entries) Text('${e.key}: ${(e.value as Map)['spent']} (${(e.value as Map)['orders']})'),
            ]),
          ),
        );
      case 'meal_plans':
        final plans = (card['plans'] as List).cast<Map>();
        return Column(children: [
          for (final (i, p) in plans.indexed)
            Card(
              margin: const EdgeInsets.only(top: 8),
              child: ListTile(
                title: Text('${p['restaurant']} · ${p['total']}', style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text('${(p['items'] as List).join(' · ')}${p['arrives_around'] != null ? '\nArrives ~${p['arrives_around']}' : ''}'),
                trailing: TextButton(onPressed: () => onSay('plan ${i + 1}'), child: const Text('Order')),
              ),
            ),
        ]);
      case 'order_draft':
      case 'order_status':
        final o = Map<String, dynamic>.from(card['order'] as Map);
        return Card(
          margin: const EdgeInsets.only(top: 8),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('#${o['short_code']} · ${o['restaurant']}', style: const TextStyle(fontWeight: FontWeight.w800)),
              if (o['status_label'] != null) Text('${o['status_label']}', style: TextStyle(color: scheme.primary, fontWeight: FontWeight.w700)),
              for (final item in (o['items'] as List? ?? const [])) Text('$item'),
              Text('Total ${o['total']}', style: const TextStyle(fontWeight: FontWeight.w800)),
              if (o['order_id'] != null)
                TextButton(onPressed: () => onOpen('/orders/${o['order_id']}'), child: const Text('Open order')),
            ]),
          ),
        );
      case 'restaurants':
        final items = (card['items'] as List).cast<Map>();
        return Column(children: [
          for (final r in items.take(5))
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: Icon(r['service'] == null || r['service'] == 'food' ? Icons.storefront_rounded : serviceCopy('${r['service']}').icon, color: brandRed),
              title: Text('${r['name']}'),
              subtitle: Text(r['no_orders_now'] != null
                  ? '${r['no_orders_now']}'
                  : [if (r['eta_minutes'] != null) '${r['eta_minutes']} min', if (r['delivery_fee'] != null) '${r['delivery_fee']} delivery'].join(' · ')),
              onTap: () => onOpen('/restaurants/${r['restaurant_id']}'),
            ),
        ]);
      case 'parcel_quote':
        final q = Map<String, dynamic>.from(card['quote'] as Map);
        return Card(
          margin: const EdgeInsets.only(top: 8),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Package · ${q['size']} · ${q['distance_km']} km', style: const TextStyle(fontWeight: FontWeight.w800)),
              Text('From ${q['from']}'),
              Text('To ${q['to']}'),
              Text('${q['pickup']} · arrives ~${q['estimated_delivery']}'),
              Text('Total ${q['total']}', style: const TextStyle(fontWeight: FontWeight.w800)),
            ]),
          ),
        );
      case 'support_contacts':
        return Padding(
          padding: const EdgeInsets.only(top: 8),
          child: FilledButton.tonalIcon(onPressed: () => onOpen('/support'), icon: const Icon(Icons.headset_mic_rounded, size: 18), label: const Text('Open Support')),
        );
      case 'support_ticket':
        return Padding(
          padding: const EdgeInsets.only(top: 8),
          child: FilledButton.tonalIcon(
            onPressed: () => onOpen('/support/${card['ticket_id']}'),
            icon: const Icon(Icons.support_agent_rounded, size: 18),
            label: Text('Your request ${card['reference'] ?? ''}'.trim()),
          ),
        );
      case 'payment_link':
        return Padding(
          padding: const EdgeInsets.only(top: 8),
          child: FilledButton.icon(
            onPressed: () async {
              final messenger = ScaffoldMessenger.of(context);
              if (!await openPayPage('${card['url']}')) messenger.showSnackBar(const SnackBar(content: Text(payPageDidNotOpen)));
            },
            icon: const Icon(Icons.lock_rounded),
            label: Text('Pay ${card['amount']} securely'),
          ),
        );
      default:
        return const SizedBox.shrink();
    }
  }
}

class _ApprovalView extends StatelessWidget {
  const _ApprovalView({required this.approval, required this.onDecide});
  final ChatApproval approval;

  /// Null while Yummy is busy.
  final ValueChanged<bool>? onDecide;

  @override
  Widget build(BuildContext context) {
    final preview = approval.preview;
    final order = preview['order'] is Map ? Map<String, dynamic>.from(preview['order'] as Map) : null;
    final parcel = preview['parcel'] is Map ? Map<String, dynamic>.from(preview['parcel'] as Map) : null;
    final collect = order?['fulfillment'] == 'pickup' && order?['service'] != 'waybill'; // a waybill's recipient collects it
    final onDecide = this.onDecide;
    return Container(
      margin: const EdgeInsets.only(top: 8),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(border: Border.all(color: brandRed, width: 2), borderRadius: BorderRadius.circular(GmRadius.md)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${preview['title'] ?? 'Approve this action?'}', style: const TextStyle(fontWeight: FontWeight.w800)),
        if (order != null) ...[
          for (final item in (order['items'] as List? ?? const [])) Text('$item'),
          _Amount('Subtotal', order['subtotal']),
          if (!collect) _Amount('Delivery', order['delivery_fee']),
          _Amount('Service fee', order['service_fee'], includes: order['service_fee_includes']),
          _Amount('VAT', order['vat']),
          if (order['discount'] != null) _Amount('Discount', '-${order['discount']}'),
          _Amount('Total', order['total'], total: true),
          if (order['estimated_arrival'] != null) Text('${collect ? 'Ready about' : 'Estimated arrival'} ${order['estimated_arrival']}'),
        ],
        if (parcel != null) ...[
          Text('From ${parcel['from']}'),
          Text('To ${parcel['to']}'),
          _Amount('Delivery', parcel['delivery_fee']),
          _Amount('Booking fee', parcel['service_fee']),
          _Amount('VAT', parcel['vat']),
          _Amount('Total', parcel['total'], total: true),
        ],
        if (preview['message'] != null) Text('${preview['message']}', style: Theme.of(context).textTheme.bodySmall),
        const SizedBox(height: 8),
        // A Wrap, not a Row: with large text the two buttons do not fit side by side.
        Wrap(spacing: 8, runSpacing: 8, children: [
          FilledButton(onPressed: onDecide == null ? null : () => onDecide(true), child: const Text('Approve')),
          OutlinedButton(onPressed: onDecide == null ? null : () => onDecide(false), child: const Text('Not now')),
        ]),
      ]),
    );
  }
}

/// One line of what they are asked to pay, in Yummy's words. Nothing when Yummy does not know the [amount].
class _Amount extends StatelessWidget {
  const _Amount(this.name, this.amount, {this.includes, this.total = false});
  final String name;
  final Object? amount;

  /// "a small order fee of ₦300", which has a line of its own at checkout.
  final Object? includes;
  final bool total;

  @override
  Widget build(BuildContext context) {
    if (amount == null) return const SizedBox.shrink();
    final style = TextStyle(fontWeight: total ? FontWeight.w800 : FontWeight.w400);
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: MergeSemantics(
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, spacing: 8, children: [
          Expanded(child: Text(includes == null ? name : '$name\nIncludes $includes', style: style)),
          Text('$amount', style: style),
        ]),
      ),
    );
  }
}
