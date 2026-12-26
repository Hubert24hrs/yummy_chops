import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart' show PlatformException;
import 'package:geolocator/geolocator.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

final configProvider = Provider<AppConfig>((ref) => AppConfig.fromEnvironment());
final authRepositoryProvider = Provider<AuthRepository>((ref) => throw UnimplementedError('override in main'));
final authStateProvider = StreamProvider<GmUser?>((ref) => ref.watch(authRepositoryProvider).authStateChanges());

/// Who is signed in (null for nobody). Until the first sign-in news arrives, it is who the app already knows.
final signedInUidProvider = Provider<String?>((ref) {
  final auth = ref.watch(authRepositoryProvider);
  return ref.watch(authStateProvider.select((state) => state.hasValue ? state.value?.uid : auth.currentUser?.uid));
});

final apiProvider = Provider<GudMealApi>((ref) {
  final auth = ref.watch(authRepositoryProvider);
  // A new client for each rider: everything read through it (profile, earnings, KYC...) is fetched again for them,
  // and the location reporter built on it stops. When a rider leaves, `PerUserScope` in main() also throws away
  // what was kept in memory.
  ref.watch(signedInUidProvider);
  // A refused session is checked with Firebase; when it is over, the rider is signed out and told why.
  return GudMealApi(baseUrl: ref.watch(configProvider).apiUrl, token: auth.idToken, recheck: auth.recheckSession);
});

/// What the phone's settings say no to, when a rider can't be followed, or only badly.
enum LocationTrouble {
  /// Location is switched off for the whole phone.
  off,

  /// This app may not use it.
  refused,

  /// This app may only know roughly where the phone is, which can be some kilometres wrong (Android 12 and later,
  /// iPhones). The position is shared all the same.
  rough;

  /// Nothing can be shared.
  bool get stops => this != rough;
}

/// Location port: Geolocator on devices, a fixed spot in browser test builds, a fake in tests.
abstract class LocationSource {
  /// Whether the location may be read already, without asking.
  Future<bool> hasPermission();
  Future<bool> ensurePermission();

  /// What stands in the way now; null when nothing does, or when it can't be known. The rider is asked nothing.
  Future<LocationTrouble?> trouble() async => null;

  /// Opens the page of the phone's settings where that is put right. False when this can't be done.
  Future<bool> openSettings(LocationTrouble trouble) async => false;
  Stream<(GeoPoint, double)> positions();

  /// One position right now, or null if none can be had quickly.
  Future<(GeoPoint, double)?> current();
}

/// How the rider's position is followed while they are online. Battery-aware: an update when the rider moves 25 m
/// (the API rate-limits pings too). The stream runs only while the rider is online, so tracking keeps going when
/// Google Maps is in front and stops the moment they go offline or sign out:
/// - Android: a foreground service with an ongoing notification for as long as the rider is online;
/// - iOS: background location updates (the blue location bar shows while they run).
LocationSettings onlineLocationSettings(TargetPlatform platform) {
  const accuracy = LocationAccuracy.high;
  const distanceFilter = 25;
  switch (platform) {
    case TargetPlatform.android:
      return AndroidSettings(
        accuracy: accuracy,
        distanceFilter: distanceFilter,
        foregroundNotificationConfig: const ForegroundNotificationConfig(
          notificationTitle: "You're online for deliveries",
          notificationText: 'Yummy Chops shares your location for jobs until you go offline.',
          notificationChannelName: 'Online for deliveries',
          enableWakeLock: true,
          setOngoing: true,
        ),
      );
    case TargetPlatform.iOS:
      return AppleSettings(
        accuracy: accuracy,
        distanceFilter: distanceFilter,
        activityType: ActivityType.otherNavigation,
        pauseLocationUpdatesAutomatically: false,
        allowBackgroundLocationUpdates: true,
        showBackgroundLocationIndicator: true,
      );
    default:
      return const LocationSettings(accuracy: accuracy, distanceFilter: distanceFilter);
  }
}

class GeolocatorSource implements LocationSource {
  @override
  Future<bool> hasPermission() async {
    final permission = await Geolocator.checkPermission();
    return permission == LocationPermission.always || permission == LocationPermission.whileInUse;
  }

