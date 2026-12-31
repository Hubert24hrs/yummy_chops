import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../providers.dart';
import '../../ui/components.dart';
import '../../widgets.dart' show WholeText;
import '../profile/account_section.dart' show SaveAccountCard;

// Screens the website already had and the app did not: the help centre, the two sign-ups (sell on Yummy Chops,
// ride with Yummy Chops) and tracking a package by its number. The words match the website's pages.

/// Help centre: common questions, privacy and terms, in the words of the website's /help.
///
/// The first answer comes from the server with the rates of now ([feesTextProvider]); this is what it says until then.
const helpFaqs = [
  (
    'How are fees calculated?',
    'Delivery fees depend on distance and are shown before you pay. A service fee applies, plus a fee on small delivery '
        'orders, and VAT on these fees. The total you approve is exactly what you pay.'
  ),
  (
    'How do I pay?',
    'By card, bank transfer or USSD on a secure payment page. We send your order once your payment is confirmed.'
  ),
  (
    'Is my payment safe?',
    'Payments are processed on a secure page by our payment partners. Yummy Chops never sees your card details and '
        'will never ask for your PIN or OTP.'
  ),
  (
    "What if the shop can't fulfil my order?",
    "If the shop turns your order down or doesn't confirm it in time, everything you paid goes back to you without you "
        'asking. If only something in it is sold out, nothing is replaced without your yes: you can take what the shop '
        "offers instead, leave it out, or cancel the order. What you don't get is refunded."
  ),
  (
    'Can I cancel?',
    'Yes, while the order still shows "Cancel": an order from a shop until the shop accepts it, a package until a rider '
        'takes it. If we find no rider for a long time we tell you, and you can cancel then too. Each time you get back '
        'everything you paid. After that, open the order and press "Report a problem".'
  ),
  (
    'What is the delivery code?',
    'A 4-digit code shown on your order. Give it to the rider only when you have your order: it confirms the delivery. '
        'If you collect the order yourself, show the shop your pickup code.'
  ),
  (
    'Something was missing or wrong',
    'Open the order and press "Report a problem" within 48 hours, with photos if you like. Our team looks into it, and '
        'you find the answer in Support, under Your requests. Approved refunds go back the way you paid.'
  ),
  (
    'When do I get my refund?',
    "You can follow it on the order's page. Your bank can take up to 10 working days to show the money. If the bank "
        "can't tell which account you paid from, we ask you there for your bank account and send it to that one."
  ),
];

/// The policies are pages of the website, so there is one text of each. Until the owner has completed and approved one,
/// its page says so (apps/web/src/lib/legal.ts).
final policyPages = [
  ('Terms of Service', Uri.parse('https://yummy247.com/terms')),
  ('Refund and cancellation policy', Uri.parse('https://yummy247.com/refunds')),
  ('Delivery policy', Uri.parse('https://yummy247.com/delivery')),
  ('Privacy policy', privacyPolicyUrl),
];

class HelpScreen extends ConsumerWidget {
  const HelpScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final fees = ref.watch(feesTextProvider).value;
    Widget block(String title, String body) => Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
            const SizedBox(height: 6),
            Text(body),
          ]),
        );
    return Scaffold(
      appBar: AppBar(title: const Text('Help centre')),
      body: ListView(padding: const EdgeInsets.only(bottom: 32), children: [
        for (final (i, (q, a)) in helpFaqs.indexed)
          ExpansionTile(
            title: Text(q, style: const TextStyle(fontWeight: FontWeight.w600)),
            childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
            expandedCrossAxisAlignment: CrossAxisAlignment.start,
            children: [Text(i == 0 ? fees ?? a : a)],
          ),
        block(
          'Privacy',
          'We process your data under the Nigeria Data Protection Act 2023 to deliver orders, prevent fraud and suggest '
              'what you may like. Under Profile you can switch the suggestions off, download your data or delete your '
              'account.',
        ),
        block(
          'Terms',
          'Orders are prepared by independent partner restaurants and shops. Prices include VAT where applicable. '
              'You pay by card, bank transfer or USSD on a secure payment page. Our policies are on our website:',
        ),
        for (final (title, url) in policyPages)
          ListTile(
            dense: true,
            leading: const Icon(Icons.description_outlined),
            title: Text(title, style: TextStyle(color: theme.colorScheme.primary, fontWeight: FontWeight.w700)),
            trailing: const Icon(Icons.open_in_new_rounded, size: 18),
            onTap: () => launchUrl(url, mode: LaunchMode.inAppBrowserView),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 20, 16, 0),
          child: Wrap(spacing: 8, runSpacing: 8, children: [
            FilledButton.icon(
              onPressed: () => context.push('/assistant'),
              icon: const Icon(Icons.smart_toy_outlined),
              label: const Text('Ask Yummy'),
            ),
            OutlinedButton.icon(
              onPressed: () => context.go('/support'),
              icon: const Icon(Icons.headset_mic_outlined),
              label: const Text('Contact support'),
            ),
          ]),
        ),
      ]),
    );
  }
}

