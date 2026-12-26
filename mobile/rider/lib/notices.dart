import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show Refreshable;
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'pages.dart' show ReadsAgain;
import 'providers.dart';
import 'screens/kyc_screen.dart' show riderKycProvider;

/// Rings once for each job offer (docs/adr/0037-phone-notices.md).
///
/// With the app on the screen the phone shows nothing of what Google delivers, so the ring is the app's own. In the
/// background Google's message rings; the app, which goes on looking for offers while the rider is online, only rings
/// when that did not come: a phone without Google's services, or the local test server.
class OfferBell {
  OfferBell(this._notices, {this.googleHas = const Duration(seconds: 3), this.stopwatch = Stopwatch.new});
  final PhoneNotices _notices;

  /// How long Google's message may take before the app rings by itself.
  final Duration googleHas;

  /// Measures time since the offer's seconds left arrived (a fake in tests).
  final Stopwatch Function() stopwatch;

  final _known = <String>{}; // rung for, or opened by the rider
  final _opened = <String>{};
  final _unshown = <String>{};
  Set<String> _open = const {};
  String? _rangFor; // the offer in the notice this app showed
  int _empty = 0;
  bool _wasInFront = false;

  /// What the server offers this rider now; called after every look.
  Future<void> look(List<DeliveryOffer> offers) async {
    // On the screen since the last look: Google showed nothing meanwhile, so a notice that is here is of an older offer.
    final watched = _wasInFront && _notices.inFront;
    _wasInFront = _notices.inFront;
    _open = {for (final offer in offers) offer.id};
    if (_rangFor != null && !_open.contains(_rangFor)) await silence();
    // Nothing twice in a row while a notice is here: an answer may have left the server just before the offer was made
    // that this notice is about.
    _empty = offers.isEmpty && await _notices.isShowing(offerTag) ? _empty + 1 : 0;
    if (_empty >= 2) await silence();
    final fresh = offers.where((offer) => _known.add(offer.id)).toList();
    if (fresh.isEmpty) return;
    final offer = fresh.first;
    final seen = stopwatch()..start();
    if (!_notices.inFront) await Future<void>.delayed(googleHas);
    if (!_open.contains(offer.id) || _opened.contains(offer.id)) return;
    if (_notices.allowed.value != true && _notices.inFront) unawaited(HapticFeedback.vibrate());
    final byGoogle = _rangFor == null && !watched && !_unshown.contains(offer.id);
    if (byGoogle && await _notices.isShowing(offerTag)) return;
    _rangFor = offer.id;
    final left = (offer.expiresInSeconds ?? 45) - seen.elapsed.inSeconds;
    await _notices.show(offerNotice(offer, left), goesAfter: Duration(seconds: left < 1 ? 1 : left));
  }

  /// Google's message about this offer came with the app on the screen, so it did not ring.
  void unshown(String? offerId) {
    if (offerId == null) return;
    _unshown.add(offerId);
    // A look may have been quicker than the message, and taken an older offer's notice for the one about this offer.
    if (offerId != _rangFor) _known.remove(offerId);
  }

  /// The rider tapped the notice of this offer: they know.
  void opened(String? offerId) {
    if (offerId == null) return;
    _known.add(offerId);
    _opened.add(offerId);
  }

  /// Stops ringing: the rider answered, or the offer is gone.
  Future<void> silence() {
    _rangFor = null;
    return _notices.clear(offerTag);
  }
}

/// In the server's words (`DispatchService`), so the notice reads the same whoever rings.
Notice offerNotice(DeliveryOffer offer, int secondsLeft) => Notice(
      kind: NoticeKind.jobOffer,
      title: 'New delivery offer',
      body: [
        if (offer.job.isNotEmpty)
          offer.job
        else if (offer.pickups.length > 1)
          '${offer.pickups.length} pickups (${offer.pickups.map((p) => p.name).join(', ')}) · one customer'
        else
          'Pickup at ${offer.restaurantName}',
        if (offer.pickups.length <= 1 && offer.distanceToRestaurantKm != null) '${offer.distanceToRestaurantKm} km away',
        '$secondsLeft seconds to answer',
      ].join(' · '),
      data: {'assignment_id': offer.id, 'order_id': offer.orderId},
      channel: jobsChannel.id,
      tag: offerTag,
    );

