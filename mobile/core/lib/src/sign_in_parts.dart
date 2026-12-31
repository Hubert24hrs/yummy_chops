import 'dart:async';
import 'dart:math';

import 'package:flutter/material.dart';

import 'auth.dart';
import 'close_sheet.dart';

/// 0803…, 803…, 234803… or +234 803… as +234803…; null when it is not a Nigerian mobile number.
String? nigerianMobile(String input) {
  final digits = input.replaceAll(RegExp(r'\D'), '');
  if (input.trim().startsWith('+') && !digits.startsWith('234')) return null; // of another country
  // With the country code (also as 00234…), and with the 0 that some keep after it.
  final own = RegExp(r'^(?:(?:00)?234)?0?([789][01]\d{8})$').firstMatch(digits);
  return own == null ? null : '+234${own[1]}';
}

/// +2348031234567 as people write it: "0803 123 4567".
String _asWritten(String number) =>
    number.replaceFirstMapped(RegExp(r'^\+234(\d{3})(\d{3})(\d{4})$'), (part) => '0${part[1]} ${part[2]} ${part[3]}');

/// A phone number, then the code from the text message: to sign in, or to add the number to an account. The code can be
/// sent again after [again], and it stays typed when something goes wrong.
class PhoneCodeForm extends StatefulWidget {
  const PhoneCodeForm({super.key, required this.send, required this.confirm, required this.problem, this.onDone});

  /// Sends the code, also a second time (`AuthRepository.startPhoneSignIn`, `startAddingPhone`). An empty answer: the
  /// phone read the message by itself, and nothing has to be typed.
  final Future<String> Function(String phoneNumber) send;
  final Future<void> Function(String verificationId, String code) confirm;

  /// What went wrong, in words.
  final String Function(Object error) problem;
  final VoidCallback? onDone;

  static const again = Duration(seconds: 30);

  @override
  State<PhoneCodeForm> createState() => _PhoneCodeFormState();
}

class _PhoneCodeFormState extends State<PhoneCodeForm> {
  final _phone = TextEditingController();
  final _code = TextEditingController();
  String? _number; // the code went there
  String _verificationId = '';
  bool _busy = false;
  String? _problem;
  int _wait = 0; // seconds until the code can be sent again
  Timer? _clock;

  @override
  void dispose() {
    _clock?.cancel();
    _phone.dispose();
    _code.dispose();
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action) async {
    if (_busy) return; // two quick presses: the second can come before the button is drawn as busy
    setState(() {
      _busy = true;
      _problem = null;
    });
    try {
      await action();
    } catch (e) {
      if (mounted) setState(() => _problem = widget.problem(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _send() {
    final number = _number ?? nigerianMobile(_phone.text);
    if (number == null) {
      setState(() => _problem = 'Enter a valid Nigerian mobile number');
      return;
    }
    _run(() async {
      final id = await widget.send(number);
      if (id.isEmpty) return widget.onDone?.call();
      if (!mounted) return;
      setState(() {
        _number = number;
        _verificationId = id;
      });
      _countDown();
    });
  }

  void _countDown() {
    final until = DateTime.now().add(PhoneCodeForm.again);
    _clock?.cancel();
    setState(() => _wait = PhoneCodeForm.again.inSeconds);
    _clock = Timer.periodic(const Duration(seconds: 1), (clock) {
      // Whichever is further: a phone may stop the app's clock while they read the message in another app.
      setState(() => _wait = max(0, min(_wait - 1, until.difference(DateTime.now()).inSeconds)));
      if (_wait == 0) clock.cancel();
    });
  }

  void _confirm() {
    final code = _code.text.trim();
    if (code.isEmpty) {
      setState(() => _problem = 'Enter the code from the text message');
      return;
    }
    _run(() async {
      await widget.confirm(_verificationId, code);
      widget.onDone?.call();
    });
  }

  void _otherNumber() => setState(() {
    _clock?.cancel();
    _number = null;
    _code.clear();
    _problem = null;
  });

  @override
  Widget build(BuildContext context) {
    final number = _number;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (number == null) ...[
          TextField(
            controller: _phone,
            keyboardType: TextInputType.phone,
            autofillHints: const [AutofillHints.telephoneNumber],
            decoration: const InputDecoration(labelText: 'Phone number', hintText: '0803 000 0000'),
          ),
          const SizedBox(height: 16),
          FilledButton(onPressed: _busy ? null : _send, child: Text(_busy ? 'Sending…' : 'Send code')),
        ] else ...[
          Text('We sent a code to ${_asWritten(number)}.'),
          const SizedBox(height: 12),
          TextField(
            controller: _code,
            keyboardType: TextInputType.number,
            maxLength: 6,
            autofillHints: const [AutofillHints.oneTimeCode],
            decoration: const InputDecoration(labelText: '6-digit code'),
          ),
          const SizedBox(height: 8),
          FilledButton(onPressed: _busy ? null : _confirm, child: const Text('Verify & continue')),
          TextButton(
            onPressed: _busy || _wait > 0 ? null : _send,
            child: Text(
              _wait > 0
                  ? 'Send the code again in ${_wait ~/ 60}:${'${_wait % 60}'.padLeft(2, '0')}'
                  : 'Send the code again',
              textAlign: TextAlign.center,
            ),
          ),
          TextButton(onPressed: _busy ? null : _otherNumber, child: const Text('Change the number')),
        ],
        if (_problem != null) _ProblemText(_problem!),
      ],
    );
  }
}

class _ProblemText extends StatelessWidget {
  const _ProblemText(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 12),
    child: Semantics(
      liveRegion: true,
      child: Text(text, style: TextStyle(color: Theme.of(context).colorScheme.error)),
    ),
  );
}

/// Test server only: the Google address to sign in with; null when they changed their mind. The live app opens Google's
/// own list of accounts (see `AuthRepository.googleAsksForTestEmail`).
Future<String?> askTestGoogleAddress(BuildContext context) =>
    showDialog<String>(context: context, builder: (_) => const _TestGoogleAddress());

class _TestGoogleAddress extends StatefulWidget {
  const _TestGoogleAddress();