/// A form field with the app's spacing.
class _Field extends StatelessWidget {
  const _Field(this.controller, this.label, {this.hint, this.keyboard, this.validator, this.maxLength});
  final TextEditingController controller;
  final String label;
  final String? hint;
  final TextInputType? keyboard;
  final String? Function(String value)? validator;
  final int? maxLength;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextFormField(
        controller: controller,
        keyboardType: keyboard,
        maxLength: maxLength,
        decoration: InputDecoration(label: WholeText(label), helperText: hint, helperMaxLines: 3, errorMaxLines: 3, counterText: ''),
        validator: validator == null ? null : (v) => validator!((v ?? '').trim()),
      ),
    );
  }
}

String? _atLeast(String value, int n, String message) => value.length < n ? message : null;

/// What the applicant sees once the application is in.
class _Received extends StatelessWidget {
  const _Received({required this.title, required this.body});
  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    return EmptyState(
      icon: Icons.check_circle_outline_rounded,
      title: title,
      body: body,
      action: FilledButton(onPressed: () => context.go('/'), child: const Text('Back to Home')),
    );
  }
}

/// The kinds of business that can sell on Yummy Chops (ADR-0025): the API's service id, the name in the list, and an
/// example of what such a shop lists under "What you sell".
const businessKinds = [
  (id: 'food', label: 'Restaurant (Order Food)', example: 'Nigerian, grills'),
  (id: 'pharmacy', label: 'Pharmacy', example: 'Pain relief, vitamins, first aid'),
  (id: 'beauty', label: 'Beauty & Skin Care shop', example: 'Skincare, hair care, make-up'),
  (id: 'grocery', label: 'Supermarket or store (Shop & Groceries)', example: 'Drinks, household, baby'),
  (id: 'market', label: 'Market shopper (Buy Foodstuff)', example: 'Foodstuff, pepper & vegetables, meat & fish'),
];

/// The two sign-ups, for somebody with an account of their own: it becomes the login of the rider app or the shops' site,
/// where a guest can't sign in. A guest saves theirs first (ADR-0032, as on the website); then the form opens.
class _WithAccount extends ConsumerWidget {
  const _WithAccount({required this.title, required this.why, required this.next, required this.form});
  final String title, why, next;
  final Widget form;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(authStateProvider).value ?? ref.read(authRepositoryProvider).currentUser;
    if (user != null && !user.isAnonymous) return form;
    return Scaffold(
      appBar: AppBar(title: WholeText(title)),
      body: ListView(children: [SaveAccountCard(title: 'Save your account first', why: why, next: next)]),
    );
  }
}

/// "Add your business": a restaurant or shop of any kind applies to sell on Yummy Chops (the website's
/// /partner-with-us). A pharmacy also gives its PCN premises licence number.
class BusinessApplyScreen extends StatelessWidget {
  const BusinessApplyScreen({super.key});

  @override
  Widget build(BuildContext context) => const _WithAccount(
        title: 'Register your business',
        why: 'Your account becomes your Yummy Chops Partner login, so save it with Google or email before you apply.',
        next: '/partner-with-us',
        form: _BusinessForm(),
      );
}

class _BusinessForm extends ConsumerStatefulWidget {
  const _BusinessForm();

  @override
  ConsumerState<_BusinessForm> createState() => _BusinessFormState();
}