final offerBellProvider = Provider<OfferBell>((ref) => OfferBell(ref.watch(phoneNoticesProvider)));

/// Which page of the rider app a notice is about.
class RiderNoticeDesk extends NoticeDesk {
  RiderNoticeDesk(this._ref, this._router) : super(_ref.read(phoneNoticesProvider), _ref.read(authRepositoryProvider));

  final Ref _ref;
  final GoRouter _router;

  BuildContext? get _context => _router.routerDelegate.navigatorKey.currentContext;

  String? get _onScreen => _router.routerDelegate.currentConfiguration.lastOrNull?.matchedLocation;

  /// The page it is about. Null when there is none, or when that job is not among the [active] ones any more: then its own
  /// words have to do.
  static String? pageOf(Notice notice, {Iterable<Order> active = const []}) => switch (notice.kind) {
        NoticeKind.job when active.any((order) => order.id == notice.orderId) => '/deliveries/${notice.orderId}',
        NoticeKind.riderBank || NoticeKind.riderPayout => '/earnings',
        NoticeKind.riderKyc => '/kyc',
        // What somebody asked as a customer, or for their shop, has its page elsewhere.
        NoticeKind.support when notice.data['role'] == 'rider' && notice.data['ticket_id'] != null =>
          '/help/${notice.data['ticket_id']}',
        _ => null,
      };

  @override
  void refresh(Notice notice) {
    if (notice.kind == NoticeKind.jobOffer) return _ref.invalidate(offersProvider); // not in the list of notices
    _ref.invalidate(noticesProvider);
    _ref.invalidate(unreadNoticesProvider);
    switch (notice.kind) {
      case NoticeKind.job:
        _ref.invalidate(activeDeliveriesProvider);
        _ref.invalidate(riderTripsProvider);
      case NoticeKind.riderBank || NoticeKind.riderPayout:
        _ref.invalidate(earningsProvider);
      case NoticeKind.riderKyc || NoticeKind.application:
        _ref.invalidate(riderKycProvider);
        _ref.invalidate(riderProfileProvider);
      case NoticeKind.support:
        _ref.invalidate(myRequestsProvider);
        _ref.invalidate(requestProvider);
      default:
    }
  }

  /// An offer rings by itself, once the list has it ([OfferBell]). An answer that is on the screen needs no notice.
  @override
  bool shows(Notice notice) =>
      notice.kind != NoticeKind.jobOffer &&
      (notice.kind != NoticeKind.support || pageOf(notice) == null || pageOf(notice) != _onScreen);

  @override
  void arrived(Notice notice) {
    if (notice.kind == NoticeKind.jobOffer) _ref.read(offerBellProvider).unshown(notice.assignmentId);
  }

  @override
  Future<void> open(Notice notice) async {
    if (notice.kind == NoticeKind.jobOffer) {
      _ref.read(offerBellProvider).opened(notice.assignmentId);
      _router.go('/');
      final offers = await _latest(offersProvider.future);
      if (offers != null && !offers.any((offer) => offer.id == notice.assignmentId)) {
        _say('That job is no longer available.');
      }
      return;
    }
    final job = notice.kind == NoticeKind.job;
    final active = job ? await _latest(activeDeliveriesProvider.future) : null;
    if (gone) return;
    if (pageOf(notice, active: active ?? const []) case final page?) return _show(page);
    if (job) await _home(); // over, or not to be known without a connection
    await tell(_context, notice);
  }

  /// The newest answer of the server, or null when it cannot be had now.
  Future<T?> _latest<T>(Refreshable<Future<T>> data) async {
    try {
      return await _ref.read(data).timeout(const Duration(seconds: 10));
    } catch (_) {
      return null;
    }
  }

