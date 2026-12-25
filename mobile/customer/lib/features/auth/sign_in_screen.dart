import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/brand.dart';
import '../location/delivery_location.dart';

/// Accepts 0803…, 803… or +234803… and returns E.164 (+234…), or null if not a Nigerian mobile number.
String? normaliseNigerianPhone(String input) {
  var digits = input.replaceAll(RegExp(r'[^\d+]'), '');
  // Also written as 234803… (no plus), 002348…, or +234 0803… (the trunk 0 kept after the country code).
  if (digits.startsWith('00234')) digits = '+${digits.substring(2)}';
  if (RegExp(r'^234\d{10,11}$').hasMatch(digits)) digits = '+$digits';
  if (RegExp(r'^\+2340\d{10}$').hasMatch(digits)) digits = '+234${digits.substring(5)}';
  if (RegExp(r'^\+234[789][01]\d{8}$').hasMatch(digits)) return digits;
  if (RegExp(r'^0[789][01]\d{8}$').hasMatch(digits)) return '+234${digits.substring(1)}';
  if (RegExp(r'^[789][01]\d{8}$').hasMatch(digits)) return '+234$digits';
  return null;
}

/// Phone OTP and email sign-in: Profile → "Other ways to sign in" (staff and testers use email accounts). Customers
/// never have to sign in: the app uses a guest account until they save it with Google or Apple in Profile. Router
/// redirects away once signed in to an account.
class SignInScreen extends ConsumerStatefulWidget {
  const SignInScreen({super.key});

  @override
  ConsumerState<SignInScreen> createState() => _SignInScreenState();
}

/// Shown when a guest signs in to an account they already had: the guest's own things can't come along.
const existingAccountNotice = 'You already had an account, so you are signed in to it. Your cart stays on this phone. '
    'Orders and wallet money from before stay with the guest: write to customer care if you need them.';

class _SignInScreenState extends ConsumerState<SignInScreen> {
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _phone = TextEditingController();
  final _code = TextEditingController();
  String? _verificationId;
  String? _error;

  /// Something that went well, such as "we've sent you a link".
  String? _note;
  bool _busy = false;

  /// The email tab creates an account (and asks for a name) instead of signing in.
  bool _creating = false;

  @override
  void initState() {
    super.initState();
    // The router rebuilds its pages when the sign-in state changes. That can replace this screen with a fresh
    // copy while the sign-in call is still returning, and the old copy can no longer close itself. A copy that
    // opens when the customer is already signed in therefore leaves at once.
    WidgetsBinding.instance.addPostFrameCallback((_) => _leaveIfSignedIn());
  }

  /// Leave once signed in: back to the screen that opened sign-in (the Orders or Profile tab), or to `next`.
  /// (Pushed routes don't change the web URL, so the router's redirect alone can't do this.) Right after signing in,
  /// a customer with no saved address first chooses where to deliver: GPS, typing it, or the map.
  Future<void> _leaveIfSignedIn() async {
    final user = ref.read(authRepositoryProvider).currentUser;
    if (!mounted || user == null || user.isAnonymous) return;
    final next = GoRouterState.of(context).uri.queryParameters['next'];
    await askWhereToDeliverIfNeeded(context, ref);
    if (!mounted) return;
    if (context.canPop()) {
      context.pop();
    } else {
      context.go(next ?? '/');
    }
  }

