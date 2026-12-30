import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart';
import '../notices/notices.dart' show newsWasRead;
import '../orders/order_forms.dart' show FormInSheet, OneAtATime, StarPicker, openSheet;
import '../orders/order_parts.dart' show OrderCard, ProblemText;
import '../orders/order_refunds.dart' show RefundHead;
import 'request_photos.dart';

/// What a request is about, in the server's words. Servers from before ADR-0042 only send which kind it is.
String requestTitle(MyTicket t) => t.categoryLabel.isNotEmpty
    ? t.categoryLabel
    : ticketCategories.where((c) => c.id == t.category).firstOrNull?.label ?? 'Your question';

void copyRequestNumber(BuildContext context, String number) {
  Clipboard.setData(ClipboardData(text: number));
  ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Copied')));
}

/// One request to our team (ADR-0042): its number, how far it is, what was asked, what was written since, and what the
/// server lets the customer do with it now (`can`). It is read again when the app comes back to the front, and every
/// [_lookAgain] while it is not solved.
class RequestScreen extends ConsumerStatefulWidget {
  const RequestScreen({super.key, required this.id});
  final String id;

  @override
  ConsumerState<RequestScreen> createState() => _RequestScreenState();
}

class _RequestScreenState extends ConsumerState<RequestScreen> with WidgetsBindingObserver, OneAtATime {
  static const _lookAgain = Duration(seconds: 30);
  Timer? _timer;
  final _reply = TextEditingController();
  bool _empty = false;

  /// What the server said to the last thing they did, until the request is read again.
  MyTicket? _now;

  /// A photo that is on its way, or that failed: then with why.
  Uint8List? _photo;
  String? _photoProblem;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _timer = Timer.periodic(_lookAgain, (_) {
      final request = ref.read(ticketProvider(widget.id));
      if (request.isLoading) return; // a slow answer is waited for
      if (request.hasError || !(request.value?.isDone ?? false)) ref.invalidate(ticketProvider(widget.id));
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) ref.invalidate(ticketProvider(widget.id));
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    _reply.dispose();
    super.dispose();
  }

  /// Reads it again and waits for the answer. The page itself shows what went wrong.
  Future<void> _reload() => ref.refresh(ticketProvider(widget.id).future).then((_) {}, onError: (_) {});

  /// Shows what the server says, and reads the request again: also after a refusal, because then it has moved on, and
  /// other buttons may be there now.
  Future<void> _do(ProviderContainer container, Future<MyTicket> Function(GudMealApi api) action) async {
    try {
      _now = await action(container.read(apiProvider));
    } finally {
      container
        ..invalidate(ticketProvider(widget.id))
        ..invalidate(myTicketsProvider);
    }
  }

  Future<void> _sendReply() async {
    final words = _reply.text.trim();
    if (words.isEmpty) {
      setState(() => _empty = true);
      return;
    }
    final container = ProviderScope.containerOf(context, listen: false);
    await once(() async {
      await _do(container, (api) => api.replyToTicket(widget.id, words));
      if (mounted) _reply.clear();
    });
  }

  Future<void> _sendPhoto(Uint8List photo) async {
    if (_photo != null && _photoProblem == null) return; // one after another
    final container = ProviderScope.containerOf(context, listen: false);
    setState(() {
      _photo = photo;
      _photoProblem = null;
    });
    try {
      await _do(container, (api) => api.addTicketPhoto(widget.id, photo));
      _photo = null;
    } on ApiException catch (e) {
      _photoProblem = e.message;
    }
    if (mounted) setState(() {});
  }

