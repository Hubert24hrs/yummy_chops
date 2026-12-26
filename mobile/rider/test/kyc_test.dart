import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/photos.dart';
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/screens/kyc_screen.dart';
import 'package:gud_meal_rider/screens/sign_up_screen.dart';

const _idTypes = [
  {'key': 'national_id', 'label': 'National ID card or NIN slip'},
  {'key': 'drivers_licence', 'label': "Driver's licence"},
  {'key': 'voters_card', 'label': "Voter's card"},
  {'key': 'passport', 'label': 'International passport'},
];

/// Two real pictures (1 x 1 pixel), so it shows which one is on the screen.
final _oldPhoto = base64Decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR42mNgYGAAAAAEAAHI6uv5AAAAAElFTkSuQmCC');
final _newPhoto = base64Decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR42mP4//8/AAX+Av4zEpUUAAAAAElFTkSuQmCC');

/// The server's side of the KYC: a step changes it and is answered with the whole of it, as the API does.
class _KycApi extends GudMealApi {
  _KycApi({this.status = 'draft', this.idType, this.photo, this.note, this.idTypes = _idTypes})
      : super(baseUrl: 'http://fake', token: () async => 't');
  String status;
  String? idType;
  Uint8List? photo;
  String? note;
  List<Map<String, String>> idTypes;
  bool suspended = false;
  int _uploads = 0;

  final steps = <String>[];
  int photoLoads = 0;
  final applications = <Map<String, dynamic>>[];

  /// What goes wrong: a step is refused, the KYC or its photo cannot be loaded.
  ApiException? refusal;
  ApiException? kycProblem;
  ApiException? photoProblem;

  /// Holds the answer to a step back, like a slow connection.
  Completer<void>? slow;

  /// The same for the KYC itself, which is answered as it was when the app asked.
  Completer<void>? slowKyc;

  Map<String, dynamic> get _view => {
        'uid': 'r9',
        'status': status,
        'editable': status == 'draft' || status == 'needs_changes',
        'full_name': 'Bayo Rider',
        'whatsapp_phone': '+2348033333333',
        'email': 'bayo@gmail.com',
        'residential_address': '12 Admiralty Way, Lekki',
        'id_type': idType,
        'id_types': idTypes,
        'documents': {
          'id_card': {
            'label': 'Photo of the ID',
            'uploaded': photo != null,
            'content_type': photo == null ? null : 'image/png',
            'uploaded_at': photo == null ? null : '2026-12-25T10:00:0$_uploads+00:00',
          },
        },
        'missing': [if (idType == null) 'the kind of ID', if (photo == null) 'a photo of the ID'],
        'review_note': note,
        if (suspended) 'suspended': true,
      };

  Future<Map<String, dynamic>> _step(String step, void Function() change) async {
    steps.add(step);
    await slow?.future;
    if (refusal != null) throw refusal!;
    change();
    return _view;
  }

  @override
  Future<Map<String, dynamic>> riderKyc() async {
    final view = _view;
    await slowKyc?.future;
    return kycProblem == null ? view : throw kycProblem!;
  }

  @override
  Future<Map<String, dynamic>> updateRiderKyc(String idType) => _step(idType, () => this.idType = idType);

  @override
  Future<Map<String, dynamic>> uploadIdCard(String base64Data) => _step('photo', () {
        photo = base64Decode(base64Data);
        _uploads++;
      });

  @override
  Future<Uint8List> idCardPhoto() async {
    photoLoads++;
    return photoProblem == null ? photo! : throw photoProblem!;
  }

  @override
  Future<Map<String, dynamic>> submitRiderKyc() => _step('submit', () => status = 'submitted');

  @override
  Future<void> applyAsRider(Map<String, dynamic> application) async => applications.add(application);
}

class _FakePhotos implements PhotoSource {
  Uint8List? photo = _newPhoto; // null: the rider came back without one
  Object? trouble; // the phone does not let the app
  final picks = <PhotoFrom>[];

  /// Keeps the camera or the gallery open.
  Completer<void>? open;

  @override
  Future<Uint8List?> pick(PhotoFrom from) async {
    picks.add(from);
    await open?.future;
    if (trouble != null) throw trouble!;
    return photo;
  }
}

/// The dashboard as far as the KYC goes: its state, which opens the KYC screen.
class _Dashboard extends ConsumerWidget {
  const _Dashboard();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final kyc = ref.watch(riderKycProvider).value;
    return Scaffold(
      body: kyc == null
          ? null
          : KycStatusCard(
              kyc: kyc,
              onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const KycScreen())),
            ),
    );
  }
}

