import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../account.dart';
import '../job_widgets.dart';
import '../notices.dart';
import '../pages.dart' show HelpButton;
import '../providers.dart';
import '../safety.dart';
import '../saved_steps.dart';
import 'kyc_screen.dart';
import 'trip_screen.dart';

/// The rider's dashboard: online switch with location status, today's numbers, new offers (with a ring), the
/// deliveries in hand, and what to do while waiting.
class RiderHomeScreen extends ConsumerStatefulWidget {
  const RiderHomeScreen({super.key});

  @override
  ConsumerState<RiderHomeScreen> createState() => _RiderHomeScreenState();
}

class _RiderHomeScreenState extends ConsumerState<RiderHomeScreen> {
  Timer? _poll;
  late final AppLifecycleListener _app;
  String? _message;
  int? _activeCount;

  @override
  void initState() {
    super.initState();
    // Offers expire in ~45 s, so look often. A phone that is told by Google looks at once (see `RiderNoticeDesk`).
    _poll = Timer.periodic(const Duration(seconds: 5), (_) {
      askAgain(ref, offersProvider);
      askAgain(ref, activeDeliveriesProvider);
      askAgain(ref, riderTripsProvider);
    });
    // Back in the app: meanwhile our team may have checked their ID card, suspended them, or ended that. The phone showed
    // the notice about it by itself.
    _app = AppLifecycleListener(onResume: () {
      askAgain(ref, riderProfileProvider);
      if (!ref.read(riderKycProvider).isLoading) ref.invalidate(riderKycProvider);
    });
    // App reopened while still online: resume sharing the position.
    ref.listenManual(riderProfileProvider, (_, next) {
      final reporter = ref.read(locationReporterProvider);
      if (next.value?.isOnline == true && !reporter.active && !reporter.stoppedByServer) unawaited(_share());
    }, fireImmediately: true);
    // Also with another page on top, and in the background while the rider is online.
    ref.listenManual(offersProvider, (_, next) {
      if (next case AsyncData(:final value, isLoading: false)) unawaited(ref.read(offerBellProvider).look(value));
    }, fireImmediately: true);
    // A delivery finished or started: refresh the numbers.
    ref.listenManual(activeDeliveriesProvider, (_, next) {
      final count = next.value?.length;
      if (count != null && count != _activeCount) {
        if (_activeCount != null) {
          ref.invalidate(earningsProvider);
          ref.invalidate(riderProfileProvider);
        }
        // With a delivery in hand the customer sees where the rider is, also when they went offline after it.
        if (count > (_activeCount ?? 0)) unawaited(_share());
        _activeCount = count;
      }
    }, fireImmediately: true);
    // The answer to a customer's code was lost, and it was right. The page of the job says so itself while it is open.
    ref.listenManual(savedStepsProvider, (before, after) {
      final sure = before?.unsure.where((id) => !after.unsure.contains(id) && after.delivered(id));
      if (sure == null || sure.isEmpty || !(ModalRoute.isCurrentOf(context) ?? true)) return;
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(const SnackBar(content: Text('Delivered. Well done!')));
    });
  }

  @override
  void dispose() {
    _poll?.cancel();
    _app.dispose();
    super.dispose();
  }

  Future<bool>? _explaining;
  bool _declined = false; // "Not now": not asked again until they go online themselves

  /// Whether the location may be used. On a phone that has not been asked yet, the app says why first.
  Future<bool> _locationAgreed() => _explaining ??= () async {
        if (await ref.read(locationSourceProvider).hasPermission()) return true;
        return mounted && await explainLocation(context);
      }()
          .whenComplete(() => _explaining = null);

  bool _noticesAsked = false;

  Future<void> _askForNotices() async {
    if (_noticesAsked || !mounted) return;
    _noticesAsked = true;
    await ref.read(phoneNoticesProvider).ask();
  }

  /// Shares the position for a rider who is already online or has a delivery (the app was reopened).
  Future<void> _share() async {
    if (_declined) return;
    if (await _locationAgreed()) {
      await _askForNotices();
      if (mounted) await ref.read(locationReporterProvider).start();
    } else {
      _declined = true;
    }
    if (mounted) setState(() {});
  }