  @override
  State<_TestGoogleAddress> createState() => _TestGoogleAddressState();
}

class _TestGoogleAddressState extends State<_TestGoogleAddress> {
  final _email = TextEditingController();
  String? _problem;

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  void _continue() {
    final email = _email.text.trim().toLowerCase();
    if (!looksLikeEmail(email)) {
      setState(() => _problem = 'Enter a Google address, e.g. ada@gmail.com');
      return;
    }
    closeSheet(context, email);
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    scrollable: true,
    title: const Text('Continue with Google'),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text(
          'This is the test server, so there is no Google account chooser. Type the Google address to sign in with.',
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _email,
          autofocus: true,
          keyboardType: TextInputType.emailAddress,
          decoration: InputDecoration(labelText: 'Google address', errorText: _problem),
          onSubmitted: (_) => _continue(),
        ),
      ],
    ),
    actions: [
      TextButton(onPressed: () => closeSheet(context, null), child: const Text('Cancel')),
      FilledButton(onPressed: _continue, child: const Text('Continue')),
    ],
  );
}

bool looksLikeEmail(String text) => RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(text);

/// How somebody can sign in to their account and what they can add to it, with "Confirm your address" as long as the
/// address is not confirmed. For the page of an account.
class WaysToSignIn extends StatefulWidget {
  const WaysToSignIn({super.key, required this.auth});
  final AuthRepository auth;

  @override
  State<WaysToSignIn> createState() => _WaysToSignInState();
}

