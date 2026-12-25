/// Phone notices, as both apps use them (docs/adr/0037-phone-notices.md): what a notice is about, how it sounds, and
/// [PhoneNotices], which tells the server where to send them. The server's side of the same lists is
/// services/api/src/gudmeal_api/domain/notices.py; its tests/unit/test_notices.py compares the two.
///
/// "Notices" in the code, "notifications" on the screen: that is the word phones use.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/widgets.dart';

import 'api_client.dart';
import 'auth.dart';
import 'config.dart';
import 'notices_platform.dart';

/// Which app this is, as the server knows it.
enum PhoneApp { customer, rider }

/// What a notice is about. The app opens the page that belongs to it.
enum NoticeKind {
  order('order'),
  groupOrder('group_order'),
  wallet('wallet'),
  plus('plus'),
  rewards('rewards'),
  support('support'),
  application('application'),
  business('business'),
  jobOffer('job_offer'),
  job('job'),
  riderBank('rider_bank'),
  riderPayout('rider_payout'),
  riderKyc('rider_kyc'),

  /// From a newer server than this version of the app.
  unknown('');

  const NoticeKind(this.wire);

  /// Its name in the messages from the server.
  final String wire;

  static NoticeKind of(Object? wire) => values.firstWhere((kind) => kind.wire == wire, orElse: () => unknown);
}

/// A sort of notice in the phone's settings, where people can silence each one. The phone keeps the sound and the
/// importance a channel was first made with, so a change needs a new id (`…_v2`), here and on the server.
class NoticeChannel {
  const NoticeChannel(this.id, this.name, this.description, {this.popsUp = false, this.ring});
  final String id;
  final String name;
  final String description;

  /// Shows over whatever is on the screen, with a sound.
  final bool popsUp;

  /// A sound of its own (`res/raw` in the app), which also vibrates for longer.
  final String? ring;
}

const ordersChannel = NoticeChannel('orders_v1', 'Your orders', 'What happens with your orders and group orders', popsUp: true);
const jobsChannel = NoticeChannel('jobs_v1', 'New jobs', 'Rings when a delivery is offered to you', popsUp: true, ring: 'new_job');
const deliveriesChannel =
    NoticeChannel('deliveries_v1', 'Your deliveries', 'Changes to the deliveries you have', popsUp: true);
const customerAccountChannel =
    NoticeChannel('account_v1', 'Your account', 'Refunds, wallet, points, Plus and answers from customer care');
const riderAccountChannel =
    NoticeChannel('account_v1', 'Your account', 'Payouts, your KYC and answers from customer care');

/// The channels of an app, the one it is mostly there for first.
List<NoticeChannel> channelsOf(PhoneApp app) => switch (app) {
      PhoneApp.customer => const [ordersChannel, customerAccountChannel],
      PhoneApp.rider => const [jobsChannel, deliveriesChannel, riderAccountChannel],
    };

/// The tag of a rider's offer notices: a newer offer takes the older one's place on the phone.
const offerTag = 'offer';

@immutable
class Notice {
  const Notice({required this.kind, this.title = '', this.body = '', this.data = const {}, this.channel, this.tag});

  final NoticeKind kind;
  final String title;
  final String body;
  final Map<String, String> data;

  /// The id of the channel the server chose.
  final String? channel;

  /// A newer notice with the same tag takes the older one's place on the phone.
  final String? tag;

  String? get orderId => data['order_id'];
  String? get groupOrderId => data['group_order_id'];
  String? get assignmentId => data['assignment_id'];

  /// What tells it from every other notice, if anything does.
  String? get id => data['note_id'] ?? assignmentId;

  /// The tag it is shown under: notices the server gave none do not replace each other.
  String get shownAs => tag ?? 'note-${data['note_id'] ?? identityHashCode(this)}';

  /// As text, which the phone hands back when a notice the app itself showed is tapped.
  String toText() =>
      jsonEncode({'kind': kind.wire, 'title': title, 'body': body, 'data': data, 'channel': channel, 'tag': tag});