class _BusinessFormState extends ConsumerState<_BusinessForm> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _sells = TextEditingController();
  final _address = TextEditingController();
  final _contact = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _cac = TextEditingController();
  final _licence = TextEditingController();
  // More branches besides the main one (docs/adr/0028-business-branches-and-split-payments.md).
  final _branches = <({TextEditingController address, Area? area})>[];
  String _kind = 'food';
  Area? _area;
  bool _busy = false;
  bool _sent = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    areasWhenOpened(ref);
    final user = ref.read(authRepositoryProvider).currentUser;
    _contact.text = user?.name ?? '';
    _email.text = user?.email ?? '';
  }

  @override
  void dispose() {
    for (final c in [_name, _sells, _address, _contact, _phone, _email, _cac, _licence, for (final b in _branches) b.address]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _submit(Area area) async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(apiProvider).applyAsBusiness({
        'vertical': _kind,
        if (_kind == 'pharmacy') 'pcn_licence_number': _licence.text.trim(),
        'business_name': _name.text.trim(),
        'cac_number': _cac.text.trim(),
        'contact_name': _contact.text.trim(),
        'contact_phone': _phone.text.trim(),
        'email': _email.text.trim(),
        'address': _address.text.trim(),
        'area': area.name,
        'location': area.location.toJson(),
        'branches': [
          for (final b in _branches)
            {'address': b.address.text.trim(), 'area': (b.area ?? area).name, 'location': (b.area ?? area).location.toJson()},
        ],
        'cuisines': FoodPreferences.split(_sells.text),
      });
      if (mounted) setState(() => _sent = true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _areaPicker(List<Area> areas, Area value, String label, ValueChanged<Area?> onChanged, {Key? key}) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: DropdownButtonFormField<Area>(
          key: key,
          isExpanded: true, // a long name gets smaller instead of running past the edge
          initialValue: areas.contains(value) ? value : areas.first,
          decoration: InputDecoration(labelText: label),
          items: [for (final a in areas) DropdownMenuItem(value: a, child: WholeText('${a.name}, ${a.cityName}'))],
          onChanged: onChanged,
        ),
      );

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final areas = ref.watch(areasProvider).value ?? builtInAreas;
    final Area area = _area ?? ref.watch(areaProvider);
    final kind = businessKinds.firstWhere((k) => k.id == _kind);
    return Scaffold(
      appBar: AppBar(title: const WholeText('Register your business')),
      body: _sent
          ? const _Received(
              title: 'Application received',
              body: 'Our partnerships team will review it within 2 business days. When you are approved, your partner '
                  'dashboard shows your business ID, your branches and where to add your bank account.',
            )
          : Form(
              key: _form,
              child: ListView(padding: const EdgeInsets.all(16), children: [
                Text('Register your business', style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900)),
                const SizedBox(height: 8),
                const Text('• Add every branch: customers order from the one nearest to them, with one menu for all.'),
                const Text("• Your own business ID, a live order board and a manager's number for each branch."),
                const Text('• Paid straight away: Paystack sends your share of every card payment to your bank account.'),
                const SizedBox(height: 8),
                Text('We verify every partner (CAC registration and, for pharmacies, the PCN premises licence) before going '
                    'live. After approval, add your bank account in your partner dashboard.',
                    style: theme.textTheme.bodySmall),
                const SizedBox(height: 16),
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: DropdownButtonFormField<String>(
                    key: const ValueKey('business-kind'),
                    isExpanded: true,
                    initialValue: _kind,
                    decoration: const InputDecoration(label: WholeText('Kind of business')),
                    items: [for (final k in businessKinds) DropdownMenuItem(value: k.id, child: WholeText(k.label))],
                    onChanged: (v) => setState(() => _kind = v ?? 'food'),
                  ),
                ),
                _Field(_name, 'Business name', validator: (v) => _atLeast(v, 2, 'Enter the name of your restaurant or shop'), maxLength: 80),
                _Field(_phone, 'Phone number', keyboard: TextInputType.phone, validator: (v) => _atLeast(v, 7, 'Enter a phone number'), maxLength: 20),
                _Field(
                  _email,
                  'Email',
                  keyboard: TextInputType.emailAddress,
                  validator: (v) => RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(v) ? null : 'Enter a valid email address',
                  maxLength: 120,
                ),
                _Field(_contact, 'Your name', validator: (v) => _atLeast(v, 2, 'Enter your name'), maxLength: 80),
                _Field(_address, 'Address (main branch)', validator: (v) => _atLeast(v, 5, 'Enter the street address'), maxLength: 200),
                _areaPicker(areas, area, 'Area', (a) => setState(() => _area = a)),
                for (var i = 0; i < _branches.length; i++) ...[
                  Row(children: [
                    Expanded(child: Text('Branch ${i + 2}', style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800))),
                    IconButton(
                      tooltip: 'Remove branch ${i + 2}',
                      icon: const Icon(Icons.close_rounded),
                      onPressed: () => setState(() => _branches.removeAt(i).address.dispose()),
                    ),
                  ]),
                  _Field(_branches[i].address, 'Branch ${i + 2} address',
                      validator: (v) => _atLeast(v, 5, "Enter the branch's street address"), maxLength: 200),
                  _areaPicker(
                    areas,
                    _branches[i].area ?? area,
                    'Branch ${i + 2} area',
                    (a) => setState(() => _branches[i] = (address: _branches[i].address, area: a)),
                    key: ValueKey('branch-area-$i'),
                  ),
                ],
                Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    key: const ValueKey('add-branch'),
                    onPressed: _branches.length >= 20
                        ? null
                        : () => setState(() => _branches.add((address: TextEditingController(), area: null))),
                    icon: const Icon(Icons.add_rounded),
                    label: const Text('Add another branch'),
                  ),
                ),
                const SizedBox(height: 12),
                _Field(_cac, 'CAC number', validator: (v) => _atLeast(v, 4, 'Enter your CAC registration number'), maxLength: 20),
                _Field(_sells, 'What you sell', hint: 'Comma separated, e.g. ${kind.example}', validator: (v) => _atLeast(v, 2, 'List at least one')),
                if (_kind == 'pharmacy')
                  _Field(_licence, 'PCN premises licence number',
                      hint: 'From the Pharmacists Council of Nigeria',
                      validator: (v) => _atLeast(v, 4, 'Enter your PCN premises licence number'),
                      maxLength: 30),
                if (_error != null) Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
                FilledButton(onPressed: _busy ? null : () => _submit(area), child: Text(_busy ? 'Sending…' : 'Send application')),
              ]),
            ),
    );
  }
}