class _WaysToSignInState extends State<WaysToSignIn> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  late final StreamSubscription<GmUser?> _changes;
  late final AppLifecycleListener _app;
  late GmUser? _user = widget.auth.currentUser;
  SignInWay? _adding; // its fields are open
  bool _busy = false;
  SignInWay? _about; // what [_problem] and [_note] belong to
  String? _problem;
  String? _note;

  @override
  void initState() {
    super.initState();
    _changes = widget.auth.authStateChanges().listen((user) {
      if (mounted) setState(() => _user = user);
    });
    // They come back from their e-mail, where they opened the link.
    _app = AppLifecycleListener(onResume: () => unawaited(_look()));
  }

  @override
  void dispose() {
    unawaited(_changes.cancel());
    _app.dispose();
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  bool get _unconfirmed => _user != null && _user!.ways.contains(SignInWay.email) && !_user!.emailConfirmed;

  Future<void> _look() async {
    if (!_unconfirmed) return;
    try {
      await widget.auth.reloadAccount();
    } catch (_) {
      // No connection: the line stays, and the next time they come back asks again.
    }
  }

  Future<void> _run(SignInWay way, Future<void> Function() action, {String? done}) async {
    if (_busy) return; // two quick presses: the second can come before the button is drawn as busy
    setState(() {
      _busy = true;
      _about = way;
      _problem = _note = null;
    });
    try {
      await action();
      if (mounted) setState(() => _note = done);
    } catch (e) {
      if (mounted && !signInCancelled(e)) setState(() => _problem = addWayProblem(e, way));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  static const _added = 'Added. You can sign in with it from now on.';

  Future<void> _addGoogle() async {
    final auth = widget.auth;
    String? testEmail;
    if (auth.googleAsksForTestEmail) {
      testEmail = await askTestGoogleAddress(context);
      if (testEmail == null || !mounted) return;
    }
    await _run(SignInWay.google, () => auth.addGoogle(testEmail: testEmail), done: _added);
  }

  Future<void> _addEmail() async {
    if (_busy) return; // as in [_run]: the first press closes the fields, once it is done
    final email = _email.text.trim();
    final wrong = !looksLikeEmail(email)
        ? 'Enter a valid email address.'
        : _password.text.length < 6
        ? 'Use a password of at least 6 characters.'
        : null;
    if (wrong != null) {
      setState(() {
        _about = SignInWay.email;
        _problem = wrong;
      });
      return;
    }
    await _run(SignInWay.email, () => widget.auth.addEmail(email, _password.text), done: _added);
    if (!mounted || _problem != null) return;
    setState(() => _adding = null);
    unawaited(_confirm());
  }

  Future<void> _confirm() => _run(
    SignInWay.email,
    widget.auth.sendEmailConfirmation,
    done: 'Sent to ${_user?.email ?? 'your address'}. Open the link in it, then come back here.',
  );

  void _open(SignInWay way) => setState(() {
    _adding = _adding == way ? null : way;
    _problem = _note = null;
  });

  @override
  Widget build(BuildContext context) {
    final user = _user;
    if (user == null) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        ...user.ways.contains(SignInWay.email)
            ? [_Way(Icons.mail_rounded, 'Email and password', user.email), if (_unconfirmed) _confirmLine(context)]
            : [
                _Way(
                  Icons.mail_rounded,
                  'Email and password',
                  null,
                  add: 'Add an email address',
                  onAdd: _busy ? null : () => _open(SignInWay.email),
                ),
                if (_adding == SignInWay.email) _emailForm(),
              ],
        ..._words(SignInWay.email),
        const Divider(),
        user.ways.contains(SignInWay.phone)
            ? _Way(Icons.phone_rounded, 'Phone number', _asWritten(user.phone ?? ''))
            : _Way(
                Icons.phone_rounded,
                'Phone number',
                null,
                add: 'Add your phone number',
                onAdd: _busy ? null : () => _open(SignInWay.phone),
              ),
        if (_adding == SignInWay.phone && !user.ways.contains(SignInWay.phone))
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: PhoneCodeForm(
              send: widget.auth.startAddingPhone,
              confirm: widget.auth.addPhone,
              problem: (e) => addWayProblem(e, SignInWay.phone),
              onDone: () {
                if (!mounted) return;
                setState(() {
                  _adding = null;
                  _about = SignInWay.phone;
                  _note = _added;
                });
              },
            ),
          ),
        ..._words(SignInWay.phone),
        const Divider(),
        user.ways.contains(SignInWay.google)
            ? const _Way(Icons.account_circle_outlined, 'Google', 'Connected')
            : _Way(
                Icons.account_circle_outlined,
                'Google',
                null,
                add: 'Connect Google',
                onAdd: _busy ? null : () => unawaited(_addGoogle()),
              ),
        ..._words(SignInWay.google),
        if (user.ways.contains(SignInWay.apple)) ...[
          const Divider(),
          const _Way(Icons.apple_rounded, 'Apple', 'Connected'),
        ],
      ],
    );
  }

  List<Widget> _words(SignInWay way) => [
    if (_about == way && _problem != null) _ProblemText(_problem!),
    if (_about == way && _note != null)
      Padding(
        padding: const EdgeInsets.only(top: 4, bottom: 8),
        child: Semantics(liveRegion: true, child: Text(_note!)),
      ),
  ];

  /// In line with the address, beside the icon.
  Widget _confirmLine(BuildContext context) => Padding(
    padding: const EdgeInsets.only(left: 40, top: 4),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Confirm your address', style: TextStyle(fontWeight: FontWeight.w800)),
        const Text('Open the link in the e-mail from us. Then a new password can always reach you.'),
        TextButton(
          style: TextButton.styleFrom(padding: EdgeInsets.zero, alignment: Alignment.centerLeft),
          onPressed: _busy ? null : _confirm,
          child: const Text('Send the e-mail again'),
        ),
      ],
    ),
  );

  Widget _emailForm() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      TextField(
        controller: _email,
        keyboardType: TextInputType.emailAddress,
        autofillHints: const [AutofillHints.email],
        decoration: const InputDecoration(labelText: 'Email'),
      ),
      const SizedBox(height: 12),
      TextField(
        controller: _password,
        obscureText: true,
        autofillHints: const [AutofillHints.newPassword],
        decoration: const InputDecoration(labelText: 'Password', helperText: 'At least 6 characters'),
      ),
      const SizedBox(height: 12),
      FilledButton(onPressed: _busy ? null : _addEmail, child: Text(_busy ? 'Adding…' : 'Add it')),
    ],
  );
}

/// One way to sign in: what it is, and either which one they have or a button to add it.
class _Way extends StatelessWidget {
  const _Way(this.icon, this.name, this.what, {this.add, this.onAdd});
  final IconData icon;
  final String name;
  final String? what;
  final String? add;
  final VoidCallback? onAdd;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(padding: const EdgeInsets.only(top: 4), child: Icon(icon)),
        const SizedBox(width: 16),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(name, style: Theme.of(context).textTheme.titleMedium),
              if (what != null) Text(what!),
              if (add != null)
                TextButton(
                  style: TextButton.styleFrom(padding: EdgeInsets.zero, alignment: Alignment.centerLeft),
                  onPressed: onAdd,
                  child: Text(add!),
                ),
            ],
          ),
        ),
      ],
    ),
  );
}
