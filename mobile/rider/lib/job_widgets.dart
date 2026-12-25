import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'providers.dart';
import 'saved_steps.dart';

/// What the dashboard, the trip and a single delivery share: the buttons of a job, and what the server or the phone has
/// to say about it.

/// For a button that matters. Two quick presses can both come before the button is drawn as busy: only the first one
/// counts. What the server says when it refuses is kept in [problem].
mixin OneAtATime<T extends ConsumerStatefulWidget> on ConsumerState<T> {
  bool busy = false;
  String? problem;

  /// Whether the rider still sees this. They can close a sheet while the request runs.
  bool get onTop => mounted && (ModalRoute.isCurrentOf(context) ?? false);

  /// [tell] is for a sheet: when it has been closed, the rider hears by it why the server refused.
  Future<void> once(Order order, Future<void> Function(GudMealApi api) action, {ValueChanged<String>? tell}) async {
    if (busy) return;
    setState(() {
      busy = true;
      problem = null;
    });
    // Read now: the job can leave the screen while the request runs, and `ref` with it.
    final api = ref.read(apiProvider);
    final steps = ref.read(savedStepsProvider.notifier);
    try {
      await action(api);
    } on ApiException catch (e) {
      if (mounted) setState(() => problem = e.message);
      if (e.isNotYourDelivery) {
        steps.lost(order, e); // the page shows it until it is read
      } else if (!onTop) {
        tell?.call(e.message);
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }
}

/// A page about one trip or delivery, which the rider leaves when there is nothing left to do.
mixin LeavesForDashboard<T extends ConsumerStatefulWidget> on ConsumerState<T> {
  bool _left = false;

  /// Not while something is open on top of the page: an emergency call must never be closed by it. Then false.
  bool leave() {
    if (!mounted || _left || !(ModalRoute.isCurrentOf(context) ?? true)) return false;
    _left = true;
    context.go('/');
    return true;
  }

  /// To be looked at often: what was tapped without a connection goes out by itself, so the server can say at any time
  /// that all of it is delivered.
  void leaveWhenDelivered(Iterable<String> orderIds) {
    if (orderIds.isEmpty || !orderIds.every(ref.read(savedStepsProvider).delivered)) return;
    final messenger = ScaffoldMessenger.of(context);
    if (leave()) messenger.showSnackBar(const SnackBar(content: Text('Delivered. Well done!')));
  }
}

/// An icon with a line of text: an address, a note, or something that has just changed ([news], which a screen reader
/// says by itself).
class JobLine extends StatelessWidget {
  const JobLine({super.key, required this.icon, required this.text, this.news = false});
  final IconData icon;
  final String text;
  final bool news;

  @override
  Widget build(BuildContext context) => Padding(
    padding: EdgeInsets.only(top: news ? 6 : 0, bottom: 6),
    child: Semantics(
      liveRegion: news,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 18, color: Theme.of(context).colorScheme.onSurfaceVariant),
          const SizedBox(width: 10),
          Expanded(
            child: Text(text, style: news ? const TextStyle(fontWeight: FontWeight.w700) : null),
          ),
        ],
      ),
    ),
  );
}

/// In place of a button: the tap is on the phone and goes out by itself.
class SavedLine extends StatelessWidget {
  const SavedLine(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => JobLine(icon: Icons.cloud_upload_rounded, text: text, news: true);
}

/// In place of the customer's code: nobody has checked it yet.
class SavedDelivery extends StatelessWidget {
  const SavedDelivery(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      SavedLine(text),
      const JobLine(icon: Icons.hourglass_top_rounded, text: 'Not delivered yet: we check the code when it is sent.'),
    ],
  );
}

/// Why the last tap did not work, under the button that was pressed. It brings itself into view: a rider at the
/// customer's door must not have to look for the reason.
class ProblemNote extends StatefulWidget {
  const ProblemNote(this.message, {super.key});
  final String message;

  @override
  State<ProblemNote> createState() => _ProblemNoteState();
}