  Future<void> _addPhoto() => openSheet(
    context,
    Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Add a photo', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 14),
        Builder(
          builder: (sheet) => AddPhotoButtons(
            onPhoto: (photo) {
              closeSheet(sheet);
              if (mounted) unawaited(_sendPhoto(photo));
            },
          ),
        ),
      ],
    ),
  );

  /// Something that needs a few words more. The question stays open, with what was written, until the server has it.
  Future<void> _ask(_Question question) => openSheet(
    context,
    _WordsSheet(
      question,
      start: question.optional ? '' : _reply.text.trim(),
      send: (container, words) async {
        await _do(container, (api) => question.send(api, widget.id, words));
        if (mounted && !question.optional) _reply.clear(); // what could not be sent as a reply went along
      },
    ),
  );

  @override
  Widget build(BuildContext context) {
    ref.listen(ticketProvider(widget.id), (before, now) {
      final t = now.value;
      if (now.isLoading || now.hasError || t == null) return;
      _now = null;
      // A reply whose answer got lost: it is there all the same.
      if (unanswered && t.messages.any((m) => m.from == 'customer' && m.text == _reply.text.trim())) {
        _reply.clear();
        setState(() {
          problem = null;
          unanswered = false;
        });
      }
      if (before?.value?.updatedAt != t.updatedAt || before?.value == null) {
        newsWasRead(
          ProviderScope.containerOf(context, listen: false),
          (n) => n.kind == 'support' && n.data['ticket_id'] == widget.id,
        );
      }
    });
    final request = ref.watch(ticketProvider(widget.id));
    return Scaffold(
      appBar: AppBar(title: const Text('Your request')),
      body: request.when(
        skipError: true, // what was read stays, with the problem above it
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(error: e, onRetry: _reload),
        data: (read) {
          final t = _now ?? read;
          return RefreshIndicator(
            onRefresh: _reload,
            // Not a list: what is scrolled away keeps what it knows (a half-written comment).
            child: SingleChildScrollView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: EdgeInsets.fromLTRB(16, 8, 16, 24 + MediaQuery.paddingOf(context).bottom),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (request.hasError) ...[
                    Text('${request.error}', style: TextStyle(color: Theme.of(context).colorScheme.error)),
                    Align(alignment: Alignment.centerLeft, child: TryAgainButton(_reload)),
                    const SizedBox(height: 12),
                  ],
                  ..._head(context, t),
                  const SizedBox(height: 16),
                  _Bubble(from: 'customer', text: _asked(t), at: t.createdAt),
                  if (t.photos > 0)
                    Padding(
                      padding: const EdgeInsets.only(top: 8, left: 32),
                      child: Align(
                        alignment: Alignment.centerRight,
                        child: SentPhotos(ticketId: t.id, count: t.photos),
                      ),
                    ),
                  for (final message in t.messages) _Bubble(from: message.from, text: message.text, at: message.at),
                  if (t.refund case final refund?) _Refund(refund, orderId: t.orderId),
                  ..._whatNext(context, t),
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  List<Widget> _head(BuildContext context, MyTicket t) {
    final text = Theme.of(context).textTheme;
    return [
      Semantics(header: true, child: Text(requestTitle(t), style: text.titleLarge)),
      if (t.reference.isNotEmpty)
        Row(
          children: [
            Flexible(
              child: Text(t.reference, style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 1)),
            ),
            IconButton(
              tooltip: 'Copy the number of your request',
              onPressed: () => copyRequestNumber(context, t.reference),
              icon: const Icon(Icons.copy_rounded, size: 20),
            ),
          ],
        ),
      if (t.orderCode != null)
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton(
            style: TextButton.styleFrom(padding: EdgeInsets.zero, alignment: Alignment.centerLeft),
            onPressed: () => context.push('/orders/${t.orderId}'),
            child: Text(['Order #${t.orderCode}', ?t.restaurantName].join(' · ')),
          ),
        ),
      if (t.paymentReference != null) Text('Payment ${t.paymentReference}'),
      const SizedBox(height: 8),
      Semantics(
        liveRegion: true,
        child: Text(t.statusLabel, style: const TextStyle(fontWeight: FontWeight.w800)),
      ),
      if ((t.answerText ?? '').isNotEmpty) Text(t.answerText!),
    ];
  }

  /// What the server lets them do now.
  List<Widget> _whatNext(BuildContext context, MyTicket t) => [
    if (t.can.reply)
      OrderCard(
        children: [
          TextField(
            controller: _reply,
            minLines: 2,
            maxLines: 8,
            maxLength: 2000,
            textCapitalization: TextCapitalization.sentences,
            onChanged: (_) {
              if (_empty) setState(() => _empty = false);
            },
            decoration: InputDecoration(
              label: const WholeText('Write to our team'),
              alignLabelWithHint: true,
              errorText: _empty ? 'Write a few words first' : null,
            ),
          ),
          const SizedBox(height: 8),
          FilledButton(onPressed: busy ? null : _sendReply, child: Text(busy ? 'Sending…' : 'Send')),
        ],
      ),
    // Outside of the card: a refusal can take the card away, and what was written is not lost.
    ProblemText(problem),
    if (!t.can.reply && !t.can.reopen && _reply.text.isNotEmpty)
      Padding(padding: const EdgeInsets.only(top: 8), child: SelectableText(_reply.text)),
    if (_photo case final photo?) _photoOnItsWay(photo),
    if (t.can.photo && _photo == null)
      Padding(
        padding: const EdgeInsets.only(top: 12),
        child: OutlinedButton.icon(
          onPressed: _addPhoto,
          icon: const Icon(Icons.add_a_photo_outlined),
          label: const Text('Add a photo'),
        ),
      ),
    for (final (may, question) in [(t.can.escalate, _askAManager), (t.can.reopen, _notSolved)])
      if (may)
        Padding(
          padding: const EdgeInsets.only(top: 12),
          child: OutlinedButton(
            onPressed: () => _ask(question),
            child: Text(question.button, textAlign: TextAlign.center),
          ),
        ),
    if (t.can.rate)
      _RateHelp(
        send: (container, stars, comment) => _do(container, (api) => api.rateTicket(t.id, stars, comment: comment)),
      )
    else if (t.rating case final stars?)
      Padding(
        padding: const EdgeInsets.only(top: 16),
        child: Text(
          'You gave our help $stars of 5 stars. Thank you.',
          textAlign: TextAlign.center,
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
      ),
  ];

  Widget _photoOnItsWay(Uint8List photo) => OrderCard(
    children: [
      Row(
        children: [
          PhotoThumb(photo, label: 'Your photo'),
          const SizedBox(width: 12),
          Expanded(
            child: Semantics(
              liveRegion: true,
              child: Text(_photoProblem ?? 'Sending your photo…', style: const TextStyle(fontWeight: FontWeight.w700)),
            ),
          ),
        ],
      ),
      if (_photoProblem != null) ...[
        const SizedBox(height: 10),
        TryAgainButton(() => _sendPhoto(photo)),
        TextButton(onPressed: () => setState(() => _photo = _photoProblem = null), child: const Text('Leave it out')),
      ],
    ],
  );

  /// What they wrote, and which things of the order it is about.
  static String _asked(MyTicket t) => [
    for (final line in t.lines) '${line.quantity} × ${line.name}',
    if (t.description.isNotEmpty) t.description,
  ].join('\n');
}

/// Something to tell our team about how the request goes.
class _Question {
  const _Question({
    required this.button,
    required this.title,
    required this.body,
    required this.label,
    required this.yes,
    required this.send,
    this.optional = false,
    this.most = 2000,
  });

  /// On the page of the request.
  final String button;
  final String title;
  final String body;
  final String label;

  /// On the sheet.
  final String yes;
  final Future<MyTicket> Function(GudMealApi api, String id, String words) send;
  final bool optional;
  final int most;
}

final _askAManager = _Question(
  button: 'This is not solved: ask a manager',
  title: 'Ask a manager',
  body: 'A senior member of our team takes over your request and answers here.',
  label: 'What is still wrong? (optional)',
  yes: 'Ask a manager',
  send: (api, id, words) => api.escalateTicket(id, words),
  optional: true,
  most: 1000,
);

final _notSolved = _Question(
  button: 'It is not solved',
  title: 'It is not solved?',
  body: 'We open your request again, and our team looks into it.',
  label: 'What is still wrong?',
  yes: 'Open it again',
  send: (api, id, words) => api.reopenTicket(id, words),
);

class _WordsSheet extends ConsumerStatefulWidget {
  const _WordsSheet(this.question, {required this.send, this.start = ''});
  final _Question question;
  final Future<void> Function(ProviderContainer container, String words) send;

  /// Words that were typed already.
  final String start;

  @override
  ConsumerState<_WordsSheet> createState() => _WordsSheetState();
}

class _WordsSheetState extends ConsumerState<_WordsSheet> with OneAtATime, FormInSheet {
  late final _words = TextEditingController(text: widget.start);
  bool _empty = false;

  @override
  bool get filledIn => _words.text.trim() != widget.start;

  @override
  void dispose() {
    _words.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final words = _words.text.trim();
    if (words.isEmpty && !widget.question.optional) {
      setState(() => _empty = true);
      return;
    }
    final container = ProviderScope.containerOf(context, listen: false);
    await once(() async {
      await widget.send(container, words);
      if (mounted) closeSheet(context);
    });
  }

  @override
  Widget build(BuildContext context) {
    final q = widget.question;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(q.title, style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        Text(q.body),
        const SizedBox(height: 14),
        TextField(
          controller: _words,
          minLines: 2,
          maxLines: 6,
          maxLength: q.most,
          textCapitalization: TextCapitalization.sentences,
          onChanged: (_) {
            if (_empty) setState(() => _empty = false);
          },
          decoration: InputDecoration(
            label: WholeText(q.label),
            alignLabelWithHint: true,
            errorText: _empty ? 'Tell us in a few words what is still wrong' : null,
            errorMaxLines: 3,
          ),
        ),
        ProblemText(problem),
        const SizedBox(height: 12),
        FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : q.yes)),
      ],
    );
  }
}

