import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:image_picker/image_picker.dart';

/// Photos from the rider's phone: of their ID card, of what was handed over, and for a request to our team.
enum PhotoFrom { camera, gallery }

/// Takes or picks a photo, already made smaller for the upload. A fake in tests.
abstract class PhotoSource {
  /// Null when they changed their mind.
  Future<Uint8List?> pick(PhotoFrom from);
}

class ImagePickerSource implements PhotoSource {
  final _picker = ImagePicker();

  @override
  Future<Uint8List?> pick(PhotoFrom from) async {
    final file = await _picker.pickImage(
      source: from == PhotoFrom.camera ? ImageSource.camera : ImageSource.gallery,
      maxWidth: 1600,
      maxHeight: 1600,
      imageQuality: 75,
    );
    return file?.readAsBytes();
  }
}

final photoSourceProvider = Provider<PhotoSource>((ref) => ImagePickerSource());

/// Why there is no photo, and what else can be done.
String whyNoPhoto(Object error, PhotoFrom from) => switch (error) {
  PlatformException(code: 'camera_access_denied' || 'camera_access_restricted') =>
    "The app may not use the camera. You can allow it in your phone's settings, or choose a photo from your phone.",
  PlatformException(code: 'photo_access_denied' || 'photo_access_restricted') =>
    "The app may not see your photos. You can allow it in your phone's settings, or take a photo.",
  PlatformException(code: 'no_available_camera') =>
    'This phone has no camera that we can open. Choose a photo from your phone instead.',
  _ =>
    from == PhotoFrom.camera
        ? 'The camera did not open. Please try again, or choose a photo from your phone.'
        : 'That photo could not be opened. Please choose another one.',
};

/// "Take a photo" and "Choose a photo". When one of them does not work it says why, and the other one stays.
class AddPhotoButtons extends ConsumerStatefulWidget {
  const AddPhotoButtons({super.key, required this.onPhoto});
  final ValueChanged<Uint8List> onPhoto;

  @override
  ConsumerState<AddPhotoButtons> createState() => _AddPhotoButtonsState();
}

class _AddPhotoButtonsState extends ConsumerState<AddPhotoButtons> {
  bool _open = false;
  String? _problem;

  Future<void> _pick(PhotoFrom from) async {
    if (_open) return;
    setState(() {
      _open = true;
      _problem = null;
    });
    try {
      final photo = await ref.read(photoSourceProvider).pick(from);
      if (photo != null && mounted) widget.onPhoto(photo);
    } catch (e) {
      if (mounted) setState(() => _problem = whyNoPhoto(e, from));
    } finally {
      if (mounted) setState(() => _open = false);
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      OutlinedButton.icon(
        onPressed: _open ? null : () => _pick(PhotoFrom.camera),
        icon: const Icon(Icons.photo_camera_rounded),
        label: const Text('Take a photo'),
      ),
      const SizedBox(height: 8),
      OutlinedButton.icon(
        onPressed: _open ? null : () => _pick(PhotoFrom.gallery),
        icon: const Icon(Icons.photo_library_rounded),
        label: const Text('Choose a photo'),
      ),
      if (_problem case final problem?)
        Padding(
          padding: const EdgeInsets.only(top: 12),
          child: Semantics(
            liveRegion: true,
            child: Text(problem, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
        ),
    ],
  );
}

/// A small photo. Pressing it shows all of it.
class PhotoThumb extends StatelessWidget {
  const PhotoThumb(this.photo, {super.key, required this.label});
  final Uint8List photo;

  /// What a screen reader says, and the title of the large one.
  final String label;

  static const size = 88.0;

  void _show(BuildContext context) => showDialog<void>(
    context: context,
    builder: (dialog) => Dialog.fullscreen(
      child: Scaffold(
        appBar: AppBar(
          leading: IconButton(
            tooltip: 'Close',
            onPressed: () => Navigator.pop(dialog),
            icon: const Icon(Icons.close_rounded),
          ),
          title: Text(label),
        ),
        body: InteractiveViewer(
          child: Center(
            child: Image.memory(
              photo,
              semanticLabel: label,
              errorBuilder: (_, _, _) => const Text("This photo can't be shown on this phone."),
            ),
          ),
        ),
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    label: label,
    onTap: () => _show(context),
    excludeSemantics: true,
    child: ClipRRect(
      borderRadius: BorderRadius.circular(GmRadius.md),
      child: Material(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        child: InkWell(
          onTap: () => _show(context),
          child: SizedBox.square(
            dimension: size,
            child: Image.memory(
              photo,
              fit: BoxFit.cover,
              cacheWidth: (size * MediaQuery.devicePixelRatioOf(context)).round(),
              errorBuilder: (_, _, _) => const Icon(Icons.broken_image_rounded),
            ),
          ),
        ),
      ),
    ),
  );
}

/// A photo that is on its way to the server, or that did not get there ([problem]): then it can be sent again.
class PhotoOnItsWay extends StatelessWidget {
  const PhotoOnItsWay(this.photo, {super.key, required this.problem, required this.onAgain, required this.onLeaveOut});
  final Uint8List photo;
  final String? problem;
  final VoidCallback onAgain;
  final VoidCallback onLeaveOut;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Row(
        children: [
          PhotoThumb(photo, label: 'Your photo'),
          const SizedBox(width: 12),
          Expanded(
            child: Semantics(
              liveRegion: true,
              child: Text(
                problem ?? 'Sending your photo…',
                style: TextStyle(
                  fontWeight: FontWeight.w700,
                  color: problem == null ? null : Theme.of(context).colorScheme.error,
                ),
              ),
            ),
          ),
        ],
      ),
      if (problem != null) ...[
        const SizedBox(height: 8),
        OutlinedButton(onPressed: onAgain, child: const Text('Send the photo again')),
        TextButton(onPressed: onLeaveOut, child: const Text('Leave it out')),
      ],
    ],
  );
}
