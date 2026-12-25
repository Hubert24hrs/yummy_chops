import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../account.dart';
import '../notices.dart';
import '../providers.dart';
import '../safety.dart';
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
  String? _message;
  int? _activeCount;

  @override
  void initState() {
    super.initState();
    // Offers expire in ~45 s, so look often. A phone that is told by Google looks at once (see `RiderNoticeDesk`).
    _poll = Timer.periodic(const Duration(seconds: 5), (_) {
      ref.invalidate(offersProvider);
      ref.invalidate(activeDeliveriesProvider);
      ref.invalidate(riderTripsProvider);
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
  }

  @override
  void dispose() {
    _poll?.cancel();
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
    if (_delivering) {
      final leave = await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: const Text('Sign out now?'),
          content: const Text('You still have a delivery to finish. If you sign out, the customer can no longer see where you are.'),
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

  Future<void> _setOnline(bool online) async {
    if (online) {
      if (!await _locationAgreed() || !mounted) return;
      _declined = false;
    }
    final message = await setRiderOnline(ref.read(apiProvider), ref.read(locationReporterProvider), online,
        delivering: _delivering, askForNotices: _askForNotices);
    if (!mounted) return;
    ref.invalidate(riderProfileProvider);
    ref.invalidate(offersProvider);
    if (mounted) setState(() => _message = message);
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
          IconButton(tooltip: 'Earnings', onPressed: () => context.push('/earnings'), icon: const Icon(Icons.account_balance_wallet_rounded)),
          PopupMenuButton<Future<void> Function()>(
            tooltip: 'Your account',
            icon: const Icon(Icons.account_circle_rounded),
            onSelected: (act) => act(),
            itemBuilder: (_) => [
              PopupMenuItem(value: () => openPrivacyPolicy(ref), child: const Text('Privacy policy')),
              PopupMenuItem(value: () => closeMyAccount(context, ref), child: const Text('Close my account')),
              const PopupMenuDivider(),
              PopupMenuItem(value: _signOut, child: const Text('Sign out')),
            ],
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: theme.colorScheme.error,
        foregroundColor: Colors.white,
        onPressed: () => raiseEmergency(context, ref),
        icon: const Icon(Icons.sos_rounded),
        label: const Text('Emergency'),
      ),
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(riderKycProvider);
          ref.invalidate(riderProfileProvider);
          ref.invalidate(earningsProvider);
          ref.invalidate(offersProvider);
          ref.invalidate(activeDeliveriesProvider);
          ref.invalidate(riderTripsProvider);
        },
        child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 96), children: [
          // New riders: their KYC comes first; the team's verification lets them go online (the Verified badge).
          if (kyc != null && !verified)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: KycStatusCard(kyc: kyc, onTap: () => context.push('/kyc')),
            ),
          profile.when(
            loading: () => const LinearProgressIndicator(),
            error: (e, _) => e is ApiException && (e.status == 403 || e.status == 404)
                ? Card(
                    key: const ValueKey('not-a-rider'),
                    child: ListTile(
                      leading: const Icon(Icons.two_wheeler_rounded),
                      title: const Text('This account is not a rider yet'),
                      subtitle: const Text('Sign up as a rider, then complete your KYC.'),
                      trailing: const Icon(Icons.chevron_right_rounded),
                      onTap: () => context.push('/sign-up'),
                    ),
                  )
                : Text('$e'),
            data: (p) => _StatusCard(
                profile: p, reporter: reporter, sharing: !_declined, onChanged: p.status == 'active' ? _setOnline : null),
          ),
          if (_message != null)
            Padding(padding: const EdgeInsets.only(top: 8), child: Text(_message!, style: TextStyle(color: theme.colorScheme.error))),
          if (p != null) const NoticesOffCard(),
          const SizedBox(height: 12),
          _Stats(earnings: earnings.value, profile: p),
          if ((earnings.value?.cashHeldKobo ?? 0) > 0)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text('You are holding ${formatNaira(earnings.value!.cashHeldKobo)} in cash to hand in.',
                  style: TextStyle(color: theme.colorScheme.error, fontWeight: FontWeight.w700)),
            ),
          if (offerList.isNotEmpty) ...[
            const SizedBox(height: 20),
            _SectionTitle('New offers', count: offerList.length),
            for (final offer in offerList) OfferCard(offer: offer),
          ],
          if (offers.hasError) Text('${offers.error}', style: TextStyle(color: theme.colorScheme.error)),
          const SizedBox(height: 20),
          _SectionTitle('Active deliveries', count: jobs.length),
          if (active.hasError) Text('${active.error}', style: TextStyle(color: theme.colorScheme.error)),
          if (jobs.isEmpty)
            const Padding(padding: EdgeInsets.symmetric(vertical: 6), child: Text('No active deliveries'))
          else
            for (final job in jobs)
              if (job.trip != null)
                TripCard(trip: job.trip!)
              else
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.delivery_dining_rounded),
                    title: Text('${job.order!.restaurantName} · #${job.order!.shortCode}', style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text('${statusLabel(job.order!.status)} · earn ${formatNaira(job.order!.riderPayKobo)}'),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => context.push('/deliveries/${job.order!.id}'),
                  ),
                ),
          if (offerList.isEmpty) ...[
            const SizedBox(height: 16),
            ValueListenableBuilder(
              valueListenable: ref.watch(phoneNoticesProvider).allowed,
              builder: (_, rings, _) =>
                  _WaitingCard(online: p?.isOnline ?? false, busy: activeList.isNotEmpty, rings: rings ?? false),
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

  @override
  Widget build(BuildContext context) {
    final o = widget.offer;
    final remaining = _remaining;
    final expired = remaining <= 0;
    final multi = o.pickups.length > 1;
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
          Text('${o.distanceToRestaurantKm.toStringAsFixed(1)} km to ${multi ? 'the first pickup' : 'pickup'}'
              '${o.dropoffArea != null ? ' · drop-off in ${o.dropoffArea}' : ''}'),
          Text('You earn ${formatNaira(o.payoutKobo)}${multi ? ' for the whole trip' : ''}', style: const TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 10),
          Row(children: [
            Expanded(
              child: FilledButton(
                onPressed: expired || _busy
                    ? null
                    : () async {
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
                        } finally {
                          if (mounted) setState(() => _busy = false);
                        }
                      },
                child: const Text('Accept'),
              ),
            ),
            const SizedBox(width: 8),
            OutlinedButton(
              onPressed: expired || _busy
                  ? null
                  : () async {
                      final messenger = ScaffoldMessenger.of(context);
                      setState(() => _busy = true);
                      unawaited(ref.read(offerBellProvider).silence());
                      try {
                        await ref.read(apiProvider).declineOffer(o.id, 'Declined in app');
                      } on ApiException catch (e) {
                        messenger.showSnackBar(SnackBar(content: Text(e.message)));
                      } finally {
                        if (mounted) {
                          setState(() => _busy = false);
                          ref.invalidate(offersProvider);
                        }
                      }
                    },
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
  const TripCard({super.key, required this.trip});
  final RiderTrip trip;

  @override
  Widget build(BuildContext context) {
    final next = trip.nextStop < trip.stops.length ? trip.stops[trip.nextStop] : null;
    final title = next == null
        ? 'Trip ${trip.tripId}'
        : next.isPickup
            ? 'Next: pick up at ${next.name}'
            : 'Next: deliver to ${next.name}';
    final left = trip.stops.where((s) => !s.done).length;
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
                Text(
                  profile.status != 'active'
                      ? 'Your account is ${profile.status}. Contact support.'
                      : online
                          ? 'You get delivery offers near you'
                          : 'Go online to get delivery offers',
                  style: TextStyle(color: foreground),
                ),
              ]),
            ),
            Switch(value: online, onChanged: onChanged),
          ]),
          const SizedBox(height: 10),
          Row(children: [
            Icon(reporter.active && !reporter.lost ? Icons.my_location_rounded : Icons.location_disabled_rounded, size: 16, color: foreground),
            const SizedBox(width: 6),
            Expanded(child: Text(location, style: theme.textTheme.bodySmall?.copyWith(color: foreground))),
            Text('${profile.vehicle} · ★ ${profile.rating.toStringAsFixed(1)}', style: theme.textTheme.bodySmall?.copyWith(color: foreground)),
          ]),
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
    return Column(children: [
      Row(children: [
        tile(Icons.payments_rounded, e == null ? '…' : formatNaira(e.earnedLast7DaysKobo), 'Earned in 7 days'),
        const SizedBox(width: 10),
        tile(Icons.account_balance_wallet_rounded, e == null ? '…' : formatNaira(e.availableKobo), 'Ready to withdraw'),
      ]),
      const SizedBox(height: 10),
      Row(children: [
        tile(Icons.check_circle_rounded, '${profile?.completedDeliveries ?? e?.deliveriesCompleted ?? 0}', 'Deliveries done'),
        const SizedBox(width: 10),
        tile(Icons.star_rounded, profile == null ? '…' : profile!.rating.toStringAsFixed(2), 'Your rating'),
      ]),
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
              Text(value, maxLines: 1, overflow: TextOverflow.ellipsis, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
              Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: theme.textTheme.bodySmall),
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
        Text(text, style: theme.textTheme.titleLarge),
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
