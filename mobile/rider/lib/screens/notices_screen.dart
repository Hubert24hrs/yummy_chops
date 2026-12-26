import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../notices.dart';
import '../pages.dart';
import '../providers.dart';

/// What the rider was told, the latest first: also for whoever has no notices on the phone, or swiped them away. A press
/// opens what it is about.
class NoticesScreen extends ConsumerStatefulWidget {
  const NoticesScreen({super.key});

  @override
  ConsumerState<NoticesScreen> createState() => _NoticesScreenState();
}

class _NoticesScreenState extends ConsumerState<NoticesScreen> with ReadsAgain {
  /// Unread when they were shown here: they stand out until the page is closed, although they count as read from then on.
  final _new = <String>{};

  @override
  void initState() {
    super.initState();
    ref.listenManual(noticesProvider, (_, now) {
      if (now case AsyncData(:final value, isLoading: false)) unawaited(_shown(value));
    });
  }

  @override
  void readAgain() => askAgain(ref, noticesProvider);

  Future<void> _reload() => ref.refresh(noticesProvider.future).then((_) {}, onError: (_) {});

  /// All of them count as read once they were shown, on every phone. Also older ones that are not in the list any more: they
  /// would keep the dot at the bell. When it can't be sent they stay new until the next time.
  Future<void> _shown(List<PersonalNotice> notices) async {
    final unread = {
      for (final notice in notices)
        if (notice.readAt == null) notice.id,
    };
    if (unread.isEmpty && (ref.read(unreadNoticesProvider).value ?? 0) == 0) return;
    setState(() => _new.addAll(unread));
    final app = ProviderScope.containerOf(context, listen: false); // the page can be closed by then
    try {
      await app.read(apiProvider).readNotices('rider');
      app.invalidate(unreadNoticesProvider);
    } catch (_) {
      // No connection, or they signed out meanwhile: not worth a message.
    }
  }

  @override
  Widget build(BuildContext context) {
    final active = ref.watch(activeDeliveriesProvider).value ?? const <Order>[];
    return Scaffold(
      appBar: AppBar(title: const Text('Notices')),
      body: RefreshIndicator(
        onRefresh: _reload,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.only(bottom: 32),
          children: [
            Loaded(
              ref.watch(noticesProvider),
              onRetry: _reload,
              builder: (notices) => Column(
                children: [
                  if (notices.isEmpty)
                    const Padding(
                      padding: EdgeInsets.all(24),
                      child: Text(
                        'Nothing yet. News about your deliveries, your pay and your account shows up here.',
                        textAlign: TextAlign.center,
                      ),
                    ),
                  for (final notice in notices)
                    _NoticeRow(
                      notice,
                      isNew: _new.contains(notice.id),
                      page: RiderNoticeDesk.pageOf(notice.onPhone, active: active),
                      key: ValueKey(notice.id),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _NoticeRow extends StatelessWidget {
  const _NoticeRow(this.notice, {super.key, required this.isNew, required this.page});
  final PersonalNotice notice;
  final bool isNew;

  /// What it is about. Null when everything there is to it stands in its own words.
  final String? page;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Column(
      children: [
        ListTile(
          minTileHeight: 64,
          tileColor: isNew ? scheme.primaryContainer.withValues(alpha: .45) : null,
          leading: Icon(switch (notice.onPhone.kind) {
            NoticeKind.job => Icons.delivery_dining_rounded,
            NoticeKind.riderBank => Icons.account_balance_rounded,
            NoticeKind.riderPayout => Icons.payments_rounded,
            NoticeKind.riderKyc || NoticeKind.application => Icons.badge_rounded,
            NoticeKind.support => Icons.support_agent_rounded,
            _ => Icons.notifications_rounded,
          }, color: isNew ? scheme.primary : null),
          title: Text(notice.title, style: TextStyle(fontWeight: isNew ? FontWeight.w900 : FontWeight.w600)),
          subtitle: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (notice.body.isNotEmpty) Text(notice.body, style: TextStyle(color: scheme.onSurface)),
              Text.rich(
                TextSpan(
                  children: [
                    if (isNew)
                      TextSpan(
                        text: 'New',
                        style: TextStyle(color: scheme.primary, fontWeight: FontWeight.w900),
                      ),
                    if (isNew && notice.createdAt != null) const TextSpan(text: ' · '),
                    if (notice.createdAt != null) TextSpan(text: formatLocalWhen(notice.createdAt)),
                  ],
                ),
                style: theme.textTheme.bodySmall,
              ),
            ],
          ),
          trailing: page == null ? null : const Icon(Icons.chevron_right_rounded),
          onTap: page == null ? null : () => context.push(page!),
        ),
        const Divider(height: 1),
      ],
    );
  }
}