  @override
  void dispose() {
    for (final c in [_name, _email, _password, _phone, _code]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action) async {
    final auth = ref.read(authRepositoryProvider);
    final before = auth.currentUser;
    final messenger = ScaffoldMessenger.of(context);
    setState(() {
      _busy = true;
      _error = null;
      _note = null;
    });
    try {
      await action();
      final after = auth.currentUser;
      if (before != null && before.isAnonymous && after != null && after.uid != before.uid) {
        messenger.showSnackBar(const SnackBar(duration: Duration(seconds: 10), content: Text(existingAccountNotice)));
      }
      if (mounted) _leaveIfSignedIn();
    } catch (e) {
      debugPrint('Sign-in failed: $e');
      if (mounted) setState(() => _error = signInProblem(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// "Forgot password?": Firebase emails a link to choose a new one.
  Future<void> _forgotPassword() async {
    final email = _email.text.trim();
    if (!email.contains('@')) {
      setState(() => _error = 'Type your email address first, then tap "Forgot password?" again.');
      return;
    }
    await _run(() async {
      await ref.read(authRepositoryProvider).sendPasswordReset(email);
      if (mounted) setState(() => _note = "If $email has an account, we've sent it a link to choose a new password.");
    });
  }

  /// "Continue with Google". A phone on the local test server has no Google account chooser, so it asks which
  /// Google address to use (the sign-in emulator's stand-in for the chooser).
  Future<void> _google(AuthRepository auth) async {
    String? testEmail;
    if (auth.googleAsksForTestEmail) {
      testEmail = await showDialog<String>(context: context, builder: (_) => const TestGoogleAccountDialog());
      if (testEmail == null) return;
    }
    // A guest is linked to the Google account, so the orders they placed as a guest stay theirs.
    final guest = auth.currentUser?.isAnonymous ?? false;
    await _run(() => guest ? auth.linkWithGoogle(testEmail: testEmail) : auth.signInWithGoogle(testEmail: testEmail));
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authRepositoryProvider);
    // Android can read the text message by itself while the customer is still typing the code: signed in, so leave.
    ref.listen(authStateProvider, (_, next) {
      final user = next.value;
      if (_verificationId != null && !_busy && user != null && !user.isAnonymous) _leaveIfSignedIn();
    });
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(title: const Text('Sign in'), bottom: const TabBar(tabs: [Tab(text: 'Phone'), Tab(text: 'Email')])),
        body: TabBarView(children: [
          ListView(padding: const EdgeInsets.all(20), children: [
            const Center(child: YummyChopsLogo()),
            const SizedBox(height: 20),
            if (_verificationId == null) ...[
              TextField(
                controller: _phone,
                keyboardType: TextInputType.phone,
                decoration: const InputDecoration(labelText: 'Phone number', hintText: '0803 000 0000', prefixText: '🇳🇬  '),
              ),
              const SizedBox(height: 16),
              FilledButton(
                onPressed: _busy
                    ? null
                    : () {
                        final phone = normaliseNigerianPhone(_phone.text);
                        if (phone == null) {
                          setState(() => _error = 'Enter a valid Nigerian mobile number');
                          return;
                        }
                        _run(() async {
                          final id = await auth.startPhoneSignIn(phone);
                          if (mounted && id.isNotEmpty) setState(() => _verificationId = id);
                        });
                      },
                child: const Text('Send code'),
              ),
            ] else ...[
              TextField(controller: _code, keyboardType: TextInputType.number, maxLength: 6, decoration: const InputDecoration(labelText: '6-digit code')),
              const SizedBox(height: 8),
              FilledButton(
                onPressed: _busy ? null : () => _run(() => auth.confirmPhoneCode(_verificationId!, _code.text.trim())),
                child: const Text('Verify & continue'),
              ),
              TextButton(
                onPressed: _busy
                    ? null
                    : () => setState(() {
                          _verificationId = null;
                          _code.clear();
                          _error = null;
                        }),
                child: const Text('Send a new code or change the number'),
              ),
            ],
          ]),
          ListView(padding: const EdgeInsets.all(20), children: [
            const Center(child: YummyChopsLogo()),
            const SizedBox(height: 20),
            if (_creating) ...[
              TextField(
                controller: _name,
                textCapitalization: TextCapitalization.words,
                autofillHints: const [AutofillHints.name],
                decoration: const InputDecoration(labelText: 'Your name', helperText: 'Shown to the shop and the rider'),
              ),
              const SizedBox(height: 12),
            ],
            TextField(controller: _email, keyboardType: TextInputType.emailAddress, autofillHints: const [AutofillHints.email], decoration: const InputDecoration(labelText: 'Email')),
            const SizedBox(height: 12),
            TextField(controller: _password, obscureText: true, autofillHints: const [AutofillHints.password], decoration: const InputDecoration(labelText: 'Password')),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: _busy
                  ? null
                  : () {
                      final name = _name.text.trim();
                      if (_creating && name.length < 2) {
                        setState(() => _error = 'Enter your name');
                        return;
                      }
                      _run(() => _creating
                          ? auth.signUpWithEmail(name, _email.text.trim(), _password.text)
                          : auth.signInWithEmail(_email.text.trim(), _password.text));
                    },
              child: Text(_creating ? 'Create account' : 'Sign in'),
            ),
            if (_note != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_note!, key: const ValueKey('sign-in-note'))),
            if (!_creating)
              TextButton(
                key: const ValueKey('forgot-password'),
                onPressed: _busy ? null : _forgotPassword,
                child: const Text('Forgot password?'),
              ),
            TextButton(
              onPressed: _busy
                  ? null
                  : () => setState(() {
                        _creating = !_creating;
                        _error = null;
                        _note = null;
                      }),
              child: Text(_creating ? 'I already have an account' : 'Create an account'),
            ),
          ]),
        ]),
        // "Continue with Google" sits under both tabs, as on the website's sign-in page.
        bottomNavigationBar: SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              if (_error != null)
                Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
              OutlinedButton.icon(
                key: const ValueKey('google-sign-in'),
                onPressed: _busy ? null : () => _google(auth),
                icon: const Icon(Icons.account_circle_outlined),
                label: const Text('Continue with Google'),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}

/// Test server only: the Google account to sign in with (also Profile → Continue with Google). The live app opens Google's own account chooser.
class TestGoogleAccountDialog extends StatefulWidget {
  const TestGoogleAccountDialog({super.key});

  @override
  State<TestGoogleAccountDialog> createState() => _TestGoogleAccountDialogState();
}

class _TestGoogleAccountDialogState extends State<TestGoogleAccountDialog> {
  final _email = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  void _continue() {
    final email = _email.text.trim().toLowerCase();
    if (!RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(email)) {
      setState(() => _error = 'Enter a Google address, e.g. ada@gmail.com');
      return;
    }
    Navigator.of(context).pop(email);
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Continue with Google'),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('This is the test server, so there is no Google account chooser. Type the Google address to sign in with.'),
        const SizedBox(height: 12),
        TextField(
          controller: _email,
          autofocus: true,
          keyboardType: TextInputType.emailAddress,
          decoration: InputDecoration(labelText: 'Google address', errorText: _error),
          onSubmitted: (_) => _continue(),
        ),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
        FilledButton(onPressed: _continue, child: const Text('Continue')),
      ],
    );
  }
}