class _ProblemNoteState extends State<ProblemNote> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) Scrollable.ensureVisible(context, alignment: 1, duration: const Duration(milliseconds: 200));
    });
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 12),
    child: Semantics(
      liveRegion: true,
      child: Text(
        widget.message,
        style: TextStyle(color: Theme.of(context).colorScheme.error, fontWeight: FontWeight.w700),
      ),
    ),
  );
}

/// The server's words, and for a wrong code whom to ask again. A package goes to somebody else than our customer.
String refusalText(Refusal refusal) {
  if (refusal.reason != 'incorrect_code' || refusal.text.endsWith('.')) return refusal.text; // it says what to do
  final who = refusal.kind == StepKind.pickup ? 'the shop' : 'the person at the door';
  return '${refusal.text}. Ask $who to read it out again.';
}

/// What the server said no to when the rider may be looking at something else, until they have read it.
class RefusalCard extends ConsumerWidget {
  RefusalCard(this.refusal) : super(key: ValueKey('refused-${refusal.orderId}'));
  final Refusal refusal;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final error = Theme.of(context).colorScheme.error;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: error, width: 2),
      ),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 8, 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Semantics(
              liveRegion: true,
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.error_outline_rounded, color: error),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('#${refusal.orderCode}', style: const TextStyle(fontWeight: FontWeight.w800)),
                        Text(refusalText(refusal)),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton(
                onPressed: () => ref.read(savedStepsProvider.notifier).read(refusal.orderId),
                child: const Text('OK'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Why something could not be loaded, and "Try again": greyed out until that is done, so a press shows that something
/// happens, also when it fails again.
class LoadError extends StatefulWidget {
  const LoadError(this.error, {super.key, required this.onRetry});
  final Object error;
  final Future<void> Function() onRetry;

  @override
  State<LoadError> createState() => _LoadErrorState();
}

class _LoadErrorState extends State<LoadError> {
  bool _busy = false;

  Future<void> _retry() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await widget.onRetry();
    } on ApiException catch (_) {
      // Shown here by whoever loads it.
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 8),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(Icons.wifi_off_rounded, size: 32, color: Theme.of(context).colorScheme.onSurfaceVariant),
        const SizedBox(height: 8),
        Text('${widget.error}', textAlign: TextAlign.center),
        const SizedBox(height: 8),
        OutlinedButton(onPressed: _busy ? null : _retry, child: Text(_busy ? 'Trying…' : 'Try again')),
      ],
    ),
  );
}

/// Above what was loaded before, when it could not be loaded again.
class StaleNote extends StatelessWidget {
  const StaleNote(this.error, {super.key});
  final Object error;

  @override
  Widget build(BuildContext context) {
    final offline = error is ApiException && (error as ApiException).status == 0;
    return JobLine(
      icon: Icons.wifi_off_rounded,
      text: offline
          ? 'No connection. You can still collect and deliver: we save it on your phone and send it later.'
          : '$error',
      news: true,
    );
  }
}

/// A trip or a delivery that has left the rider's list, with what the server said about it.
class NoLongerActive extends ConsumerWidget {
  const NoLongerActive(this.text, {super.key, required this.about});
  final String text;
  final bool Function(Refusal) about;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final refused = ref.watch(savedStepsProvider).unread.where(about).toList();
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        for (final refusal in refused) RefusalCard(refusal),
        if (refused.isEmpty)
          Padding(
            padding: const EdgeInsets.all(16),
            child: Text(text, textAlign: TextAlign.center),
          ),
        const SizedBox(height: 8),
        FilledButton(onPressed: () => context.go('/'), child: const Text('Back to your deliveries')),
      ],
    );
  }
}

/// When an order can be collected, as far as the shop has said.
String readyText({required bool ready, DateTime? readyBy, String? vertical}) {
  if (ready) return 'Ready to collect';
  if (readyBy == null) {
    return vertical == 'food' ? 'The kitchen is still preparing this order.' : 'The shop is still packing this order.';
  }
  final time = formatLocalWhen(readyBy);
  return readyBy.isAfter(DateTime.now()) ? 'Ready at about $time' : 'Not ready yet. The shop said about $time.';
}