  /// Signing out ends the shift first: the phone stops sharing its position and the server stops offering jobs.
  /// The rider is signed out even when the server cannot be told (no connection).
  Future<void> _signOut() async {
    final auth = ref.read(authRepositoryProvider);
    final unsent = ref.read(savedStepsProvider).waiting.isNotEmpty;
    if (_delivering || unsent) {
      final leave = await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: const Text('Sign out now?'),
          content: Text([
            if (_delivering) 'You still have a delivery to finish. If you sign out, the customer can no longer see where you are.',
            if (unsent) 'Something you tapped has not been sent yet. We send it when you sign in again on this phone.',
          ].join('\n\n')),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialog, true), child: const Text('Sign out')),
            FilledButton(onPressed: () => Navigator.pop(dialog, false), child: const Text('Stay signed in')),
          ],
        ),
      );
      if (leave != true || !mounted) return;
    }
    await setRiderOnline(ref.read(apiProvider), ref.read(locationReporterProvider), false);
    await auth.signOut();
  }

  bool get _delivering => (ref.read(activeDeliveriesProvider).value ?? const <Order>[]).isNotEmpty;

  bool _switching = false; // on the way online or offline

  Future<void> _setOnline(bool online) async {
    if (_switching) return; // two quick presses: the second can come before this is drawn
    setState(() => _switching = true);
    try {
      await _switchTo(online);
    } finally {
      if (mounted) setState(() => _switching = false);
    }
  }

  Future<void> _switchTo(bool online) async {
    final rides = ref.read(riderProfileProvider).value?.status == 'active';
    var message = online && !rides ? await _whyNotOnline() : null;
    if (!mounted) return;
    if (message == null) {
      if (online) {
        if (!await _locationAgreed() || !mounted) return;
        _declined = false;
      }
      message = await setRiderOnline(ref.read(apiProvider), ref.read(locationReporterProvider), online,
          delivering: _delivering, askForNotices: _askForNotices);
      if (!mounted) return;
    }
    ref.invalidate(riderProfileProvider);
    ref.invalidate(offersProvider);
    setState(() => _message = message);
  }

  /// For a rider who may not ride, as far as this page knows: what the server says to it, or null when they may by now.
  /// Asked first, or they would give the phone their location for nothing.
  Future<String?> _whyNotOnline() async {
    final api = ref.read(apiProvider);
    try {
      if ((await api.riderProfile()).status != 'active') await api.setOnline(true);
      return null;
    } on ApiException catch (e) {
      return e.message;
    }
  }

  /// Everything on this page, again.
  Future<void> _reload() async {
    ref.invalidate(riderKycProvider);
    ref.invalidate(riderProfileProvider);
    ref.invalidate(earningsProvider);
    ref.invalidate(offersProvider);
    ref.invalidate(activeDeliveriesProvider);
    ref.invalidate(riderTripsProvider);
    ref.invalidate(unreadNoticesProvider);
    try {
      await ref.read(activeDeliveriesProvider.future).timeout(const Duration(seconds: 5));
    } catch (_) {
      // The page says what is wrong, and goes on trying by itself.
    }
  }

  @override
  Widget build(BuildContext context) {
    final profile = ref.watch(riderProfileProvider);
    final offers = ref.watch(offersProvider);
    final active = ref.watch(activeDeliveriesProvider);
    final earnings = ref.watch(earningsProvider);
    final reporter = ref.watch(locationReporterProvider);
    final kyc = ref.watch(riderKycProvider).value;
    final verified = kyc?['status'] == 'verified';
    final theme = Theme.of(context);
    final p = profile.value;
    final offerList = offers.value ?? const <DeliveryOffer>[];
    final activeList = active.value ?? const <Order>[];
    final jobs = activeJobs(activeList, ref.watch(riderTripsProvider).value ?? const <RiderTrip>[]);
    final steps = ref.watch(savedStepsProvider);
    final newcomer = isNoRider(profile);
    // Without a connection it is the same for everything on this page: said once.
    final failed = newcomer ? null : [profile, offers, active].where((answer) => answer.hasError).firstOrNull?.error;

    return Scaffold(
      appBar: AppBar(
        title: Row(mainAxisSize: MainAxisSize.min, children: [
          Flexible(child: Text(p == null ? 'Yummy Chops Rider' : 'Hi, ${p.name.split(' ').first}', overflow: TextOverflow.ellipsis)),
          if (verified) ...[
            const SizedBox(width: 6),
            const Tooltip(message: 'Verified rider', child: Icon(Icons.verified_rounded, color: GmLight.success, key: ValueKey('verified-badge'))),
          ],
        ]),
        actions: [
          const NoticeBell(),
          IconButton(tooltip: 'Earnings', onPressed: () => context.push('/earnings'), icon: const Icon(Icons.payments_rounded)),
          PopupMenuButton<Future<void> Function()>(
            tooltip: 'Your account',
            icon: const Icon(Icons.account_circle_rounded),
            onSelected: (act) => act(),
            itemBuilder: (_) => [
              if (p != null) PopupMenuItem(value: () => context.push('/record'), child: const Text('My record')),
              PopupMenuItem(value: () => context.push('/help'), child: const Text('Help')),
              PopupMenuItem(value: () => context.push('/ways-to-sign-in'), child: const Text('Ways to sign in')),
              const PopupMenuDivider(),
              PopupMenuItem(value: () => openPrivacyPolicy(context, ref), child: const Text('Privacy policy')),
              PopupMenuItem(value: () => closeMyAccount(context, ref), child: const Text('Close my account')),
              const PopupMenuDivider(),
              PopupMenuItem(value: _signOut, child: const Text('Sign out')),
            ],
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: theme.colorScheme.error,
        foregroundColor: theme.colorScheme.onError,
        onPressed: () => raiseEmergency(context, ref),
        icon: const Icon(Icons.sos_rounded),
        label: const Text('Emergency'),
      ),
      body: RefreshIndicator(
        onRefresh: _reload,
        child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 96), children: [
          // New riders: their KYC comes first; the team's verification lets them go online (the Verified badge).
          if (kyc != null && !verified)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: KycStatusCard(kyc: kyc, onTap: () => context.push('/kyc')),
            ),
          if (p != null)
            _StatusCard(profile: p, reporter: reporter, sharing: !_declined, onChanged: _switching ? null : _setOnline)
          else if (newcomer)
            Card(
              key: const ValueKey('not-a-rider'),
              child: ListTile(
                leading: const Icon(Icons.two_wheeler_rounded),
                title: const Text('This account is not a rider yet'),
                subtitle: const Text('Sign up as a rider, then send a photo of your ID card.'),
                trailing: const Icon(Icons.chevron_right_rounded),
                onTap: () => context.push('/sign-up'),
              ),
            )
          else if (!profile.hasError)
            const LinearProgressIndicator(),
          if (_message case final message? when p == null || message != _standing(p))
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Semantics(
                liveRegion: true,
                child: Text(message, style: TextStyle(color: theme.colorScheme.error)),
              ),
            ),
          if (p != null) const NoticesOffCard(),
          const SizedBox(height: 12),
          _Stats(earnings: earnings.value, profile: p),
          if (offerList.isNotEmpty) ...[
            const SizedBox(height: 20),
            _SectionTitle('New offers', count: offerList.length),
            // By its own key: what became of one offer must not close the next one in its place.
            for (final offer in offerList) OfferCard(key: ValueKey(offer.id), offer: offer),
          ],
          // Below the offers: "Accept" must not move away under the rider's finger. With something to show already it is
          // only a line: the page looks again by itself.
          if (failed != null)
            p != null && active.hasValue
                ? JobLine(icon: Icons.wifi_off_rounded, text: whatWentWrong(failed), news: true)
                : LoadError(failed, onRetry: _reload),
          const SizedBox(height: 20),
          _SectionTitle('Active deliveries', count: jobs.length),
          for (final no in steps.unread)
            if (!no.isOver(ready: activeList.any((o) => o.id == no.orderId && o.ready == true))) RefusalCard(no),
          _WaitingToBeSent(steps),
          if (jobs.isEmpty && (active.hasValue || newcomer))
            const Padding(padding: EdgeInsets.symmetric(vertical: 6), child: Text('No active deliveries'))
          else if (jobs.isEmpty && !active.hasError)
            const LinearProgressIndicator()
          else
            for (final job in jobs)
              if (job.trip != null)
                TripCard(trip: job.trip!, steps: steps)
              else
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.delivery_dining_rounded),
                    title: Text('${job.order!.restaurantName} · #${job.order!.shortCode}', style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text([
                      job.order!.calledBack ? 'Stopped: take the package to the hub' : statusLabel(job.order!.status),
                      'earn ${formatNaira(job.order!.riderPayKobo)}',
                    ].join(' · ')),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => context.push('/deliveries/${job.order!.id}'),
                  ),
                ),
          if (offerList.isEmpty && p?.status == 'active') ...[
            const SizedBox(height: 16),
            ValueListenableBuilder(
              valueListenable: ref.watch(phoneNoticesProvider).allowed,
              builder: (_, rings, _) => _WaitingCard(online: p!.isOnline, busy: activeList.isNotEmpty, rings: rings ?? false),
            ),
          ],
        ]),
      ),
    );
  }
}

