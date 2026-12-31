import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:geolocator/geolocator.dart';
import 'package:gud_meal_rider/providers.dart';

/// What a phone says about its location, as geolocator passes it on.
class _Geolocator extends GeolocatorPlatform {
  bool on = true;
  LocationPermission permission = LocationPermission.whileInUse;
  LocationAccuracyStatus? accuracy = LocationAccuracyStatus.precise;
  final opened = <String>[];

  @override
  Future<bool> isLocationServiceEnabled() async => on;
  @override
  Future<LocationPermission> checkPermission() async => permission;
  @override
  Future<LocationAccuracyStatus> getLocationAccuracy() async => accuracy ?? (throw UnimplementedError());
  @override
  Future<bool> openLocationSettings() async {
    opened.add('of the location');
    return true;
  }

  @override
  Future<bool> openAppSettings() async {
    opened.add('of this app');
    return true;
  }
}

void main() {
  test('what stands in the way of the location, and the page of the settings where that is put right', () async {
    final before = GeolocatorPlatform.instance;
    addTearDown(() => GeolocatorPlatform.instance = before);
    final phone = GeolocatorPlatform.instance = _Geolocator();
    final source = GeolocatorSource();
    expect(await source.trouble(), isNull);
    phone.accuracy = LocationAccuracyStatus.reduced;
    expect(await source.trouble(), LocationTrouble.rough);
    phone.accuracy = null; // an older phone can't say
    expect(await source.trouble(), isNull);
    for (final no in [LocationPermission.denied, LocationPermission.deniedForever]) {
      phone.permission = no;
      expect(await source.trouble(), LocationTrouble.refused);
    }
    phone.on = false;
    expect(await source.trouble(), LocationTrouble.off);

    for (final trouble in LocationTrouble.values) {
      expect(await source.openSettings(trouble), isTrue);
    }
    expect(phone.opened, ['of the location', 'of this app', 'of this app']);
  });

  test('on Android an online rider is followed through an ongoing notification', () {
    final settings = onlineLocationSettings(TargetPlatform.android) as AndroidSettings;
    final notice = settings.foregroundNotificationConfig!;
    expect(notice.setOngoing, isTrue);
    expect(notice.notificationTitle, contains('online'));
    expect(settings.distanceFilter, 25);
  });

  test('on iPhones background updates show the location bar', () {
    final settings = onlineLocationSettings(TargetPlatform.iOS) as AppleSettings;
    expect(settings.allowBackgroundLocationUpdates, isTrue);
    expect(settings.showBackgroundLocationIndicator, isTrue);
    expect(settings.pauseLocationUpdatesAutomatically, isFalse);
  });

  test('elsewhere (browser test builds) plain settings', () {
    final settings = onlineLocationSettings(TargetPlatform.windows);
    expect(settings, isNot(isA<AndroidSettings>()));
    expect(settings.distanceFilter, 25);
  });
}
