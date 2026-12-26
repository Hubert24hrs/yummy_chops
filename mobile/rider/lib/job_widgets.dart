import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'providers.dart';
import 'saved_steps.dart';

/// What the dashboard, the trip and a single delivery share: the buttons of a job, and what the server or the phone has
/// to say about it.

/// For a button that matters. Two quick presses can both come before the button is drawn as busy, or before what came of
/// the first one is on the screen: only the first one counts. What the server says when it refuses is kept in [problem].
mixin OneAtATime<T extends ConsumerStatefulWidget> on ConsumerState<T> {
  bool busy = false;
  String? problem;
  bool _drawn = true; // what came of the last press

  /// Whether a press counts now.
  bool get takesPress => !busy && _drawn;

  /// Whether the rider still sees this. They can close a sheet while the request runs.
  bool get onTop => mounted && (ModalRoute.isCurrentOf(context) ?? false);

  /// [work] goes on when the rider leaves meanwhile. It answers with the [problem].
  Future<void> _press(Future<String?> Function() work) async {
    if (!takesPress) return;
    setState(() {
      busy = true;
      problem = null;
    });
    String? answer;
    try {
      answer = await work();
    } finally {
      if (mounted) {
        setState(() {
          busy = false;
          problem = answer;
        });
        _drawn = false;
        WidgetsBinding.instance.addPostFrameCallback((_) => _drawn = true);
      }
    }
  }

  /// [order]: the job it is about, null where it is about none. [tell] is for a sheet: when it has been closed, the rider
  /// hears by it why the server refused.
  Future<void> once(Order? order, Future<void> Function(GudMealApi api) action, {ValueChanged<String>? tell}) {
    // Read now: the job can leave the screen while the request runs, and `ref` with it.
    final api = ref.read(apiProvider);
    final steps = order == null ? null : ref.read(savedStepsProvider.notifier);
    return _press(() async {
      try {
        await action(api);
        return null;
      } on ApiException catch (e) {
        if (order != null && e.isNotYourDelivery) {
          steps!.lost(order, e); // the page shows it until it is read
        } else if (!onTop) {
          tell?.call(e.message);
        }
        return e.message;
      }
    });
  }
}

/// For the pages of a job, where a tap goes through [RiderSteps]: [problem] is what the rider has to do about it when it did
/// not get there.
mixin TapsOfAJob<T extends ConsumerStatefulWidget> on OneAtATime<T> {
  /// [action] goes on when the rider leaves the page meanwhile, so it gets what it needs from [ProviderContainer] instead
  /// of `ref`. It answers with the [problem].
  Future<void> tapped(Future<String?> Function(ProviderContainer app) action) {
    final app = ProviderScope.containerOf(context, listen: false);
    return _press(() => action(app));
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

/// Which door it is: the house or flat, the estate, and the gate to use.
List<Widget> doorLines({String? estate, String? building, String? gate}) {
  final door = [building, estate].nonNulls.map((part) => part.trim()).where((part) => part.isNotEmpty).join(', ');
  final entrance = (gate ?? '').trim();
  return [
    if (door.isNotEmpty) JobLine(icon: Icons.apartment_rounded, text: door),
    if (entrance.isNotEmpty) JobLine(icon: Icons.door_front_door_rounded, text: 'Gate: $entrance'),
  ];
}

/// In place of a button: the tap is on the phone and goes out by itself.
class SavedLine extends StatelessWidget {
  const SavedLine(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => JobLine(icon: Icons.cloud_upload_rounded, text: text, news: true);
}

/// On top of a delivery that was stopped: where the package goes now, in the server's words.
class CalledBackCard extends StatelessWidget {
  const CalledBackCard(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Card(
      key: const ValueKey('called-back'),
      color: scheme.errorContainer,
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Semantics(
          liveRegion: true,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(Icons.assignment_return_rounded, color: scheme.onErrorContainer),
              const SizedBox(width: 12),
              Expanded(
                child: Text(text, style: TextStyle(color: scheme.onErrorContainer, fontWeight: FontWeight.w700)),
              ),
            ],
          ),
        ),
      ),
    );
  }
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
                        Text(refusal.text),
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

/// What went wrong, in words: the server's, or our own when its answer could not be read.
String whatWentWrong(Object error) =>
    error is ApiException ? error.message : 'Something went wrong. Please try again in a moment.';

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
    } catch (_) {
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
        Text(whatWentWrong(widget.error), textAlign: TextAlign.center),
        const SizedBox(height: 8),
        OutlinedButton(onPressed: _busy ? null : _retry, child: Text(_busy ? 'Trying…' : 'Try again')),
      ],
    ),
  );
}

