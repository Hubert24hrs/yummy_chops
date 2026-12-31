import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../shops.dart';
import '../../widgets.dart' show ErrorRetry, WholeText;
import '../notices/notice_choices.dart' show NoticesTile;
import '../notices/notices_screen.dart' show NoticeBell;
import '../orders/order_forms.dart' show FormInSheet, OneAtATime, openSheet;
import '../orders/order_parts.dart' show ProblemText;
import 'account_section.dart';
import 'delete_account.dart';
import 'whatsapp_sheet.dart';
import '../../ui/components.dart';

/// Profile: who you are, your addresses, deals, payments, settings and help. The only place to sign in: a guest
/// (guest mode, see features/auth/guest_session.dart) can save their account here with Google or Apple.
class ProfileScreen extends ConsumerWidget {
  const ProfileScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(authStateProvider).value;
    final guest = user == null || user.isAnonymous;
    final theme = Theme.of(context);
    final top = MediaQuery.paddingOf(context).top;
    final name = (user?.name?.trim().isNotEmpty ?? false) ? user!.name!.trim() : null;
    return Scaffold(
      body: ListView(
        padding: EdgeInsets.zero,
        children: [
          Container(
            decoration: const BoxDecoration(gradient: brandGradient),
            padding: EdgeInsets.fromLTRB(16, top + 12, 16, 36),
            child: Column(
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.end,
                  children: [
                    const NoticeBell(),
                    const SizedBox(width: 8),
                    FilledButton.tonalIcon(
                      style: FilledButton.styleFrom(backgroundColor: const Color(0xFF3A0D05), foregroundColor: Colors.white),
                      onPressed: () => context.go('/support'),
                      icon: const Icon(Icons.help_outline_rounded, size: 18),
                      label: const Text('Help'),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    CircleAvatar(
                      radius: 34,
                      backgroundColor: const Color(0xFFFDE7E6),
                      child: name == null
                          ? const Icon(Icons.person_rounded, size: 36, color: Color(0xFFB3050B))
                          : Text(
                              name.characters.first.toUpperCase(),
                              style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w800, color: Color(0xFFB3050B)),
                            ),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          // Beside each other, or below when the name or the letters are large.
                          Wrap(
                            spacing: 12,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              Text(
                                name ?? 'Welcome to Yummy Chops',
                                style: theme.textTheme.titleLarge?.copyWith(color: Colors.white, fontWeight: FontWeight.w900),
                              ),
                              if (user != null) _ChangeName(name, color: Colors.white),
                            ],
                          ),
                          if (!guest) Text(user.email ?? user.phone ?? '', style: const TextStyle(color: Colors.white)),
                        ],
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          Transform.translate(
            offset: const Offset(0, -20),
            // A Material (not a coloured box), so taps on the rows below show their ripple.
            child: Material(
              color: theme.scaffoldBackgroundColor,
              borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
              clipBehavior: Clip.antiAlias,
              child: Padding(
                padding: const EdgeInsets.only(top: 12, bottom: 96),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 8, 16, 4),
                      child: Text('Profile', style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900)),
                    ),
                    if (guest) const SaveAccountCard(),
                    const HomeAddressTile(),
                    const FingerprintTile(),
                    _tile(context, Icons.shopping_bag_outlined, 'Order history', onTap: () => context.go('/orders')),
                    if (!guest)
                      _tile(
                        context,
                        Icons.person_outline_rounded,
                        'Account',
                        badge: user.ways.contains(SignInWay.email) && !user.emailConfirmed ? 'Confirm your address' : null,
                        onTap: () => _account(context),
                      ),
                    _tile(context, Icons.favorite_border_rounded, 'Favourites', onTap: () => context.push('/favourites')),
                    _tile(context, Icons.location_on_outlined, 'Addresses', onTap: () => context.push('/addresses')),
                    _tile(context, Icons.receipt_long_outlined, 'My receipts', onTap: () => context.push('/receipts')),
                    _tile(context, Icons.restaurant_menu_outlined, 'Food preferences', onTap: () => showFoodPreferences(context)),
                    const SoldOutTile(),
                    _tile(context, Icons.local_offer_outlined, 'Promo codes', onTap: () => _promos(context)),
                    _tile(context, Icons.credit_card_outlined, 'Payments', onTap: () => _payments(context)),
                    _tile(context, Icons.workspace_premium_outlined, 'Yummy Chops Plus', badge: 'Free delivery', onTap: () => context.push('/plus')),
                    _tile(context, Icons.card_giftcard_rounded, 'Yummy points and invite friends', onTap: () => context.push('/rewards')),
                    _tile(context, Icons.groups_outlined, 'Group orders', onTap: () => context.push('/group')),
                    _tile(
                      context,
                      Icons.chat_outlined,
                      'Order on WhatsApp',
                      onTap: () => openSheet(context, const WhatsAppSheet()),
                    ),
                    _tile(context, Icons.settings_outlined, 'App settings', onTap: () => _settings(context)),
                    const NoticesTile(),
                    // Nothing in browser builds, which have no notices.
                    ListenableBuilder(
                      listenable: Listenable.merge([ref.watch(phoneNoticesProvider).allowed, ref.watch(phoneNoticesProvider).unreachable]),
                      builder: (context, _) {
                        final notices = ref.read(phoneNoticesProvider);
                        final on = notices.allowed.value;
                        if (on == null) return const SizedBox.shrink();
                        return _tile(
                          context,
                          Icons.notifications_outlined,
                          'Notifications',
                          // Google's service on the phone gave no address (or there is none on it): nothing can arrive.
                          badge: !on ? 'Off' : notices.unreachable.value ? 'Not working' : 'On',
                          onTap: on ? notices.openSettings : notices.turnOn,
                        );
                      },
                    ),
                    _tile(context, Icons.local_shipping_outlined, 'Track a package', onTap: () => context.push('/track')),
                    _tile(context, Icons.storefront_outlined, 'Register your business', onTap: () => context.push('/partner-with-us')),
                    _tile(context, Icons.pedal_bike_rounded, 'Ride with Yummy Chops', onTap: () => context.push('/ride')),
                    _tile(context, Icons.quiz_outlined, 'FAQ and terms', onTap: () => context.push('/help')),
                    _tile(context, Icons.privacy_tip_outlined, 'Privacy policy', onTap: openPrivacyPolicy),
                    if (user != null) _tile(context, Icons.download_outlined, 'Download my data', onTap: () => openSheet(context, const _MyData())),
                    // Signing out starts afresh with a new guest; a guest has nothing to sign out of.
                    if (!guest) _tile(context, Icons.logout_rounded, 'Sign out', danger: true, onTap: () => signOutOfProfile(ref)),
                    // Google Play: a signed-in customer can delete their account in the app (ADR-0035).
                    if (!guest) _tile(context, Icons.delete_forever_outlined, 'Delete my account', danger: true, onTap: () => deleteMyAccount(context, ref)),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _tile(BuildContext context, IconData icon, String title, {required VoidCallback onTap, String? badge, bool danger = false}) {
    final color = danger ? Theme.of(context).colorScheme.error : null;
    return Column(
      children: [
        ListTile(
          leading: Icon(icon, color: color),
          // Long titles and large text sizes wrap instead of running off the screen.
          title: Wrap(
            spacing: 8,
            runSpacing: 4,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(title, style: TextStyle(color: color, fontSize: 16)),
              if (badge != null)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(color: const Color(0xFFF4E8E3), borderRadius: BorderRadius.circular(6)),
                  child: Text(
                    badge,
                    style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w800, color: Color(0xFF3A0D05)),
                  ),
                ),
            ],
          ),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: onTap,
        ),
        const Divider(height: 1, indent: 16, endIndent: 16),
      ],
    );
  }

  void _account(BuildContext context) => openSheet(context, const _Account());

  void _payments(BuildContext context) => openSheet(
    context,
    const Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Payments', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
        SizedBox(height: 8),
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: Icon(Icons.lock_outline_rounded),
          title: Text('Card, bank transfer or USSD'),
          subtitle: Text('Paid on a secure payment page. Yummy Chops never stores your card.'),
        ),
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: Icon(Icons.undo_rounded),
          title: Text('Refunds'),
          subtitle: Text('They go back the way you paid.'),
        ),
      ],
    ),
  );

  void _promos(BuildContext context) => openSheet(context, const _Deals());

  void _settings(BuildContext context) => openSheet(
    context,
    Consumer(
      builder: (context, ref, _) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text('App settings', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
          const SizedBox(height: 12),
          const Text('Appearance', style: TextStyle(fontWeight: FontWeight.w800)),
          RadioGroup<ThemeMode>(
            groupValue: ref.watch(themeModeProvider),
            onChanged: (m) => ref.read(themeModeProvider.notifier).set(m ?? ThemeMode.system),
            child: Column(
              children: [
                for (final (mode, name) in const [
                  (ThemeMode.system, 'Match my phone'),
                  (ThemeMode.light, 'Light'),
                  (ThemeMode.dark, 'Dark'),
                ])
                  RadioListTile(contentPadding: EdgeInsets.zero, value: mode, title: Text(name)),
              ],
            ),
          ),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.location_city_outlined),
            title: const Text('Delivery area'),
            subtitle: Text('${ref.watch(areaProvider).name}, ${ref.watch(areaProvider).cityName}'),
            onTap: () => showAreaPicker(context, ref),
          ),
        ],
      ),
    ),
  );
}

