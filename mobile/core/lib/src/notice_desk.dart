import 'dart:async';

import 'package:flutter/material.dart';

import 'auth.dart';
import 'close_sheet.dart';
import 'notices.dart';

/// What an app does with notices: news that comes while it is on the screen brings its pages up to date, and a tapped
/// notice opens the page it is about. Which pages those are, each app says in a class of its own.
abstract class NoticeDesk {
  NoticeDesk(this.notices, this.auth) {
    _subs
      ..add(notices.arrivals.listen(_arrived))
      // A tap on a phone nobody is signed in on waits until somebody is.
      ..add(auth.authStateChanges().listen((user) {
        if (user != null && notices.tapped.value != null) _soon();
      }));
    notices.tapped.addListener(_open);
    _soon();
  }

  final PhoneNotices notices;
  final AuthRepository auth;
  final _subs = <StreamSubscription<Object?>>[];
  bool _drawn = false;

  /// True once somebody else has the phone, or the app is closing: nothing opens any more.
  @protected
  bool gone = false;

  @mustCallSuper
  void dispose() {
    gone = true;
    for (final sub in _subs) {
      sub.cancel();
    }
    notices.tapped.removeListener(_open);
  }

  /// Reads again what this news is about.
  @protected
  void refresh(Notice notice);

  /// News came while the app was on the screen: the phone showed nothing of it by itself.
  @protected
  void arrived(Notice notice) {}

  /// Whether news that comes while the app is on the screen is shown as a notice too.
  @protected
  bool shows(Notice notice) => true;

  /// Opens what a tapped notice is about.
  @protected
  Future<void> open(Notice notice);

  /// The notice itself, for news without a page of its own.
  @protected
  Future<void> tell(BuildContext? context, Notice notice) async {
    if (gone || context == null || !context.mounted) return;
    await showDialog<void>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: Text(notice.title),
        content: SingleChildScrollView(child: Text(notice.body)),
        actions: [TextButton(onPressed: () => closeSheet(dialog, null), child: const Text('OK'))],
      ),
    );
  }

  /// After the next frame: there are no pages to open before the first one, nor before a sign-in has been drawn.
  void _soon() {
    WidgetsBinding.instance
      ..addPostFrameCallback((_) {
        _drawn = true;
        _open();
      })
      ..ensureVisualUpdate();
  }

  /// Google's next message about the same order cannot take the place of a notice that the app itself showed, and the
  /// two would stand side by side. So the app's own goes by itself.
  static const _overtaken = {NoticeKind.order, NoticeKind.groupOrder, NoticeKind.job};
  static const _stays = Duration(minutes: 10);

  Future<void> _arrived(Notice notice) async {
    if (auth.currentUser == null) return;
    arrived(notice);
    await _read(notice);
    if (gone || !shows(notice)) return;
    await notices.show(notice, goesAfter: _overtaken.contains(notice.kind) ? _stays : null);
  }

  Future<void> _open() async {
    if (gone || !_drawn || auth.currentUser == null) return;
    final notice = notices.take();
    if (notice == null) return;
    await _read(notice);
    if (!gone) await open(notice);
  }

  Future<void> _read(Notice notice) async {
    if (notice.kind == NoticeKind.application) {
      // Approved: the account has a new role, which the server reads from the sign-in token.
      try {
        await auth.refreshToken();
      } catch (_) {
        // No connection: the token renews itself within the hour.
      }
    }
    if (!gone) refresh(notice);
  }
}
