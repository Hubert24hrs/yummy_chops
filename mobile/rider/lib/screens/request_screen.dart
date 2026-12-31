import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../job_widgets.dart';
import '../notices.dart' show answersWereRead;
import '../pages.dart';
import '../photos.dart';
import '../providers.dart';
import 'new_request_screen.dart' show requestTitle;

/// One request to our team: its number, how far it is, what was written, and what the server lets the rider do with it now
/// (`can`). It is read again every [_lookAgain] until it is solved.
class RequestScreen extends ConsumerStatefulWidget {
  const RequestScreen({super.key, required this.id});
  final String id;

  @override
  ConsumerState<RequestScreen> createState() => _RequestScreenState();
}

class _RequestScreenState extends ConsumerState<RequestScreen> with ReadsAgain, OneAtATime {
  static const _lookAgain = Duration(seconds: 30);
  Timer? _timer;
  final _reply = TextEditingController();
  bool _empty = false;

  /// What the server said to the last thing they did, until the request is read again.
  MyTicket? _now;

  /// A photo on its way, or that did not get there: then with why.
  Uint8List? _photo;
  String? _photoProblem;

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(_lookAgain, (_) {
      if (!(ref.read(requestProvider(widget.id)).value?.isDone ?? false)) readAgain();
    });
    ref.listenManual(requestProvider(widget.id), (before, now) {
      if (now case AsyncData(:final value, isLoading: false)) _heard(before?.value, value);
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _reply.dispose();
    super.dispose();
  }

  @override
  void readAgain() => askAgain(ref, requestProvider(widget.id));

  Future<void> _reload() => ref.refresh(requestProvider(widget.id).future).then((_) {}, onError: (_) {});

  void _heard(MyTicket? before, MyTicket now) {
    // The answer to a reply got lost, and it is there all the same.
    final sent = _reply.text.trim();
    if (problem != null && now.messages.any((m) => m.from == 'rider' && m.text == sent)) {
      _reply.clear();
      problem = null;
    }
    setState(() => _now = null);
    if (before == null || before.updatedAt != now.updatedAt) {
      unawaited(answersWereRead(ProviderScope.containerOf(context, listen: false), widget.id));
    }
  }

  /// Shows what the server answers, and reads the request again: also after a refusal, for then it has moved on, and there
  /// may be other buttons now. The rider can leave the page meanwhile.
  Future<void> _tell(Future<MyTicket> Function(GudMealApi api) action) async {
    final app = ProviderScope.containerOf(context, listen: false);
    try {
      _now = await action(app.read(apiProvider));
    } finally {
      app
        ..invalidate(requestProvider(widget.id))
        ..invalidate(myRequestsProvider);
    }
  }

  void _send() {
    if (!takesPress) return; // the second of two: their words are on their way, or there already
    final words = _reply.text.trim();
    setState(() => _empty = words.isEmpty);
    if (words.isEmpty) return;
    once(null, tell: teller(context), (_) async {
      await _tell((api) => api.replyToTicket(widget.id, words));
      if (mounted && _reply.text.trim() == words) _reply.clear(); // else they went on writing
    });
  }

  Future<void> _sendPhoto(Uint8List photo) async {
    if (_photo != null && _photoProblem == null) return; // one after another
    final tell = teller(context);
    setState(() {
      _photo = photo;
      _photoProblem = null;
    });
    try {
      await _tell((api) => api.addTicketPhoto(widget.id, photo));
      _photo = null;
    } on ApiException catch (e) {
      _photoProblem = e.message;
      if (!mounted) tell('Your photo was not sent. Open your request to add it again.');
    }
    if (mounted) setState(() {});
  }

  void _choosePhoto() => openSheet<void>(
    context,
    Builder(
      builder: (sheet) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Heading('Add a photo'),
          AddPhotoButtons(
            onPhoto: (photo) {
              Navigator.pop(sheet);
              if (mounted) unawaited(_sendPhoto(photo));
            },
          ),
        ],
      ),
    ),
  );

  void _askAManager() => openSheet<void>(
    context,
    _WordsSheet(
      title: 'Ask a manager',
      body: 'A senior member of our team takes over your request and answers here.',
      label: 'What is still wrong? (optional)',
      button: 'Ask a manager',
      most: 1000,
      send: (words) => _tell((api) => api.escalateTicket(widget.id, words)),
    ),
  );

  void _notSolved() => openSheet<void>(
    context,
    _WordsSheet(
      title: 'It is not solved?',
      body: 'We open your request again, and our team looks into it.',
      label: 'What is still wrong?',
      button: 'Open it again',
      needed: 'Tell us in a few words what is still wrong',
      send: (words) => _tell((api) => api.reopenTicket(widget.id, words)),
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Your request')),
    body: RefreshIndicator(
      onRefresh: _reload,
      // Not a list: what is scrolled away keeps what was typed in it.
      child: SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        child: Loaded(
          ref.watch(requestProvider(widget.id)),
          onRetry: _reload,
          builder: (read) => _request(_now ?? read),
        ),
      ),
    ),
  );

  Widget _request(MyTicket t) {
    final text = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Heading(requestTitle(t)),
        if (t.reference.isNotEmpty) _Number(t.reference),
        if (t.orderCode case final code?) Text([?t.restaurantName, '#$code'].join(' · '), style: text.bodyMedium),
        const SizedBox(height: 8),
        Semantics(
          liveRegion: true,
          child: Text(t.statusLabel, style: const TextStyle(fontWeight: FontWeight.w800)),
        ),
        if (t.answerText case final hearBy? when hearBy.isNotEmpty) Text(hearBy),
        const SizedBox(height: 16),
        _Bubble(from: 'rider', text: t.description, at: t.createdAt),
        if (t.photos > 0)
          Padding(
            padding: const EdgeInsets.only(top: 8, left: 32),
            child: Wrap(
              alignment: WrapAlignment.end,
              spacing: 8,
              runSpacing: 8,
              children: [
                for (var n = 0; n < t.photos; n++)
                  _SentPhoto((requestId: t.id, number: n), 'Photo ${n + 1} of ${t.photos}'),
              ],
            ),
          ),
        for (final message in t.messages) _Bubble(from: message.from, text: message.text, at: message.at),
        const SizedBox(height: 16),
        if (t.can.reply) ...[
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
              labelText: 'Write to our team',
              alignLabelWithHint: true,
              errorText: _empty ? 'Write a few words first' : null,
            ),
          ),
          FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : 'Send')),
        ] else if (_reply.text.isNotEmpty)
          SelectableText(_reply.text), // it can't be sent any more, and is not lost
        if (problem case final text?) ProblemNote(text),
        if (_photo case final photo?)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: PhotoOnItsWay(
              photo,
              problem: _photoProblem,
              onAgain: () {
                if (_photo != null) _sendPhoto(photo); // pressed twice: the first one can have got through by now
              },
              onLeaveOut: () => setState(() => _photo = _photoProblem = null),
            ),
          )
        else if (t.can.photo)
          _button('Add a photo', _choosePhoto, icon: Icons.add_a_photo_rounded),
        if (t.can.escalate) _button('This is not solved: ask a manager', _askAManager),
        if (t.can.reopen) _button('It is not solved', _notSolved),
        if (t.can.rate)
          _RateHelp(send: (stars, comment) => _tell((api) => api.rateTicket(widget.id, stars, comment: comment)))
        else if (t.rating case final stars?)
          Padding(
            padding: const EdgeInsets.only(top: 16),
            child: Text(
              'You gave our help $stars of 5 stars. Thank you.',
              textAlign: TextAlign.center,
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
          ),
      ],
    );
  }

  Widget _button(String label, VoidCallback onPressed, {IconData? icon}) => Padding(
    padding: const EdgeInsets.only(top: 12),
    child: OutlinedButton.icon(
      onPressed: onPressed,
      icon: icon == null ? null : Icon(icon),
      label: Text(label, textAlign: TextAlign.center),
    ),
  );
}