/// "Become our rider" (the website's /ride; ADR-0039): the sign-up. The photo of one valid ID card follows in the
/// Yummy Chops Rider app, or on the website.
class RiderApplyScreen extends StatelessWidget {
  const RiderApplyScreen({super.key});

  @override
  Widget build(BuildContext context) => const _WithAccount(
        title: 'Become our rider',
        why: 'Your account becomes your Yummy Chops Rider login, so save it with Google or email before you sign up.',
        next: '/ride',
        form: _RiderForm(),
      );
}

class _RiderForm extends ConsumerStatefulWidget {
  const _RiderForm();

  @override
  ConsumerState<_RiderForm> createState() => _RiderFormState();
}

class _RiderFormState extends ConsumerState<_RiderForm> {
  static const _vehicles = {'motorcycle': 'Motorcycle', 'bicycle': 'Bicycle', 'car': 'Car'};
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _address = TextEditingController();
  String _vehicle = 'motorcycle';
  bool _busy = false;
  bool _sent = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final user = ref.read(authRepositoryProvider).currentUser;
    _name.text = user?.name ?? '';
    _email.text = user?.email ?? '';
  }

  @override
  void dispose() {
    for (final c in [_name, _phone, _email, _address]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(apiProvider).applyAsRider({
        'full_name': _name.text.trim(),
        'phone': _phone.text.trim(),
        'email': _email.text.trim(),
        'residential_address': _address.text.trim(),
        'vehicle': _vehicle,
        'city': ref.read(areaProvider).cityName,
      });
      if (mounted) setState(() => _sent = true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Become our rider')),
      body: _sent
          ? const _Received(
              title: "You're signed up",
              body: 'Next, open the Yummy Chops Rider app and sign in with this account (or go to '
                  'yummy247.com/ride/kyc). Send a photo of one valid ID card: your National ID card or NIN slip, '
                  "driver's licence, voter's card or international passport. When the team has checked it you get the "
                  'Verified badge and can start delivering.',
            )
          : Form(
              key: _form,
              child: ListView(padding: const EdgeInsets.all(16), children: [
                Text('Become our rider', style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900)),
                const SizedBox(height: 8),
                const Text('Flexible hours, clear earnings for every delivery, and withdrawals to your bank. Sign up '
                    'here, then send a photo of one valid ID card in the Yummy Chops Rider app.'),
                const SizedBox(height: 16),
                _Field(_name, 'Full name', hint: 'As it stands on your ID card', validator: (v) => _atLeast(v, 2, 'Enter your full name'), maxLength: 80),
                _Field(_phone, 'WhatsApp phone number', keyboard: TextInputType.phone, validator: (v) => _atLeast(v, 7, 'Enter your WhatsApp number'), maxLength: 20),
                _Field(
                  _email,
                  'Email',
                  keyboard: TextInputType.emailAddress,
                  validator: (v) => RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(v) ? null : 'Enter a valid email address',
                  maxLength: 120,
                ),
                _Field(_address, 'Residential address', validator: (v) => _atLeast(v, 5, 'Enter where you live'), maxLength: 200),
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: DropdownButtonFormField<String>(
                    isExpanded: true, // a long name is cut short instead of running past the edge
                    initialValue: _vehicle,
                    decoration: const InputDecoration(labelText: 'Vehicle'),
                    items: [for (final v in _vehicles.entries) DropdownMenuItem(value: v.key, child: Text(v.value))],
                    onChanged: (v) => setState(() => _vehicle = v ?? 'motorcycle'),
                  ),
                ),
                if (_error != null) Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
                FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Sending…' : 'Sign up as a rider')),
              ]),
            ),
    );
  }
}