/// A delivery offer with a live countdown. Accepting after expiry is impossible (the API rejects it too).
class OfferCard extends ConsumerStatefulWidget {
  const OfferCard({super.key, required this.offer, this.now, this.stopwatch});
  final DeliveryOffer offer;
  final DateTime Function()? now;

  /// Measures time since the offer's seconds left arrived (a fake in tests).
  final Stopwatch Function()? stopwatch;

  @override
  ConsumerState<OfferCard> createState() => _OfferCardState();
}

class _OfferCardState extends ConsumerState<OfferCard> {
  Timer? _tick;
  bool _busy = false;

  /// The countdown runs on the phone's monotonic clock from the seconds left the API sent with this fetch, so a
  /// phone whose clock is wrong (or changes) still shows the right time and can accept. `expires_at` is only used
  /// with a server that does not send `expires_in_seconds`.
  late Stopwatch _sinceFetch;

  DateTime _now() => (widget.now ?? DateTime.now)().toUtc();

  Stopwatch _startStopwatch() => (widget.stopwatch ?? Stopwatch.new)()..start();

  int get _remaining {
    final left = widget.offer.expiresInSeconds;
    if (left != null) return left - _sinceFetch.elapsed.inSeconds;
    return widget.offer.expiresAt.toUtc().difference(_now()).inSeconds;
  }

