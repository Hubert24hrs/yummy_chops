import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

void main() {
  void check({bool release = true, bool emulators = false, String apiUrl = 'https://api.yummy247.com', String project = 'p'}) =>
      AppConfig.checkRelease(release: release, emulators: emulators, apiUrl: apiUrl, project: project);

  test('a release build that was not told its server or its project stops at once, and says how to make it', () {
    // It used to open on this computer's own address with a made-up project: nothing worked and nothing said why.
    expect(() => check(apiUrl: ''), throwsA(isA<StateError>().having((e) => e.message, 'message', contains('build-play-bundle.mjs'))));
    expect(() => check(project: ''), throwsStateError);
    check();
  });

  test('debug runs and test builds keep their local defaults', () {
    check(release: false, apiUrl: '', project: '');
    check(emulators: true, apiUrl: '', project: '');
  });
}
