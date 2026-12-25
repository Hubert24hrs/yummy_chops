import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../providers.dart';

/// Which page of the customer app a notice is about (docs/adr/0037-phone-notices.md).
class CustomerNoticeDesk extends NoticeDesk {
  CustomerNoticeDesk(this._ref, this._router) : super(_ref.read(phoneNoticesProvider), _ref.read(authRepositoryProvider)) {
    _router.routerDelegate.addListener(_seen);
    _lifecycle = AppLifecycleListener(onResume: _seen);
  }

  final Ref _ref;
  final GoRouter _router;
  late final AppLifecycleListener _lifecycle;

  @override
  void dispose() {
    _router.routerDelegate.removeListener(_seen);
    _lifecycle.dispose();
    super.dispose();
  }

  String? get _onScreen => _router.routerDelegate.currentConfiguration.lastOrNull?.matchedLocation;

  static String? pageOf(Notice notice) => switch (notice.kind) {
        NoticeKind.order when notice.orderId != null => '/orders/${notice.orderId}',
        NoticeKind.groupOrder when notice.groupOrderId != null => '/group/${notice.groupOrderId}',
        NoticeKind.wallet => '/wallet',
        NoticeKind.plus => '/plus',
        NoticeKind.rewards => '/rewards',
        NoticeKind.support => '/support',
        _ => null, // a sign-up that was answered, a shop's bank account, or something newer than this app
      };

  /// What the customer has in front of them is no news any more.
  void _seen() {
    switch (_onScreen?.split('/')) {
      case ['', 'orders', final id]:
        notices.clear('order-$id');
      case ['', 'group', final id]:
        notices.clear('group-$id');
    }
  }

  @override
  void refresh(Notice notice) {
    final order = notice.orderId, group = notice.groupOrderId;
    if (order != null) {
      _ref.invalidate(orderProvider(order));
      _ref.invalidate(myOrdersProvider);
      _ref.invalidate(orderSummaryProvider);
    }
    switch (notice.kind) {
      case NoticeKind.groupOrder:
        if (group != null) _ref.invalidate(groupProvider(group));
        _ref.invalidate(myGroupsProvider);
      case NoticeKind.wallet:
        _ref.invalidate(walletProvider);
      case NoticeKind.plus:
        _ref.invalidate(plusProvider);
      case NoticeKind.rewards:
        _ref.invalidate(rewardsProvider);
        _ref.invalidate(myVouchersProvider);
      case NoticeKind.support:
        _ref.invalidate(myTicketsProvider);
      default:
    }
  }

  /// Not when its page is on the screen: that shows it already.
  @override
  bool shows(Notice notice) => pageOf(notice) == null || pageOf(notice) != _onScreen;

  @override
  Future<void> open(Notice notice) async {
    final page = pageOf(notice);
    if (page == null) {
      await tell(_router.routerDelegate.navigatorKey.currentContext, notice);
    } else if (page == '/support') {
      _router.go(page); // one of the tabs
    } else if (page != _onScreen) {
      unawaited(_router.push(page));
    }
  }
}

/// Whether the customer was asked on this phone if they want news about their orders: once is enough, Profile has a
/// line for it too.
class NoticesAskedStore {
  /// Without [_prefs] in memory (tests, and when the phone's storage can't be read).
  NoticesAskedStore([this._prefs]) : _asked = _prefs?.getBool(_key) ?? false;
  final SharedPreferences? _prefs;
  static const _key = 'notices_asked';
  bool _asked;

  static Future<NoticesAskedStore> open() async {
    try {
      return NoticesAskedStore(await SharedPreferences.getInstance());
    } catch (_) {
      return NoticesAskedStore();
    }
  }

  bool get asked => _asked;

  void save() {
    _asked = true;
    unawaited(_prefs?.setBool(_key, true).catchError((Object _) => false));
  }
}

final noticesAskedStoreProvider = Provider<NoticesAskedStore>((ref) => NoticesAskedStore());

/// On the page of an order that is under way: the one moment where it is clear what notices are for. Nothing once they
/// are on, once the customer has answered, or where there are none.
class OrderNewsCard extends ConsumerStatefulWidget {
  const OrderNewsCard({super.key});

  @override
  ConsumerState<OrderNewsCard> createState() => _OrderNewsCardState();
}

class _OrderNewsCardState extends ConsumerState<OrderNewsCard> {
  Future<void> _answer({required bool yes}) async {
    final asked = ref.read(noticesAskedStoreProvider); // the page may be gone by the time the phone has its answer
    if (yes) await ref.read(phoneNoticesProvider).turnOn();
    asked.save();
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final notices = ref.watch(phoneNoticesProvider);
    if (ref.watch(noticesAskedStoreProvider).asked) return const SizedBox.shrink();
    return ValueListenableBuilder(
      valueListenable: notices.allowed,
      builder: (context, allowed, _) => allowed != false
          ? const SizedBox.shrink()
          : Card(
              key: const ValueKey('order-news'),
              margin: const EdgeInsets.only(top: 12),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(14, 14, 14, 6),
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  Row(children: [
                    Icon(Icons.notifications_active_outlined, color: Theme.of(context).colorScheme.primary),
                    const SizedBox(width: 10),
                    const Expanded(child: Text('Get news about this order', style: TextStyle(fontWeight: FontWeight.w800))),
                  ]),
                  const SizedBox(height: 4),
                  const Text('Your phone tells you when something changes, also with the app closed.'),
                  OverflowBar(alignment: MainAxisAlignment.end, children: [
                    TextButton(onPressed: () => _answer(yes: false), child: const Text('Not now')),
                    TextButton(onPressed: () => _answer(yes: true), child: const Text('Turn on')),
                  ]),
                ]),
              ),
            ),
    );
  }
}
