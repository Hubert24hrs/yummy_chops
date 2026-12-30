import 'package:flutter/material.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import '../../widgets.dart' show WholeText;

/// The parts of an address between the street and the door: shown, and typed, the same way everywhere.

bool _there(String? text) => text != null && text.trim().isNotEmpty;
String? _orNothing(String text) => text.trim().isEmpty ? null : text.trim();

/// A whole address in one line: house, street, estate and area. An address from the search has its area in the street
/// already.
String addressLine(DeliveryAddress a) {
  final written = {for (final part in a.line1.split(',')) part.trim().toLowerCase()};
  return [
    if (_there(a.building)) a.building!,
    a.line1,
    for (final part in [a.estate, a.area])
      if (_there(part) && !written.contains(part!.trim().toLowerCase())) part,
  ].join(', ');
}

/// A whole address to read: its name when it has one, the way to the door, and what to do at the gate.
class AddressText extends StatelessWidget {
  const AddressText(this.address, {super.key});
  final DeliveryAddress address;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    final line = addressLine(address);
    final named = _there(address.label);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(named ? address.label! : line, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
        if (named) Text(line, style: muted),
        if (_there(address.gate)) Text('Gate: ${address.gate}', style: muted),
      ],
    );
  }
}

/// What helps the rider from the street to the door. All of it can be left out.
typedef Door = ({String? estate, String? building, String? gate});

/// Under "Estate, house and gate", where it can be typed: what is there already, or what it is good for.
String doorLine(Door door) {
  final typed = [door.estate, door.building, door.gate].where(_there).join(' · ');
  return typed.isEmpty ? 'They help the rider find your door' : typed;
}

extension DoorOfAddress on DeliveryAddress {
  Door get door => (estate: estate, building: building, gate: gate);
  DeliveryAddress withDoor(Door door) => copyWith(estate: door.estate, building: door.building, gate: door.gate);
}

/// What is typed into [DoorFields].
class DoorText {
  DoorText([Door? door])
    : estate = TextEditingController(text: door?.estate),
      building = TextEditingController(text: door?.building),
      gate = TextEditingController(text: door?.gate);

  final TextEditingController estate, building, gate;

  /// Nothing typed is nothing.
  Door get door => (estate: _orNothing(estate.text), building: _orNothing(building.text), gate: _orNothing(gate.text));

  set door(Door door) {
    estate.text = door.estate ?? '';
    building.text = door.building ?? '';
    gate.text = door.gate ?? '';
  }

  void dispose() {
    estate.dispose();
    building.dispose();
    gate.dispose();
  }
}

/// The three fields, wherever an address is typed.
class DoorFields extends StatelessWidget {
  const DoorFields(this.typed, {super.key});
  final DoorText typed;

  @override
  Widget build(BuildContext context) {
    Widget field(TextEditingController controller, String label, String hint, int longest) => Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextField(
        controller: controller,
        textCapitalization: TextCapitalization.sentences,
        maxLength: longest,
        decoration: InputDecoration(label: WholeText(label), hintText: hint, counterText: ''),
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        field(typed.estate, 'Estate (optional)', 'e.g. Friends Colony Estate', 80),
        field(typed.building, 'House, block, floor or flat (optional)', 'e.g. Block C, flat 4', 80),
        field(typed.gate, 'Gate or entrance (optional)', 'e.g. second gate, by the pharmacy', 120),
      ],
    );
  }
}

/// Asks for the way to the door of an address that is there already. Null when they close it.
Future<Door?> showDoorSheet(BuildContext context, Door door) => showModalBottomSheet<Door>(
  context: context,
  isScrollControlled: true,
  showDragHandle: true,
  useSafeArea: true,
  builder: (_) => _DoorSheet(door),
);

class _DoorSheet extends StatefulWidget {
  const _DoorSheet(this.door);
  final Door door;

  @override
  State<_DoorSheet> createState() => _DoorSheetState();
}

class _DoorSheetState extends State<_DoorSheet> {
  late final _typed = DoorText(widget.door);

  @override
  void dispose() {
    _typed.dispose();
    super.dispose();
  }

  void _save() => closeSheet(context, _typed.door);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
      child: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Estate, house and gate',
                style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900),
              ),
              const SizedBox(height: 16),
              DoorFields(_typed),
              FilledButton(
                onPressed: _save,
                style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
                child: const Text('Save'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
