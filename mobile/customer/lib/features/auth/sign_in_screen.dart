import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/brand.dart';
import '../cart/widgets/cart_widgets.dart' show SoftBanner;
import '../location/delivery_location.dart';
import '../orders/order_parts.dart' show ProblemText;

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
    'Orders from before stay with the guest: write to customer care if you need them.';

class _SignInScreenState extends ConsumerState<SignInScreen> {
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  String? _error;
  SignInWay _about = SignInWay.email; // what [_error] belongs to

  /// Something that went well, such as "we've sent you a link".
  String? _note;
  bool _busy = false;
  bool _leaving = false;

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
    if (_leaving || !mounted || user == null || user.isAnonymous) return;
    _leaving = true;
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
    for (final c in [_name, _email, _password]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action, {SignInWay way = SignInWay.email}) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _about = way;
      _error = null;
      _note = null;
    });
    try {
      await action();
      if (mounted) _leaveIfSignedIn();
    } catch (e) {
      debugPrint('Sign-in failed: $e');
      // Closing Google's list of accounts is no error.
      if (mounted && !signInCancelled(e)) setState(() => _error = signInProblem(e, way: way));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _create(AuthRepository auth, String name) async {
    final email = _email.text.trim();
    final messenger = ScaffoldMessenger.of(context);
    await auth.signUpWithEmail(name, email, _password.text);
    try {
      await auth.sendEmailConfirmation();
      messenger.showSnackBar(SnackBar(content: Text('We sent an e-mail to $email. Open the link in it to confirm your address.')));
    } catch (_) {
      // Profile → Account has "Send the e-mail again".
    }
  }

  void _wrong(String words) => setState(() {
        _about = SignInWay.email;
        _error = words;
      });

  /// "Forgot password?": Firebase emails a link to choose a new one.
  Future<void> _forgotPassword() async {
    final email = _email.text.trim();
    if (!looksLikeEmail(email)) {
      _wrong('Type your email address first, then tap "Forgot password?" again.');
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
      testEmail = await askTestGoogleAddress(context);
      if (testEmail == null || !mounted) return;
    }
    // A guest is linked to the Google account, so the orders they placed as a guest stay theirs.
    final guest = auth.currentUser?.isAnonymous ?? false;
    await _run(
      () => guest ? auth.linkWithGoogle(testEmail: testEmail) : auth.signInWithGoogle(testEmail: testEmail),
      way: SignInWay.google,
    );
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authRepositoryProvider);
    ref.listen(authStateProvider, (before, now) {
      final user = now.value;
      if (user == null || user.isAnonymous) return;
      if (before?.value case final guest? when guest.isAnonymous && guest.uid != user.uid) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(duration: Duration(seconds: 10), content: Text(existingAccountNotice)));
      }
      // Android can read the text message by itself while the customer is still typing the code: signed in, so leave.
      if (!_busy) _leaveIfSignedIn();
    });
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(title: const Text('Sign in'), bottom: const TabBar(tabs: [Tab(text: 'Phone'), Tab(text: 'Email')])),
        body: TabBarView(children: [
          _Kept(
            ListView(padding: const EdgeInsets.all(20), children: [
              const Center(child: YummyChopsLogo()),
              const SizedBox(height: 20),
              const _GuestOrders(),
              PhoneCodeForm(
                send: auth.startPhoneSignIn,
                confirm: auth.confirmPhoneCode,
                problem: (e) => signInProblem(e, way: SignInWay.phone),
                onDone: _leaveIfSignedIn,
              ),
            ]),
          ),
          ListView(padding: const EdgeInsets.all(20), children: [
            const Center(child: YummyChopsLogo()),
            const SizedBox(height: 20),
            const _GuestOrders(),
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
            TextField(
              controller: _password,
              obscureText: true,
              autofillHints: [_creating ? AutofillHints.newPassword : AutofillHints.password],
              decoration: InputDecoration(labelText: 'Password', helperText: _creating ? 'At least 6 characters' : null),
            ),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: _busy
                  ? null
                  : () {
                      final name = _name.text.trim();
                      if (_creating && name.length < 2) {
                        _wrong('Enter your name');
                        return;
                      }
                      _run(() => _creating ? _create(auth, name) : auth.signInWithEmail(_email.text.trim(), _password.text));
                    },
              child: Text(_creating ? 'Create account' : 'Sign in'),
            ),
            ProblemText(_about == SignInWay.email ? _error : null),
            if (_note != null)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Semantics(liveRegion: true, child: Text(_note!, key: const ValueKey('sign-in-note'))),
              ),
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
              ProblemText(_about == SignInWay.google ? _error : null),
              const SizedBox(height: 8),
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

/// For a guest whose order is still on its way, before they sign in: it does not come along to an account they already have
/// (ADR-0032), nor does the code for the rider.
class _GuestOrders extends ConsumerWidget {
  const _GuestOrders();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (ref.watch(authStateProvider).value?.isAnonymous != true) return const SizedBox.shrink();
    final codes = [
      for (final o in ref.watch(myOrdersProvider).value ?? const <Order>[])
        if (activeOrderStatuses.contains(o.status)) '#${o.shortCode}',
    ];
    if (codes.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 20),
      child: SoftBanner(
        icon: Icons.receipt_long_outlined,
        actions: [OutlinedButton(onPressed: () => context.go('/profile'), child: const Text('Save your account'))],
        child: Text(codes.length == 1
            ? "You have an order as a guest: ${codes.single}. If you sign in to another account, you won't see it or its code there. "
                'Save your account instead to keep it.'
            : "You have orders as a guest: ${codes.join(', ')}. If you sign in to another account, you won't see them or their codes "
                'there. Save your account instead to keep them.'),
      ),
    );
  }
}

/// A tab that stays as it is while the other one shows: the code they wait for can still be typed.
class _Kept extends StatefulWidget {
  const _Kept(this.child);
  final Widget child;

  @override
  State<_Kept> createState() => _KeptState();
}

class _KeptState extends State<_Kept> with AutomaticKeepAliveClientMixin {
  @override
  bool get wantKeepAlive => true;

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return widget.child;
  }
}
