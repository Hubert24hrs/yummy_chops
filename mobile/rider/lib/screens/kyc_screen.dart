import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../job_widgets.dart' show LoadError, OneAtATime, ProblemNote;
import '../pages.dart' show HelpButton, ReadsAgain;
import '../photos.dart';
import '../providers.dart';

/// The rider's KYC (docs/adr/0039-riders-one-id-card.md): one valid ID card, which the team checks before the rider may
/// go online.
final riderKycProvider = AsyncNotifierProvider<RiderKyc, Map<String, dynamic>>(RiderKyc.new);

class RiderKyc extends AsyncNotifier<Map<String, dynamic>> {
  @override
  Future<Map<String, dynamic>> build() => ref.watch(apiProvider).riderKyc();

  /// Carries out one step. The server answers with the KYC as it then is, so the dashboard shows it as well, also when
  /// the rider has left the KYC screen by then.
  Future<void> send(Future<Map<String, dynamic>> Function(GudMealApi api) step) async {
    final kyc = await step(ref.read(apiProvider));
    if (!ref.mounted) return; // signed out meanwhile
    final refreshing = state.isLoading;
    state = AsyncData(kyc);
    if (refreshing) ref.invalidateSelf(); // that refresh may not know of this step yet: a new one takes its place
  }
}

/// The photo the team has. A new photo has a new time of upload, so it is loaded in place of the old one.
final _idPhotoProvider = FutureProvider.autoDispose
    .family<Uint8List, String?>((ref, uploadedAt) => ref.watch(apiProvider).idCardPhoto());

/// Our team has suspended this rider. An older server does not say it here; for one whose sign-up was turned down it is not so.
bool _isSuspended(Map<String, dynamic> kyc) => kyc['suspended'] == true;

/// What the KYC's status means for the rider: a title and a line under it. For one who is suspended nothing here matters but
/// that, in the words of the notice they got.
(String, String) kycStatusText(Map<String, dynamic> kyc) {
  if (_isSuspended(kyc)) {
    return (
      'Your rider account is suspended',
      "You can't take deliveries for now. To know why, or if you think this is a mistake, write to our team under Help.",
    );
  }
  final missing = (kyc['missing'] as List?) ?? const [];
  final todo = '${missing.length == 1 ? '1 thing' : '${missing.length} things'} still to do: ${missing.join(', ')}.';
  final note = (kyc['review_note'] as String?)?.trim() ?? '';
  return switch (kyc['status']) {
    'verified' => ('Verified', 'You can go online and take deliveries.'),
    'submitted' => ('With the team for review', 'We check your ID and let you know. No changes meanwhile.'),
    'needs_changes' => (
        'Please fix your KYC',
        [note.isEmpty ? 'The team asked for a new photo of your ID.' : note, if (missing.isNotEmpty) todo].join('\n'),
      ),
    'rejected' => ('Not approved', note.isEmpty ? 'Your sign-up was not approved.' : note),
    _ => ('Complete your KYC', missing.isEmpty ? 'All done: submit it for checking.' : todo),
  };
}

class KycScreen extends ConsumerStatefulWidget {
  const KycScreen({super.key});

  @override
  ConsumerState<KycScreen> createState() => _KycScreenState();
}

class _KycScreenState extends ConsumerState<KycScreen> with ReadsAgain, OneAtATime {
  @override
  void readAgain() {
    if (!ref.read(riderKycProvider).isLoading) ref.invalidate(riderKycProvider);
  }

  String? _choosing; // the kind of ID being saved: shown as chosen at once
  bool _picking = false; // the camera or the phone's photos are open
  bool _uploading = false;
  Uint8List? _sent; // the photo sent from this screen: shown without loading it from the server