  static Notice? fromText(String? text) {
    try {
      final j = jsonDecode(text!) as Map<String, dynamic>;
      return Notice(
        kind: NoticeKind.of(j['kind']),
        title: '${j['title'] ?? ''}',
        body: '${j['body'] ?? ''}',
        data: {for (final e in (j['data'] as Map? ?? const {}).entries) '${e.key}': '${e.value}'},
        channel: j['channel'] as String?,
        tag: j['tag'] as String?,
      );
    } catch (_) {
      return null; // not one of ours
    }
  }
}

/// What a phone does for notices. Android's is `AndroidNoticePhone` (notices_android.dart); browser builds have none.
abstract class NoticePhone {
  /// Makes the channels and starts listening; before anything else.
  Future<void> prepare(List<NoticeChannel> channels);

  /// The address Google delivers this installed app's messages to: its Firebase installation ID. It comes after each
  /// [register], and again whenever Google changes it.
  Stream<String> get addresses;

  /// Done once the address has come.
  Future<void> register();

  /// Google stops delivering to this phone, whatever the server still sends.
  Future<void> unregister();

  /// The address that [unregister] ended, also one from an earlier time the app ran; nothing when there was none.
  Stream<String> get endedAddresses;

  /// Messages that came while the app was on the screen: the phone shows nothing for those by itself.
  Stream<Notice> get arrivals;

  /// Notices tapped while the app was running.
  Stream<Notice> get taps;

  /// The notice whose tap opened the app.
  Future<Notice?> openedBy();

  Future<void> show(Notice notice, NoticeChannel channel, {Duration? goesAfter});
  Future<bool> isShowing(String tag);
  Future<void> clear(String tag);
  Future<void> clearAll();

  /// Whether the phone shows this app's notices at all, and those of one channel.
  Future<bool> allowed();
  Future<bool> channelOn(NoticeChannel channel);

  /// Puts the phone's own question. False when it was not shown: Android asks twice at most, and before version 13
  /// never.
  Future<bool> ask();

  /// The phone's settings page for this app's notices.
  Future<void> openSettings();
}

/// Keeps this phone and the server agreed on who is told what here. It lives above the app's `PerUserScope`, so it
/// is still there when one person signs out and another signs in.
///
/// The server hears about the phone only while someone is signed in and the phone shows this app's notices; when
/// that person signs out, or switches notices off, it is told to forget it. A phone belongs to whoever is signed in
/// on it, so nobody gets the news of the person before them.
class PhoneNotices {
  PhoneNotices({
    required this.app,
    required AuthRepository this._auth,
    required GudMealApi this._api,
    required NoticePhone this._phone,
    this.partingAfter = const Duration(seconds: 10),
    this.tellAgainAfter = const Duration(minutes: 1),
    this.retryAfter = const [Duration(seconds: 15), Duration(minutes: 1), Duration(minutes: 5), Duration(minutes: 15)],
  });

  /// The app's own, made in `main()`.
  factory PhoneNotices.of(PhoneApp app, {required AuthRepository auth, required AppConfig config}) {
    final phone = noticePhone(googleMessages: !config.useEmulators);
    if (phone == null) return PhoneNotices.none(app);
    final api = GudMealApi(baseUrl: config.apiUrl, token: auth.idToken, recheck: auth.recheckSession);
    return PhoneNotices(app: app, auth: auth, api: api, phone: phone);
  }

  /// Where there are no notices: browser builds, and tests that are about something else.
  PhoneNotices.none(this.app)
      : _auth = null,
        _api = null,
        _phone = null,
        partingAfter = Duration.zero,
        tellAgainAfter = Duration.zero,
        retryAfter = const [];

  final PhoneApp app;
  final AuthRepository? _auth;
  final GudMealApi? _api;
  final NoticePhone? _phone;

  /// How long nobody may be signed in before Google is told to stop: the customer app signs a guest in at once.
  final Duration partingAfter;

  /// The server forgets a phone that Google calls gone, and Google also says that of some that are there. So an app that
  /// comes back to the front says again that it is here, unless it did less than this ago.
  final Duration tellAgainAfter;