  @override
  Future<bool> ensurePermission() async {
    if (!await Geolocator.isLocationServiceEnabled()) return false;
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) permission = await Geolocator.requestPermission();
    return permission == LocationPermission.always || permission == LocationPermission.whileInUse;
  }

  @override
  Future<LocationTrouble?> trouble() async {
    try {
      if (!await Geolocator.isLocationServiceEnabled()) return LocationTrouble.off;
      if (!await hasPermission()) return LocationTrouble.refused;
      final accuracy = await Geolocator.getLocationAccuracy();
      return accuracy == LocationAccuracyStatus.reduced ? LocationTrouble.rough : null;
    } catch (_) {
      return null; // a phone that can't say: whether positions come tells soon enough
    }
  }

  @override
  Future<bool> openSettings(LocationTrouble trouble) async {
    try {
      return await (trouble == LocationTrouble.off ? Geolocator.openLocationSettings() : Geolocator.openAppSettings());
    } catch (_) {
      return false;
    }
  }

  @override
  Stream<(GeoPoint, double)> positions() => Geolocator.getPositionStream(
        locationSettings: onlineLocationSettings(defaultTargetPlatform),
      ).map((p) => (GeoPoint(lat: p.latitude, lng: p.longitude), p.accuracy));

  @override
  Future<(GeoPoint, double)?> current() async {
    try {
      final p = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 15)),
      );
      return (GeoPoint(lat: p.latitude, lng: p.longitude), p.accuracy);
    } catch (_) {
      return null; // no fix in time: the heartbeat re-sends the last known position instead
    }
  }
}

/// Browser test builds have no GPS: `--dart-define=RIDER_TEST_LOCATION=6.4478,3.4723` pins the rider there.
class FixedLocationSource extends LocationSource {
  FixedLocationSource(this.point);
  factory FixedLocationSource.parse(String latLng) {
    final parts = latLng.split(',').map((s) => double.parse(s.trim())).toList();
    return FixedLocationSource(GeoPoint(lat: parts[0], lng: parts[1]));
  }
  final GeoPoint point;

  @override
  Future<bool> hasPermission() async => true;
  @override
  Future<bool> ensurePermission() async => true;

  @override
  Stream<(GeoPoint, double)> positions() => Stream.value((point, 10.0));

  @override
  Future<(GeoPoint, double)?> current() async => (point, 10.0);
}

final locationSourceProvider = Provider<LocationSource>((ref) {
  const testLocation = String.fromEnvironment('RIDER_TEST_LOCATION');
  return testLocation.isNotEmpty ? FixedLocationSource.parse(testLocation) : GeolocatorSource();
});

/// The notices on this phone; `main()` gives the real ones. None in tests that are about something else, nor in browser
/// builds.
///
/// Android 13 and later hide all notices until an app has asked, also the "You're online for deliveries" one that says
/// the location is shared, so going online asks first ([PhoneNotices.ask]). A no keeps nobody offline.
final phoneNoticesProvider = Provider<PhoneNotices>((ref) => PhoneNotices.none(PhoneApp.rider));

final riderProfileProvider = FutureProvider<RiderProfile>((ref) => ref.watch(apiProvider).riderProfile());
final offersProvider = FutureProvider<List<DeliveryOffer>>((ref) => ref.watch(apiProvider).offers());
final activeDeliveriesProvider = FutureProvider<List<Order>>((ref) => ref.watch(apiProvider).activeDeliveries());
final earningsProvider = FutureProvider<Earnings>((ref) => ref.watch(apiProvider).earnings());

/// The rider's planned trips (shops in the fastest order, then the customer). A server without trips yet (404) has none.
final riderTripsProvider = FutureProvider<List<RiderTrip>>((ref) => tripsOrNone(ref.watch(apiProvider)));

/// Somebody is signed in who has not signed up as a rider.
bool isNoRider(AsyncValue<RiderProfile> profile) => switch (profile.error) {
      ApiException(status: 403 || 404) => !profile.hasValue,
      _ => false,
    };

/// The rider's last jobs, the latest first. An older server has what they are doing now in it too.
final lastJobsProvider =
    FutureProvider.autoDispose<List<Order>>(retry: failAtOnce, (ref) => ref.watch(apiProvider).pastDeliveries());

