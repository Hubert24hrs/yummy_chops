import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart';
import '../cart/widgets/cart_widgets.dart' show QuantityStepper, successColor, warningColor;
import '../orders/order_forms.dart' show NotReceived, OneAtATime;
import '../orders/order_parts.dart';
import 'request_photos.dart';
import 'request_screen.dart' show copyRequestNumber;

/// What a request about [order] can be about: what fits this order as it is now. Without an order: what needs none. The
/// website has the same rules (`lib/requests.ts`).
List<TicketCategory> whatCanBeWrong(Order? order) {
  if (order == null) {
    return [
      for (final c in ticketCategories)
        if (!c.needsOrder) c,
    ];
  }
  final package = isPackage(order);
  final came = _came(order);
  final paid = !const {'draft', 'pending_payment'}.contains(order.status);
  // Collected by the customer: the shop has it ready, nobody brings it. (A waybill travels in any case.)
  final brought = order.fulfillment == 'delivery' || order.waybill != null;
  // What was ordered for later can't be late before its time.
  final early = order.scheduledFor?.isAfter(DateTime.now()) ?? false;
  bool fits(String category) => switch (category) {
    'missing_item' || 'wrong_order' || 'quality' || 'substitution' => came && !package,
    'damaged' => came,
    'late_delivery' => brought && !early && (order.progress?.step ?? 0) > 0,
    'not_received' => order.actions?.notReceived ?? false,
    'rider' => paid && (order.rider != null || order.riderName != null || order.waybill != null),
    'shop' => paid && !package,
    'account' => false,
    _ => true,
  };
  return [
    for (final c in ticketCategories)
      if (fits(c.id)) c,
  ];
}

/// They have it: it was brought, or they collected it, also when some of the money went back since. (A waybill that has
/// arrived is at step 4 of its own.)
bool _came(Order order) =>
    order.deliveredAt != null ||
    const {'delivered', 'completed'}.contains(order.status) ||
    (order.fulfillment == 'pickup' && order.waybill == null && order.pickedUpAt != null);

/// The words for [category]: an order on its way did not come late yet, a package went to somebody else, and only food is
/// spoiled.
String _wrongWords(TicketCategory category, Order? order) => switch (category.id) {
  'late_delivery' when order != null && !_came(order) => 'It is late',
  'not_received' when order != null && isPackage(order) => 'It did not arrive',
  'quality' when order != null && order.vertical != 'food' => 'Not good, or not fresh',
  _ => category.label,
};

/// The steps of a request. Which ones there are depends on what is wrong.
enum _Step { order, problem, things, photos, words }

class _Photo {
  _Photo(this.bytes);
  final Uint8List bytes;
  bool sending = false, sent = false;
  String? problem;
}

/// A request to our team, one question at a time (ADR-0042): the order it is about (only asked in Support), what is wrong,
/// which things, photos, and a few words. What was chosen and written stays when they go back, and when sending fails.
class ReportScreen extends ConsumerStatefulWidget {
  const ReportScreen({super.key, this.orderId});

  /// The order it is about, when it was opened from that order.
  final String? orderId;

  @override
  ConsumerState<ReportScreen> createState() => _ReportScreenState();
}

class _ReportScreenState extends ConsumerState<ReportScreen> with OneAtATime {
  late var _step = widget.orderId == null ? _Step.order : _Step.problem;

  /// The order they chose in Support.
  Order? _chosen;
  TicketCategory? _about;

  /// The things it is about: their place in `Order.lines`, and how many.
  final _things = <int, int>{};
  final _photos = <_Photo>[];
  final _words = TextEditingController();
  final _payment = TextEditingController();
  bool _tooShort = false;
  String? _wrongPayment;

  /// Our team has it. [_request] is null when its number could not be read.
  bool _sent = false;
  MyTicket? _request;

  @override
  void dispose() {
    _words.dispose();
    _payment.dispose();
    super.dispose();
  }

  bool _asksWhich(Order? order) => (_about?.aboutThings ?? false) && (order?.lines.isNotEmpty ?? false);

  List<_Step> _steps(Order? order) => [
    if (widget.orderId == null) _Step.order,
    _Step.problem,
    if (_asksWhich(order)) _Step.things,
    _Step.photos,
    _Step.words,
  ];

  void _go(Order? order, int by) {
    FocusManager.instance.primaryFocus?.unfocus();
    final steps = _steps(order);
    setState(() => _step = steps[(steps.indexOf(_step) + by).clamp(0, steps.length - 1)]);
  }

  /// On from [step]. An answer that is pressed twice before the next question is drawn does not skip that one.
  void _next(_Step step, Order? order) {
    if (_step == step) _go(order, 1);
  }