  /// One step at a time: the kind of ID, its photo, Submit. A refused step leaves everything as it was saved.
  Future<void> _send(
    Future<Map<String, dynamic>> Function(GudMealApi api) step, {
    String? kind,
    Uint8List? photo,
  }) async {
    if (!takesPress) return;
    setState(() {
      _choosing = kind;
      _uploading = photo != null;
    });
    try {
      await once(null, (_) async {
        await ref.read(riderKycProvider.notifier).send(step);
        _sent = photo ?? _sent;
      });
    } finally {
      // The rider may have left the screen while the request ran.
      if (mounted) {
        setState(() {
          _choosing = null;
          _uploading = false;
        });
      }
    }
  }

  Future<void> _sendPhoto(PhotoFrom from) async {
    if (_picking) return;
    _picking = true;
    final Uint8List? picked;
    try {
      picked = await ref.read(photoSourceProvider).pick(from);
    } catch (e) {
      if (mounted) setState(() => problem = whyNoPhoto(e, from));
      return;
    } finally {
      _picking = false;
    }
    if (picked == null || !mounted) return;
    final photo = picked;
    await _send((api) => api.uploadIdCard(base64Encode(photo)), photo: photo);
  }

  @override
  Widget build(BuildContext context) {
    final kyc = ref.watch(riderKycProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Your KYC')),
      body: kyc.when(
        skipError: true, // asking again failed: what we know stays on the screen
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: LoadError(e, onRetry: () => ref.refresh(riderKycProvider.future)),
          ),
        ),
        data: (k) => SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              KycStatusCard(kyc: k),
              // Our team decides once more, about a new application and a new photo.
              if (k['status'] == 'rejected' && !_isSuspended(k))
                Padding(
                  padding: const EdgeInsets.only(top: 16),
                  child: FilledButton(onPressed: () => context.push('/sign-up'), child: const Text('Sign up again')),
                ),
              ...k['editable'] == true ? _form(k) : _idCard(k),
              if (k['status'] != 'verified' || _isSuspended(k))
                const Padding(padding: EdgeInsets.only(top: 24), child: HelpButton()),
            ],
          ),
        ),
      ),
    );
  }

  /// The kind of ID and one photo of it, then Submit.
  List<Widget> _form(Map<String, dynamic> kyc) {
    final name = (kyc['full_name'] as String?)?.trim() ?? '';
    final photo = _photo(kyc);
    final uploaded = photo != null;
    final missing = (kyc['missing'] as List?) ?? const [];
    return [
      const _Heading('Your ID card'),
      Text.rich(TextSpan(children: [
        const TextSpan(text: 'One valid ID is enough. The name on it must be the name you signed up with'),
        if (name.isNotEmpty) ...[
          const TextSpan(text: ': '),
          TextSpan(text: name, style: const TextStyle(fontWeight: FontWeight.w700)),
        ],
        const TextSpan(text: '.'),
      ])),
      const SizedBox(height: 8),
      RadioGroup<String>(
        groupValue: _choosing ?? kyc['id_type'] as String?,
        onChanged: (kind) {
          if (kind != null) _send((api) => api.updateRiderKyc(kind), kind: kind);
        },
        child: Column(children: [
          for (final (key, label) in _kinds(kyc))
            RadioListTile(value: key, enabled: !busy, contentPadding: EdgeInsets.zero, title: Text(label)),
        ]),
      ),
      ListTile(
        contentPadding: const EdgeInsets.only(left: 8), // in line with the radio buttons above
        horizontalTitleGap: 24,
        leading: uploaded
            ? const Icon(Icons.check_circle_rounded, color: GmLight.success)
            : const Icon(Icons.add_a_photo_rounded),
        title: const Text('A photo of your ID'),
        subtitle: Text(_uploading
            ? 'Uploading…'
            : uploaded
                ? 'Uploaded'
                : 'In good light, with every word easy to read'),
        trailing: _uploading ? const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2)) : null,
      ),
      if (photo != null) Padding(padding: const EdgeInsets.only(bottom: 12), child: photo),
      OutlinedButton.icon(
        onPressed: busy ? null : () => _sendPhoto(PhotoFrom.camera),
        icon: const Icon(Icons.photo_camera_rounded),
        label: Text(uploaded ? 'Take a new photo' : 'Take a photo'),
      ),
      const SizedBox(height: 8),
      OutlinedButton.icon(
        onPressed: busy ? null : () => _sendPhoto(PhotoFrom.gallery),
        icon: const Icon(Icons.photo_library_rounded),
        label: Text(uploaded ? 'Choose another photo' : 'Choose a photo'),
      ),
      const SizedBox(height: 20),
      FilledButton(
        key: const ValueKey('submit-kyc'),
        onPressed: busy || missing.isNotEmpty ? null : () => _send((api) => api.submitRiderKyc()),
        child: const Text('Submit for checking'),
      ),
      if (problem case final text?) ProblemNote(text),
    ];
  }

  /// The ID the team has, while nothing can be changed.
  List<Widget> _idCard(Map<String, dynamic> kyc) {
    final photo = _photo(kyc);
    if (photo == null) return const [];
    return [
      const _Heading('Your ID card'),
      for (final (key, label) in _kinds(kyc))
        if (key == kyc['id_type']) Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(label)),
      photo,
    ];
  }

  /// The kinds of ID the team takes, as the server lists them: each one's key and label.
  List<(String, String)> _kinds(Map<String, dynamic> kyc) =>
      [for (final Map t in (kyc['id_types'] as List?) ?? const []) ('${t['key']}', '${t['label']}')];

  Widget? _photo(Map<String, dynamic> kyc) {
    final Map? card = (kyc['documents'] as Map?)?['id_card'];
    return card?['uploaded'] == true ? _IdPhoto(sent: _sent, uploadedAt: card?['uploaded_at'] as String?) : null;
  }
}