/// "Picked up", with the shop's code where it is needed. While the shop still has to press Ready ([waits]) it says so.
/// Whether the rider may collect all the same is the server's decision: our team can switch that rule off.
class PickupButton extends StatelessWidget {
  const PickupButton({
    super.key,
    required this.label,
    required this.code,
    required this.onPickedUp,
    this.needsCode = false,
    this.waits = false,
    this.enabled = true,
  });
  final String label;
  final TextEditingController code;
  final ValueChanged<String?> onPickedUp;
  final bool needsCode;
  final bool waits;
  final bool enabled;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (needsCode)
        DeliveryCodeForm(
          controller: code,
          codeLabel: 'Pickup code from the shop',
          label: label,
          busy: !enabled,
          onSubmit: onPickedUp,
        )
      else
        FilledButton(onPressed: enabled ? () => onPickedUp(null) : null, child: Text(label)),
      if (waits)
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text(
            'Is it ready? Ask the shop to press Ready first, then tap the button.',
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ),
    ],
  );
}

/// The 4-digit code the customer reads out on arrival (or the shop, for a pickup). Validated locally, verified by the API
/// (5 attempts max).
class DeliveryCodeForm extends StatelessWidget {
  const DeliveryCodeForm({
    super.key,
    required this.controller,
    required this.onSubmit,
    this.busy = false,
    this.label = 'Complete delivery',
    this.codeLabel = "Customer's delivery code",
  });
  final TextEditingController controller;
  final ValueChanged<String> onSubmit;
  final bool busy;
  final String label;
  final String codeLabel;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: ValueListenableBuilder<TextEditingValue>(
        valueListenable: controller,
        builder: (context, value, _) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              controller: controller,
              keyboardType: TextInputType.number,
              maxLength: 4,
              inputFormatters: [FilteringTextInputFormatter.digitsOnly],
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 28, letterSpacing: 12, fontWeight: FontWeight.w800),
              decoration: InputDecoration(labelText: codeLabel, counterText: ''),
            ),
            const SizedBox(height: 8),
            FilledButton(
              onPressed: busy || value.text.length != 4 ? null : () => onSubmit(value.text),
              child: Text(label),
            ),
          ],
        ),
      ),
    );
  }
}

/// "I'm at the shop" and "I'm outside": one tap, and the shop or the customer knows. The server also notices a rider at
/// the shop by their position ([there]).
class ArrivedButton extends ConsumerStatefulWidget {
  /// It belongs to this order and this place: a trip can lose an order, and the next one then moves up.
  ArrivedButton({required this.order, required this.door, required this.there, required this.onTold})
    : super(key: ValueKey('${door ? 'door' : 'shop'}-${order.id}'));
  final Order order;

  /// The customer's door; else the shop, or the sender of a package.
  final bool door;
  final bool there;
  final VoidCallback onTold;

  @override
  ConsumerState<ArrivedButton> createState() => _ArrivedButtonState();
}

class _ArrivedButtonState extends ConsumerState<ArrivedButton> with OneAtATime {
  bool _told = false;

  void _tell() => once(widget.order, (api) async {
    await api.arrived(widget.order.id, widget.door ? 'door' : 'shop');
    if (!mounted) return;
    setState(() => _told = true); // the list says so in a moment
    widget.onTold();
  });

  @override
  Widget build(BuildContext context) {
    final package = widget.order.parcel != null;
    final (label, told) = switch ((widget.door, package)) {
      (true, false) => ("I'm outside", 'The customer knows you are outside.'),
      (true, true) => ("I'm outside", 'The sender knows you are outside.'),
      (false, false) => ("I'm at the shop", 'The shop knows you are here.'),
      (false, true) => ("I'm at the pickup point", 'The sender knows you are here.'),
    };
    if (widget.there || _told) return JobLine(icon: Icons.where_to_vote_rounded, text: told, news: true);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        OutlinedButton.icon(
          onPressed: busy ? null : _tell,
          icon: const Icon(Icons.where_to_vote_rounded),
          label: Text(label),
        ),
        if (problem != null) ProblemNote(problem!),
      ],
    );
  }
}