/// Whose account it is, and how they can sign in to it.
class _Account extends ConsumerStatefulWidget {
  const _Account();

  @override
  ConsumerState<_Account> createState() => _AccountState();
}

class _AccountState extends ConsumerState<_Account> with FormInSheet {
  /// What is typed to add a way to sign in. Those fields belong to both apps ([WaysToSignIn]), so it looks at them. The one
  /// for the code counts empty, too: the message with it is on its way.
  @override
  bool get filledIn {
    var found = false;
    void look(Element part) {
      if (part.widget case TextField(:final controller?, :final autofillHints)) {
        found |= controller.text.isNotEmpty || (autofillHints?.contains(AutofillHints.oneTimeCode) ?? false);
      } else {
        part.visitChildren(look);
      }
    }

    context.visitChildElements(look);
    return found;
  }

  @override
  bool get busy => false;

  @override
  Widget build(BuildContext context) {
    final name = ref.watch(authStateProvider).value?.name?.trim() ?? '';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text('Account', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
        const SizedBox(height: 8),
        Wrap(
          spacing: 12,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            if (name.isNotEmpty) Text(name, style: Theme.of(context).textTheme.titleMedium),
            _ChangeName(name),
          ],
        ),
        const SizedBox(height: 12),
        const Text('How you can sign in', style: TextStyle(fontWeight: FontWeight.w800)),
        const SizedBox(height: 4),
        WaysToSignIn(auth: ref.watch(authRepositoryProvider)),
      ],
    );
  }
}

