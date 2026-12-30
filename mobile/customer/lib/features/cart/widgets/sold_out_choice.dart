import 'package:flutter/material.dart';
import 'package:gud_meal_core/gud_meal_core.dart' show ifUnavailableChoices;

/// The title of the choice, wherever it is offered.
const soldOutTitle = 'If something is sold out';

const _labels = {'ask': 'Ask me', 'remove': 'Take it off and refund me', 'cancel': 'Cancel the whole order'};
const _notes = {'ask': "We message you. If you don't answer in time, we take it off and refund it."};

/// What was chosen, in a few words. [choice] is one of [ifUnavailableChoices].
String soldOutLabel(String choice) => _labels[choice] ?? _labels['ask']!;

/// What happens when the shop runs out of something after it took the order (ADR-0046).
class SoldOutChoice extends StatelessWidget {
  const SoldOutChoice({super.key, required this.value, required this.onChanged});

  /// What counts now, as the server says it.
  final String value;

  /// Null while it can't be changed.
  final ValueChanged<String>? onChanged;

  @override
  Widget build(BuildContext context) => RadioGroup<String>(
    groupValue: value,
    onChanged: (choice) {
      if (choice != null && choice != value) onChanged?.call(choice);
    },
    child: Column(
      children: [
        for (final choice in ifUnavailableChoices)
          RadioListTile(
            key: ValueKey('sold-out-$choice'),
            value: choice,
            enabled: onChanged != null,
            title: Text(_labels[choice]!, style: const TextStyle(fontWeight: FontWeight.w600)),
            subtitle: _notes[choice] == null ? null : Text(_notes[choice]!),
          ),
      ],
    ),
  );
}