  @override
  void didUpdateWidget(OfferCard old) {
    super.didUpdateWidget(old);
    // A newer fetch: count down from its seconds left.
    if (old.offer.id != widget.offer.id || old.offer.expiresInSeconds != widget.offer.expiresInSeconds) {
      _sinceFetch = _startStopwatch();
    }
  }

  @override
  void initState() {
    super.initState();
    _sinceFetch = _startStopwatch();
    _tick = Timer.periodic(const Duration(seconds: 1), (_) => mounted ? setState(() {}) : null);
  }

  @override
  void dispose() {
    _tick?.cancel();
    super.dispose();
  }

  /// With a reason, in one tap, or without one. The card can leave the dashboard while the rider chooses (the offer ran
  /// out), so what this needs is taken before.
  Future<void> _decline() async {
    if (_busy) return; // as for "Accept"
    final container = ProviderScope.containerOf(context, listen: false);
    final messenger = ScaffoldMessenger.of(context);
    final id = widget.offer.id;
    setState(() => _busy = true);
    unawaited(container.read(offerBellProvider).silence());
    final why = await askWhyNot(context);
    if (why != null) {
      try {
        await container.read(apiProvider).declineOffer(id, null, code: why.isEmpty ? null : why);
      } on ApiException catch (e) {
        messenger.showSnackBar(SnackBar(content: Text(e.message)));
      }
      container.invalidate(offersProvider);
    }
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final o = widget.offer;
    final remaining = _remaining;
    final expired = remaining <= 0;
    final multi = o.pickups.length > 1;
    final km = o.distanceToRestaurantKm; // null while nobody knows where this rider is
    final where = [
      if (km != null) '${km.toStringAsFixed(1)} km to ${multi ? 'the first pickup' : 'pickup'}',
      if (o.dropoffArea != null) '${km == null ? 'Drop-off' : 'drop-off'} in ${o.dropoffArea}',
    ].join(' · ');
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(
              child: Text(multi ? '${o.pickups.length} pickups' : o.restaurantName,
                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
            ),
            Text(expired ? 'Expired' : '${remaining}s', style: TextStyle(fontWeight: FontWeight.w800, color: Theme.of(context).colorScheme.primary)),
          ]),
          if (multi)
            // A mixed cart: every place to collect from, then one customer.
            for (final p in o.pickups)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Icon(Icons.storefront_rounded, size: 18),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text.rich(TextSpan(children: [
                      TextSpan(text: p.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                      if ((p.address ?? '').isNotEmpty) TextSpan(text: ' · ${p.address}'),
                    ])),
                  ),
                ]),
              ),
          if (multi) const SizedBox(height: 4),
          if (where.isNotEmpty) Text(where),
          Text('You earn ${formatNaira(o.payoutKobo)}${multi ? ' for the whole trip' : ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 10),
          Row(children: [
            Expanded(
              child: FilledButton(
                onPressed: expired || _busy
                    ? null
                    : () async {
                        if (_busy) return; // two quick presses: the second can come before this is drawn as busy
                        // Taken before the request: the dashboard's poll can drop this offer (it was just
                        // accepted) and remove this card while the request runs, and the rider must still get
                        // to the trip.
                        final container = ProviderScope.containerOf(context, listen: false);
                        final router = GoRouter.of(context);
                        final messenger = ScaffoldMessenger.of(context);
                        setState(() => _busy = true);
                        unawaited(container.read(offerBellProvider).silence());
                        try {
                          final order = await container.read(apiProvider).acceptOffer(o.id);
                          container.invalidate(offersProvider);
                          container.invalidate(activeDeliveriesProvider);
                          container.invalidate(riderTripsProvider);
                          router.push('/deliveries/${order.id}');
                        } on ApiException catch (e) {
                          messenger.showSnackBar(SnackBar(content: Text(e.message)));
                          // They may not ride any more: the dashboard says so, with the way to our team.
                          if (e.status == 403) container.invalidate(riderProfileProvider);
                          if (mounted) setState(() => _busy = false); // else it is theirs: this card goes
                        }
                      },
                child: const Text('Accept'),
              ),
            ),
            const SizedBox(width: 8),
            OutlinedButton(
              onPressed: expired || _busy ? null : _decline,
              child: const Text('Decline'),
            ),
          ]),
        ]),
      ),
    );
  }
}