/// "Change" beside their name, or a way to add one.
class _ChangeName extends StatelessWidget {
  const _ChangeName(this.name, {this.color});
  final String? name;
  final Color? color;

  @override
  Widget build(BuildContext context) => TextButton(
    key: const ValueKey('change-name'),
    // Its words start where the name does when they are below it.
    style: TextButton.styleFrom(
      foregroundColor: color,
      padding: EdgeInsets.zero,
      minimumSize: const Size.square(48),
      alignment: AlignmentDirectional.centerStart,
    ),
    onPressed: () => openSheet(context, const _NameSheet()),
    child: name?.isNotEmpty ?? false
        ? const Text('Change', semanticsLabel: 'Change your name')
        : const Text('Add your name'),
  );
}

/// Two places keep a name. Our team finds people by the one in the profile, and the server looks at it; shops, riders and the
/// friends of a group order read the one that belongs to the sign-in.
class _NameSheet extends ConsumerStatefulWidget {
  const _NameSheet();

  @override
  ConsumerState<_NameSheet> createState() => _NameSheetState();
}

class _NameSheetState extends ConsumerState<_NameSheet> with OneAtATime, FormInSheet {
  late final _before = ref.read(authRepositoryProvider).currentUser?.name?.trim() ?? '';
  late final _name = TextEditingController(text: _before);
  bool _missing = false;

