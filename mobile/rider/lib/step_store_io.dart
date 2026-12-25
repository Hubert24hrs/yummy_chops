import 'dart:io';

import 'step_store.dart';

StepStore phoneStepStore() => FileStepStore(File('${Directory.systemTemp.path}/rider_steps'));

/// A small file in the app's own folder, as `LastTap` in the core package has one. No other app can read it and it is not
/// backed up; the phone may clear it when its storage is full or the app is updated.
class FileStepStore implements StepStore {
  FileStepStore(this._file);
  final File _file;

  /// One after the other: a slow write must not come after a newer one.
  Future<void> _last = Future.value();

  Future<T> _inTurn<T>(Future<T> Function() act) {
    final turn = _last.then((_) => act());
    _last = turn;
    return turn;
  }

  @override
  Future<String?> read() => _inTurn(() async {
    try {
      return await _file.exists() ? await _file.readAsString() : null;
    } catch (_) {
      return null;
    }
  });

  @override
  Future<void> write(String? text) => _inTurn(() async {
    try {
      if (text == null) {
        if (await _file.exists()) await _file.delete();
        return;
      }
      // Under another name first: a phone that is switched off halfway still has the text from before.
      final next = File('${_file.path}.next');
      await next.writeAsString(text, flush: true);
      await next.rename(_file.path);
    } catch (_) {
      // The phone's storage is full: what is waiting is still in memory and gets sent from there.
    }
  });
}