/// One line of the dashboard's active work: a planned trip, or an order the trips do not cover (packages,
/// interstate legs, or a server without trips yet).
typedef ActiveJob = ({RiderTrip? trip, Order? order});

List<ActiveJob> activeJobs(List<Order> orders, List<RiderTrip> trips) {
  final byId = {for (final o in orders) o.id: o};
  final shown = trips
      .where((t) => t.orderIds.isNotEmpty && !t.orderIds.any((id) => byId[id] != null && isParcelJob(byId[id]!)))
      .toList();
  final covered = {for (final t in shown) ...t.orderIds};
  return [
    for (final t in shown) (trip: t, order: null),
    for (final o in orders)
      if (!covered.contains(o.id)) (trip: null, order: o),
  ];
}

/// A trip on the dashboard: where to go next, how many stops and how long it takes. Opens the trip screen.
class TripCard extends StatelessWidget {
  const TripCard({super.key, required this.trip, this.steps = const SavedSteps()});
  final RiderTrip trip;

  /// What the rider has done and the plan does not know yet.
  final SavedSteps steps;

  @override
  Widget build(BuildContext context) {
    final next = nextStopOf(trip, steps);
    final title = next == null
        ? 'Trip ${trip.tripId}'
        : next.isPickup
            ? 'Next: pick up at ${next.name}'
            : 'Next: deliver to ${next.name}';
    final left = trip.stops.where((s) => isOpen(s, steps)).length;
    return Card(
      key: ValueKey('trip-${trip.tripId}'),
      child: ListTile(
        leading: const Icon(Icons.route_rounded),
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
        subtitle: Text([
          '$left of ${trip.stops.length} stops left',
          if (trip.totalMinutes != null) '${trip.totalMinutes} min',
          if (trip.totalKm != null) '${trip.totalKm!.toStringAsFixed(1)} km',
          if (trip.payoutKobo != null) 'earn ${formatNaira(trip.payoutKobo)}',
        ].join(' · ')),
        trailing: const Icon(Icons.chevron_right_rounded),
        onTap: () => context.push('/trips/${Uri.encodeComponent(trip.tripId)}'),
      ),
    );
  }
}

