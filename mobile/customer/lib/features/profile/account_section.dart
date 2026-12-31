import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../widgets.dart' show ErrorRetry;
import '../auth/sign_in_screen.dart' show existingAccountNotice;
import '../cart/widgets/sold_out_choice.dart';
import '../location/address_fields.dart';
import '../location/address_picker.dart';
import '../orders/order_forms.dart' show OneAtATime, openSheet;
import '../orders/order_parts.dart' show ProblemText;
import '../security/app_lock.dart';

/// Profile, for a guest: "Save your account" with Google (and Apple when the build turns it on). Saving links the
/// guest to that account, so the same customer keeps their orders. Email and phone sign-in sit behind "Other ways to
/// sign in" (staff and testers use email accounts).
class SaveAccountCard extends ConsumerStatefulWidget {
  const SaveAccountCard({
    super.key,
    this.title = 'Save your account',
    this.why = 'You keep your orders, addresses and points, and you have them on any phone.',
    this.next = '/profile',
  });

  final String title, why;

  /// Where they go on after "Other ways to sign in".
  final String next;

  @override
  ConsumerState<SaveAccountCard> createState() => _SaveAccountCardState();
}

class _SaveAccountCardState extends ConsumerState<SaveAccountCard> {
  bool _busy = false;
  String? _error;