/// The KYC's state at the top of the KYC screen and on the home screen.
class KycStatusCard extends StatelessWidget {
  const KycStatusCard({super.key, required this.kyc, this.onTap});
  final Map<String, dynamic> kyc;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final (title, body) = kycStatusText(kyc);
    final (icon, color) = switch (kyc['status']) {
      _ when _isSuspended(kyc) => (Icons.block_rounded, GmLight.warning),
      'verified' => (Icons.verified_rounded, GmLight.success),
      'submitted' => (Icons.hourglass_top_rounded, GmLight.info),
      'needs_changes' || 'rejected' => (Icons.error_rounded, GmLight.warning),
      _ => (Icons.badge_rounded, Theme.of(context).colorScheme.primary),
    };
    return Card(
      key: const ValueKey('kyc-status'),
      child: ListTile(
        leading: Icon(icon, color: color, size: 32),
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.w800)),
        subtitle: Text(body),
        trailing: onTap == null ? null : const Icon(Icons.chevron_right_rounded),
        onTap: onTap,
      ),
    );
  }
}

/// The photo of the ID that the team has: the one sent from this screen, or the server's copy.
class _IdPhoto extends ConsumerWidget {
  const _IdPhoto({required this.sent, required this.uploadedAt});
  final Uint8List? sent;
  final String? uploadedAt;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final photo = sent == null ? ref.watch(_idPhotoProvider(uploadedAt)) : AsyncData(sent!);
    return ClipRRect(
      borderRadius: BorderRadius.circular(GmRadius.md),
      child: Container(
        height: 220,
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        alignment: Alignment.center,
        child: photo.when(
          loading: () => const CircularProgressIndicator(),
          error: (_, _) => TextButton(
            onPressed: () => ref.invalidate(_idPhotoProvider(uploadedAt)),
            child: const Text("We couldn't load your photo. Try again"),
          ),
          data: (bytes) => Image.memory(
            bytes,
            semanticLabel: 'The photo of your ID',
            errorBuilder: (_, _, _) => const Text("We couldn't show your photo"),
          ),
        ),
      ),
    );
  }
}

class _Heading extends StatelessWidget {
  const _Heading(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 24, bottom: 8),
        child: Text(text, style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
      );
}