/// How good our help was, once the request is over.
class _RateHelp extends ConsumerStatefulWidget {
  const _RateHelp({required this.send});
  final Future<void> Function(ProviderContainer container, int stars, String? comment) send;

  @override
  ConsumerState<_RateHelp> createState() => _RateHelpState();
}

class _RateHelpState extends ConsumerState<_RateHelp> with OneAtATime {
  final _comment = TextEditingController();
  int _stars = 0;

  @override
  void dispose() {
    _comment.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final comment = _comment.text.trim();
    final container = ProviderScope.containerOf(context, listen: false);
    await once(() => widget.send(container, _stars, comment.isEmpty ? null : comment));
  }

  @override
  Widget build(BuildContext context) => OrderCard(
    children: [
      const Text('How was our help?', style: TextStyle(fontWeight: FontWeight.w800)),
      StarPicker(stars: _stars, onChanged: busy ? null : (stars) => setState(() => _stars = stars)),
      if (_stars > 0) ...[
        TextField(
          controller: _comment,
          minLines: 1,
          maxLines: 4,
          maxLength: 1000,
          textCapitalization: TextCapitalization.sentences,
          decoration: const InputDecoration(label: WholeText('What can we do better? (optional)')),
        ),
        FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : 'Send rating')),
      ],
      ProblemText(problem),
    ],
  );
}