  Future<void> _save(SignInWay way, Future<LinkOutcome> Function() link) async {
    if (_busy) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final outcome = await link();
      messenger.showSnackBar(SnackBar(
        content: Text(switch (outcome) {
          LinkOutcome.linked => 'Your account is saved. Your orders stay with it.',
          LinkOutcome.signedInToExisting => existingAccountNotice,
        }),
      ));
    } catch (e) {
      debugPrint('Save account failed: $e');
      // Closing Google's list of accounts is no error.
      if (mounted && !signInCancelled(e)) setState(() => _error = signInProblem(e, way: way));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _google(AuthRepository auth) async {
    String? testEmail;
    if (auth.googleAsksForTestEmail) {
      testEmail = await askTestGoogleAddress(context);
      if (testEmail == null || !mounted) return;
    }
    await _save(SignInWay.google, () => auth.linkWithGoogle(testEmail: testEmail));
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authRepositoryProvider);
    final apple = ref.watch(configProvider).appleSignIn;
    final theme = Theme.of(context);
    return Card(
      key: const ValueKey('save-account'),
      margin: const EdgeInsets.fromLTRB(16, 8, 16, 8),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(widget.title, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800)),
            const SizedBox(height: 4),
            Text(widget.why, style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
            const SizedBox(height: 12),
            OutlinedButton.icon(
              key: const ValueKey('link-google'),
              onPressed: _busy ? null : () => _google(auth),
              icon: const Icon(Icons.account_circle_outlined),
              label: const Text('Continue with Google'),
            ),
            if (apple) ...[
              const SizedBox(height: 8),
              OutlinedButton.icon(
                key: const ValueKey('link-apple'),
                onPressed: _busy ? null : () => _save(SignInWay.apple, auth.linkWithApple),
                icon: const Icon(Icons.apple_rounded),
                label: const Text('Continue with Apple'),
              ),
            ],
            if (_busy) const Padding(padding: EdgeInsets.only(top: 8), child: LinearProgressIndicator()),
            ProblemText(_error),
            const Divider(height: 32),
            Text(
              'Sign in to an account you already have. Orders you placed as a guest stay with the guest.',
              style: TextStyle(color: theme.colorScheme.onSurfaceVariant),
            ),
            Align(
              child: TextButton(
                key: const ValueKey('other-sign-in'),
                onPressed: _busy ? null : () => context.push('/sign-in?next=${widget.next}'),
                child: const Text('Other ways to sign in'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The address labelled "Home" in the customer's address book (the newest one), if any.
DeliveryAddress? homeAddress(List<DeliveryAddress> saved) {
  DeliveryAddress? home;
  for (final a in saved) {
    if ((a.label ?? '').trim().toLowerCase() == 'home') home = a;
  }
  return home;
}

/// Profile → "Home address · Use my location": the phone's GPS finds the address, the map shows it to confirm, and it
/// is saved to the address book as "Home". Afterwards the row shows it, with Change.
class HomeAddressTile extends ConsumerStatefulWidget {
  const HomeAddressTile({super.key});

  @override
  ConsumerState<HomeAddressTile> createState() => _HomeAddressTileState();
}

class _HomeAddressTileState extends ConsumerState<HomeAddressTile> {
  Future<void> _useMyLocation() async {
    final messenger = ScaffoldMessenger.of(context);
    final app = ProviderScope.containerOf(context, listen: false);
    final picked = await pickDeliveryAddress(context, title: 'Home address', start: AddressStart.myLocation, save: (address) async {
      final api = app.read(apiProvider);
      // "Change" replaces the Home address: a second "Home" would leave two, and the address book's order (by id,
      // not by age) decides which one shows and which one checkout uses.
      final current = homeAddress(await api.addresses());
      final home = address.copyWith(
        label: 'Home',
        // The rider's number on the old Home address stays, unless the new one brings its own.
        contactPhone: address.contactPhone ?? current?.contactPhone,
      );
      DeliveryAddress saved;
      if (current?.id case final id?) {
        await api.updateAddress(id, home);
        saved = home.copyWith(id: id);
      } else {
        saved = await api.saveAddress(home);
      }
      app.invalidate(addressesProvider);
      app.read(usedAddressProvider.notifier).use(saved);
    });
    if (picked != null) messenger.showSnackBar(const SnackBar(content: Text('Home address saved')));
  }

  @override
  Widget build(BuildContext context) {
    final home = homeAddress(ref.watch(addressesProvider).of(ref.watch(signedInUidProvider)) ?? const []);
    return Column(children: [
      ListTile(
        key: const ValueKey('home-address'),
        leading: const Icon(Icons.home_outlined),
        title: const Text('Home address', style: TextStyle(fontSize: 16)),
        subtitle: Text(home == null ? 'Use my location' : addressLine(home)),
        trailing: home == null
            ? const Icon(Icons.my_location_rounded)
            : TextButton(key: const ValueKey('home-address-change'), onPressed: _useMyLocation, child: const Text('Change')),
        onTap: _useMyLocation,
      ),
      const Divider(height: 1, indent: 16, endIndent: 16),
    ]);
  }
}

/// Profile → "If something is sold out": the same choice as at checkout, for the next orders.
class SoldOutTile extends ConsumerWidget {
  const SoldOutTile({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final choice = ref.watch(profileChoicesProvider).of(ref.watch(signedInUidProvider))?.ifUnavailable;
    return Column(children: [
      ListTile(
        key: const ValueKey('sold-out-tile'),
        leading: const Icon(Icons.remove_shopping_cart_outlined),
        title: const Text(soldOutTitle, style: TextStyle(fontSize: 16)),
        subtitle: choice == null ? null : Text(soldOutLabel(choice)),
        trailing: const Icon(Icons.chevron_right_rounded),
        onTap: () => openSheet(context, const _SoldOutSheet()),
      ),
      const Divider(height: 1, indent: 16, endIndent: 16),
    ]);
  }
}

class _SoldOutSheet extends ConsumerStatefulWidget {
  const _SoldOutSheet();

  @override
  ConsumerState<_SoldOutSheet> createState() => _SoldOutSheetState();
}

class _SoldOutSheetState extends ConsumerState<_SoldOutSheet> with OneAtATime {
  /// What they have just chosen. Before that, and when it could not be saved, it is as the server says.
  String? _chosen;

  /// Saved as soon as it is chosen.
  void _choose(String choice) => once(() async {
        final container = ProviderScope.containerOf(context, listen: false); // the sheet can be closed by then
        setState(() => _chosen = choice);
        try {
          await container.read(apiProvider).saveProfileChoices(ifUnavailable: choice);
        } on ApiException {
          if (mounted) setState(() => _chosen = null);
          rethrow;
        } finally {
          container.invalidate(profileChoicesProvider);
        }
      });

  @override
  Widget build(BuildContext context) {
    final choices = ref.watch(profileChoicesProvider);
    final now = _chosen ?? choices.of(ref.watch(signedInUidProvider))?.ifUnavailable;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(soldOutTitle, style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800)),
      const SizedBox(height: 4),
      const Text('For your next orders. You can also change it when you pay.'),
      const SizedBox(height: 8),
      if (now != null)
        ListTileTheme.merge(contentPadding: EdgeInsets.zero, child: SoldOutChoice(value: now, onChanged: busy ? null : _choose))
      else if (choices.hasError && !choices.isLoading)
        ErrorRetry(error: choices.error!, onRetry: () => ref.refresh(profileChoicesProvider.future).then((_) {}, onError: (_) {}))
      else
        const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
      if (_chosen != null && !busy) Semantics(liveRegion: true, child: const Text('Saved')),
      ProblemText(problem),
    ]);
  }
}

/// Profile → "Unlock with fingerprint": only for a customer who has saved their account, on a phone that can check a
/// fingerprint.
class FingerprintTile extends ConsumerWidget {
  const FingerprintTile({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(authStateProvider).value;
    if (user == null || user.isAnonymous) return const SizedBox.shrink();
    if (ref.watch(biometricAvailableProvider).value != true) return const SizedBox.shrink();
    return Column(children: [
      SwitchListTile(
        key: const ValueKey('fingerprint-switch'),
        secondary: const Icon(Icons.fingerprint_rounded),
        title: const Text('Unlock with fingerprint', style: TextStyle(fontSize: 16)),
        subtitle: const Text('Ask for your fingerprint when Yummy Chops opens'),
        value: ref.watch(appLockProvider),
        onChanged: (on) async {
          final messenger = ScaffoldMessenger.of(context);
          final message = await setFingerprintUnlock(ref, on);
          if (message != null) messenger.showSnackBar(SnackBar(content: Text(message)));
        },
      ),
      const Divider(height: 1, indent: 16, endIndent: 16),
    ]);
  }
}

/// Signs out (turning the fingerprint lock off): the app then starts afresh with a new guest.
Future<void> signOutOfProfile(WidgetRef ref) => ref.read(appLockProvider.notifier).signOut();
