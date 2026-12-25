import 'dart:async';
import 'dart:io';

import 'package:fake_async/fake_async.dart';
import 'package:firebase_messaging/firebase_messaging.dart' show RemoteMessage;
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart' show AndroidFlutterLocalNotificationsPlugin;
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_core/src/notices_android.dart' show AndroidNoticePhone, LastTap, noticeOf;

/// Records what the server is told about phones.
class _Api extends GudMealApi {
  _Api(this._auth) : super(baseUrl: 'http://fake', token: () async => 't');
  final FakeAuthRepository _auth;
  final told = <String>[];
  Object? fails;

  /// Set: calls wait for it (a slow connection).
  Completer<void>? hold;

  Future<void> _call(String what) async {
    final who = _auth.currentUser?.uid; // the token goes along with the request
    await hold?.future;
    if (fails != null) throw fails!;
    told.add('$what for $who');
  }

  @override
  Future<void> registerPhone(String address, String app) => _call('$app at $address');
  @override
  Future<void> forgetPhone(String address) => _call('forget $address');
  @override
  Future<void> phoneProblem(String app, String reason) => _call('$app has no address, $reason,');
}

const _ada = GmUser(uid: 'ada');
const _offer = Notice(
  kind: NoticeKind.jobOffer,
  title: 'New delivery offer',
  body: 'Pickup at Suya Lane',
  data: {'assignment_id': 'a1'},
  channel: 'jobs_v1',
  tag: offerTag,
);