/// "HELP-7K2M9Q": what a rider says on the phone, with a button that copies it.
class _Number extends StatelessWidget {
  const _Number(this.number);
  final String number;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Flexible(
        child: Text(number, style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 1)),
      ),
      IconButton(
        tooltip: 'Copy the number of your request',
        onPressed: () {
          Clipboard.setData(ClipboardData(text: number));
          teller(context)('Copied');
        },
        icon: const Icon(Icons.copy_rounded, size: 20),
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
    final mine = from == 'rider';
    final who = switch (from) {
      'rider' => 'You',
      'shop' => 'The shop',
      'customer' => 'The customer',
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

/// A photo our team has. Each one is loaded on its own, with the rider's sign-in.
class _SentPhoto extends ConsumerWidget {
  const _SentPhoto(this.photo, this.label);
  final RequestPhoto photo;
  final String label;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final read = ref.watch(requestPhotoProvider(photo));
    if (read.value case final bytes?) return PhotoThumb(bytes, label: label);
    return SizedBox.square(
      dimension: PhotoThumb.size,
      child: Center(
        child: read.isLoading
            ? Semantics(label: '$label is loading', child: const CircularProgressIndicator())
            : IconButton(
                tooltip: '$label did not load. Try again',
                onPressed: () => ref.invalidate(requestPhotoProvider(photo)),
                icon: const Icon(Icons.refresh_rounded),
              ),
      ),
    );
  }
}

/// A few words more. They stay, with the sheet, until the server has them.
class _WordsSheet extends ConsumerStatefulWidget {
  const _WordsSheet({
    required this.title,
    required this.body,
    required this.label,
    required this.button,
    required this.send,
    this.needed,
    this.most = 2000,
  });
  final String title;
  final String body;
  final String label;
  final String button;
  final Future<void> Function(String words) send;

  /// What it says when nothing was written; null when that is fine.
  final String? needed;
  final int most;

  @override
  ConsumerState<_WordsSheet> createState() => _WordsSheetState();
}

class _WordsSheetState extends ConsumerState<_WordsSheet> with OneAtATime {
  final _words = TextEditingController();
  bool _empty = false;

  @override
  void dispose() {
    _words.dispose();
    super.dispose();
  }

  void _send() {
    final words = _words.text.trim();
    setState(() => _empty = words.isEmpty && widget.needed != null);
    if (_empty) return;
    once(null, tell: teller(context), (_) async {
      await widget.send(words);
      if (mounted && onTop) Navigator.pop(context); // else it would close the page below
    });
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Heading(widget.title),
      Text(widget.body),
      const SizedBox(height: 12),
      TextField(
        controller: _words,
        minLines: 2,
        maxLines: 6,
        maxLength: widget.most,
        textCapitalization: TextCapitalization.sentences,
        onChanged: (_) {
          if (_empty) setState(() => _empty = false);
        },
        decoration: InputDecoration(
          labelText: widget.label,
          alignLabelWithHint: true,
          errorText: _empty ? widget.needed : null,
          errorMaxLines: 3,
        ),
      ),
      if (problem case final text?) ProblemNote(text),
      const SizedBox(height: 8),
      FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : widget.button)),
    ],
  );
}