  @override
  bool get filledIn => _name.text.trim() != _before;

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final name = _name.text.trim().replaceAll(RegExp(r'\s+'), ' ');
    if (name.isEmpty) return setState(() => _missing = true);
    await once(() async {
      final (api, auth, messenger) = (ref.read(apiProvider), ref.read(authRepositoryProvider), ScaffoldMessenger.of(context));
      await api.saveProfileChoices(name: name);
      try {
        await auth.rename(name);
      } on Exception catch (e) {
        debugPrint('Changing the name failed: $e');
        if (mounted) setState(() => problem = 'Shops and riders can\'t read your new name yet. Press "Save" again.');
        return;
      }
      messenger.showSnackBar(const SnackBar(content: Text('Your name is saved')));
      if (mounted) closeSheet(context);
    });
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(
        _before.isEmpty ? 'Add your name' : 'Change your name',
        style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
      ),
      const SizedBox(height: 12),
      TextField(
        key: const ValueKey('name'),
        controller: _name,
        autofocus: true,
        textCapitalization: TextCapitalization.words,
        textInputAction: TextInputAction.done,
        autofillHints: const [AutofillHints.name],
        maxLength: 60,
        decoration: InputDecoration(
          labelText: 'Your name',
          helperText: 'Shops, riders and the friends in a group order see it.',
          helperMaxLines: 4,
          errorText: _missing ? 'Enter your name' : null,
          errorMaxLines: 3,
          counterText: '',
        ),
        onChanged: (_) {
          if (_missing) setState(() => _missing = false);
        },
        onSubmitted: (_) => _save(),
      ),
      ProblemText(problem),
      const SizedBox(height: 16),
      FilledButton(key: const ValueKey('save-name'), onPressed: busy ? null : _save, child: Text(busy ? 'Saving…' : 'Save')),
    ],
  );
}

/// The deals of the shops near the customer, with their codes.
class _Deals extends ConsumerWidget {
  const _Deals();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final place = ref.watch(placeProvider);
    final lists = [
      for (final service in merchantServices)
        merchantsProvider(shopsNear(place, service.id, filters: const ShopFilters(category: 'promotions'))),
    ];
    final found = [for (final list in lists) ref.watch(list)];
    final deals = [
      for (final shops in found)
        for (final shop in shops.value ?? const <RestaurantCard>[])
          for (final deal in shop.promotions) (shop, deal),
    ];
    final failed = found.where((shops) => shops.hasError).firstOrNull;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text('Deals near you', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
        const SizedBox(height: 4),
        const Text('Enter the code at checkout.'),
        const SizedBox(height: 8),
        for (final (shop, deal) in deals)
          Card(
            child: ListTile(
              title: Text(deal.label, style: const TextStyle(fontWeight: FontWeight.w700)),
              subtitle: Text('${shop.name}\nCode: ${deal.code}'),
              onTap: () {
                final router = GoRouter.of(context);
                closeSheet(context);
                router.push('/restaurants/${shop.id}');
              },
            ),
          ),
        if (found.any((shops) => shops.isLoading) && deals.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: CircularProgressIndicator()),
          )
        else if (failed != null && deals.isEmpty)
          ErrorRetry(error: failed.error!, onRetry: () => lists.forEach(ref.invalidate))
        else if (deals.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: Text('No deals in your area right now')),
          ),
      ],
    );
  }
}

/// Food preferences (the website's account page): allergies, diet, and whether orders may shape recommendations.
Future<void> showFoodPreferences(BuildContext context) => openSheet(context, const _FoodPreferencesSheet());

class _FoodPreferencesSheet extends ConsumerStatefulWidget {
  const _FoodPreferencesSheet();

  @override
  ConsumerState<_FoodPreferencesSheet> createState() => _FoodPreferencesState();
}

class _FoodPreferencesState extends ConsumerState<_FoodPreferencesSheet> with FormInSheet {
  final _allergens = TextEditingController();
  final _dietary = TextEditingController();
  bool _personalise = false;
  bool _loading = true;

  /// What is saved now is on the screen. Until then there is nothing to save: an empty form would wipe the
  /// customer's allergies.
  bool _loaded = false;
  bool _saving = false;
  String? _message;

  /// What is on the screen, and what of it the server has.
  (String, String, bool) get _now => (_allergens.text.trim(), _dietary.text.trim(), _personalise);
  late (String, String, bool) _saved;