/// How a job ended, for the rider. What the customer and we settle after it (a refund, a complaint) is not about them.
String howItEnded(Order job) => switch (job.status) {
  _ when job.deliveredAt != null => job.calledBack ? 'Brought back to the hub' : 'Delivered',
  'cancelled' || 'refund_pending' || 'partially_refunded' || 'refunded' => 'Cancelled',
  'disputed' => 'Stopped',
  final status => statusLabel(status),
};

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
          ? 'No connection. The steps you tap are kept and sent later. Codes, photos and reports need a connection.'
          : whatWentWrong(error),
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

/// In place of a job that has left the list just as the rider gave the customer's code, and the answer was lost.
class CheckingDelivery extends StatelessWidget {
  const CheckingDelivery({super.key});

  @override
  Widget build(BuildContext context) => const Center(
    child: Padding(
      padding: EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          CircularProgressIndicator(),
          SizedBox(height: 16),
          Text('We are checking whether it is delivered…', textAlign: TextAlign.center),
        ],
      ),
    ),
  );
}

/// What the rider collects: by the plan of the trip, which also knows the options, or by the order.
List<String> whatToCollect(Order? order, [TripStop? stop]) => stop != null && stop.items.isNotEmpty
    ? [for (final i in stop.items) '${i.quantity}× ${i.name}${i.options.isEmpty ? '' : ' (${i.options.join(', ')})'}']
    : order == null
    ? const []
    : order.items.isNotEmpty
    ? [for (final i in order.items) '${i.quantity}× ${i.name}']
    : [for (final l in order.lines) '${l.quantity}× ${l.name}'];

/// The shop or our team changed what is in the order since the rider first saw it here.
class OrderChanged extends StatelessWidget {
  const OrderChanged({super.key});

  @override
  Widget build(BuildContext context) => const JobLine(
    icon: Icons.published_with_changes_rounded,
    text: 'This order has changed. Check what you collect.',
    news: true,
  );
}

/// The rider confirms a pickup, with the shop's [code] where it is needed. What is in the order is read once more first
/// ([look]; null when it is collected already): when that is not what the rider saw ([shown]), they check it and press
/// again. They do not wait long for it, and without a connection ([stale]) they go on. A job that has left their list goes
/// to the server too, which says why. Answers with what the rider has to do now; null when that is nothing, or when the
/// page or [SavedSteps.refused] says it.
Future<String?> confirmPickup(
  ProviderContainer app, {
  required String tripId,
  required Tap tap,
  required String? code,
  required List<String> shown,
  required Object? stale,
  required Future<({List<String>? items, bool? canCollect})?> Function() look,
}) async {
  final steps = app.read(savedStepsProvider.notifier);
  var outOfReach = stale is ApiException && stale.status == 0;
  if (!outOfReach) {
    try {
      final now = await look().timeout(const Duration(seconds: 8));
      if (now == null || now.canCollect == false) return null; // the page has it too
      if (now.items != null && !listEquals(now.items, shown)) {
        return 'This order has just changed. Check what you collect, then press the button again.';
      }
    } on TimeoutException {
      outOfReach = true;
    } on ApiException catch (e) {
      outOfReach = e.status == 0; // else the server has its say about the pickup itself
    }
    if (outOfReach && code != null) return RiderSteps.noConnection;
  }
  if (code != null) return steps.giveCode(code, tripId: tripId, taps: [tap]);
  await steps.take(tripId: tripId, taps: [tap], outOfReach: outOfReach);
  return null;
}

/// Whether a code has done its work: the server said no to it. After "not ready" the same one is given again.
bool codeIsUsedUp(SavedSteps steps, Iterable<String> orderIds) =>
    steps.unread.any((no) => orderIds.contains(no.orderId) && no.reason != 'not_ready');