/// What the rider tapped without a connection. It goes out by itself; until the server has answered it is not done.
class _WaitingToBeSent extends StatelessWidget {
  const _WaitingToBeSent(this.steps);
  final SavedSteps steps;

  @override
  Widget build(BuildContext context) {
    final orders = <String, List<RiderStep>>{};
    for (final step in steps.waiting) {
      if (step.saved) (orders[step.orderId] ??= []).add(step);
    }
    if (orders.isEmpty) return const SizedBox.shrink();
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const Text('Waiting to be sent', style: TextStyle(fontWeight: FontWeight.w800)),
          for (final mine in orders.values) ...[
            const SizedBox(height: 6),
            Text('#${mine.first.orderCode} · ${mine.map((step) => switch (step.kind) {
                  StepKind.atShop => 'At the shop',
                  StepKind.pickup => 'Picked up',
                  StepKind.inTransit => 'On the way',
                  StepKind.atDoor => 'Outside',
                  StepKind.deliver => 'Delivered',
                }).join(', ')}'),
            SavedLine(steps.line(mine.first)),
          ],
        ]),
      ),
    );
  }
}

/// What the rider can do now, or why they can't: for one who is suspended or turned down in the server's words
/// (`DispatchService`).
String _standing(RiderProfile rider) => switch (rider.status) {
      'active' => rider.isOnline ? 'You get delivery offers near you' : 'Go online to get delivery offers',
      'pending' => 'You can go online once we have checked your ID card',
      _ => 'Your rider account is not active, so you cannot take deliveries. Please contact support.',
    };

/// Online switch, account line and whether the position is reaching Yummy Chops (dispatch only offers jobs to riders
/// it heard from in the last 3 minutes).
class _StatusCard extends StatelessWidget {
  const _StatusCard({required this.profile, required this.reporter, required this.sharing, required this.onChanged});
  final RiderProfile profile;
  final LocationReporter reporter;
  final bool sharing; // false once the rider said the app may not use their location
  final ValueChanged<bool>? onChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final online = profile.isOnline;
    final sent = reporter.lastSentAt;
    final location = reporter.lost
        ? "Your phone can't find where you are. Check that location is on."
        : !online
        ? reporter.active
              ? 'Location shared until your delivery ends'
              : 'Location sharing is off'
        : !sharing
            ? "You're not sharing your location, so you get no offers. Go offline and online again to share it."
        : sent == null
            ? 'Finding your location…'
            : 'Location shared · updated ${_ago(sent)}';
    final foreground = online ? scheme.onSecondaryContainer : scheme.onSurfaceVariant;
    return Card(
      color: online ? scheme.secondaryContainer : scheme.surfaceContainerHighest,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(online ? Icons.delivery_dining_rounded : Icons.bedtime_rounded, size: 34, color: foreground),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(online ? "You're online" : "You're offline",
                    style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800, color: foreground)),
                Text(_standing(profile), style: TextStyle(color: foreground)),
              ]),
            ),
            MergeSemantics(
              child: Semantics(label: 'Online for deliveries', child: Switch(value: online, onChanged: onChanged)),
            ),
          ]),
          const SizedBox(height: 10),
          // Side by side, or below each other where there is no room for that (large letters).
          SizedBox(
            width: double.infinity,
            child: Wrap(alignment: WrapAlignment.spaceBetween, spacing: 8, runSpacing: 4, children: [
              Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(reporter.active && !reporter.lost ? Icons.my_location_rounded : Icons.location_disabled_rounded, size: 16, color: foreground),
                const SizedBox(width: 6),
                Flexible(child: Text(location, style: theme.textTheme.bodySmall?.copyWith(color: foreground))),
              ]),
              Text('${profile.vehicle} · ★ ${profile.rating.toStringAsFixed(1)}', style: theme.textTheme.bodySmall?.copyWith(color: foreground)),
            ]),
          ),
          if (profile.status != 'active') const Padding(padding: EdgeInsets.only(top: 12), child: HelpButton()),
        ]),
      ),
    );
  }
}