/// "Track a package": anyone with a tracking number can follow an interstate waybill (the website's /track).
class TrackScreen extends ConsumerStatefulWidget {
  const TrackScreen({super.key, this.code});
  final String? code;

  @override
  ConsumerState<TrackScreen> createState() => _TrackState();
}

class _TrackState extends ConsumerState<TrackScreen> {
  late final _code = TextEditingController(text: widget.code ?? '');
  WaybillTracking? _found;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    if ((widget.code ?? '').isNotEmpty) WidgetsBinding.instance.addPostFrameCallback((_) => _track());
  }

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _track() async {
    if (_busy) return;
    final code = _code.text.trim().toUpperCase();
    if (code.length < 6) {
      setState(() => _error = 'Enter the tracking number on your waybill, e.g. YCW2ABC3DEF');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _found = null;
    });
    try {
      final found = await ref.read(apiProvider).trackWaybill(code);
      if (mounted) setState(() => _found = found);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.status == 404 ? "We couldn't find that tracking number. Check it and try again." : e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final t = _found;
    return Scaffold(
      appBar: AppBar(title: const Text('Track a package')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        const Text('Enter the tracking number of an interstate waybill. You do not need to sign in.'),
        const SizedBox(height: 12),
        TextField(
          controller: _code,
          textCapitalization: TextCapitalization.characters,
          inputFormatters: [FilteringTextInputFormatter.allow(RegExp('[a-zA-Z0-9]'))],
          decoration: const InputDecoration(labelText: 'Tracking number', hintText: 'YCW…'),
          onSubmitted: (_) => _track(),
        ),
        const SizedBox(height: 12),
        FilledButton.icon(
          onPressed: _busy ? null : _track,
          icon: const Icon(Icons.search_rounded),
          label: Text(_busy ? 'Looking…' : 'Track'),
        ),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
        if (t != null)
          Card(
            margin: const EdgeInsets.only(top: 16),
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  const Icon(Icons.local_shipping_rounded),
                  const SizedBox(width: 8),
                  Expanded(child: Text('${t.origin} → ${t.destination}', style: const TextStyle(fontWeight: FontWeight.w800))),
                  SelectableText(t.trackingCode, style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: 1)),
                ]),
                const SizedBox(height: 6),
                Text(t.label, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
                // Not once it lies at the hub for whoever collects it: then it is there.
                if (!t.delivered && t.step >= 0 && t.label != 'Cancelled' && t.milestones.lastOrNull?.stage != 'ready_for_collection')
                  Padding(padding: const EdgeInsets.only(top: 4), child: Text('Expected ${t.etaText}')),
                const SizedBox(height: 8),
                for (final m in t.milestones.reversed)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 3),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Icon(Icons.circle, size: 10, color: m == t.milestones.last ? theme.colorScheme.primary : theme.colorScheme.outline),
                      const SizedBox(width: 8),
                      Expanded(child: Text('${m.label} · ${formatLagosDateTime(m.at)}${m.place == null ? '' : ' · ${m.place}'}')),
                    ]),
                  ),
              ]),
            ),
          ),
      ]),
    );
  }
}
