import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../ui/components.dart' show EmptyState;
import '../../widgets.dart' show ErrorRetry;
import '../cart/checkout_draft.dart' show checkoutDraftProvider;
import '../orders/order_forms.dart' show OneAtATime;
import '../orders/order_parts.dart' show ProblemText;
import 'address_fields.dart';
import 'address_picker.dart';

/// Profile → Addresses: every address in the address book, and the one things go to now.
class AddressesScreen extends ConsumerStatefulWidget {
  const AddressesScreen({super.key});

  @override
  ConsumerState<AddressesScreen> createState() => _AddressesScreenState();
}

class _AddressesScreenState extends ConsumerState<AddressesScreen> {
  @override
  void initState() {
    super.initState();
    againWhenOpened(ref, addressesProvider);
  }

  /// The first one is used at once.
  void _add({required bool first}) {
    final app = ProviderScope.containerOf(context, listen: false); // the page can be closed by the time it is saved
    pickDeliveryAddress(
      context,
      title: 'Add an address',
      askName: true,
      save: (address) async {
        final saved = await app.read(apiProvider).saveAddress(address);
        app.invalidate(addressesProvider);
        if (first) app.read(usedAddressProvider.notifier).use(saved);
      },
    );
  }

  Future<void> _readAgain() => ref.refresh(addressesProvider.future).then((_) {}, onError: (_) {});

  @override
  Widget build(BuildContext context) {
    final saved = ref.watch(addressesProvider);
    final used = ref.watch(usedAddressProvider)?.id;
    final area = ref.watch(areaProvider);
    final theme = Theme.of(context);
    final book = saved.of(ref.watch(signedInUidProvider));
    // "No addresses yet" has a margin of its own.
    final side = book?.isEmpty ?? false ? 0.0 : 16.0;
    return Scaffold(
      appBar: AppBar(title: const Text('Addresses')),
      body: RefreshIndicator(
        onRefresh: _readAgain,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: EdgeInsets.fromLTRB(side, 8, side, 32),
          children: switch (book) {
            [] => [
              EmptyState(
                icon: Icons.location_on_outlined,
                title: 'No addresses yet',
                body: 'Save where you live or work, and the next order goes there without typing.',
                action: FilledButton.icon(
                  onPressed: () => _add(first: true),
                  icon: const Icon(Icons.add_rounded),
                  label: const Text('Add an address'),
                ),
              ),
            ],
            final list? => [
              Text(
                'You see the shops near ${area.name}, ${area.cityName}.',
                style: TextStyle(color: theme.colorScheme.onSurfaceVariant),
              ),
              const SizedBox(height: 8),
              for (final address in list) _AddressCard(address, used: address.id == used, key: ValueKey(address.id)),
              const SizedBox(height: 8),
              FilledButton.icon(
                onPressed: () => _add(first: false),
                icon: const Icon(Icons.add_rounded),
                label: const Text('Add an address'),
              ),
            ],
            null when saved.hasError && !saved.isLoading => [ErrorRetry(error: saved.error!, onRetry: _readAgain)],
            null => const [
              Padding(
                padding: EdgeInsets.all(48),
                child: Center(child: CircularProgressIndicator()),
              ),
            ],
          },
        ),
      ),
    );
  }
}

class _AddressCard extends ConsumerStatefulWidget {
  const _AddressCard(this.address, {required this.used, super.key});
  final DeliveryAddress address;
  final bool used;

  @override
  ConsumerState<_AddressCard> createState() => _AddressCardState();
}

class _AddressCardState extends ConsumerState<_AddressCard> with OneAtATime {
  /// What the buttons of this card are about, for those who hear it.
  String get _name => switch (widget.address.label?.trim()) {
    final name? when name.isNotEmpty => name,
    _ => widget.address.line1,
  };

  void _use() {
    final near = ref.read(usedAddressProvider.notifier).use(widget.address);
    if (near) ref.read(checkoutDraftProvider.notifier).forgetAddress();
    setState(() => problem = near ? null : 'This address is outside our delivery area for now.');
  }

  void _change() {
    final app = ProviderScope.containerOf(context, listen: false);
    final before = widget.address;
    pickDeliveryAddress(
      context,
      title: 'Change this address',
      askName: true,
      change: before,
      save: (address) async {
        await app.read(apiProvider).updateAddress(before.id!, address);
        app.invalidate(addressesProvider);
        final used = app.read(usedAddressProvider.notifier);
        // Things still go to it, wherever it is now.
        if (app.read(usedAddressProvider)?.id == before.id && !used.use(address.copyWith(id: before.id))) used.forget();
      },
    );
  }

  Future<void> _remove() async {
    final app = ProviderScope.containerOf(context, listen: false);
    final id = widget.address.id!;
    final sure = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Remove this address?'),
        content: Text(addressLine(widget.address)),
        actions: [
          TextButton(onPressed: () => closeSheet(dialog, false), child: const Text('Keep it')),
          FilledButton(onPressed: () => closeSheet(dialog), child: const Text('Yes, remove it')),
        ],
      ),
    );
    if (sure != true || !mounted) return;
    await once(() async {
      await app.read(apiProvider).deleteAddress(id);
      if (app.read(usedAddressProvider)?.id == id) app.read(usedAddressProvider.notifier).forget();
      // Until it is gone from the list, too.
      await app.refresh(addressesProvider.future).then((_) {}, onError: (_) {});
    });
  }

  @override
  Widget build(BuildContext context) {
    final a = widget.address;
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (widget.used)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Row(
                  spacing: 6,
                  children: [
                    Icon(Icons.check_circle_rounded, size: 20, color: theme.colorScheme.primary),
                    Flexible(
                      child: Text(
                        'Used now',
                        style: TextStyle(color: theme.colorScheme.primary, fontWeight: FontWeight.w800),
                      ),
                    ),
                  ],
                ),
              ),
            AddressText(a),
            if (a.instructions case final words? when words.trim().isNotEmpty) Text(words, style: muted),
            if (a.contactPhone case final phone? when phone.trim().isNotEmpty)
              Text('The rider calls $phone', style: muted),
            const SizedBox(height: 4),
            Wrap(
              spacing: 8,
              children: [
                if (!widget.used)
                  TextButton(
                    onPressed: busy ? null : _use,
                    child: Text('Deliver here', semanticsLabel: 'Deliver to $_name'),
                  ),
                TextButton(
                  onPressed: busy ? null : _change,
                  child: Text('Change', semanticsLabel: 'Change $_name'),
                ),
                TextButton(
                  onPressed: busy ? null : _remove,
                  child: Text(busy ? 'Removing…' : 'Remove', semanticsLabel: busy ? null : 'Remove $_name'),
                ),
              ],
            ),
            ProblemText(problem),
          ],
        ),
      ),
    );
  }
}