void main() {
  late FakeAuthRepository auth;
  late FakeNoticePhone phone;
  late _Api api;
  late PhoneNotices notices;

  /// Starts the notices of an app, with the clock in the test's hands.
  void run(
    void Function(FakeAsync clock) test, {
    GmUser? user = _ada,
    PhoneApp app = PhoneApp.rider,
    bool on = true,
    String? registered,
    Duration tellAgainAfter = const Duration(minutes: 1),
  }) =>
      fakeAsync((clock) {
        TestWidgetsFlutterBinding.ensureInitialized();
        auth = FakeAuthRepository(user);
        phone = FakeNoticePhone(on: on, registered: registered);
        api = _Api(auth);
        notices = PhoneNotices(app: app, auth: auth, api: api, phone: phone, tellAgainAfter: tellAgainAfter);
        notices.start();
        clock.flushMicrotasks();
        test(clock);
        notices.dispose();
        clock.flushTimers();
      });

  test('signed in with notices on: the channels are made first, then the server hears where to send them', () {
    run((clock) {
      expect(phone.asked, ['prepare jobs_v1 deliveries_v1 account_v1', 'register']);
      expect(api.told, ['rider at phone-1 for ada']);
      expect(notices.allowed.value, isTrue);
    });
  });

  test('the customer app has its own channels, and tells the server which app it is', () {
    run((clock) {
      expect(phone.asked.first, 'prepare orders_v1 account_v1');
      expect(api.told, ['customer at phone-1 for ada']);
    }, app: PhoneApp.customer);
  });

  test('a new address from Google is passed on; news about the sign-in token is not', () {
    run((clock) {
      auth.signInWithEmail('ada', 'long-enough'); // u-ada: another person
      clock.flushMicrotasks();
      expect(api.told, ['rider at phone-1 for ada', 'rider at phone-1 for u-ada']);
      phone.newAddress('phone-2');
      clock.flushMicrotasks();
      expect(api.told.last, 'rider at phone-2 for u-ada');
      final before = api.told.length;
      notices.refresh(); // the app comes back to the front: nothing changed
      clock.flushMicrotasks();
      expect(api.told, hasLength(before));
    });
  });

  test('coming back to the front, the app says again that the phone is here: the server may have forgotten it', () {
    void awayAndBack(FakeAsync clock) {
      for (final state in [AppLifecycleState.inactive, AppLifecycleState.resumed]) {
        WidgetsBinding.instance.handleAppLifecycleStateChanged(state);
      }
      clock.flushMicrotasks();
    }

    run((clock) {
      awayAndBack(clock);
      expect(api.told, ['rider at phone-1 for ada', 'rider at phone-1 for ada']);
      auth.signOut();
      clock.flushMicrotasks();
      expect(api.told.last, 'forget phone-1 for ada');
    }, tellAgainAfter: Duration.zero);

    run((clock) {
      awayAndBack(clock);
      expect(api.told, hasLength(1), reason: 'said a moment ago');
    });
  });

  test('with notices off nobody hears about the phone; once they are on, the server does', () {
    run((clock) {
      expect(api.told, isEmpty);
      expect(phone.asked, isNot(contains('register')));
      expect(notices.allowed.value, isFalse);
      phone.answer = true;
      notices.ask();
      clock.flushMicrotasks();
      expect(notices.allowed.value, isTrue);
      expect(api.told, ['rider at phone-1 for ada']);
    }, on: false);
  });

  test('going online does not wait for Google, and a phone without an address says so', () {
    run((clock) {
      phone.answer = true;
      phone.hold = Completer<void>(); // Google does not answer
      var asked = false;
      notices.ask().then((_) => asked = true);
      clock.flushMicrotasks();
      expect(asked, isTrue);
      expect(notices.allowed.value, isTrue);
      expect(notices.unreachable.value, isFalse, reason: 'not known yet');
      clock.elapse(const Duration(minutes: 1));
      expect(notices.unreachable.value, isTrue);
      phone.hold!.complete();
      notices.refresh();
      clock.flushMicrotasks();
      expect(notices.unreachable.value, isFalse);
      expect(api.told.last, 'rider at phone-1 for ada');
    }, on: false);
  });

  test('switched off in the phone settings: the server forgets the phone, and Google stops', () {
    run((clock) {
      phone.on = false;
      notices.refresh();
      clock.flushMicrotasks();
      expect(api.told.last, 'forget phone-1 for ada');
      expect(phone.asked.last, 'unregister');
      expect(notices.allowed.value, isFalse);
      phone.on = true;
      notices.refresh();
      clock.flushMicrotasks();
      expect(api.told.last, 'rider at phone-1 for ada');
    });
  });

  test('switched off while the app was closed: the server hears of it when the app is opened', () {
    run((clock) {
      expect(phone.asked, ['prepare jobs_v1 deliveries_v1 account_v1', 'unregister']);
      expect(api.told, ['forget phone-1 for ada']);
      notices.refresh();
      clock.flushMicrotasks();
      expect(api.told, hasLength(1), reason: 'once is enough');
      phone.on = true;
      notices.refresh();
      clock.flushMicrotasks();
      expect(api.told, ['forget phone-1 for ada', 'rider at phone-1 for ada']);
    }, on: false, registered: 'phone-1');
  });

  test('switched off without a connection: the server hears of it later', () {
    run((clock) {
      api.fails = Exception('no connection');
      phone.on = false;
      notices.refresh();
      clock.flushMicrotasks();
      expect(api.told, ['rider at phone-1 for ada']);
      api.fails = null;
      clock.elapse(const Duration(seconds: 16));
      expect(api.told.last, 'forget phone-1 for ada');
    });
  });

  test("Google's library repeats an address that was ended: the app registers again all the same", () {
    run((clock) {
      phone.newAddress('phone-1'); // what it last said before the app was opened again
      clock.flushMicrotasks();
      expect(api.told, isEmpty);
      auth.signInWithEmail('obi', 'long-enough');
      clock.flushMicrotasks();
      expect(phone.asked.last, 'register');
      expect(api.told, ['rider at phone-1 for u-obi']);
    }, user: null);
  });

  test('only the channel for new jobs switched off: the rider is told, other notices still come', () {
    run((clock) {
      phone.silenced.add('jobs_v1');
      notices.refresh();
      clock.flushMicrotasks();
      expect(notices.allowed.value, isFalse);
      expect(api.told, ['rider at phone-1 for ada']);
    });
  });

  test('signing out: the server forgets the phone while it still knows who asks, and Google stops a little later', () {
    run((clock) {
      phone.showByItself(_offer);
      auth.signOut();
      clock.flushMicrotasks();
      expect(auth.currentUser, isNull);
      expect(api.told, ['rider at phone-1 for ada', 'forget phone-1 for ada']);
      expect(phone.showing, isEmpty, reason: 'the news of whoever left');
      expect(phone.asked, isNot(contains('unregister')));
      clock.elapse(const Duration(seconds: 11));
      expect(phone.asked.last, 'unregister');
      auth.signInWithEmail('obi', 'long-enough');
      clock.flushMicrotasks();
      expect(api.told.last, 'rider at phone-1 for u-obi');
    });
  });

  test('signing out without a connection does not keep anybody waiting for long', () {
    run((clock) {
      api.hold = Completer();
      auth.signOut();
      clock.elapse(const Duration(seconds: 2));
      expect(auth.currentUser, isNotNull);
      clock.elapse(const Duration(seconds: 2));
      expect(auth.currentUser, isNull);
      clock.elapse(const Duration(seconds: 11));
      expect(phone.asked.last, 'unregister', reason: 'the server could not be told, so Google is');
    });
  });

  test('signed out without a connection: Google is told once there is one, and then it is quiet', () {
    run((clock) {
      phone.address = null;
      auth.signOut();
      clock.elapse(const Duration(seconds: 20));
      expect(phone.asked.last, 'unregister');
      expect(phone.registered, 'phone-1');
      phone.address = 'phone-1';
      clock.elapse(const Duration(seconds: 16));
      expect(phone.registered, isNull);
      final before = phone.asked.length;
      clock.elapse(const Duration(hours: 1));
      expect(phone.asked, hasLength(before));
    });
  });

  test("Google's service on the phone does not answer: asked again after a while", () {
    run((clock) {
      phone.hold = Completer();
      phone.on = true;
      notices.refresh();
      clock.elapse(const Duration(seconds: 50));
      expect(phone.asked.where((a) => a == 'register'), hasLength(1));
      phone.hold = null;
      clock.elapse(const Duration(seconds: 30));
      expect(phone.asked.where((a) => a == 'register'), hasLength(2));
      expect(api.told, [contains('TimeoutException'), 'rider at phone-1 for ada']);
    }, on: false);
  });

  test('an address that Google ended while it is in use: registered again', () {
    run((clock) {
      phone.end();
      clock.flushMicrotasks();
      expect(phone.registered, 'phone-1');
      expect(api.told, ['rider at phone-1 for ada', 'rider at phone-1 for ada']);
    });
  });

  test('news of the sign-in token while signing out does not bring the phone back', () {
    run((clock) {
      api.hold = Completer();
      auth.signOut();
      clock.flushMicrotasks();
      notices.refresh();
      clock.flushMicrotasks();
      api.hold!.complete();
      clock.flushMicrotasks();
      expect(api.told, ['rider at phone-1 for ada', 'forget phone-1 for ada']);
    });
  });

  test('the customer app: the guest who takes over gets the phone at once, and Google never stops', () {
    run((clock) {
      auth.signOut();
      clock.flushMicrotasks();
      auth.signInAnonymously();
      clock.flushMicrotasks();
      expect(api.told, ['customer at phone-1 for ada', 'forget phone-1 for ada', 'customer at phone-1 for guest-1']);
      clock.elapse(const Duration(seconds: 30));
      expect(phone.asked, isNot(contains('unregister')));
      // Saving the guest's account keeps the same person: nothing to say, and their notices stay.
      phone.showByItself(const Notice(kind: NoticeKind.order, tag: 'order-o1'));
      auth.linkWithGoogle();
      clock.flushMicrotasks();
      expect(api.told, hasLength(3));
      expect(phone.showing, isNotEmpty);
    }, app: PhoneApp.customer);
  });

  test('somebody else signs in while the server is still hearing about the first: the last word is about them', () {
    run((clock) {
      api.hold = Completer();
      phone.newAddress('phone-2');
      clock.flushMicrotasks(); // "phone-2 is ada's" is on its way
      auth.signInWithEmail('obi', 'long-enough');
      clock.flushMicrotasks();
      api.hold!.complete();
      api.hold = null;
      clock.flushMicrotasks();
      expect(api.told, ['rider at phone-1 for ada', 'rider at phone-2 for ada', 'rider at phone-2 for u-obi']);
    });
  });

  test('no connection: tried again later, and at once when the app is opened again', () {
    run((clock) {
      api.fails = ApiException(0, 'network_error', 'offline');
      phone.newAddress('phone-2');
      clock.flushMicrotasks();
      api.fails = null;
      clock.elapse(const Duration(seconds: 14));
      expect(api.told, hasLength(1));
      clock.elapse(const Duration(seconds: 2));
      expect(api.told.last, 'rider at phone-2 for ada');

      api.fails = ApiException(0, 'network_error', 'offline');
      phone.newAddress('phone-3');
      clock.flushMicrotasks();
      api.fails = null;
      notices.refresh();
      clock.flushMicrotasks();
      expect(api.told.last, 'rider at phone-3 for ada');
    });
  });

  test("a phone without Google's services: tried a few times, then not until the app is opened again", () {
    run((clock) {
      phone
        ..address = null
        ..on = false;
      notices.refresh();
      clock.flushMicrotasks();
      phone.on = true;
      phone.asked.clear();
      notices.refresh();
      clock.elapse(const Duration(hours: 12));
      expect(phone.asked.where((a) => a == 'register'), hasLength(9));
      notices.refresh();
      clock.flushMicrotasks();
      expect(phone.asked.where((a) => a == 'register'), hasLength(10));
      expect(api.told.skip(1), ['rider has no address, Exception: SERVICE_NOT_AVAILABLE, for ada'], reason: 'once');
    });
  });

  test('the server hears why a phone cannot register as soon as it can be reached itself', () {
    run((clock) {
      api.fails = ApiException(0, 'network_error', 'offline');
      phone
        ..address = null
        ..end();
      clock.flushMicrotasks();
      expect(api.told, ['rider at phone-1 for ada']);
      api.fails = null;
      clock.elapse(const Duration(seconds: 16));
      expect(api.told.last, 'rider has no address, Exception: SERVICE_NOT_AVAILABLE, for ada');
    });
  });

  test('"Turn on" opens the settings when the phone does not ask any more, and not right after a no', () {
    run((clock) {
      phone.answer = false;
      notices.turnOn();
      clock.flushMicrotasks();
      expect(phone.asked, contains('ask'));
      expect(phone.asked, isNot(contains('settings')));
      phone.answer = null; // Android asks twice at most
      notices.turnOn();
      clock.flushMicrotasks();
      expect(phone.asked.last, 'settings');
    }, on: false);
  });

  test('a rider who said no is not sent to the settings for going online', () {
    run((clock) {
      notices.ask();
      clock.flushMicrotasks();
      expect(phone.asked, contains('ask'));
      expect(phone.asked, isNot(contains('settings')));
    }, on: false);
  });

  test('a tap is handed over once, also the one that opened the app', () {
    fakeAsync((clock) {
      TestWidgetsFlutterBinding.ensureInitialized();
      auth = FakeAuthRepository(_ada);
      phone = FakeNoticePhone(opener: _offer);
      notices = PhoneNotices(app: PhoneApp.rider, auth: auth, api: _Api(auth), phone: phone)..start();
      clock.flushMicrotasks();
      expect(notices.take()?.assignmentId, 'a1');
      expect(notices.take(), isNull);
      phone.tap(const Notice(kind: NoticeKind.job, data: {'order_id': 'o1'}));
      expect(notices.take()?.orderId, 'o1');
      notices.dispose();
    });
  });

  test('the tap that opened the app does so once, also when Android hands it over again', () async {
    final folder = await Directory.systemTemp.createTemp('last_tap');
    addTearDown(() => folder.delete(recursive: true));
    LastTap app() => LastTap(File('${folder.path}/tap')); // each time the app starts
    expect(await app().isNew('0:1'), isTrue);
    expect(await app().isNew('0:1'), isFalse);
    expect(await app().isNew('0:2'), isTrue);
    expect(await app().isNew(null), isTrue);
    expect(await LastTap(File('${folder.path}/no/such/folder/tap')).isNew('0:1'), isTrue, reason: 'rather twice than never');
  });

  test("a tap on the app's own notice opens it once too: later its icon starts the app with the old tap", () async {
    TestWidgetsFlutterBinding.ensureInitialized();
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    const plugin = MethodChannel('dexterous.com/flutter/local_notifications');
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    var tapped = _offer;
    messenger.setMockMethodCallHandler(plugin, (call) async {
      expect(call.method, 'getNotificationAppLaunchDetails');
      return {
        'notificationLaunchedApp': true,
        'notificationResponse': {'notificationId': 0, 'notificationResponseType': 0, 'payload': tapped.toText()},
      };
    });
    addTearDown(() => messenger.setMockMethodCallHandler(plugin, null));
    final folder = await Directory.systemTemp.createTemp('last_tap');
    addTearDown(() => folder.delete(recursive: true));
    Future<Notice?> start() => IOOverrides.runZoned(
          () => AndroidNoticePhone(googleMessages: false).openedBy(),
          getSystemTempDirectory: () => folder,
        );
    expect((await start())?.assignmentId, 'a1');
    expect(await start(), isNull);
    tapped = const Notice(kind: NoticeKind.jobOffer, data: {'assignment_id': 'a2'}, tag: offerTag);
    expect((await start())?.assignmentId, 'a2');
  });

  test('notices that stand side by side open their own pages, and one is taken off whoever showed it', () async {
    // Android keeps one thing to open per number: with the same number for all, the older notice opened the newer's page.
    TestWidgetsFlutterBinding.ensureInitialized();
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    const plugin = MethodChannel('dexterous.com/flutter/local_notifications');
    final onPhone = <(int, String)>{(0, 'order-o1'), (0, offerTag), (0, 'support')}; // Google's
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(plugin, (call) async {
      final arguments = call.arguments as Map?;
      switch (call.method) {
        case 'show':
          onPhone.add((arguments!['id'] as int, (arguments['platformSpecifics'] as Map)['tag'] as String));
        case 'cancel':
          onPhone.remove((arguments!['id'] as int, arguments['tag'] as String));
        case 'getActiveNotifications':
          return [for (final (id, tag) in onPhone) {'id': id, 'tag': tag}];
      }
      return null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(plugin, null));

    final here = AndroidNoticePhone(googleMessages: false);
    final channel = channelsOf(PhoneApp.customer).first;
    for (final id in ['o1', 'o2']) {
      await here.show(Notice(kind: NoticeKind.order, title: 'Order accepted', data: {'order_id': id}, tag: 'order-$id'), channel);
    }
    await here.show(_offer, channelsOf(PhoneApp.rider).first);
    int numberOf(String tag) => onPhone.where((n) => n.$2 == tag).single.$1; // one each: Google's older one went
    expect({numberOf('order-o1'), numberOf('order-o2'), 0}, hasLength(3));
    expect(numberOf(offerTag), 0, reason: "the ring for a job and Google's replace each other");

    onPhone.add((0, 'order-o1')); // a later one from Google stands beside it
    await here.clear('order-o1');
    expect(onPhone.map((n) => n.$2), unorderedEquals(['order-o2', offerTag, 'support']));
  });

  test("Google's message becomes the notice the server meant", () {
    // As Android hands it over (RemoteMessage.fromMap), with the fields FcmSender fills in.
    final notice = noticeOf(RemoteMessage.fromMap({
      'messageId': '0:1',
      'data': {'kind': 'order', 'order_id': 'o1', 'status': 'delivered', 'note_id': 'n1'},
      'notification': {
        'title': 'Delivered',
        'body': 'Enjoy your meal from Suya Lane!',
        'android': {'channelId': 'orders_v1', 'tag': 'order-o1'},
      },
    }));
    expect((notice.kind, notice.title, notice.body), (NoticeKind.order, 'Delivered', 'Enjoy your meal from Suya Lane!'));
    expect((notice.orderId, notice.channel, notice.tag, notice.shownAs), ('o1', 'orders_v1', 'order-o1', 'order-o1'));
  });

  test('a notice of the app itself survives being a text, and strange texts are nothing', () {
    final back = Notice.fromText(_offer.toText())!;
    expect((back.kind, back.title, back.body, back.channel, back.tag),
        (_offer.kind, _offer.title, _offer.body, _offer.channel, _offer.tag));
    expect(back.data, _offer.data);
    for (final text in [null, '', 'tel:112', '[]', '{"kind": 3}']) {
      expect(Notice.fromText(text)?.kind ?? NoticeKind.unknown, NoticeKind.unknown, reason: '$text');
    }
    expect(NoticeKind.of('loyalty_card'), NoticeKind.unknown, reason: 'from a newer server');
  });

  test('two notices without a tag do not replace each other', () {
    const first = Notice(kind: NoticeKind.rewards, data: {'note_id': 'n1'});
    const second = Notice(kind: NoticeKind.rewards, data: {'note_id': 'n2'});
    expect(first.shownAs, isNot(second.shownAs));
  });

  test('an unknown channel falls back to the last one, and a failing phone breaks nothing', () async {
    TestWidgetsFlutterBinding.ensureInitialized();
    auth = FakeAuthRepository(_ada);
    phone = FakeNoticePhone()..silenced.add('account_v1');
    notices = PhoneNotices(app: PhoneApp.rider, auth: auth, api: _Api(auth), phone: phone);
    await notices.show(const Notice(kind: NoticeKind.unknown, channel: 'jobs_v9'));
    expect(phone.shown, isEmpty, reason: 'account_v1 is silenced');
    await notices.show(const Notice(kind: NoticeKind.job, channel: 'deliveries_v1'));
    expect(phone.shown, hasLength(1));
  });

  test('without a phone to show them (browser builds) everything is quiet', () async {
    final none = PhoneNotices.none(PhoneApp.customer);
    await none.start();
    await none.ask();
    await none.turnOn();
    await none.show(_offer);
    expect(await none.isShowing(offerTag), isFalse);
    expect(none.allowed.value, isNull);
    expect(await none.arrivals.isEmpty, isTrue);
    none.dispose();
  });

  testWidgets('in front: also with the phone panel pulled over the app, not in the background', (tester) async {
    final none = PhoneNotices.none(PhoneApp.rider);
    void go(AppLifecycleState state) => tester.binding.handleAppLifecycleStateChanged(state);
    expect(none.inFront, isTrue);
    go(AppLifecycleState.inactive);
    expect(none.inFront, isTrue);
    go(AppLifecycleState.hidden);
    expect(none.inFront, isFalse);
    go(AppLifecycleState.paused);
    expect(none.inFront, isFalse);
    go(AppLifecycleState.hidden);
    go(AppLifecycleState.inactive);
    go(AppLifecycleState.resumed);
    expect(none.inFront, isTrue);
  });
}
