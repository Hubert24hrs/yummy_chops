/// Where the phone keeps what a rider tapped and the server has not heard yet (see `saved_steps.dart`).
library;

export 'step_store_stub.dart' if (dart.library.io) 'step_store_io.dart';

/// One text for the whole app. Whatever goes wrong with the phone's storage, a rider goes on: nothing here throws.
abstract class StepStore {
  Future<String?> read();

  /// Null: nothing has to be kept any more.
  Future<void> write(String? text);
}

/// Forgets everything when the app is closed: for browser builds, and for tests.
class MemoryStepStore implements StepStore {
  MemoryStepStore([this.text]);
  String? text;

  @override
  Future<String?> read() async => text;

  @override
  Future<void> write(String? text) async => this.text = text;
}