/// How the rider did in the last so many days (docs/adr/0043-shop-and-rider-records.md).
final recordProvider = FutureProvider.autoDispose
    .family<RiderRecord, int>(retry: failAtOnce, (ref, days) => ref.watch(apiProvider).riderRecord(days: days));

/// What the rider asked our team (docs/adr/0042-support-requests.md), the latest first, and how to reach us otherwise.
final myRequestsProvider =
    FutureProvider<List<MyTicket>>(retry: failAtOnce, (ref) => ref.watch(apiProvider).myTickets(role: 'rider'));
final supportContactsProvider =
    FutureProvider<SupportContacts>(retry: failAtOnce, (ref) => ref.watch(apiProvider).supportContacts());

/// One request, with everything that was written in it.
final requestProvider = FutureProvider.autoDispose
    .family<MyTicket, String>(retry: failAtOnce, (ref, id) => ref.watch(apiProvider).ticket(id));

/// A photo of a request; [number] counts from 0. Only its owner can load it.
typedef RequestPhoto = ({String requestId, int number});
final requestPhotoProvider = FutureProvider.autoDispose.family<Uint8List, RequestPhoto>(
    retry: failAtOnce, (ref, photo) => ref.watch(apiProvider).ticketPhoto(photo.requestId, photo.number));

/// What the rider was told, the latest first, and how much of it they have not read yet. Job offers are not in it.
final noticesProvider =
    FutureProvider<List<PersonalNotice>>(retry: failAtOnce, (ref) => ref.watch(apiProvider).notices('rider'));
final unreadNoticesProvider =
    FutureProvider<int>(retry: failAtOnce, (ref) => ref.watch(apiProvider).unreadNotices('rider'));

/// The rider's trips; none from a server without trips yet (404).
Future<List<RiderTrip>> tripsOrNone(GudMealApi api) async {
  try {
    return await api.riderTrips();
  } on ApiException catch (e) {
    if (e.status == 404) return const <RiderTrip>[];
    rethrow;
  }
}

/// For what its page asks for again every few seconds anyway. Riverpod would first try ten times by itself, and only
/// then say what is wrong to whoever waits for the answer.
Duration? failAtOnce(int tries, Object error) => null;

/// Asks the server again, unless its last answer is still on the way: on a slow connection the rider would otherwise
/// never see one, nor hear that there is no connection.
void askAgain<T>(WidgetRef ref, FutureProvider<T> provider) {
  if (!ref.read(provider).isLoading) ref.invalidate(provider);
}

/// Opens a link outside the app (Google Maps, the dialer, WhatsApp, the mail); false when nothing on this phone can.
/// Replaced in tests.
typedef UrlOpener = Future<bool> Function(Uri uri);
final urlOpenerProvider = Provider<UrlOpener>((ref) => (uri) async {
      try {
        return await launchUrl(uri, mode: LaunchMode.externalApplication);
      } on PlatformException {
        return false; // how Android says it
      }
    });

/// Streams the rider's GPS position to the API while online. Poor connectivity: failed pings are dropped
/// (the next position supersedes them) rather than queued, so the server never receives stale bursts.
/// The API refuses positions from riders who are offline with no delivery in hand (409); the reporter then stops.
///
/// Riders often wait in one place, and the position stream only fires after 25 m of movement, so the reporter
/// also sends the current (or last known) position every [heartbeat]: dispatch only offers jobs to riders it has
/// heard from in the last 3 minutes (found on a phone test: a rider waiting online never got an offer).
///
/// The server takes every position it gets as "now", so an old one is not sent again: past [resendFor], or once the
/// phone says location is off, the rider is [lost] until the phone finds itself.
class LocationReporter {
  LocationReporter(this._api, this._source,
      {this.heartbeat = const Duration(seconds: 60), this.now = DateTime.now, this.onStopped});
  final GudMealApi _api;
  final LocationSource _source;
  final Duration heartbeat;
  final DateTime Function() now;

  /// How long the last position still counts when the phone finds no newer one (indoors, waiting in one place).
  static const resendFor = Duration(minutes: 5);

  StreamSubscription<(GeoPoint, double)>? _sub;
  Future<bool>? _starting;
  Timer? _beat;
  double? _accuracy;
  DateTime? _startedAt;
  bool _off = false; // the phone said it cannot follow the position (location switched off)

  /// Where the phone last was and when; both forgotten when sharing stops.
  GeoPoint? last;
  DateTime? lastAt;