String _ago(DateTime t) {
  final seconds = DateTime.now().difference(t).inSeconds;
  if (seconds < 10) return 'just now';
  if (seconds < 60) return '${seconds}s ago';
  return '${seconds ~/ 60} min ago';
}

/// Earnings and delivery numbers at a glance.
class _Stats extends StatelessWidget {
  const _Stats({required this.earnings, required this.profile});
  final Earnings? earnings;
  final RiderProfile? profile;

  @override
  Widget build(BuildContext context) {
    final e = earnings;
    Widget tile(IconData icon, String value, String label) => Expanded(child: _StatTile(icon: icon, value: value, label: label));
    // Both of a row are as high as the one whose words need more lines.
    Widget row(Widget first, Widget second) => IntrinsicHeight(
          child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [first, const SizedBox(width: 10), second]),
        );
    return Column(children: [
      row(
        tile(Icons.payments_rounded, e == null ? '…' : formatNaira(e.earnedLast7DaysKobo), 'Earned in 7 days'),
        tile(Icons.account_balance_rounded, e == null ? '…' : formatNaira(e.availableKobo), 'Ready to withdraw'),
      ),
      const SizedBox(height: 10),
      row(
        tile(Icons.check_circle_rounded, '${profile?.completedDeliveries ?? e?.deliveriesCompleted ?? '…'}', 'Deliveries done'),
        tile(Icons.star_rounded, profile == null ? '…' : profile!.rating.toStringAsFixed(2), 'Your rating'),
      ),
    ]);
  }
}

class _StatTile extends StatelessWidget {
  const _StatTile({required this.icon, required this.value, required this.label});
  final IconData icon;
  final String value;
  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(children: [
          Icon(icon, color: theme.colorScheme.primary),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              // Smaller where there is no room for it: an amount without its end would be a wrong one.
              FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(value, maxLines: 1, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              ),
              Text(label, style: theme.textTheme.bodySmall),
            ]),
          ),
        ]),
      ),
    );
  }
}

class _SectionTitle extends StatelessWidget {
  const _SectionTitle(this.text, {required this.count});
  final String text;
  final int count;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Row(children: [
        Flexible(child: Text(text, style: theme.textTheme.titleLarge)),
        if (count > 0) ...[
          const SizedBox(width: 8),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
            decoration: BoxDecoration(color: theme.colorScheme.primary, borderRadius: BorderRadius.circular(12)),
            child: Text('$count', style: TextStyle(color: theme.colorScheme.onPrimary, fontWeight: FontWeight.w800)),
          ),
        ],
      ]),
    );
  }
}

/// What the rider sees while there is no offer: how they will hear of one when online, or how to start.
class _WaitingCard extends StatelessWidget {
  const _WaitingCard({required this.online, required this.busy, required this.rings});
  final bool online;
  final bool busy;
  final bool rings; // the phone shows this app's notices

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final (icon, title, body) = !online
        ? (Icons.power_settings_new_rounded, 'Go online to start', 'Switch on above when you are ready to ride.')
        : busy
            ? (Icons.route_rounded, 'Finish your delivery', 'New offers appear here while you can still take one.')
            : (Icons.radar_rounded, 'Waiting for orders near you…', rings
                ? 'Your phone rings when a job comes in, also when it is locked or you are in another app. You have 45 seconds to answer.'
                : 'Keep this app open. Each offer lasts 45 seconds and your phone buzzes when one arrives.');
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(children: [
          Icon(icon, size: 40, color: theme.colorScheme.primary),
          const SizedBox(height: 8),
          Text(title, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800), textAlign: TextAlign.center),
          const SizedBox(height: 4),
          Text(body, textAlign: TextAlign.center, style: theme.textTheme.bodyMedium),
        ]),
      ),
    );
  }
}
