import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'phone_store.dart';
import 'providers.dart';

/// Hearts on their way to the server: the shop, and whether it becomes a favourite. The server keeps them with the
/// account, a guest's too, so they are the same on every phone and after a restart.
class HeartsController extends Notifier<Map<String, bool>> {
  /// What a guest has on this phone: the only way to take it along to an account they already had.
  static const _ofGuest = 'guest_favourites';

  /// One after another, so that each answer knows the hearts before it.
  Future<void> _before = Future.value();

  @override
  Map<String, bool> build() {
    final auth = ref.watch(authRepositoryProvider);
    final (uid, guest) = ref.watch(
      authStateProvider.select((state) {
        final user = state.hasValue ? state.value : auth.currentUser;
        return (user?.uid, user?.isAnonymous ?? true);
      }),
    );
    final store = ref.watch(phoneStoreProvider);
    if (store.read(_ofGuest) case {'uid': final String owner, 'ids': final List<dynamic> ids} && final kept
        when uid != null && !(guest && owner == uid)) {
      if (!guest && owner != uid && (kept['to'] ?? uid) == uid) {
        unawaited(Future.microtask(() => _takeAlong(owner, uid, [for (final id in ids) '$id'])));
      } else {
        store.save(_ofGuest, null); // the guest became this account, or it is somebody else's phone now
      }
    }
    return const {};
  }

  /// Gives [shop] a heart, or takes it away. Shows at once; when it can't be saved, it is as it was.
  Future<void> set(String shop, bool favourite) async {
    if (state.containsKey(shop)) return; // the last press is still on its way
    state = {...state, shop: favourite};
    try {
      await _send(shop, favourite);
      if (ref.mounted) ref.invalidate(discoverFeedProvider); // "For you" there comes from the favourites, too
    } finally {
      if (ref.mounted) state = {...state}..remove(shop);
    }
  }

  Future<void> _send(String shop, bool favourite) {
    final sent = _before.then((_) async {
      final user = ref.read(authRepositoryProvider).currentUser;
      final choices = await ref.read(apiProvider).setFavourite(shop, favourite);
      if (!ref.mounted || user == null || ref.read(signedInUidProvider) != user.uid) return; // somebody else by now
      ref.read(profileChoicesProvider.notifier).changed(choices);
      if (user.isAnonymous) ref.read(phoneStoreProvider).save(_ofGuest, {'uid': user.uid, 'ids': choices.favourites});
    });
    _before = sent.then((_) {}, onError: (_) {});
    return sent;
  }

  /// The guest [owner] signed in to an account they already had ([uid]): their hearts come along, the newest last. What
  /// can't be sent now is sent when the app starts again.
  Future<void> _takeAlong(String owner, String uid, List<String> ids) async {
    while (ids.isNotEmpty) {
      if (!ref.mounted || ref.read(signedInUidProvider) != uid) return;
      ref.read(phoneStoreProvider).save(_ofGuest, {'uid': owner, 'to': uid, 'ids': ids});
      try {
        await _send(ids.last, true);
      } on ApiException catch (e) {
        if (!e.isFinalAnswer) return;
      }
      ids.removeLast();
    }
    if (!ref.mounted) return;
    ref.read(phoneStoreProvider).save(_ofGuest, null);
    ref.invalidate(discoverFeedProvider);
  }
}

final heartsProvider = NotifierProvider<HeartsController, Map<String, bool>>(HeartsController.new);

/// The ids of the shops with a heart. Null until they are known: a heart that can't be kept would only seem to work.
final favouritesProvider = Provider<List<String>?>((ref) {
  final uid = ref.watch(signedInUidProvider);
  final known = uid == null ? null : ref.watch(profileChoicesProvider).of(uid)?.favourites;
  if (known == null) return null;
  final changing = ref.watch(heartsProvider);
  return [
    for (final MapEntry(key: shop, value: liked) in changing.entries)
      if (liked && !known.contains(shop)) shop,
    for (final shop in known)
      if (changing[shop] ?? true) shop,
  ];
});

/// The heart of a shop, on its card and at the top of its page.
class FavouriteHeart extends ConsumerWidget {
  const FavouriteHeart(this.shop, {super.key});
  final RestaurantCard shop;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final liked = ref.watch(favouritesProvider.select((shops) => shops?.contains(shop.id)));
    if (liked == null) return const SizedBox.shrink();
    return Material(
      color: Colors.white,
      shape: const CircleBorder(),
      elevation: 2,
      child: IconButton(
        tooltip: liked ? 'Remove ${shop.name} from favourites' : 'Add ${shop.name} to favourites',
        onPressed: () async {
          final messenger = ScaffoldMessenger.of(context);
          try {
            await ref.read(heartsProvider.notifier).set(shop.id, !liked);
          } on ApiException catch (e) {
            messenger.showSnackBar(SnackBar(content: Text(e.message)));
          }
        },
        icon: Icon(
          liked ? Icons.favorite_rounded : Icons.favorite_border_rounded,
          color: liked ? const Color(0xFFE0040B) : const Color(0xFF2A0D06),
        ),
      ),
    );
  }
}
