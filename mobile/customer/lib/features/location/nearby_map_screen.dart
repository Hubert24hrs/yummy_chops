import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../providers.dart';
import '../../shops.dart';
import '../../ui/gm_map.dart';
import '../../widgets.dart';

/// Restaurants or shops around the customer, closest first. Uses the free local estimates (no Google
/// call per view); checkout prices the exact delivery fee and time.
final nearbyPlacesProvider = FutureProvider.autoDispose.family<List<MapPlace>, ({String vertical, Place place})>(retry: failAtOnce, (ref, q) {
  againOnResume(ref);
  return ref.watch(apiProvider).nearbyOnMap(near: q.place.near, vertical: q.vertical);
});

class NearbyMapScreen extends ConsumerStatefulWidget {
  const NearbyMapScreen({super.key, this.vertical = 'food'});
  final String vertical;

  @override
  ConsumerState<NearbyMapScreen> createState() => _NearbyMapScreenState();
}

class _NearbyMapScreenState extends ConsumerState<NearbyMapScreen> {
  String? _selected;
  bool _openOnly = false;
  final _cards = ScrollController();

  @override
  void dispose() {
    _cards.dispose();
    super.dispose();
  }

  /// The shop whose pin was tapped comes first in the list.
  void _choose(String id) {
    setState(() => _selected = id);
    if (_cards.hasClients) _cards.jumpTo(0);
  }

  @override
  Widget build(BuildContext context) {
    final area = ref.watch(areaProvider);
    final place = ref.watch(placeProvider);
    final provider = nearbyPlacesProvider((vertical: widget.vertical, place: place));
    final theme = Theme.of(context);
    final noun = serviceCopy(widget.vertical).shops;
    return Scaffold(
      appBar: AppBar(title: WholeText('${noun[0].toUpperCase()}${noun.substring(1)} near ${area.name}')),
      body: ref.watch(provider).when(
        skipError: true, // what was there stays when it can't be read again
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(error: e, onRetry: () => ref.refresh(provider.future).then((_) {}, onError: (_) {})),
        data: (all) {
          // As the server means it: one that has paused is left out, too.
          final list = _openOnly ? all.where((p) => p.whyNoOrders == null).toList() : all;
          final near = {for (final (i, p) in list.indexed) p.id: i + 1};
          final cards = [...list.where((p) => p.id == _selected), ...list.where((p) => p.id != _selected)];
          final pins = [
            MapPin(place.near, PinKind.you, label: area.name),
            for (final p in list) MapPin(p.location, PinKind.place, id: p.id, label: p.name),
          ];
          return Column(children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
              child: GmMap(
                height: 260,
                pins: pins,
                connectKitchenToHome: false,
                selectedId: _selected,
                onPinTap: _choose,
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
              child: SizedBox(
                width: double.infinity,
                child: Wrap(alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center, spacing: 12, children: [
                  FilterChip(
                    label: const Text('Open now'),
                    selected: _openOnly,
                    onSelected: (v) => setState(() => _openOnly = v),
                  ),
                  Text('${list.length} found', style: theme.textTheme.bodySmall),
                ]),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 2, 16, 0),
              child: Text(
                'Distances and times are estimates. Checkout shows the exact delivery fee and arrival time.',
                style: theme.textTheme.bodySmall,
              ),
            ),
            Expanded(
              child: list.isEmpty
                  ? Center(child: Text('No $noun ${_openOnly ? 'open ' : ''}near ${area.name} right now.'))
                  : ListView.builder(
                      controller: _cards,
                      padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
                      itemCount: cards.length,
                      itemBuilder: (context, i) {
                        final p = cards[i];
                        final selected = p.id == _selected;
                        return Card(
                          margin: const EdgeInsets.only(bottom: 8),
                          color: selected ? theme.colorScheme.primaryContainer : null,
                          child: ListTile(
                            leading: CircleAvatar(
                              backgroundColor: theme.colorScheme.primary,
                              foregroundColor: theme.colorScheme.onPrimary,
                              child: Text('${near[p.id]}'),
                            ),
                            title: Text(p.name, style: const TextStyle(fontWeight: FontWeight.w800)),
                            subtitle: Text([
                              p.area,
                              if (p.cuisines.isNotEmpty) p.cuisines.take(2).join(', '),
                              if (p.rating > 0) '★ ${p.rating.toStringAsFixed(1)}',
                              ?p.whyNoOrders,
                              if (p.deliversHere == false) 'Pickup only here',
                            ].join(' · ')),
                            trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
                              if (p.etaMinutes != null) Text('~${p.etaMinutes} min', style: const TextStyle(fontWeight: FontWeight.w800)),
                              if (p.distanceKm != null) Text('${p.distanceKm!.toStringAsFixed(1)} km', style: theme.textTheme.bodySmall),
                            ]),
                            onTap: () => context.push('/restaurants/${p.id}'),
                            onLongPress: () => _choose(p.id),
                          ),
                        );
                      },
                    ),
            ),
          ]);
        },
      ),
    );
  }
}