/// How good our help was, once the request is over.
class _RateHelp extends ConsumerStatefulWidget {
  const _RateHelp({required this.send});
  final Future<void> Function(int stars, String? comment) send;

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

  void _send() {
    final comment = _comment.text.trim();
    once(null, (_) => widget.send(_stars, comment.isEmpty ? null : comment));
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 24),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text(
          'How was our help?',
          textAlign: TextAlign.center,
          style: TextStyle(fontWeight: FontWeight.w800),
        ),
        Wrap(
          alignment: WrapAlignment.center,
          children: [
            for (var star = 1; star <= 5; star++)
              IconButton(
                tooltip: star == 1 ? '1 star' : '$star stars',
                isSelected: star <= _stars,
                onPressed: busy ? null : () => setState(() => _stars = star),
                icon: const Icon(Icons.star_border_rounded),
                selectedIcon: const Icon(Icons.star_rounded),
              ),
          ],
        ),
        if (_stars > 0) ...[
          TextField(
            controller: _comment,
            minLines: 1,
            maxLines: 4,
            maxLength: 1000,
            textCapitalization: TextCapitalization.sentences,
            decoration: const InputDecoration(labelText: 'What can we do better? (optional)'),
          ),
          FilledButton(onPressed: busy ? null : _send, child: Text(busy ? 'Sending…' : 'Send rating')),
        ],
        if (problem case final text?) ProblemNote(text),
      ],
    ),
  );
}
