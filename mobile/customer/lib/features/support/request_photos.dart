import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:image_picker/image_picker.dart';

import '../../providers.dart';
import '../orders/order_parts.dart' show ProblemText;

/// The photos of a request to our team (ADR-0042): taking or choosing one, and showing the ones that were sent. The
/// server takes [photosPerRequest] of them.
const photosPerRequest = 4;

enum PhotoFrom { camera, gallery }

/// Takes or picks a photo, already made smaller for the upload. A fake in tests.
abstract class PhotoSource {
  /// Null when they changed their mind.
  Future<Uint8List?> pick(PhotoFrom from);
}

class PhonePhotos implements PhotoSource {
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

final photoSourceProvider = Provider<PhotoSource>((ref) => PhonePhotos());

/// Why there is no photo, and what else can be done.
String whyNoPhoto(Object error, PhotoFrom from) => switch (error) {
  PlatformException(code: 'camera_access_denied' || 'camera_access_restricted') =>
    "Yummy Chops may not use the camera. You can allow it in your phone's settings, or choose a photo from your phone.",
  PlatformException(code: 'photo_access_denied' || 'photo_access_restricted') =>
    "Yummy Chops may not see your photos. You can allow it in your phone's settings, or take a photo.",
  PlatformException(code: 'no_available_camera') =>
    'This phone has no camera that we can open. Choose a photo from your phone instead.',
  _ =>
    from == PhotoFrom.camera
        ? 'The camera did not open. Please try again, or choose a photo from your phone.'
        : 'That photo could not be opened. Please choose another one.',
};

/// "Take a photo" and "Choose from my phone". When one of them does not work it says why, and the other one stays.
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
        icon: const Icon(Icons.photo_camera_outlined),
        label: const Text('Take a photo'),
      ),
      const SizedBox(height: 8),
      OutlinedButton.icon(
        onPressed: _open ? null : () => _pick(PhotoFrom.gallery),
        icon: const Icon(Icons.photo_library_outlined),
        label: const Text('Choose from my phone'),
      ),
      ProblemText(_problem),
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
            onPressed: () => closeSheet(dialog),
            icon: const Icon(Icons.close_rounded),
          ),
          title: Text(label),
        ),
        body: InteractiveViewer(
          child: Center(
            child: Image.memory(
              photo,
              semanticLabel: label,
              errorBuilder: (_, _, _) => const Text('This photo can’t be shown on this phone.'),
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
              errorBuilder: (_, _, _) => const Icon(Icons.broken_image_outlined),
            ),
          ),
        ),
      ),
    ),
  );
}

/// The photos that our team has of a request. Each one is loaded on its own, with the customer's token.
class SentPhotos extends StatelessWidget {
  const SentPhotos({super.key, required this.ticketId, required this.count});
  final String ticketId;
  final int count;

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 8,
    runSpacing: 8,
    children: [
      for (var n = 0; n < count; n++)
        _SentPhoto(key: ValueKey(n), photo: (ticketId: ticketId, number: n), label: 'Photo ${n + 1} of $count'),
    ],
  );
}

class _SentPhoto extends ConsumerWidget {
  const _SentPhoto({super.key, required this.photo, required this.label});
  final TicketPhoto photo;
  final String label;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final scheme = Theme.of(context).colorScheme;
    final read = ref.watch(ticketPhotoProvider(photo));
    if (read.value case final bytes?) return PhotoThumb(bytes, label: label);
    return Container(
      width: PhotoThumb.size,
      height: PhotoThumb.size,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(GmRadius.md),
      ),
      child: read.isLoading
          ? Semantics(
              label: '$label is loading',
              child: const SizedBox.square(dimension: 24, child: CircularProgressIndicator(strokeWidth: 3)),
            )
          : IconButton(
              tooltip: '$label did not load. Try again',
              onPressed: () => ref.invalidate(ticketPhotoProvider(photo)),
              icon: const Icon(Icons.refresh_rounded),
            ),
    );
  }
}