  /// Waits before trying again when the phone or the server could not be reached.
  final List<Duration> retryAfter;

  /// How long Google's service on the phone may take to answer; its library waits for ever.
  static const _patience = Duration(minutes: 1);

  /// Whether this phone shows the notices this app is mostly there for; null when not known yet, or where there are
  /// none.
  final allowed = ValueNotifier<bool?>(null);

  /// Notices are on, but Google gave this phone no address: nothing it sends can arrive.
  final unreachable = ValueNotifier<bool>(false);

  /// The notice that was tapped, until its page was opened ([take]).
  final tapped = ValueNotifier<Notice?>(null);

  /// Messages that came while the app was on the screen.
  Stream<Notice> get arrivals => _phone?.arrivals ?? const Stream.empty();

  final _subs = <StreamSubscription<Object?>>[];
  AppLifecycleListener? _lifecycle;
  Timer? _retry, _parting;
  int _tries = 0;
  bool _ready = false, _busy = false, _again = false, _partNow = false, _reported = false;

  /// With Google. Not known at first: perhaps still from the last time the app ran.
  bool? _registered;
  String? _address;
  String? _ended; // Google stopped delivering here; the server may still have it
  ({String uid, String address})? _told; // what the server knows of this phone
  DateTime? _toldAt;
  String? _uid;
  String? _leaving; // the person who is signing out right now

  /// Called once, in `main()`.
  Future<void> start() async {
    final phone = _phone, auth = _auth;
    if (phone == null || auth == null) return;
    // Before `register()`: the address comes right after it.
    _subs
      ..add(phone.addresses.listen((address) {
        _address = address;
        _told = null; // said again each time, so the server knows the phone is still in use
        _settle();
      }))
      ..add(phone.endedAddresses.listen((address) {
        _ended = address;
        if (address == _address) _registered = false; // ended late, when it was in use again
        _settle();
      }))
      ..add(phone.taps.listen((notice) => tapped.value = notice));
    try {
      await phone.prepare(channelsOf(app));
      final opener = await phone.openedBy();
      if (opener != null) tapped.value = opener;
    } catch (e) {
      debugPrint('Notices are not available: $e');
      return;
    }
    _ready = true;
    _uid = auth.currentUser?.uid;
    auth.beforeSignOut = leaving;
    _lifecycle = AppLifecycleListener(onResume: refresh); // back from the phone's settings, perhaps
    _subs.add(auth.authStateChanges().listen((user) => _changed(user?.uid)));
    unawaited(_settle());
  }

  void dispose() {
    for (final sub in _subs) {
      sub.cancel();
    }
    _lifecycle?.dispose();
    _retry?.cancel();
    _parting?.cancel();
  }

  void _changed(String? uid) {
    if (uid != _leaving) _leaving = null;
    if (_uid != null && uid != _uid) unawaited(_quietly(() => _phone!.clearAll())); // the news of who left
    _uid = uid;
    _settle();
  }

  /// Looks again at whether notices are on, and tells the server if that changed.
  Future<void> refresh() {
    _tries = 0;
    return _settle();
  }

  /// One thing at a time, and the last look is always at how things are now: two calls to the server that cross
  /// could leave the phone with the wrong person.
  Future<void> _settle() async {
    if (!_ready) return;
    _again = true;
    if (_busy) return;
    _busy = true;
    try {
      while (_again) {
        _again = false;
        try {
          await _step();
          _retry?.cancel();
          _tries = 0;
        } catch (e) {
          if (!_again) _tryLater(); // otherwise the next look, right now, decides
        }
      }
    } finally {
      _busy = false;
    }
  }

