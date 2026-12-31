import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

/// Display-only cart. Prices shown here are estimates; the server quote is authoritative.
/// One cart holds items from any number of shops: each shop becomes its own order, all paid at once.
class CartItem {
  const CartItem({
    required this.itemId,
    required this.name,
    required this.unitPriceKobo,
    required this.quantity,
    this.selections = const [],
    this.selectionLabels = const [],
    this.notes,
    this.restaurantId = '',
    this.restaurantName = '',
    this.emoji,
  });

  final String itemId;
  final String name;
  final int unitPriceKobo;
  final int quantity;
  final List<OptionSelection> selections;
  final List<String> selectionLabels;
  final String? notes;

  /// The shop this item is bought from (set by [CartController.add]).
  final String restaurantId;
  final String restaurantName;

  /// The product's picture placeholder (shops, pharmacies, markets), shown on the cart's thumbnail.
  final String? emoji;

  /// [line] as the shop sells it today: its name, its price and what was chosen, in words. Null when the shop doesn't have
  /// something of it any more.
  static CartItem? of(CartLine line, MenuItem item, Map<String, OptionGroup> groups) {
    var price = item.priceKobo;
    final labels = <String>[];
    for (final selection in line.selections) {
      final group = groups[selection.groupId];
      for (final id in selection.choiceIds) {
        final choice = group?.choices.where((c) => c.id == id).firstOrNull;
        if (choice == null) return null;
        price += choice.priceDeltaKobo;
        labels.add('${group!.name}: ${choice.name}');
      }
    }
    return CartItem(
      itemId: item.id,
      name: item.name,
      unitPriceKobo: price,
      quantity: line.quantity,
      selections: line.selections,
      selectionLabels: labels,
      notes: line.notes,
      emoji: item.emoji,
    );
  }

  /// Same shop, same item, same choices and notes = the same line.
  String get key {
    final sel = selections.map((s) => '${s.groupId}:${([...s.choiceIds]..sort()).join(',')}').toList()..sort();
    return '$restaurantId#$itemId#${sel.join('|')}#${notes ?? ''}';
  }

  /// [notes]: '' takes the note away.
  CartItem copyWith({int? quantity, String? notes, String? restaurantId, String? restaurantName}) => CartItem(
        itemId: itemId,
        name: name,
        unitPriceKobo: unitPriceKobo,
        quantity: quantity ?? this.quantity,
        selections: selections,
        selectionLabels: selectionLabels,
        notes: notes == '' ? null : notes ?? this.notes,
        restaurantId: restaurantId ?? this.restaurantId,
        restaurantName: restaurantName ?? this.restaurantName,
        emoji: emoji,
      );
}

/// The items of one shop in the cart.
class CartShop {
  const CartShop({required this.restaurantId, required this.restaurantName, required this.items});
  final String restaurantId;
  final String restaurantName;
  final List<CartItem> items;

  int get count => items.fold(0, (n, i) => n + i.quantity);
  int get subtotalKobo => items.fold(0, (n, i) => n + i.unitPriceKobo * i.quantity);

  List<CartLine> toLines() => [
        for (final i in items) CartLine(itemId: i.itemId, quantity: i.quantity, selections: i.selections, notes: i.notes),
      ];
}

/// Something to read in the cart: what "Order again" left out, or why a shop can't make the order. It goes when the lines
/// it is about were changed, and with the cart.
class CartNotice {
  const CartNotice(this.text, {this.lines = const {}});
  final String text;

  /// The keys of the lines it is about.
  final Set<String> lines;
}

class CartState {
  const CartState({this.items = const [], this.notice});
  final List<CartItem> items;
  final CartNotice? notice;

  int get count => items.fold(0, (n, i) => n + i.quantity);
  int get subtotalKobo => items.fold(0, (n, i) => n + i.unitPriceKobo * i.quantity);
  bool get isEmpty => items.isEmpty;

  /// Every line of every shop (a quote is asked per shop: see [CartShop.toLines]).
  List<CartLine> toLines() => [
        for (final i in items) CartLine(itemId: i.itemId, quantity: i.quantity, selections: i.selections, notes: i.notes),
      ];

  /// The items grouped by shop, shops in the order they were first added.
  List<CartShop> get shops {
    final byShop = <String, List<CartItem>>{};
    final names = <String, String>{};
    for (final i in items) {
      (byShop[i.restaurantId] ??= []).add(i);
      names.putIfAbsent(i.restaurantId, () => i.restaurantName);
    }
    return [for (final e in byShop.entries) CartShop(restaurantId: e.key, restaurantName: names[e.key]!, items: e.value)];
  }

  /// Item ids already in the cart, per shop (for "You might also like").
  Set<String> itemIdsOf(String restaurantId) => {for (final i in items) if (i.restaurantId == restaurantId) i.itemId};

  /// "Suya Lane" for one shop, "2 shops" for several.
  String get title {
    final s = shops;
    if (s.length == 1) return s.single.restaurantName;
    return '${s.length} shops';
  }
}

class CartController extends Notifier<CartState> {
  @override
  CartState build() => const CartState();

  /// Adds [item] from the given shop; an identical line (same shop, item and choices) adds up its quantity.
  void add(String restaurantId, String restaurantName, CartItem item) {
    final added = item.copyWith(restaurantId: restaurantId, restaurantName: restaurantName);
    final items = [...state.items];
    final idx = items.indexWhere((i) => i.key == added.key);
    if (idx >= 0) {
      items[idx] = items[idx].copyWith(quantity: (items[idx].quantity + added.quantity).clamp(1, 50));
    } else {
      items.add(added);
    }
    _show(items);
  }