/// What came of the refund, in the server's words. A bank account is added on the order's page.
class _Refund extends StatelessWidget {
  const _Refund(this.refund, {required this.orderId});
  final TicketRefund refund;
  final String? orderId;

  @override
  Widget build(BuildContext context) => OrderCard(
    children: [
      RefundHead(amountKobo: refund.amountKobo, status: refund.status),
      if (refund.text.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 6), child: Text(refund.text)),
      if (refund.status == 'needs_details' && orderId != null)
        Padding(
          padding: const EdgeInsets.only(top: 10),
          child: FilledButton(onPressed: () => context.push('/orders/$orderId'), child: const Text('Add bank details')),
        ),
    ],
  );
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.from, required this.text, required this.at});
  final String from;
  final String text;
  final DateTime? at;

  @override
  Widget build(BuildContext context) {
    if (text.isEmpty) return const SizedBox.shrink();
    final theme = Theme.of(context);
    final mine = from == 'customer';
    final who = switch (from) {
      'customer' => 'You',
      'rider' => 'The rider',
      'shop' => 'The shop',
      _ => 'Our team',
    };
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: MergeSemantics(
        child: Container(
          margin: EdgeInsets.fromLTRB(mine ? 32 : 0, 8, mine ? 0 : 32, 0),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: mine ? theme.colorScheme.primaryContainer : theme.colorScheme.surfaceContainerHighest,
            borderRadius: BorderRadius.circular(GmRadius.md),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(who, style: theme.textTheme.labelMedium?.copyWith(fontWeight: FontWeight.w800)),
              const SizedBox(height: 2),
              Text(text),
              if (at != null)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(formatLocalWhen(at), style: theme.textTheme.bodySmall),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