  /// When the API last accepted a position (shown on the dashboard).
  DateTime? lastSentAt;

  bool get active => _sub != null;

  /// How old [last] is, or null without one.
  Duration? get lastAge => lastAt == null ? null : now().difference(lastAt!);

  /// Sharing, but the phone does not know where it is: dispatch and the customer cannot see this rider.
  bool get lost {
    if (!active) return false;
    final age = lastAge;
    if (_off) return true;
    return age == null ? now().difference(_startedAt!) > const Duration(minutes: 1) : age > resendFor;
  }

  /// True when the server said this rider is offline and sharing stopped.
  bool stoppedByServer = false;

  /// Called then: whoever shows the rider as online has to look again.
  final void Function()? onStopped;

  Future<bool> ensurePermission() => _source.ensurePermission();

  Future<bool> start() async {
    if (_sub != null) return true;
    try {
      return await (_starting ??= _start()); // asked twice at once: the phone is followed once
    } finally {
      _starting = null;
    }
  }

  Future<bool> _start() async {
    if (!await _source.ensurePermission()) return false;
    stoppedByServer = false;
    _off = false;
    _startedAt = now();
    _sub = _source.positions().listen((event) => _send(event.$1, event.$2), onError: (_) => _off = true);
    _beat = Timer.periodic(heartbeat, (_) => _heartbeat());
    unawaited(_heartbeat()); // share the position as soon as the rider goes online
    return true;
  }

  /// Looks for the position now and not at the next beat: the phone may find itself again.
  Future<void> lookAgain() => _heartbeat();

  Future<void> _heartbeat() async {
    if (!active) return;
    final sent = lastSentAt;
    if (!lost && sent != null && now().difference(sent) < heartbeat ~/ 2) return; // a movement ping just went
    final fix = await _source.current();
    if (!active) return;
    if (fix != null) {
      await _send(fix.$1, fix.$2);
    } else if (last != null && !lost) {
      await _ping(last!, _accuracy);
    }
  }

  Future<void> _send(GeoPoint point, double? accuracy) {
    last = point;
    lastAt = now();
    _accuracy = accuracy;
    _off = false;
    return _ping(point, accuracy);
  }

  Future<void> _ping(GeoPoint point, double? accuracy) async {
    try {
      await _api.sendLocation(point, accuracyM: accuracy);
      lastSentAt = now();
    } on ApiException catch (e) {
      if (e.status == 409) {
        stoppedByServer = true;
        onStopped?.call();
        await stop();
      }
      // Otherwise offline or rate limited: skip this ping.
    } catch (_) {
      // Skip this ping.
    }
  }

  Future<void> stop() async {
    _beat?.cancel();
    _beat = null;
    final sub = _sub;
    _sub = null;
    // Not kept for later: hours from now it would pass for where the rider is (an emergency sends the last position).
    last = lastAt = lastSentAt = null;
    _accuracy = null;
    sub?.cancel().ignore(); // going offline does not wait for the phone
  }
}

final locationReporterProvider = Provider<LocationReporter>((ref) {
  final reporter = LocationReporter(ref.watch(apiProvider), ref.watch(locationSourceProvider), onStopped: () {
    if (ref.mounted) ref.invalidate(riderProfileProvider);
  });
  ref.onDispose(reporter.stop);
  return reporter;
});

/// Goes online or offline in the order the API needs: online first, then share positions; stop sharing first,
/// then go offline. Returns a message to show, or null on success.
///
/// Going offline while [delivering] stops new offers only: the customer keeps seeing where their order is, and the
/// server ends the sharing (409) when that delivery is done.
///
/// [askForNotices] runs once the location is allowed and before it is shared, so that the notice about it can show.
Future<String?> setRiderOnline(GudMealApi api, LocationReporter reporter, bool online,
    {bool delivering = false, Future<void> Function()? askForNotices}) async {
  try {
    if (online) {
      if (!await reporter.ensurePermission()) return 'Location permission is required to go online.';
      await askForNotices?.call();
      await api.setOnline(true);
      await reporter.start();
    } else {
      if (!delivering) await reporter.stop();
      await api.setOnline(false);
    }
    return null;
  } on ApiException catch (e) {
    if (!delivering) await reporter.stop();
    return e.message;
  }
}