/// Opens the KYC screen from the dashboard, on a small phone.
Future<_FakePhotos> _open(WidgetTester tester, _KycApi api) async {
  tester.view.physicalSize = const Size(720, 1280);
  tester.view.devicePixelRatio = 2;
  addTearDown(tester.view.reset);
  final photos = _FakePhotos();
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'r9'))),
      apiProvider.overrideWithValue(api),
      photoSourceProvider.overrideWithValue(photos),
    ],
    child: const MaterialApp(home: _Dashboard()),
  ));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const ValueKey('kyc-status')));
  await tester.pumpAndSettle();
  expect(find.text('Your KYC'), findsOneWidget);
  return photos;
}

Future<void> _tap(WidgetTester tester, String text) async {
  await tester.ensureVisible(find.text(text));
  await tester.tap(find.text(text));
  await tester.pump(); // the tap, and the photo being picked
  await tester.pump();
}

/// What a notice about the KYC does.
void _askAgain(WidgetTester tester) =>
    ProviderScope.containerOf(tester.element(find.byType(KycScreen))).invalidate(riderKycProvider);

String? _chosen(WidgetTester tester) => tester.widget<RadioGroup<String>>(find.byType(RadioGroup<String>)).groupValue;

Uint8List _shownPhoto(WidgetTester tester) => (tester.widget<Image>(find.byType(Image)).image as MemoryImage).bytes;

bool _canSubmit(WidgetTester tester) => tester.widget<FilledButton>(find.byKey(const ValueKey('submit-kyc'))).onPressed != null;

/// Nothing to choose, send or submit.
void _expectNoForm() {
  expect(find.byType(RadioListTile<String>), findsNothing);
  expect(find.byIcon(Icons.photo_camera_rounded), findsNothing);
  expect(find.byIcon(Icons.photo_library_rounded), findsNothing);
  expect(find.byKey(const ValueKey('submit-kyc')), findsNothing);
}

