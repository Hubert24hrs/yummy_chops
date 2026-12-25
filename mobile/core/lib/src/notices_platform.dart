/// What the phone this runs on does for notices: Android's own, none in a browser.
library;

export 'notices_stub.dart' if (dart.library.io) 'notices_android.dart';
