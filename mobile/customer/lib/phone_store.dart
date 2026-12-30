import 'dart:async';
import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Small things this phone remembers by itself, by name. Only in memory in tests, and when its storage can't be used.
class PhoneStore {
  PhoneStore([this._prefs]);
  final SharedPreferences? _prefs;
  final _memory = <String, String>{};

  /// Signing out starts the app afresh. This is said there, once (`AppShell`); never stored.
  String? toSay;

  /// Opened once, in `main()`.
  static Future<PhoneStore> open() async {
    try {
      return PhoneStore(await SharedPreferences.getInstance());
    } catch (_) {
      return PhoneStore();
    }
  }

  /// Null when there is nothing yet, or nothing this version can read.
  Map<String, dynamic>? read(String name) {
    try {
      final text = _prefs == null ? _memory[name] : _prefs.getString(name);
      return text == null ? null : jsonDecode(text) as Map<String, dynamic>;
    } catch (_) {
      return null;
    }
  }

  /// Without a [value]: forgets it.
  void save(String name, Map<String, dynamic>? value) {
    final prefs = _prefs;
    if (prefs == null) {
      value == null ? _memory.remove(name) : _memory[name] = jsonEncode(value);
    } else {
      final done = value == null ? prefs.remove(name) : prefs.setString(name, jsonEncode(value));
      unawaited(done.catchError((Object _) => false)); // then the phone only forgets it
    }
  }
}

final phoneStoreProvider = Provider((ref) => PhoneStore());