  Future<void> _home() {
    _router.go('/');
    return WidgetsBinding.instance.endOfFrame;
  }

  /// Opens a page on top of the dashboard, which looks for offers and shares the position for as long as it is there.
  Future<void> _show(String page) async {
    if (_onScreen == page) return;
    await _home();
    if (!gone) unawaited(_router.push(page));
  }

  void _say(String text) {
    final context = gone ? null : _context;
    if (context != null) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }
}

/// A line of the list of notices, as the phone gets it.
extension NoticeOfTheList on PersonalNotice {
  Notice get onPhone => Notice(
        kind: NoticeKind.of(kind),
        title: title,
        body: body,
        data: {
          for (final MapEntry(:key, :value) in data.entries)
            if (value != null) key: '$value',
        },
      );

  /// About this request, and the rider has not read it: our team has answered, or only has the request.
  bool isNewsOf(String requestId) =>
      readAt == null && kind == NoticeKind.support.wire && '${data['ticket_id']}' == requestId;
}

/// The requests with a notice that the rider has not read yet.
final requestsWithNewsProvider = Provider<Set<String>>((ref) => {
      for (final notice in ref.watch(noticesProvider).value ?? const <PersonalNotice>[])
        if (notice.data['ticket_id'] case final Object id when notice.isNewsOf('$id')) '$id',
    });

/// The rider has the request in front of them: its answers are not news any more, on any phone. When this fails they stay
/// new until the next time.
Future<void> answersWereRead(ProviderContainer app, String requestId) async {
  unawaited(app.read(phoneNoticesProvider).clear('ticket-$requestId'));
  try {
    final notices = await app.refresh(noticesProvider.future);
    final read = [
      for (final notice in notices)
        if (notice.isNewsOf(requestId)) notice.id,
    ];
    if (read.isEmpty) return;
    await app.read(apiProvider).readNotices('rider', ids: read);
    app
      ..invalidate(noticesProvider)
      ..invalidate(unreadNoticesProvider);
  } catch (_) {
    // No connection, or they signed out meanwhile. Not worth a message: the page itself says what is wrong.
  }
}

/// The way to the list of notices, with a dot while something in it is new.
class NoticeBell extends ConsumerStatefulWidget {
  const NoticeBell({super.key});

  @override
  ConsumerState<NoticeBell> createState() => _NoticeBellState();
}

class _NoticeBellState extends ConsumerState<NoticeBell> with ReadsAgain {
  @override
  void readAgain() => askAgain(ref, unreadNoticesProvider);

  @override
  Widget build(BuildContext context) {
    final unread = ref.watch(unreadNoticesProvider).value ?? 0;
    return IconButton(
      tooltip: unread == 0 ? 'Notices' : 'Notices, $unread new',
      onPressed: () => context.push('/notices'),
      icon: Badge(
        isLabelVisible: unread > 0,
        smallSize: 10,
        child: const Icon(Icons.notifications_rounded),
      ),
    );
  }
}

/// Asks the rider to let the phone show notices; nothing while they are on, or where there are none.
class NoticesOffCard extends ConsumerWidget {
  const NoticesOffCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final notices = ref.watch(phoneNoticesProvider);
    return ValueListenableBuilder(
      valueListenable: notices.allowed,
      builder: (context, allowed, _) => allowed != false
          ? const SizedBox.shrink()
          : Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Card(
                key: const ValueKey('notices-off'),
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 12, 8),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    Row(children: [
                      Icon(Icons.notifications_off_rounded, color: Theme.of(context).colorScheme.error),
                      const SizedBox(width: 12),
                      const Expanded(
                        child: Text('Notifications for new jobs are off', style: TextStyle(fontWeight: FontWeight.w800)),
                      ),
                    ]),
                    const SizedBox(height: 4),
                    const Text('Turn them on to hear of a job when your phone is locked or you are in another app.'),
                    Align(
                      alignment: Alignment.centerRight,
                      child: TextButton(onPressed: notices.turnOn, child: const Text('Turn on')),
                    ),
                  ]),
                ),
              ),
            ),
    );
  }
}
