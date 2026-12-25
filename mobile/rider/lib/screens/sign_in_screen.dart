import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../brand.dart';
import '../providers.dart';

class RiderSignInScreen extends ConsumerStatefulWidget {
  const RiderSignInScreen({super.key});

  @override
  ConsumerState<RiderSignInScreen> createState() => _RiderSignInScreenState();
}

class _RiderSignInScreenState extends ConsumerState<RiderSignInScreen> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  String? _error;
  String? _note;
  bool _busy = false;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _run(Future<void> Function(AuthRepository auth) action) async {
    setState(() {
      _busy = true;
      _error = null;
      _note = null;
    });
    try {
      await action(ref.read(authRepositoryProvider));
    } catch (e) {
      if (mounted) setState(() => _error = signInProblem(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _signIn() => _run((auth) async {
        await auth.signInWithEmail(_email.text.trim(), _password.text);
        auth.sessionEnded.value = false; // signed in again: the notice has done its job
      });

  Future<void> _forgotPassword() async {
    final email = _email.text.trim();
    if (!email.contains('@')) {
      setState(() => _error = 'Type your email address first, then tap "Forgot password?" again.');
      return;
    }
    await _run((auth) async {
      await auth.sendPasswordReset(email);
      if (mounted) setState(() => _note = "If $email has an account, we've sent it a link to choose a new password.");
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.all(24), children: [
          const SizedBox(height: 24),
          const Center(child: YummyChopsLogo(height: 150)),
          const SizedBox(height: 16),
          Text('Yummy Chops Rider', style: Theme.of(context).textTheme.headlineLarge),
          const SizedBox(height: 4),
          const Text('Sign in with your rider account. New riders sign up first, then send a photo of their ID card here.'),
          const SizedBox(height: 24),
          // Signed out because the session ended elsewhere (the password was changed or the account deleted).
          ValueListenableBuilder<bool>(
            valueListenable: ref.read(authRepositoryProvider).sessionEnded,
            builder: (context, ended, _) => !ended
                ? const SizedBox.shrink()
                : Container(
                    key: const ValueKey('session-ended'),
                    margin: const EdgeInsets.only(bottom: 16),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: Theme.of(context).colorScheme.errorContainer,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(
                      "You've been signed out because this account's password or access changed. Sign in again to carry on.",
                      style: TextStyle(color: Theme.of(context).colorScheme.onErrorContainer),
                    ),
                  ),
          ),
          const SizedBox(height: 8),
          TextField(controller: _email, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Email')),
          const SizedBox(height: 12),
          TextField(controller: _password, obscureText: true, decoration: const InputDecoration(labelText: 'Password')),
          const SizedBox(height: 20),
          FilledButton(
            onPressed: _busy ? null : _signIn,
            child: const Text('Sign in'),
          ),
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
          if (_note != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_note!)),
          const SizedBox(height: 12),
          TextButton(
            key: const ValueKey('forgot-password'),
            onPressed: _busy ? null : _forgotPassword,
            child: const Text('Forgot password?'),
          ),
          TextButton(
            key: const ValueKey('become-a-rider'),
            // Not pushed on top of this page: this page goes the moment an account exists, and would take the
            // sign-up with it before the application was sent.
            onPressed: () => context.go('/sign-up'),
            child: const Text('New here? Become our rider'),
          ),
        ]),
      ),
    );
  }
}