/// A sheet with a choice. It scrolls, so it also fits with large letters and with the keyboard open.
Future<T?> _openSheet<T>(BuildContext context, Widget sheet) => showModalBottomSheet<T>(
  context: context,
  isScrollControlled: true,
  showDragHandle: true,
  useSafeArea: true,
  builder: (context) => SafeArea(
    child: SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(16, 0, 16, MediaQuery.viewInsetsOf(context).bottom + 16),
      child: sheet,
    ),
  ),
);

/// Says something at the bottom of the page, also when the sheet it is about has been closed.
ValueChanged<String> _teller(BuildContext context) {
  final page = ScaffoldMessenger.of(context);
  return (text) {
    if (!page.mounted) return; // signed out
    page
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text)));
  };
}

class _SheetTitle extends StatelessWidget {
  const _SheetTitle(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Semantics(header: true, child: Text(text, style: Theme.of(context).textTheme.titleLarge)),
  );
}

/// Why the rider does not want this job: one of `declineReasons`, '' when they would rather not say, null when they keep
/// the offer after all.
Future<String?> askWhyNot(BuildContext context) => _openSheet<String>(
  context,
  Builder(
    builder: (context) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const _SheetTitle('Why not this one?'),
        for (final MapEntry(key: code, value: reason) in declineReasons.entries)
          ListTile(contentPadding: EdgeInsets.zero, title: Text(reason), onTap: () => Navigator.pop(context, code)),
        const SizedBox(height: 8),
        OutlinedButton(onPressed: () => Navigator.pop(context, ''), child: const Text('Decline without a reason')),
        const SizedBox(height: 8),
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Keep this offer')),
      ],
    ),
  ),
);

/// The choice between [reasons], as in `handBackReasons` and `problemReports`.
class _Reasons extends StatelessWidget {
  const _Reasons({required this.reasons, required this.chosen, required this.onChosen});
  final Map<String, String> reasons;
  final String? chosen;
  final ValueChanged<String?> onChosen;

  @override
  Widget build(BuildContext context) => RadioGroup<String>(
    groupValue: chosen,
    onChanged: onChosen,
    child: Column(
      children: [
        for (final MapEntry(key: code, value: reason) in reasons.entries)
          RadioListTile(value: code, title: Text(reason), contentPadding: EdgeInsets.zero),
      ],
    ),
  );
}

/// "I can't do this delivery", for as long as the server lets the rider give it back (`Order.canHandBack`).
class HandBackButton extends StatelessWidget {
  const HandBackButton({super.key, required this.order, this.together = 1, required this.onGone});
  final Order order;

  /// How many orders of this trip are not collected yet, with this one: they go back together.
  final int together;
  final VoidCallback onGone;

  @override
  Widget build(BuildContext context) => TextButton.icon(
    onPressed: () => _openSheet<void>(context, _HandBackSheet(order: order, together: together, onGone: onGone)),
    icon: const Icon(Icons.undo_rounded),
    label: const Text("I can't do this delivery"),
  );
}

/// It sends by itself: the trip can change while the rider chooses, and take the button away that opened it.
class _HandBackSheet extends ConsumerStatefulWidget {
  const _HandBackSheet({required this.order, required this.together, required this.onGone});
  final Order order;
  final int together;
  final VoidCallback onGone;

  @override
  ConsumerState<_HandBackSheet> createState() => _HandBackSheetState();
}

class _HandBackSheetState extends ConsumerState<_HandBackSheet> with OneAtATime {
  String? _code;

  void _giveBack() {
    final app = ProviderScope.containerOf(context, listen: false);
    final tell = _teller(context);
    once(widget.order, tell: tell, (api) async {
      await api.handBack(widget.order.id, code: _code);
      tell('Given back. We are looking for another rider.');
      app
        ..invalidate(activeDeliveriesProvider)
        ..invalidate(riderTripsProvider);
      if (mounted && onTop) Navigator.pop(context); // else it would close the page below
      widget.onGone();
    });
  }