  void _pick(Order? order) {
    if (_step != _Step.order) return;
    if (order?.id != _chosen?.id) {
      _about = null; // another order: other things, and something else can be wrong
      _things.clear();
    }
    _chosen = order;
    _next(_Step.order, order);
  }

  Future<void> _choose(TicketCategory category, Order? order) async {
    if (_step != _Step.problem) return;
    if (category.id == 'not_received' && order != null) return _notReceived(order);
    _about = category;
    _next(_Step.problem, order);
  }

  /// The server makes a request of it by itself: here only its number is looked up.
  Future<void> _notReceived(Order order) async {
    final container = ProviderScope.containerOf(context, listen: false);
    if (!await NotReceived.ask(context, order)) return;
    if (mounted) setState(() => _sent = true);
    try {
      final requests = await container.read(myTicketsProvider.future);
      _request = requests.where((t) => t.orderId == order.id).firstOrNull;
    } catch (_) {
      // The page says where to find it.
    }
    if (mounted) setState(() {});
    if (_request != null) await _sendPhotos(container);
  }

  Future<void> _send(Order? order) async {
    final about = _about;
    if (about == null) return;
    final words = _words.text.trim();
    final things = _asksWhich(order) ? {..._things} : const <int, int>{};
    final payment = order == null && about.id == 'payment' ? _payment.text.trim() : '';
    setState(() {
      _tooShort = things.isEmpty && words.length < 5;
      _wrongPayment = null;
    });
    if (_tooShort) return;
    // Read now: the page can be gone before the photos are sent.
    final container = ProviderScope.containerOf(context, listen: false);
    await once(() async {
      try {
        _request = await container
            .read(apiProvider)
            .openSupportTicket(
              category: about.id,
              description: words,
              orderId: order?.id,
              lines: things,
              paymentReference: payment.isEmpty ? null : payment,
              role: 'customer',
            );
      } on ApiException catch (e) {
        if (payment.isEmpty || e.status != 404) rethrow;
        _wrongPayment = e.message;
        return;
      }
      container.invalidate(myTicketsProvider);
      _sent = true;
    });
    if (_sent) await _sendPhotos(container);
  }

  Future<void> _sendPhotos(ProviderContainer container) async {
    for (final photo in _photos) {
      await _sendPhoto(container, photo);
    }
  }

