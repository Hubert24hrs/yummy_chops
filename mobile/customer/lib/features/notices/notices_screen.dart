import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/components.dart';
import '../../widgets.dart';
import '../orders/order_forms.dart' show openSheet;
import '../orders/order_parts.dart' show StaleNote;
import 'notice_choices.dart';
import 'notices.dart';

/// The way to the page "Notices", on the red header of Home and Profile. It has a dot while something there is new, which is
/// asked again whenever its page shows; news that comes meanwhile does it by itself (`CustomerNoticeDesk.refresh`).
class NoticeBell extends ConsumerStatefulWidget {
  const NoticeBell({super.key});

  @override
  ConsumerState<NoticeBell> createState() => _NoticeBellState();
}

class _NoticeBellState extends ConsumerState<NoticeBell> with WidgetsBindingObserver, ReadAgainWhenShown {
  @override
  void initState() {
    super.initState();
    againWhenOpened(ref, unreadNoticesProvider); // the bell of the other page has counted them before
  }

  @override
  void readAgain() => ref.invalidate(unreadNoticesProvider);

  @override
  Widget build(BuildContext context) {
    final unread = ref.watch(unreadNoticesProvider).value ?? 0;
    return IconButton(
      tooltip: unread == 0 ? 'Notices' : 'Notices, $unread new',
      onPressed: () => context.push('/notices'),
      style: IconButton.styleFrom(
        fixedSize: const Size.square(44),
        backgroundColor: Colors.white.withValues(alpha: .9),
        foregroundColor: const Color(0xFF3A1A0C),
      ),
      icon: Badge(
        isLabelVisible: unread > 0,
        smallSize: 11,
        backgroundColor: brandRed,
        child: const Icon(Icons.notifications_none_rounded),
      ),
    );
  }
}

/// What the customer was told, the newest first: also for whoever has no notices on the phone, or swiped them away. A press
/// opens what it is about.
class NoticesScreen extends ConsumerStatefulWidget {
  const NoticesScreen({super.key});

  @override
  ConsumerState<NoticesScreen> createState() => _NoticesScreenState();
}

class _NoticesScreenState extends ConsumerState<NoticesScreen> with WidgetsBindingObserver, ReadAgainWhenShown {
  /// New when they were shown here. They stand out until the page is closed, although they count as read from then on.
  final _new = <String>{};
  bool _marked = false;

  @override
  void initState() {
    super.initState();
    againWhenOpened(ref, myNoticesProvider); // the Support tab reads them too
  }

  @override
  void readAgain() => ref.invalidate(myNoticesProvider);

  Future<void> _reload() => ref.refresh(myNoticesProvider.future).then((_) {}, onError: (_) {});

  /// All of them count as read once they were shown, on every phone. Also the older ones that are not on this page: they
  /// would keep the dot at the bell. When it can't be sent they stay new until the next time.
  Future<void> _shown(List<PersonalNotice> notices) async {
    final unread = [
      for (final notice in notices)
        if (notice.readAt == null) notice.id,
    ];
    final older = !_marked && (ref.read(unreadNoticesProvider).value ?? 0) > 0;
    if (_new.containsAll(unread) && !older) return;
    _marked = true;
    setState(() => _new.addAll(unread));
    final container = ProviderScope.containerOf(context, listen: false); // the page can be closed by then
    try {
      await container.read(apiProvider).readNotices('customer');
      container.invalidate(unreadNoticesProvider);
    } on ApiException {
      // Not worth a message.
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(myNoticesProvider, (_, now) {
      if (now case AsyncValue(isLoading: false, hasError: false, :final value?)) _shown(value);
    });
    final read = ref.watch(myNoticesProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Notices')),
      body: RefreshIndicator(
        onRefresh: _reload,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.only(bottom: 24),
          children: [
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 4),
                child: TextButton.icon(
                  onPressed: () => openSheet(context, const NoticeChoices()),
                  icon: const Icon(Icons.tune_rounded),
                  label: const Text('Choose what we send you'),
                ),
              ),
            ),
            ...read.when(
              skipError: true,
              loading: () => const [
                Padding(
                  padding: EdgeInsets.all(32),
                  child: Center(child: CircularProgressIndicator()),
                ),
              ],
              error: (e, _) => [ErrorRetry(error: e, onRetry: _reload)],
              data: (notices) => [
                if (read.hasError)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                    child: StaleNote(error: read.error!, readAt: readAt(notices), onRetry: _reload),
                  ),
                if (notices.isEmpty)
                  const EmptyState(
                    icon: Icons.notifications_none_rounded,
                    title: 'Nothing yet',
                    body: 'News about your orders shows up here.',
                  ),
                for (final notice in notices)
                  _NoticeRow(notice, isNew: _new.contains(notice.id), key: ValueKey(notice.id)),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _NoticeRow extends StatelessWidget {
  const _NoticeRow(this.notice, {required this.isNew, super.key});
  final PersonalNotice notice;
  final bool isNew;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final about = notice.onPhone;
    final page = CustomerNoticeDesk.pageOf(about);
    return Column(
      children: [
        ListTile(
          minTileHeight: 64,
          tileColor: isNew ? scheme.primaryContainer.withValues(alpha: .45) : null,
          leading: Icon(switch (about.kind) {
            NoticeKind.order => Icons.shopping_bag_outlined,
            NoticeKind.groupOrder => Icons.groups_outlined,
            NoticeKind.plus => Icons.workspace_premium_outlined,
            NoticeKind.rewards => Icons.card_giftcard_rounded,
            NoticeKind.support => Icons.headset_mic_outlined,
            _ => Icons.notifications_none_rounded,
          }, color: isNew ? scheme.primary : null),
          title: Wrap(
            spacing: 10,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(notice.title, style: TextStyle(fontWeight: isNew ? FontWeight.w900 : FontWeight.w600)),
              if (isNew)
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.circle, size: 10, color: scheme.primary),
                    const SizedBox(width: 6),
                    Text(
                      'New',
                      style: theme.textTheme.labelLarge?.copyWith(color: scheme.primary, fontWeight: FontWeight.w900),
                    ),
                  ],
                ),
            ],
          ),
          subtitle: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (notice.body.isNotEmpty) Text(notice.body, style: TextStyle(color: scheme.onSurface)),
              if (notice.createdAt != null) Text(formatLocalWhen(notice.createdAt), style: theme.textTheme.bodySmall),
            ],
          ),
          trailing: page == null ? null : const Icon(Icons.chevron_right_rounded),
          onTap: switch (page) {
            null => null, // everything there is to it stands here
            '/support' => () => context.go('/support'), // one of the tabs
            _ => () => context.push(page),
          },
        ),
        const Divider(height: 1),
      ],
    );
  }
}
