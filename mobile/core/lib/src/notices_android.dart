import 'dart:async';
import 'dart:io';
import 'dart:math';

import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/painting.dart' show Color;
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'notices.dart';

/// Only Android for now: iPhones need a paid Apple account and a build of their own first.
NoticePhone? noticePhone({required bool googleMessages}) =>
    defaultTargetPlatform == TargetPlatform.android ? AndroidNoticePhone(googleMessages: googleMessages) : null;

/// Notices on Android: Google's messages (Firebase Cloud Messaging), and the ones the app shows by itself.
///
/// With the app closed or in the background, Android shows Google's message without any of this code running: the
/// channel, icon and colour then come from the message and from AndroidManifest.xml.
class AndroidNoticePhone implements NoticePhone {
  AndroidNoticePhone({required this.googleMessages});

  /// Off in the phone test builds: their sign-in emulator has no Google project to send anything.
  final bool googleMessages;

  /// Google's library posts every tagged notice under this number.
  static const _googles = 0;

  /// A tap opens what was shown last under the notice's number (Android keeps one per number), so notices that can stand
  /// side by side each have their own. Only the ring for a job takes Google's: the two replace each other, both ways.
  static int _numberOf(String tag) => tag == offerTag ? _googles : max(1, tag.hashCode & 0x7fffffff);

  /// res/drawable-*/ic_notice.png, white on transparent (scripts/make-brand-assets.py).
  static const _icon = 'ic_notice';

  /// Behind the icon: the brand's red, as `notice_colour` in res/values/notices.xml.
  static const _colour = Color(0xFFB3050B);

  FirebaseMessaging get _google => FirebaseMessaging.instance;
  final _local =
      FlutterLocalNotificationsPlugin().resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()!;
  final _taps = StreamController<Notice>.broadcast();

  @override
  Future<void> prepare(List<NoticeChannel> channels) async {
    if (googleMessages) FirebaseMessaging.onMessageOpenedApp.listen((message) => _taps.add(noticeOf(message)));
    await _local.initialize(
      settings: const AndroidInitializationSettings(_icon),
      onDidReceiveNotificationResponse: (response) {
        final notice = Notice.fromText(response.payload);
        if (notice != null) _taps.add(notice);
      },
    );
    for (final channel in channels) {
      final ring = channel.ring;
      await _local.createNotificationChannel(AndroidNotificationChannel(
        channel.id,
        channel.name,
        description: channel.description,
        importance: channel.popsUp ? Importance.high : Importance.defaultImportance,
        sound: ring == null ? null : RawResourceAndroidNotificationSound(ring),
        // At the volume of a phone call's ring, which people turn down less than that of messages.
        audioAttributesUsage: ring == null ? AudioAttributesUsage.notification : AudioAttributesUsage.notificationRingtone,
        vibrationPattern: ring == null ? null : _longBuzz,
      ));
    }
  }

  static final _longBuzz = Int64List.fromList(const [0, 700, 300, 700, 300, 700, 300, 700]);

  @override
  Stream<String> get addresses => googleMessages ? _google.onRegistered : const Stream.empty();

  @override
  Future<void> register() async {
    if (!googleMessages) return;
    // Google's library is done before the address is here.
    await Future.wait<void>([_google.onRegistered.first, _google.register()], eagerError: true);
  }

  @override
  Future<void> unregister() async {
    if (googleMessages) await _google.unregister();
  }

  @override
  Stream<String> get endedAddresses => googleMessages ? _google.onUnregistered : const Stream.empty();

  @override
  Stream<Notice> get arrivals => googleMessages ? FirebaseMessaging.onMessage.map(noticeOf) : const Stream.empty();

  @override
  Stream<Notice> get taps => _taps.stream;