  Future<void> _step() async {
    final phone = _phone!, api = _api!;
    final on = await phone.allowed();
    allowed.value = on && await phone.channelOn(channelsOf(app).first);
    final uid = _auth!.currentUser?.uid;
    if (uid == null) {
      if (_partNow) {
        await _part();
        _partNow = false;
      } else if (_registered != false && !(_parting?.isActive ?? false)) {
        _parting = Timer(partingAfter, () {
          _partNow = true;
          _settle();
        });
      }
      return;
    }
    _parting?.cancel();
    _partNow = false;
    if (uid == _leaving) return;
    if (on) {
      _ended = null; // in use again, or about to be
      final address = _address;
      // Always once each time the app runs: the library may first repeat an address that was ended since.
      if (address == null || _registered != true) {
        _registered = null; // whatever comes of it
        try {
          await phone.register().timeout(_patience); // answers through `addresses`
        } catch (e) {
          unreachable.value = true;
          unawaited(_report('$e'));
          rethrow;
        }
        unreachable.value = false;
        _registered = true;
      } else if (_told != (uid: uid, address: address) || _longAgo(_toldAt!)) {
        await api.registerPhone(address, app.name);
        _told = (uid: uid, address: address);
        _toldAt = DateTime.now();
        if (_auth.currentUser?.uid != uid) _again = true;
      }
      return;
    }
    // Switched off, perhaps while the app was closed: then only Google's library still knows the address.
    await _part();
    final ended = _ended;
    if (ended != null) {
      await api.forgetPhone(ended);
      if (_ended == ended) _ended = null;
    }
  }

  /// `abs`: a phone's clock can also be set back.
  bool _longAgo(DateTime told) => DateTime.now().difference(told).abs() >= tellAgainAfter;

  Future<void> _part() async {
    _told = null;
    _address = null;
    if (_registered == false) return;
    await _phone!.unregister().timeout(_patience); // answers through `endedAddresses`, on a phone that was registered
    _registered = false;
  }

  /// Once each time the app runs: people do not notice what does not come, so our log is where it shows.
  Future<void> _report(String reason) => _quietly(() async {
        if (_reported) return;
        await _api!.phoneProblem(app.name, reason);
        _reported = true;
      });

  void _tryLater() {
    if (_tries >= 8 || retryAfter.isEmpty) return; // until the app is opened again
    _retry?.cancel();
    _retry = Timer(retryAfter[min(_tries++, retryAfter.length - 1)], _settle);
  }

  /// Before someone signs out, while the server still knows them: no more of their notices to this phone. Signing out
  /// does not wait long for it: without a connection, Google is told a little later.
  Future<void> leaving() async {
    _leaving = _auth?.currentUser?.uid;
    final told = _told;
    if (told == null) return;
    _told = null;
    await _quietly(() => _api!.forgetPhone(told.address).timeout(const Duration(seconds: 3)));
  }

  /// Whether the app is on the screen, also with the phone's own panel pulled over it. The phone shows no notices by
  /// itself then.
  bool get inFront => switch (WidgetsBinding.instance.lifecycleState) {
        null || AppLifecycleState.resumed || AppLifecycleState.inactive => true,
        _ => false,
      };

  /// Hands over the tapped notice, once.
  Notice? take() {
    final notice = tapped.value;
    tapped.value = null;
    return notice;
  }

  /// Shows a notice from the app itself: for what came while it was on the screen, or what only the app knows.
  /// [goesAfter]: takes it away again after that long.
  Future<void> show(Notice notice, {Duration? goesAfter}) => _quietly(() async {
        final channels = channelsOf(app);
        final channel = channels.where((c) => c.id == notice.channel).firstOrNull ?? channels.last;
        await _phone?.show(notice, channel, goesAfter: goesAfter);
      });

  Future<bool> isShowing(String tag) async {
    try {
      return await _phone?.isShowing(tag) ?? false;
    } catch (_) {
      return false;
    }
  }

  Future<void> clear(String tag) => _quietly(() async => _phone?.clear(tag));

  /// Lets the phone ask whether this app may show notices, at a moment where it is clear why. A no keeps nobody from
  /// anything, nor does a slow connection: telling Google and the server goes on by itself.
  Future<void> ask() => _quietly(() async {
        final phone = _phone;
        if (phone == null || !_ready || await phone.allowed()) return;
        await phone.ask().timeout(const Duration(minutes: 1), onTimeout: () => true); // left unanswered
        unawaited(refresh());
      });