  @override
  Widget build(BuildContext context) {
    final package = widget.order.parcel != null;
    final several = widget.together > 1;
    final (all, rest) = widget.together == 2
        ? ('Both orders', 'the other one')
        : ('All ${widget.together} orders', 'the others');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const _SheetTitle("I can't do this delivery"),
        Text(
          several
              ? '$all that you have not collected yet go to another rider. If this shop is closed, only this order goes '
                    'and you keep $rest.'
              : 'Another rider gets it. Tell us why:',
        ),
        const SizedBox(height: 8),
        _Reasons(
          reasons: {
            for (final MapEntry(:key, :value) in handBackReasons.entries)
              if (!package || !key.startsWith('shop_')) key: value,
          },
          chosen: _code,
          onChosen: (code) => setState(() => _code = code),
        ),
        if (problem != null) ProblemNote(problem!),
        const SizedBox(height: 8),
        FilledButton(
          onPressed: busy || _code == null ? null : _giveBack,
          child: Text(
            busy
                ? 'Giving back…'
                : several && _code != 'shop_closed'
                ? 'Give back ${widget.together} orders'
                : 'Give back this order',
          ),
        ),
        const SizedBox(height: 8),
        OutlinedButton(onPressed: busy ? null : () => Navigator.pop(context), child: const Text('Keep it')),
      ],
    );
  }
}

/// "Report a problem": what is in the way, a note if they want, then what the server says to do next.
class ReportButton extends StatelessWidget {
  const ReportButton({super.key, required this.order, required this.collected});
  final Order order;
  final bool collected;

  @override
  Widget build(BuildContext context) => TextButton.icon(
    onPressed: () => _openSheet<void>(context, _ReportSheet(order: order, collected: collected)),
    icon: const Icon(Icons.report_problem_rounded),
    label: const Text('Report a problem'),
  );
}

class _ReportSheet extends ConsumerStatefulWidget {
  const _ReportSheet({required this.order, required this.collected});
  final Order order;
  final bool collected;

  @override
  ConsumerState<_ReportSheet> createState() => _ReportSheetState();
}

class _ReportSheetState extends ConsumerState<_ReportSheet> with OneAtATime {
  final _note = TextEditingController();
  String? _kind;
  String? _next; // what the server says to do now

  /// What can be in the way at this point. A package is collected from a person, not from a shop.
  late final _kinds = {
    if (!widget.collected && widget.order.parcel == null) ...{
      'shop_not_ready',
      'shop_closed',
    } else ...{
      'customer_unreachable',
      'wrong_address',
    },
    if (widget.collected) 'customer_refused',
    'other',
  };

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  void _send() {
    final tell = _teller(context);
    once(widget.order, tell: tell, (api) async {
      final note = _note.text.trim();
      final next = await api.reportProblem(widget.order.id, _kind!, note: note.isEmpty ? null : note);
      if (mounted) setState(() => _next = next);
      if (!onTop) tell(next);
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_next case final next?) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const _SheetTitle('Sent to our team'),
          Semantics(liveRegion: true, child: Text(next)),
          const SizedBox(height: 16),
          FilledButton(onPressed: () => Navigator.pop(context), child: const Text('OK')),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const _SheetTitle('Report a problem'),
        _Reasons(
          reasons: {
            for (final MapEntry(:key, :value) in problemReports.entries)
              if (_kinds.contains(key)) key: value,
          },
          chosen: _kind,
          onChosen: (kind) => setState(() => _kind = kind),
        ),
        const SizedBox(height: 8),
        TextField(
          controller: _note,
          maxLength: 500,
          minLines: 1,
          maxLines: 4,
          textCapitalization: TextCapitalization.sentences,
          decoration: const InputDecoration(labelText: 'More about it (you can leave this empty)'),
        ),
        if (problem != null) ProblemNote(problem!),
        const SizedBox(height: 8),
        FilledButton(onPressed: busy || _kind == null ? null : _send, child: Text(busy ? 'Sending…' : 'Send')),
        const SizedBox(height: 8),
        OutlinedButton(onPressed: busy ? null : () => Navigator.pop(context), child: const Text('Cancel')),
      ],
    );
  }
}