/// When an order can be collected, as far as the shop has said. [choosing]: something is sold out, and the customer has
/// not answered yet.
String readyText({required bool ready, DateTime? readyBy, String? vertical, bool choosing = false}) {
  if (choosing) {
    return 'The customer is choosing something else for something that is sold out. The shop will tell you when it is '
        'ready.';
  }
  if (ready) return 'Ready to collect';
  if (readyBy == null) {
    return vertical == 'food' ? 'The kitchen is still preparing this order.' : 'The shop is still packing this order.';
  }
  final time = formatLocalWhen(readyBy);
  return readyBy.isAfter(DateTime.now()) ? 'Ready at about $time' : 'Not ready yet. The shop said about $time.';
}

/// "Picked up", with the shop's code where it is needed. While the shop still has to press Ready ([waits]) it says so.
/// Whether the rider may collect all the same is the server's decision (`Order.canCollect`): our team can switch that rule
/// off, and while the customer is choosing something else nobody can.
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

/// "I'm at the shop" and "I'm outside": one tap, and the shop or the customer knows. Without a connection it waits like
/// every other tap. The server also notices a rider at the shop by their position ([there]).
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
  void _tell() => once(widget.order, (_) async {
    await ref.read(savedStepsProvider.notifier).arrived(widget.order, door: widget.door);
    if (mounted) widget.onTold();
  });

  @override
  Widget build(BuildContext context) {
    final steps = ref.watch(savedStepsProvider);
    final place = placeOf(widget.order, door: widget.door);
    final package = widget.order.parcel != null;
    final (label, told) = switch ((widget.door, package)) {
      (true, false) => ("I'm outside", 'The customer knows you are outside.'),
      (true, true) => ("I'm outside", 'The sender knows you are outside.'),
      (false, false) => ("I'm at the shop", 'The shop knows you are here.'),
      (false, true) => ("I'm at the pickup point", 'The sender knows you are here.'),
    };
    if (widget.there || steps.told.contains(place)) {
      return JobLine(icon: Icons.where_to_vote_rounded, text: told, news: true);
    }
    if (steps.arrival(place) case final waiting?) return SavedLine(steps.line(waiting));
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
Future<T?> openSheet<T>(BuildContext context, Widget sheet) => showModalBottomSheet<T>(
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
ValueChanged<String> teller(BuildContext context) {
  final page = ScaffoldMessenger.of(context);
  return (text) {
    if (!page.mounted) return; // signed out
    page
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text)));
  };
}

/// What a sheet or a part of a page is about.
class Heading extends StatelessWidget {
  const Heading(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Semantics(header: true, child: Text(text, style: Theme.of(context).textTheme.titleLarge)),
  );
}

/// Why the rider does not want this job: one of `declineReasons`, '' when they would rather not say, null when they keep
/// the offer after all.
Future<String?> askWhyNot(BuildContext context) => openSheet<String>(
  context,
  Builder(
    builder: (context) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Heading('Why not this one?'),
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
    onPressed: () => openSheet<void>(context, _HandBackSheet(order: order, together: together, onGone: onGone)),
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
    final tell = teller(context);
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
        const Heading("I can't do this delivery"),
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
    onPressed: () => openSheet<void>(context, _ReportSheet(order: order, collected: collected)),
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

  late final _package = widget.order.parcel != null;

  /// What can be in the way at this point. A package is collected from a person, not from a shop, and some come from a
  /// hub of ours or go to one: nobody has to be called there.
  late final _kinds = {
    if (!widget.collected && !_package) ...{
      'shop_not_ready',
      'shop_closed',
    } else ...{
      if (!_hub) 'customer_unreachable',
      'wrong_address',
      if (widget.collected && !_hub) 'customer_refused',
    },
    'other',
  };

  bool get _hub =>
      widget.collected ? widget.order.hubHandover || widget.order.calledBack : widget.order.legKind == 'last_mile';

  /// A package has two people: the one who sends it, and once it is collected the one who gets it.
  String _words(String reason) =>
      _package ? reason.replaceFirst('customer', widget.collected ? 'recipient' : 'sender') : reason;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  void _send() {
    final tell = teller(context);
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
          const Heading('Sent to our team'),
          Semantics(liveRegion: true, child: Text(next)),
          const SizedBox(height: 16),
          FilledButton(onPressed: () => Navigator.pop(context), child: const Text('OK')),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Heading('Report a problem'),
        _Reasons(
          reasons: {
            for (final MapEntry(:key, :value) in problemReports.entries)
              if (_kinds.contains(key)) key: _words(value),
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
          decoration: const InputDecoration(labelText: 'More about it', helperText: 'You can leave this empty'),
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