  /// "Turn on notifications": the phone's question, or its settings when it will not ask (again).
  Future<void> turnOn() => _quietly(() async {
        final phone = _phone;
        if (phone == null || !_ready) return;
        if (await phone.allowed() || !await phone.ask()) await phone.openSettings();
        unawaited(refresh());
      });

  /// The phone's settings page for this app, where each channel has its own switch.
  Future<void> openSettings() => _quietly(() async => _phone?.openSettings());

  /// Notices are an extra: nothing in the app fails because one did.
  static Future<void> _quietly(Future<void> Function() run) async {
    try {
      await run();
    } catch (e) {
      debugPrint('Notice: $e');
    }
  }
}

/// A phone for tests: records what it was asked, and plays what a phone sends.
class FakeNoticePhone implements NoticePhone {
  FakeNoticePhone({this.on = true, this.opener, this.registered});

  /// Whether notices are on; [answer] is what the user says when asked, null for a phone that does not ask.
  bool on;
  bool? answer;
  final silenced = <String>{}; // channel ids
  Notice? opener;

  /// The address the next [register] gives; null: Google cannot be reached.
  String? address = 'phone-1';

  /// Google does not answer until this completes.
  Completer<void>? hold;

  /// The address registered with Google, perhaps from an earlier time the app ran.
  String? registered;
  final asked = <String>[];
  final showing = <String, Notice>{};
  final shown = <Notice>[];
  final goesAfter = <String, Duration?>{}; // by tag

  final _addresses = StreamController<String>.broadcast(sync: true);
  final _ended = StreamController<String>.broadcast(sync: true);
  final _arrivals = StreamController<Notice>.broadcast(sync: true);
  final _taps = StreamController<Notice>.broadcast(sync: true);

  void newAddress(String value) => _addresses.add(address = value);

  /// Google stops delivering to the address.
  void end() {
    final ended = registered;
    registered = null;
    if (ended != null) _ended.add(ended);
  }

  /// A message with the app on the screen.
  void arrive(Notice notice) => _arrivals.add(notice);

  /// A message with the app in the background: the phone shows it by itself.
  void showByItself(Notice notice) => showing[notice.shownAs] = notice;

  /// A tap also takes the notice away.
  void tap(Notice notice) {
    showing.remove(notice.shownAs);
    _taps.add(notice);
  }

  @override
  Future<void> prepare(List<NoticeChannel> channels) async => asked.add('prepare ${channels.map((c) => c.id).join(' ')}');

  @override
  Stream<String> get addresses => _addresses.stream;

  @override
  Future<void> register() async {
    asked.add('register');
    _addresses.add(registered = await _reached());
  }

  Future<String> _reached() async {
    if (hold != null) await hold!.future;
    return address ?? (throw Exception('SERVICE_NOT_AVAILABLE'));
  }

  @override
  Stream<String> get endedAddresses => _ended.stream;

  @override
  Future<void> unregister() async {
    asked.add('unregister');
    await _reached();
    end();
  }

  @override
  Stream<Notice> get arrivals => _arrivals.stream;
  @override
  Stream<Notice> get taps => _taps.stream;
  @override
  Future<Notice?> openedBy() async => opener;

  @override
  Future<void> show(Notice notice, NoticeChannel channel, {Duration? goesAfter}) async {
    if (!on || silenced.contains(channel.id)) return;
    showing[notice.shownAs] = notice;
    shown.add(notice);
    this.goesAfter[notice.shownAs] = goesAfter;
  }

  @override
  Future<bool> isShowing(String tag) async => showing.containsKey(tag);
  @override
  Future<void> clear(String tag) async => showing.remove(tag);
  @override
  Future<void> clearAll() async => showing.clear();

  @override
  Future<bool> allowed() async => on;
  @override
  Future<bool> channelOn(NoticeChannel channel) async => !silenced.contains(channel.id);

  @override
  Future<bool> ask() async {
    asked.add('ask');
    final said = answer;
    if (said == null) return false;
    on = said;
    return true;
  }

  @override
  Future<void> openSettings() async => asked.add('settings');
}