void main() {
  testWidgets('one ID card is all it takes: which one it is, one photo of it, submit', (tester) async {
    final api = _KycApi();
    final photos = await _open(tester, api);
    expect(find.text('Complete your KYC'), findsOneWidget);
    expect(find.text('2 things still to do: the kind of ID, a photo of the ID.'), findsOneWidget);
    expect(find.textContaining('One valid ID is enough. The name on it must be the name you signed up with: Bayo Rider.'),
        findsOneWidget);
    expect(find.byType(TextField), findsNothing); // nothing to type
    expect(find.textContaining(RegExp('guarantor|plate|permit|selfie|address|vehicle', caseSensitive: false)), findsNothing);
    expect(_chosen(tester), isNull);
    expect(_canSubmit(tester), isFalse);

    await _tap(tester, 'International passport');
    await tester.pumpAndSettle();
    expect(api.steps, ['passport']);
    expect(_chosen(tester), 'passport');
    expect(find.text('1 thing still to do: a photo of the ID.'), findsOneWidget);
    expect(_canSubmit(tester), isFalse);

    await _tap(tester, 'Take a photo');
    await tester.pumpAndSettle();
    expect(photos.picks, [PhotoFrom.camera]);
    expect(api.photo, _newPhoto);
    expect(find.text('Uploaded'), findsOneWidget);
    expect(_shownPhoto(tester), _newPhoto);
    expect(api.photoLoads, 0); // it is on the phone already: no data spent on loading it back
    expect(find.text('All done: submit it for checking.'), findsOneWidget);

    await tester.ensureVisible(find.text('Submit for checking'));
    await tester.tap(find.text('Submit for checking'));
    await _tap(tester, 'Submit for checking'); // two quick presses send it once
    await tester.pumpAndSettle();
    expect(api.steps, ['passport', 'photo', 'submit']);
    expect(find.text('With the team for review'), findsOneWidget);
    expect(find.text('International passport'), findsOneWidget); // what was sent stays to be seen
    expect(_shownPhoto(tester), _newPhoto);
    _expectNoForm();

    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('With the team for review'), findsOneWidget); // on the dashboard too
  });

  testWidgets('a suspended rider can get their ID ready, and the page says at every step that they are', (tester) async {
    final api = _KycApi()..suspended = true;
    await _open(tester, api);
    for (final step in ['International passport', 'Take a photo', 'Submit for checking']) {
      expect(find.text('Your rider account is suspended'), findsOneWidget, reason: 'before "$step"');
      await _tap(tester, step);
      await tester.pumpAndSettle();
    }
    expect(api.steps, ['passport', 'photo', 'submit']);
    expect(find.text('Your rider account is suspended'), findsOneWidget);
    expect(find.text('Get help'), findsOneWidget);
  });

  testWidgets('the kinds of ID are the ones the server lists, in its order', (tester) async {
    await _open(tester, _KycApi(idTypes: [
      {'key': 'passport', 'label': 'International passport'},
      {'key': 'residence_card', 'label': 'Residence card'},
    ]));
    expect(tester.widgetList<RadioListTile<String>>(find.byType(RadioListTile<String>)).map((t) => (t.title! as Text).data),
        ['International passport', 'Residence card']);
  });

  testWidgets('the photo the team has shows, and one from the gallery replaces it', (tester) async {
    final api = _KycApi(idType: 'voters_card', photo: _oldPhoto);
    final photos = await _open(tester, api);
    expect(_chosen(tester), 'voters_card');
    expect(_shownPhoto(tester), _oldPhoto);

    await _tap(tester, 'Choose another photo');
    await tester.pumpAndSettle();
    expect(photos.picks, [PhotoFrom.gallery]);
    expect(api.photo, _newPhoto);
    expect(_shownPhoto(tester), _newPhoto);

    await tester.pageBack();
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('kyc-status')));
    await tester.pumpAndSettle();
    expect(_shownPhoto(tester), _newPhoto); // the server's copy now, not the one loaded before
    expect(api.photoLoads, 2);
  });

  testWidgets('a photo sent elsewhere, on the website, takes the place of the one that was loaded', (tester) async {
    final api = _KycApi(idType: 'voters_card', photo: _oldPhoto);
    await _open(tester, api);
    expect(_shownPhoto(tester), _oldPhoto);
    await api.uploadIdCard(base64Encode(_newPhoto));
    _askAgain(tester);
    await tester.pumpAndSettle();
    expect(_shownPhoto(tester), _newPhoto);
  });

  testWidgets('coming back from the camera without a photo changes nothing', (tester) async {
    final api = _KycApi(idType: 'passport');
    final photos = await _open(tester, api);
    photos.photo = null;
    await _tap(tester, 'Take a photo');
    await tester.pumpAndSettle();
    expect(photos.picks, [PhotoFrom.camera]);
    expect(api.steps, isEmpty);
    expect(find.text('In good light, with every word easy to read'), findsOneWidget);
  });

  testWidgets('one step at a time: nothing else can be tapped while a photo uploads', (tester) async {
    final api = _KycApi(idType: 'passport', photo: _oldPhoto)..slow = Completer<void>();
    final photos = await _open(tester, api);
    expect(_canSubmit(tester), isTrue);
    await _tap(tester, 'Take a new photo');
    expect(find.text('Uploading…'), findsOneWidget);
    expect(_canSubmit(tester), isFalse);
    await _tap(tester, 'Choose another photo');
    await _tap(tester, "Voter's card");
    expect(photos.picks, [PhotoFrom.camera]);
    expect(api.steps, ['photo']);

    api.slow!.complete();
    await tester.pumpAndSettle();
    expect(find.text('Uploaded'), findsOneWidget);
    expect(_canSubmit(tester), isTrue);
  });

  testWidgets('a choice shows at once, and goes back to the saved one when it could not be saved', (tester) async {
    const reason = "We couldn't reach Yummy Chops. Check your connection and try again.";
    final api = _KycApi(idType: 'passport')
      ..slow = Completer<void>()
      ..refusal = ApiException(0, 'network_error', reason);
    await _open(tester, api);
    await _tap(tester, "Voter's card");
    expect(_chosen(tester), 'voters_card');

    api.slow!.complete();
    await tester.pumpAndSettle();
    expect(_chosen(tester), 'passport');
    expect(find.text(reason).hitTestable(), findsOneWidget); // in view, however far down the screen it is

    api.refusal = null;
    await _tap(tester, "Voter's card");
    await tester.pumpAndSettle();
    expect(_chosen(tester), 'voters_card');
    expect(find.text(reason), findsNothing);
  });

  testWidgets('a photo the server refuses says why, and the one before stays', (tester) async {
    final api = _KycApi(idType: 'passport', photo: _oldPhoto)
      ..refusal = ApiException(422, 'validation_failed', 'The file could not be read');
    await _open(tester, api);
    await _tap(tester, 'Take a new photo');
    await tester.pumpAndSettle();
    expect(find.text('The file could not be read').hitTestable(), findsOneWidget);
    expect(_shownPhoto(tester), _oldPhoto);
    expect(_canSubmit(tester), isTrue);
  });

  testWidgets('the phone refuses the camera: what to do about it, and a photo from the phone still works', (tester) async {
    final api = _KycApi(idType: 'passport');
    final photos = await _open(tester, api);
    photos.trouble = PlatformException(code: 'camera_access_denied');
    await _tap(tester, 'Take a photo');
    await tester.pumpAndSettle();
    expect(find.textContaining("You can allow it in your phone's settings").hitTestable(), findsOneWidget);
    photos.trouble = null;
    await _tap(tester, 'Choose a photo');
    await tester.pumpAndSettle();
    expect(find.textContaining("You can allow it in your phone's settings"), findsNothing);
    expect(photos.picks, [PhotoFrom.camera, PhotoFrom.gallery]);
    expect(api.steps, ['photo']);
  });

  testWidgets("a submission the server refuses shows the server's words", (tester) async {
    final api = _KycApi(idType: 'passport', photo: _oldPhoto)
      ..refusal = ApiException(409, 'invalid_transition', 'Your ID card is with the team for review');
    await _open(tester, api);
    await _tap(tester, 'Submit for checking');
    await tester.pumpAndSettle();
    expect(api.steps, ['submit']);
    expect(find.text('Your ID card is with the team for review').hitTestable(), findsOneWidget);
  });

  testWidgets('the team asked for changes: their note, the photo they have, and a new one to send', (tester) async {
    final api = _KycApi(status: 'needs_changes', idType: 'passport', photo: _oldPhoto, note: 'The photo is too dark to read');
    await _open(tester, api);
    expect(find.text('Please fix your KYC'), findsOneWidget);
    expect(find.text('The photo is too dark to read'), findsOneWidget);
    expect(_shownPhoto(tester), _oldPhoto);

    await _tap(tester, 'Take a new photo');
    await tester.pumpAndSettle();
    await _tap(tester, 'Submit for checking');
    await tester.pumpAndSettle();
    expect(api.photo, _newPhoto);
    expect(find.text('With the team for review'), findsOneWidget);
  });

  testWidgets('sent back without an ID card on file: the note and what is still to do', (tester) async {
    await _open(tester, _KycApi(status: 'needs_changes', note: 'We need to know who you are'));
    expect(find.text('We need to know who you are\n2 things still to do: the kind of ID, a photo of the ID.'), findsOneWidget);
    expect(_canSubmit(tester), isFalse);
  });

  testWidgets('a verified rider can go online, and sees the ID they sent', (tester) async {
    await _open(tester, _KycApi(status: 'verified', idType: 'national_id', photo: _oldPhoto));
    expect(find.text('Verified'), findsOneWidget);
    expect(find.text('You can go online and take deliveries.'), findsOneWidget);
    expect(find.text('National ID card or NIN slip'), findsOneWidget);
    expect(_shownPhoto(tester), _oldPhoto);
    _expectNoForm();
  });

  testWidgets('verified without an ID card on file: only the status, no empty place for a photo', (tester) async {
    final api = _KycApi(status: 'verified');
    await _open(tester, api);
    expect(find.text('Verified'), findsOneWidget);
    expect(find.text('Your ID card'), findsNothing);
    expect(find.byType(Image), findsNothing);
    expect(api.photoLoads, 0);
    _expectNoForm();
  });

  testWidgets('turned down: the reason, and nothing to change', (tester) async {
    await _open(tester, _KycApi(status: 'rejected', idType: 'passport', photo: _oldPhoto, note: 'This ID belongs to somebody else'));
    expect(find.text('Not approved'), findsOneWidget);
    expect(find.text('This ID belongs to somebody else'), findsOneWidget);
    _expectNoForm();
  });

  for (final (ends, refusal, status) in [
    ('arrives', null, 'All done: submit it for checking.'),
    ('fails', ApiException(0, 'network_error', "We couldn't reach Yummy Chops."), '1 thing still to do: a photo of the ID.'),
  ]) {
    testWidgets('a rider who leaves while the photo uploads sees no error when it $ends', (tester) async {
      final api = _KycApi(idType: 'passport')
        ..slow = Completer<void>()
        ..refusal = refusal;
      await _open(tester, api);
      await _tap(tester, 'Take a photo');
      expect(find.text('Uploading…'), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('Your KYC'), findsNothing);

      api.slow!.complete();
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text(status), findsOneWidget); // the dashboard knows how it ended
      expect(find.textContaining("We couldn't reach"), findsNothing);
    });
  }

  for (final late in [false, true]) {
    testWidgets('a refresh from before the photo arrived, answered ${late ? 'after' : 'before'} it, does not hide it',
        (tester) async {
      final api = _KycApi(idType: 'passport');
      await _open(tester, api);
      api
        ..slow = Completer<void>()
        ..slowKyc = Completer<void>();
      await _tap(tester, 'Take a photo');
      _askAgain(tester);
      await tester.pump();
      for (final answer in late ? [api.slow!, api.slowKyc!] : [api.slowKyc!, api.slow!]) {
        answer.complete();
        await tester.pump();
        await tester.pump();
      }
      await tester.pumpAndSettle();
      expect(find.text('Uploaded'), findsOneWidget);
      expect(find.text('All done: submit it for checking.'), findsOneWidget);
    });
  }

  testWidgets('leaving while the gallery is open sends nothing', (tester) async {
    final api = _KycApi(idType: 'passport');
    final photos = await _open(tester, api);
    photos.open = Completer<void>();
    await _tap(tester, 'Choose a photo');
    await tester.pageBack();
    await tester.pumpAndSettle();
    photos.open!.complete();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(photos.picks, [PhotoFrom.gallery]);
    expect(api.steps, isEmpty);
  });

  testWidgets('signing out while the photo uploads is no error either', (tester) async {
    final api = _KycApi(idType: 'passport')..slow = Completer<void>();
    await _open(tester, api);
    await _tap(tester, 'Take a photo');
    await tester.pumpWidget(const SizedBox()); // everything about this rider is forgotten (PerUserScope)
    api.slow!.complete();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets('a photo that does not load can be asked for again', (tester) async {
    final api = _KycApi(status: 'submitted', idType: 'passport', photo: _oldPhoto)
      ..photoProblem = ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    await _open(tester, api);
    expect(find.byType(Image), findsNothing);
    api.photoProblem = null;
    await _tap(tester, "We couldn't load your photo. Try again");
    await tester.pumpAndSettle();
    expect(_shownPhoto(tester), _oldPhoto);
  });

  testWidgets('what is known stays on the screen when the app cannot ask again', (tester) async {
    final api = _KycApi(idType: 'passport');
    await _open(tester, api);
    api.kycProblem = ApiException(0, 'network_error', "We couldn't reach Yummy Chops.");
    _askAgain(tester);
    await tester.pumpAndSettle();
    expect(_chosen(tester), 'passport');
    expect(find.textContaining("We couldn't reach"), findsNothing);
  });

  testWidgets('a photo is made smaller on the phone before it is sent', (tester) async {
    const picker = MethodChannel('plugins.flutter.io/image_picker');
    final asked = <Map<Object?, Object?>>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(picker, (call) async {
      asked.add(call.arguments as Map<Object?, Object?>);
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(picker, null));
    for (final from in PhotoFrom.values) {
      expect(await ImagePickerSource().pick(from), isNull);
    }
    expect(asked.map((a) => a['source']), [0, 1]); // the camera, the gallery
    for (final a in asked) {
      expect([a['maxWidth'], a['maxHeight'], a['imageQuality']], [1600, 1600, 75]);
    }
  });

  testWidgets('signing up creates the account, applies as a rider, refreshes the token and opens the KYC',
      (tester) async {
    final api = _KycApi();
    final auth = FakeAuthRepository();
    await tester.pumpWidget(ProviderScope(
      overrides: [authRepositoryProvider.overrideWithValue(auth), apiProvider.overrideWithValue(api)],
      child: MaterialApp.router(
        routerConfig: GoRouter(initialLocation: '/sign-up', routes: [
          GoRoute(path: '/sign-up', builder: (_, _) => const RiderSignUpScreen()),
          GoRoute(path: '/kyc', builder: (_, _) => const Scaffold(body: Text('KYC SCREEN'))),
        ]),
      ),
    ));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('name')), 'Bayo Rider');
    await tester.enterText(find.byKey(const ValueKey('phone')), '+2348033333333');
    await tester.enterText(find.byKey(const ValueKey('email')), 'bayo@gmail.com');
    await tester.enterText(find.byKey(const ValueKey('password')), 'secret123');
    await tester.enterText(find.byKey(const ValueKey('address')), '12 Admiralty Way, Lekki');
    final signUp = find.byKey(const ValueKey('sign-up'));
    // The screen's own list: its text fields have scrollables of their own.
    await tester.scrollUntilVisible(signUp, 200, scrollable: find.byType(Scrollable).first);
    await tester.tap(signUp);
    await tester.pumpAndSettle();
    expect(auth.currentUser?.email, 'bayo@gmail.com');
    expect(api.applications.single, {
      'full_name': 'Bayo Rider',
      'phone': '+2348033333333',
      'email': 'bayo@gmail.com',
      'residential_address': '12 Admiralty Way, Lekki',
      'vehicle': 'motorcycle',
      'city': 'Lagos',
    });
    expect(auth.tokenRefreshes, 1);
    expect(find.text('KYC SCREEN'), findsOneWidget);
  });
}