  @override
  Future<Notice?> openedBy() async {
    final launch = await _local.getNotificationAppLaunchDetails();
    if (launch?.didNotificationLaunchApp ?? false) {
      final notice = Notice.fromText(launch!.notificationResponse?.payload);
      if (notice != null) return await _lastTap.isNew(notice.id) ? notice : null;
    }
    final message = googleMessages ? await _google.getInitialMessage() : null;
    if (message == null || !await _lastTap.isNew(message.messageId)) return null;
    return noticeOf(message);
  }

  final _lastTap = LastTap(File('${Directory.systemTemp.path}/last_notice_tap'));

  @override
  Future<void> show(Notice notice, NoticeChannel channel, {Duration? goesAfter}) async {
    final tag = notice.shownAs, number = _numberOf(tag);
    if (number != _googles) await _local.cancel(id: _googles, tag: tag); // Google's older one about the same
    await _local.show(
      id: number,
      title: notice.title,
      body: notice.body,
      payload: notice.toText(),
      notificationDetails: AndroidNotificationDetails(
        channel.id,
        channel.name,
        channelDescription: channel.description,
        tag: tag,
        color: _colour,
        // Long texts can be opened out, as with Google's own.
        styleInformation: BigTextStyleInformation(notice.body),
        timeoutAfter: goesAfter?.inMilliseconds,
        // Android 7 has no channels: there the notice itself says how it sounds.
        importance: channel.popsUp ? Importance.high : Importance.defaultImportance,
        priority: channel.popsUp ? Priority.high : Priority.defaultPriority,
        sound: channel.ring == null ? null : RawResourceAndroidNotificationSound(channel.ring),
        vibrationPattern: channel.ring == null ? null : _longBuzz,
      ),
    );
  }

  @override
  Future<bool> isShowing(String tag) async => (await _local.getActiveNotifications()).any((n) => n.tag == tag);

  /// By what the phone really shows: another build of the app may have given the same tag another number.
  @override
  Future<void> clear(String tag) async {
    for (final shown in await _local.getActiveNotifications()) {
      if (shown.tag == tag) await _local.cancel(id: shown.id ?? _googles, tag: tag);
    }
  }

  @override
  Future<void> clearAll() => _local.cancelAll();

  @override
  Future<bool> allowed() async => await _local.areNotificationsEnabled() ?? false;

  @override
  Future<bool> channelOn(NoticeChannel channel) async {
    final all = await _local.getNotificationChannels() ?? const [];
    return !all.any((c) => c.id == channel.id && c.importance == Importance.none);
  }

  @override
  Future<bool> ask() async {
    final before = await _google.getNotificationSettings();
    if (before.authorizationStatus == AuthorizationStatus.deniedPermanently) return false;
    final waited = Stopwatch()..start();
    final after = await _google.requestPermission();
    if (after.authorizationStatus == AuthorizationStatus.authorized) return true;
    // Refused. Before Android 13 there is no question to put, and that answer comes at once.
    return waited.elapsed > const Duration(milliseconds: 500);
  }

  @override
  Future<void> openSettings() => _local.openAppNotificationSettings();
}

/// Android hands an app the tap that opened it once more when the phone had closed the app in the background and it is
/// opened again, from the list of recent apps or from its icon. A small file of the app's own remembers the last one, so
/// its page opens once.
class LastTap {
  LastTap(this._file);
  final File _file;

  Future<bool> isNew(String? id) async {
    if (id == null) return true;
    try {
      if (await _file.exists() && await _file.readAsString() == id) return false;
      await _file.writeAsString(id, flush: true);
    } catch (_) {
      // The phone's storage is full or can't be read: rather twice than never.
    }
    return true;
  }
}

/// Google's message, as the server filled it in (services/api/src/gudmeal_api/services/notices.py).
Notice noticeOf(RemoteMessage message) => Notice(
      kind: NoticeKind.of(message.data['kind']),
      title: message.notification?.title ?? '',
      body: message.notification?.body ?? '',
      data: {for (final e in message.data.entries) e.key: '${e.value}'},
      channel: message.notification?.android?.channelId,
      tag: message.notification?.android?.tag,
    );