  /// The request is sent already: a photo that fails can be tried again, or left out.
  Future<void> _sendPhoto(ProviderContainer container, _Photo photo) async {
    if (photo.sending || photo.sent) return;
    void show(VoidCallback change) => mounted ? setState(change) : change();
    show(() {
      photo.sending = true;
      photo.problem = null;
    });
    try {
      final id = _request!.id;
      await container.read(apiProvider).addTicketPhoto(id, photo.bytes);
      container.invalidate(ticketProvider(id));
      photo.sent = true;
    } on ApiException catch (e) {
      photo.problem = e.message;
    } finally {
      show(() => photo.sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final id = widget.orderId ?? _chosen?.id;
    final read = id == null ? null : ref.watch(orderProvider(id));
    final order = read?.value ?? _chosen;
    final steps = _steps(order);
    final at = steps.indexOf(_step);
    return PopScope(
      canPop: _sent || at <= 0,
      onPopInvokedWithResult: (gone, _) {
        if (!gone && !busy) _go(order, -1);
      },
      child: Scaffold(
        appBar: AppBar(
          title: Text(id == null ? 'Talk to a person' : 'Report a problem'),
          bottom: _sent
              ? null
              : PreferredSize(
                  preferredSize: const Size.fromHeight(4),
                  child: LinearProgressIndicator(
                    value: (at + 1) / steps.length,
                    semanticsLabel: 'Step ${at + 1} of ${steps.length}',
                  ),
                ),
        ),
        body: _sent
            ? _sentPage()
            : id != null && order == null
            ? (read!.hasError
                  ? ErrorRetry(
                      error: read.error!,
                      onRetry: () => ref.refresh(orderProvider(id).future).then((_) {}, onError: (_) {}),
                    )
                  : const Center(child: CircularProgressIndicator()))
            : switch (_step) {
                _Step.order => _whichOrder(),
                _Step.problem => _whatIsWrong(order),
                _Step.things => _whichThings(order!),
                _Step.photos => _addPhotos(order),
                _Step.words => _whatHappened(order),
              },
      ),
    );
  }

  /// One step: its question, and what there is to choose or to fill in.
  Widget _page(String title, List<Widget> children, {String? body}) {
    final theme = Theme.of(context);
    return SingleChildScrollView(
      key: ValueKey(title), // every step starts at its top
      padding: EdgeInsets.fromLTRB(16, 16, 16, 24 + MediaQuery.paddingOf(context).bottom),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Semantics(
            header: true,
            liveRegion: true, // the page stays, only the question changes
            child: Text(title, style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800)),
          ),
          if (body != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(body)),
          const SizedBox(height: 16),
          ...children,
        ],
      ),
    );
  }

  Widget _whichOrder() {
    final orders = ref.watch(myOrdersProvider);
    // A server from before `actions` says nothing about it: then it can be any of them.
    final list = orders.value?.where((o) => o.actions?.reportProblem ?? true).take(10).toList();
    return _page('Which order is it about?', [
      _Choice(
        icon: Icons.help_outline_rounded,
        title: 'It is not about an order',
        subtitle: 'A payment, your account, or something else',
        onTap: () => _pick(null),
      ),
      if (list == null && orders.hasError) ...[
        const SizedBox(height: 8),
        Text('${orders.error}'),
        const SizedBox(height: 8),
        TryAgainButton(() => ref.refresh(myOrdersProvider.future).then((_) {}, onError: (_) {})),
      ] else if (list == null)
        const Padding(
          padding: EdgeInsets.all(24),
          child: Center(child: CircularProgressIndicator()),
        )
      else
        for (final o in list)
          _Choice(
            icon: isPackage(o) ? Icons.local_shipping_rounded : serviceCopy(o.vertical).icon,
            title: orderTitle(o),
            subtitle: ['#${o.shortCode}', if (o.createdAt != null) formatLocalWhen(o.createdAt)].join(' · '),
            onTap: () => _pick(o),
          ),
    ]);
  }

  Widget _whatIsWrong(Order? order) => _page(order == null ? 'What is it about?' : 'What is wrong?', [
    for (final c in whatCanBeWrong(order))
      _Choice(title: _wrongWords(c, order), selected: c.id == _about?.id, onTap: () => _choose(c, order)),
  ], body: order == null ? null : '#${order.shortCode} · ${orderTitle(order)}');

  Widget _whichThings(Order order) => _page(
    switch (_about?.id) {
      'missing_item' => 'What is missing?',
      'substitution' => 'What was replaced?',
      _ => 'Which things is it about?',
    },
    [
      for (final (at, line) in order.lines.indexed)
        Card(
          margin: const EdgeInsets.only(bottom: 8),
          clipBehavior: Clip.antiAlias,
          child: Column(
            children: [
              CheckboxListTile(
                value: _things.containsKey(at),
                onChanged: (yes) => setState(() => _put(at, yes == true ? 1 : 0)),
                controlAffinity: ListTileControlAffinity.leading,
                title: Text('${line.quantity} × ${line.name}', style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: line.selectionLabels.isEmpty ? null : Text(line.selectionLabels.join(' · ')),
              ),
              if (_things[at] case final many? when line.quantity > 1)
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 12, 10),
                  child: Row(
                    children: [
                      Expanded(child: Text('How many of the ${line.quantity}?')),
                      QuantityStepper(
                        quantity: many,
                        max: line.quantity,
                        onChanged: (now) => setState(() => _put(at, now)),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),
      const SizedBox(height: 8),
      FilledButton(onPressed: () => _next(_Step.things, order), child: Text(_things.isEmpty ? 'Skip this' : 'Next')),
    ],
  );

  void _put(int line, int many) {
    if (many < 1) {
      _things.remove(line);
    } else {
      _things[line] = many;
    }
  }

  Widget _addPhotos(Order? order) => _page(
    'Add photos',
    [
      if (_photos.isNotEmpty)
        Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              for (final (n, photo) in _photos.indexed)
                Column(
                  children: [
                    PhotoThumb(photo.bytes, label: 'Photo ${n + 1} of ${_photos.length}'),
                    IconButton(
                      tooltip: 'Remove photo ${n + 1}',
                      onPressed: () => setState(() => _photos.remove(photo)),
                      icon: const Icon(Icons.delete_outline_rounded),
                    ),
                  ],
                ),
            ],
          ),
        ),
      if (_photos.length < photosPerRequest)
        AddPhotoButtons(onPhoto: (photo) => setState(() => _photos.add(_Photo(photo))))
      else
        const Text('That is the most you can send.'),
      const SizedBox(height: 20),
      FilledButton(
        onPressed: () => _next(_Step.photos, order),
        child: Text(_photos.isEmpty ? 'Go on without a photo' : 'Next'),
      ),
    ],
    body: _about?.id == 'payment'
        ? 'A photo of the message from your bank helps our team to find the payment. You can send up to $photosPerRequest.'
        : 'They show our team what happened. You can send up to $photosPerRequest.',
  );

  Widget _whatHappened(Order? order) {
    final optional = _asksWhich(order) && _things.isNotEmpty;
    return _page('Tell us what happened', [
      if (order == null && _about?.id == 'payment')
        Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: TextField(
            controller: _payment,
            maxLength: 120,
            autocorrect: false,
            onChanged: (_) {
              if (_wrongPayment != null) setState(() => _wrongPayment = null);
            },
            decoration: InputDecoration(
              label: const WholeText('Payment reference (optional)'),
              helperText: 'It is on the receipt that you got after paying.',
              helperMaxLines: 3,
              errorText: _wrongPayment,
              errorMaxLines: 4,
              counterText: '',
            ),
          ),
        ),
      TextField(
        controller: _words,
        minLines: 4,
        maxLines: 10,
        maxLength: 2000,
        textCapitalization: TextCapitalization.sentences,
        onChanged: (_) {
          if (_tooShort) setState(() => _tooShort = false);
        },
        decoration: InputDecoration(
          label: WholeText(optional ? 'What should we know? (optional)' : 'What happened?'),
          alignLabelWithHint: true,
          errorText: _tooShort ? 'Tell us in a few words what happened' : null,
          errorMaxLines: 3,
        ),
      ),
      ProblemText(problem),
      const SizedBox(height: 12),
      FilledButton(onPressed: busy ? null : () => _send(order), child: Text(busy ? 'Sending…' : 'Send to our team')),
    ]);
  }

  /// Back to where they came from.
  void _done() {
    if (ModalRoute.of(context)?.isCurrent == false) return; // pressed twice: it is closing, and what is under it stays
    context.canPop() ? context.pop() : context.go('/support');
  }

  Widget _sentPage() {
    final request = _request;
    final number = request?.reference ?? '';
    return SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(16, 32, 16, 24 + MediaQuery.paddingOf(context).bottom),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Icon(Icons.check_circle_rounded, size: 64, color: successColor(context)),
          const SizedBox(height: 16),
          Semantics(
            header: true,
            liveRegion: true,
            child: Text(
              number.isEmpty ? 'Sent to our team' : 'Sent. Your number is $number',
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800),
            ),
          ),
          if (number.isNotEmpty)
            TextButton.icon(
              onPressed: () => copyRequestNumber(context, number),
              icon: const Icon(Icons.copy_rounded, size: 20),
              label: const Text('Copy the number'),
            ),
          const SizedBox(height: 8),
          Text(
            request == null
                ? 'You will see their answer in Support, under Your requests.'
                : (request.answerText ?? 'We answer here in the app.'),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 16),
          if (request != null) ...[
            for (final (n, photo) in _photos.indexed) _photoState(n, photo),
            const SizedBox(height: 8),
            FilledButton(
              onPressed: () => context.pushReplacement('/support/${request.id}'),
              child: const Text('See my request'),
            ),
          ],
          const SizedBox(height: 8),
          OutlinedButton(onPressed: _done, child: const Text('Done')),
        ],
      ),
    );
  }

  /// Whether a photo is with our team. It is no reason to send the request once more.
  Widget _photoState(int n, _Photo photo) {
    final name = 'Photo ${n + 1} of ${_photos.length}';
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Row(
        children: [
          PhotoThumb(photo.bytes, label: name),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    if (photo.sent)
                      Icon(Icons.check_rounded, size: 18, color: successColor(context))
                    else if (photo.problem != null)
                      Icon(Icons.error_outline_rounded, size: 18, color: warningColor(context)),
                    if (photo.sent || photo.problem != null) const SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        photo.sent
                            ? '$name is sent'
                            : photo.problem != null
                            ? '$name was not sent'
                            : 'Sending ${name.toLowerCase()}…',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ),
                  ],
                ),
                if (photo.problem != null) ...[
                  Text(photo.problem!),
                  const SizedBox(height: 6),
                  TryAgainButton(() => _sendPhoto(ProviderScope.containerOf(context, listen: false), photo)),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// One of the answers of a step.
class _Choice extends StatelessWidget {
  const _Choice({required this.title, required this.onTap, this.subtitle, this.icon, this.selected = false});
  final String title;
  final String? subtitle;
  final IconData? icon;

  /// It was chosen before they came back to this step.
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(bottom: 8),
    clipBehavior: Clip.antiAlias,
    child: ListTile(
      minTileHeight: 56,
      selected: selected,
      leading: icon == null ? null : Icon(icon),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: subtitle == null ? null : Text(subtitle!),
      trailing: Icon(selected ? Icons.check_rounded : Icons.chevron_right_rounded),
      onTap: onTap,
    ),
  );
}