  @override
  bool get filledIn => _loaded && _now != _saved;
  @override
  bool get busy => _saving;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _allergens.dispose();
    _dietary.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final p = await ref.read(apiProvider).foodPreferences();
      if (!mounted) return;
      setState(() {
        _allergens.text = p.allergens.join(', ');
        _dietary.text = p.dietary.join(', ');
        _personalise = p.personalise;
        _loaded = true;
        _saved = _now;
        _message = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _message = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  void _tryAgain() {
    setState(() => _loading = true);
    _load();
  }

  Future<void> _save() async {
    final app = ProviderScope.containerOf(context, listen: false); // the sheet can be closed by then
    final sent = _now;
    setState(() {
      _saving = true;
      _message = null;
    });
    try {
      await ref.read(apiProvider).saveFoodPreferences(FoodPreferences(allergens: FoodPreferences.split(_allergens.text), dietary: FoodPreferences.split(_dietary.text), personalise: _personalise));
      app.invalidate(discoverFeedProvider); // "For you" there comes from them, too
      _saved = sent;
      if (mounted) setState(() => _message = 'Preferences saved');
    } on ApiException catch (e) {
      if (mounted) setState(() => _message = e.message);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text('Food preferences', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
        const SizedBox(height: 12),
        if (_loading)
          const SizedBox(height: 120, child: Center(child: CircularProgressIndicator()))
        else if (!_loaded) ...[
          Text(_message ?? "We couldn't load your food preferences."),
          const SizedBox(height: 12),
          FilledButton(onPressed: _tryAgain, child: const Text('Try again')),
        ] else ...[
          TextField(
            controller: _allergens,
            decoration: const InputDecoration(labelText: 'Allergies', helperText: 'Comma separated, e.g. peanuts, shellfish. Yummy never recommends these.', helperMaxLines: 4),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _dietary,
            decoration: const InputDecoration(label: WholeText('Dietary preferences'), helperText: 'e.g. vegetarian, halal'),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: _personalise,
            onChanged: (v) => setState(() => _personalise = v),
            title: const Text('Personalise recommendations using my orders and preferences'),
          ),
          if (_message != null)
            Padding(padding: const EdgeInsets.only(bottom: 8), child: Semantics(liveRegion: true, child: Text(_message!))),
          FilledButton(onPressed: _saving ? null : _save, child: Text(_saving ? 'Saving…' : 'Save preferences')),
        ],
      ],
    );
  }
}

/// "Download my data" (the website's account page): everything Yummy Chops holds about the customer, to read and copy.
class _MyData extends ConsumerStatefulWidget {
  const _MyData();

  @override
  ConsumerState<_MyData> createState() => _MyDataState();
}

class _MyDataState extends ConsumerState<_MyData> {
  final _data = FutureProvider.autoDispose<Map<String, dynamic>>(retry: failAtOnce, (ref) => ref.watch(apiProvider).exportMyData());
  bool _copied = false;

  Future<void> _copy(String text) async {
    await Clipboard.setData(ClipboardData(text: text));
    if (mounted) setState(() => _copied = true);
  }

  Widget _show(Map<String, dynamic> data) {
    final text = const JsonEncoder.withIndent('  ').convert(data);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Everything Yummy Chops holds about you: ${data.keys.join(', ')}.'),
        const SizedBox(height: 8),
        FilledButton.icon(
          onPressed: () => _copy(text),
          icon: const Icon(Icons.copy_rounded),
          label: const Text('Copy my data'),
        ),
        if (_copied)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Semantics(
              liveRegion: true,
              child: const Text('Your data is copied. Paste it into a note or an email to keep it.'),
            ),
          ),
        const SizedBox(height: 8),
        SelectableText(text, style: const TextStyle(fontFamily: 'monospace', fontSize: 12)),
      ],
    );
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      const Text('Your data', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
      const SizedBox(height: 8),
      switch (ref.watch(_data)) {
        AsyncValue(value: final data?) => _show(data),
        AsyncValue(:final error?, isLoading: false) => ErrorRetry(
          error: error,
          onRetry: () => ref.refresh(_data.future).then((_) {}, onError: (_) {}),
        ),
        _ => const Padding(
          padding: EdgeInsets.all(24),
          child: Center(child: CircularProgressIndicator()),
        ),
      },
    ],
  );
}