  /// Zero or less removes the line.
  void setQuantity(String key, int quantity) => _show([
        for (final i in state.items)
          if (i.key != key) i else if (quantity > 0) i.copyWith(quantity: quantity.clamp(1, 50)),
      ], changed: key);

  /// What the shop should know about one line; '' takes it away. Two lines that are the same now become one.
  void setNote(String key, String note) {
    final before = state.items.where((i) => i.key == key).firstOrNull;
    if (before == null || (before.notes ?? '') == note) return;
    final after = before.copyWith(notes: note);
    final same = state.items.where((i) => i.key == after.key).firstOrNull;
    _show([
      for (final i in state.items)
        if (i.key == key)
          after.copyWith(quantity: (after.quantity + (same?.quantity ?? 0)).clamp(1, 50))
        else if (i.key != after.key)
          i,
    ], changed: key);
  }

  void remove(String key) => setQuantity(key, 0);

  void clear() => state = const CartState();

  /// Shows [notice] in the cart; null closes it.
  void tell(CartNotice? notice) => state = CartState(items: state.items, notice: notice);

  void _show(List<CartItem> items, {String? changed}) {
    final notice = state.notice;
    final about = {...?notice?.lines}..remove(changed);
    final seenTo = notice != null && notice.lines.isNotEmpty && about.isEmpty;
    state = CartState(
      items: items,
      notice: notice == null || seenTo || items.isEmpty ? null : CartNotice(notice.text, lines: about),
    );
  }
}

final cartProvider = NotifierProvider<CartController, CartState>(CartController.new);

MenuItem? _onMenu(RestaurantDetail menu, String itemId) =>
    menu.sections.expand((s) => s.items).where((i) => i.id == itemId).firstOrNull;

/// A line of an old order for the cart. Null when the shop's menu doesn't have it any more.
CartItem? cartItemFrom(CartLine line, RestaurantDetail menu) {
  final item = _onMenu(menu, line.itemId);
  return item == null ? null : CartItem.of(line, item, menu.optionGroups);
}

/// Why a line can't be ordered as it is, by the [menu] of its shop. Null when nothing is wrong with it, or while the menu
/// is not there. It is only a mark in the cart: the server decides when it is ordered.
String? lineProblem(CartItem line, CartShop shop, RestaurantDetail? menu) {
  if (menu == null) return null;
  final item = _onMenu(menu, line.itemId);
  if (item == null) return 'Not sold any more';
  if (!item.isAvailable) return 'Sold out';
  for (final selection in line.selections) {
    final choices = menu.optionGroups[selection.groupId]?.choices ?? const <OptionChoice>[];
    final there = {for (final c in choices) if (c.isAvailable) c.id};
    if (!there.containsAll(selection.choiceIds)) return 'What you chose for it is sold out';
  }
  final left = item.stockLeft;
  // The same dish can be in the cart more than once, with other choices.
  final wanted = shop.items.where((i) => i.itemId == line.itemId).fold(0, (n, i) => n + i.quantity);
  return left != null && wanted > left ? 'Only $left left' : null;
}

/// The lines the server means when something can't be ordered any more: it names them by an id, or only by their names.
Set<String> linesMeant(ApiException problem, List<CartShop> shops) {
  final names = problem.unavailableItems;
  final ids = {for (final what in const ['item_id', 'group_id', 'choice_id']) ?problem.details[what]};
  bool means(CartItem i) =>
      names.contains(i.name) ||
      ids.contains(i.itemId) ||
      i.selections.any((s) => ids.contains(s.groupId) || s.choiceIds.any(ids.contains));
  return {for (final shop in shops) for (final i in shop.items) if (means(i)) i.key};
}

/// The most a line's note may hold (API).
const noteMaxLength = 200;

/// The most the allergy note may hold: it goes into a line's note, with "Allergies: " before it.
const allergiesMaxLength = noteMaxLength - 20;

/// What was said about allergies with one of these lines, as [withAllergies] wrote it.
String? allergiesSaid(List<CartLine> lines) =>
    lines.map((l) => RegExp(r'^Allergies: (.+?)(?: · |$)').firstMatch(l.notes ?? '')?.group(1)).nonNulls.firstOrNull;

/// The allergy note rides on one line of each shop, so every shop sees it with the order: the first one that has room for
/// it and for the customer's own note about that line. When none has, it goes on the first and comes first there: what is
/// cut to fit must never be the allergy. Lines that already have it (from "Order again") stay as they are.
List<CartLine> withAllergies(List<CartLine> lines, String? allergies) {
  final note = (allergies ?? '').trim();
  if (note.isEmpty || lines.isEmpty) return lines;
  final said = 'Allergies: $note';
  if (lines.any((l) => l.notes == said || (l.notes?.startsWith('$said · ') ?? false))) return lines;
  final both = [for (final l in lines) (l.notes ?? '').isEmpty ? said : '$said · ${l.notes}'];
  final room = both.indexWhere((text) => text.length <= noteMaxLength);
  final at = room < 0 ? 0 : room;
  final text = both[at].length > noteMaxLength ? both[at].substring(0, noteMaxLength) : both[at];
  return [for (final (i, line) in lines.indexed) i == at ? line.copyWith(notes: text) : line];
}
