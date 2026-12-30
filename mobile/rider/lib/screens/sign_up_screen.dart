import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../account.dart';
import '../pages.dart' show HelpButton;
import '../providers.dart';
import 'kyc_screen.dart';

/// Where Yummy Chops delivers.
const _cities = ['Lagos', 'Enugu'];

/// "Become our rider" (docs/adr/0039-riders-one-id-card.md): full name, WhatsApp number, email and residential address,
/// plus a password when there is no account yet. Then straight on to the KYC.
class RiderSignUpScreen extends ConsumerStatefulWidget {
  const RiderSignUpScreen({super.key});

  @override
  ConsumerState<RiderSignUpScreen> createState() => _RiderSignUpScreenState();
}

class _RiderSignUpScreenState extends ConsumerState<RiderSignUpScreen> {
  final _name = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _address = TextEditingController();
  String _vehicle = 'motorcycle';
  String _city = _cities.first;
  bool _busy = false;
  String? _error;

  /// What the server says to somebody it has as a rider already, and whether they may ride.
  ({String words, bool rides})? _known;

  @override
  void initState() {
    super.initState();
    final user = ref.read(authRepositoryProvider).currentUser;
    _name.text = user?.name ?? '';
    _email.text = user?.email ?? '';
  }

  @override
  void dispose() {
    for (final c in [_name, _phone, _email, _password, _address]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _check(bool needsPassword) {
    if (_name.text.trim().length < 2) return 'Enter your full name';
    if (_phone.text.trim().length < 7) return 'Enter your WhatsApp number';
    if (!RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(_email.text.trim())) return 'Enter a valid email address';
    if (_address.text.trim().length < 5) return 'Enter where you live';
    if (needsPassword && _password.text.length < 6) return 'Choose a password of at least 6 characters';
    return null;
  }

  Future<void> _signUp() async {
    if (_busy) return; // two quick presses: the second can come before this is drawn
    final auth = ref.read(authRepositoryProvider);
    final hasAccount = auth.currentUser != null;
    final problem = _check(!hasAccount);
    if (problem != null) {
      setState(() => _error = problem);
      return;
    }
    setState(() {
      _busy = true;
      _error = _known = null;
    });
    // Read before the first wait: the application must be sent even when this page is gone by then.
    final api = ref.read(apiProvider);
    final application = {
      'full_name': _name.text.trim(),
      'phone': _phone.text.trim(),
      'email': _email.text.trim(),
      'residential_address': _address.text.trim(),
      'vehicle': _vehicle,
      'city': _city,
    };
    try {
      if (!hasAccount) {
        await auth.signUpWithEmail(_name.text.trim(), _email.text.trim(), _password.text);
        // Nobody waits for it, and "Ways to sign in" can send it again. Without a confirmed address a rider who typed it
        // wrong finds out when they need a new password.
        auth.sendEmailConfirmation().ignore();
      }
      String? known;
      try {
        await api.applyAsRider(application);
      } on ApiException catch (e) {
        if (e.status != 409) rethrow;
        known = e.message;
      }
      await auth.refreshToken(); // the account is now a rider: the next requests must carry that
      // Waiting to be checked: an earlier try got through and only its answer was lost.
      final status = known == null ? 'pending' : await _statusNow(api);
      if (!mounted) return;
      ref.invalidate(riderProfileProvider);
      ref.invalidate(riderKycProvider);
      if (known == null || status == 'pending') return context.go('/kyc');
      setState(() => _known = (words: known!, rides: status == 'active'));
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (e) {
      if (mounted) setState(() => _error = signInProblem(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Null when it is not to be known now.
  Future<String?> _statusNow(GudMealApi api) async {
    try {
      return (await api.riderProfile()).status;
    } on ApiException {
      return null;
    }
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(authRepositoryProvider).currentUser;
    final hasAccount = user != null;
    // Opened from the sign-in page there is nothing underneath to go back to: back leads there (or to the dashboard
    // once signed in).
    final hasPrevious = Navigator.canPop(context);
    return PopScope(
      canPop: hasPrevious,
      onPopInvokedWithResult: (popped, _) {
        if (!popped && !_busy) context.go('/sign-in');
      },
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Become our rider'),
          leading: hasPrevious ? null : BackButton(onPressed: _busy ? null : () => context.go('/sign-in')),
        ),
        body: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            const Text('Sign up, then send a photo of one valid ID card: your National ID card or NIN slip, '
                "driver's licence, voter's card or international passport. When the team has checked it you get the "
                'Verified badge and can start delivering.'),
            const SizedBox(height: 16),
            TextField(key: const ValueKey('name'), controller: _name, textCapitalization: TextCapitalization.words,
                decoration: const InputDecoration(labelText: 'Full name', helperText: 'As it stands on your ID card')),
            const SizedBox(height: 12),
            TextField(key: const ValueKey('phone'), controller: _phone, keyboardType: TextInputType.phone,
                decoration: const InputDecoration(labelText: 'WhatsApp phone number', hintText: '+234 803 000 0000')),
            const SizedBox(height: 12),
            TextField(key: const ValueKey('email'), controller: _email, keyboardType: TextInputType.emailAddress,
                enabled: user?.email == null, decoration: const InputDecoration(labelText: 'Email')),
            if (!hasAccount) ...[
              const SizedBox(height: 12),
              TextField(key: const ValueKey('password'), controller: _password, obscureText: true,
                  decoration: const InputDecoration(labelText: 'Password', helperText: 'At least 6 characters')),
            ],
            const SizedBox(height: 12),
            TextField(key: const ValueKey('address'), controller: _address,
                decoration: const InputDecoration(labelText: 'Residential address')),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              initialValue: _vehicle,
              decoration: const InputDecoration(labelText: 'Vehicle'),
              items: const [
                DropdownMenuItem(value: 'motorcycle', child: Text('Motorcycle')),
                DropdownMenuItem(value: 'bicycle', child: Text('Bicycle')),
                DropdownMenuItem(value: 'car', child: Text('Car')),
              ],
              onChanged: (v) => setState(() => _vehicle = v ?? 'motorcycle'),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              key: const ValueKey('city'),
              initialValue: _city,
              decoration: const InputDecoration(labelText: 'City you will ride in'),
              items: [for (final city in _cities) DropdownMenuItem(value: city, child: Text(city))],
              onChanged: (v) => setState(() => _city = v ?? _cities.first),
            ),
            const SizedBox(height: 20),
            FilledButton(
              key: const ValueKey('sign-up'),
              onPressed: _busy ? null : _signUp,
              child: const Text('Sign up as a rider'),
            ),
            const SizedBox(height: 8),
            Wrap(alignment: WrapAlignment.center, crossAxisAlignment: WrapCrossAlignment.center, children: [
              const Text('How we use your details:'),
              TextButton(onPressed: () => openPrivacyPolicy(context, ref), child: const Text('Privacy policy')),
            ]),
            if (_error ?? _known?.words case final words?)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Semantics(
                  liveRegion: true,
                  child: Text(words, style: TextStyle(color: Theme.of(context).colorScheme.error)),
                ),
              ),
            if (_known case final known?)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: known.rides
                    ? FilledButton(onPressed: () => context.go('/'), child: const Text('Go to your jobs'))
                    : const HelpButton(),
              ),
          ],
        ),
      ),
    );
  }
}
