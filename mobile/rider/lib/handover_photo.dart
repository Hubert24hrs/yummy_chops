import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'job_widgets.dart';
import 'photos.dart';
import 'providers.dart';
import 'saved_steps.dart';

/// "Add a photo" of what was handed over, for when a neighbour or the gate takes it (ADR-0043). It stands beside the
/// customer's code and never takes its place. One photo for all [orders] that come to this door in one trip.
class HandoverPhoto extends ConsumerStatefulWidget {
  const HandoverPhoto({super.key, required this.orders, this.delivered = false});
  final List<Order> orders;

  /// The rider has given the code: for an hour they can still add one.
  final bool delivered;

  @override
  ConsumerState<HandoverPhoto> createState() => _HandoverPhotoState();
}

class _HandoverPhotoState extends ConsumerState<HandoverPhoto> with AutomaticKeepAliveClientMixin {
  /// On its way, or not sent ([_problem]): then it can be sent again.
  Uint8List? _photo;
  String? _problem;

  /// A list throws away what is scrolled out of sight, and this is the only place that has the photo.
  @override
  bool get wantKeepAlive => _photo != null;

  /// The orders that have the photo of now: when only some of them could be told, only the rest is sent again.
  final _sent = <String>{};
  bool _done = false; // the lists say so in a moment

  Future<void> _send(Uint8List photo) async {
    if (_photo != null && _problem == null) return; // one after another
    // Read now: the rider goes on with the code, and leaves this page when it was right.
    final api = ref.read(apiProvider);
    final steps = ref.read(savedStepsProvider.notifier);
    final tell = teller(context);
    final orders = [for (final order in widget.orders) order.id];
    final delivered = widget.delivered;
    if (!identical(photo, _photo)) _sent.clear();
    setState(() {
      _photo = photo;
      _problem = null;
    });
    updateKeepAlive();
    try {
      for (final id in orders) {
        if (_sent.contains(id)) continue;
        await api.addDeliveryPhoto(id, photo);
        _sent.add(id);
      }
      _photo = null;
      _done = true;
    } on ApiException catch (e) {
      _problem = e.message;
      if (!mounted) {
        tell(
          delivered || orders.every(steps.hasDelivered)
              ? 'Your photo was not sent. For an hour you can add it again: open Earnings, then Past deliveries.'
              : 'Your photo was not sent. Open the delivery to add it again.',
        );
      }
    }
    if (!mounted) return;
    setState(() {});
    updateKeepAlive();
  }

  void _leaveOut() {
    setState(() => _photo = _problem = null);
    updateKeepAlive();
  }

  Future<void> _choose({required bool another}) => openSheet<void>(
    context,
    Builder(
      builder: (sheet) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Heading('Add a photo'),
          Text(
            another
                ? 'A second photo takes the place of the first.'
                : 'Show what you handed over, and who took it or where it is.',
          ),
          const SizedBox(height: 12),
          AddPhotoButtons(
            onPhoto: (photo) {
              Navigator.pop(sheet);
              if (mounted) unawaited(_send(photo));
            },
          ),
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    super.build(context); // keeps it alive
    final has = _done || (widget.orders.isNotEmpty && widget.orders.every((order) => order.photoAt != null));
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (has)
            JobLine(
              icon: Icons.photo_camera_back_rounded,
              text: widget.orders.any((order) => order.legKind != null)
                  ? 'Photo added. Our team can see it.' // the way of a waybill from the hub: its sender has another order
                  : 'Photo added. The customer can see it.',
              news: true,
            )
          else
            Text(
              widget.delivered
                  ? 'Did a neighbour or the gate take it? For an hour you can add a photo.'
                  : 'If a neighbour or the gate takes it. The code is needed all the same.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          const SizedBox(height: 6),
          if (_photo case final photo?)
            PhotoOnItsWay(
              photo,
              problem: _problem,
              onAgain: () {
                if (_photo != null) _send(photo); // pressed twice: the first one can have got through by now
              },
              onLeaveOut: _leaveOut,
            )
          else
            OutlinedButton.icon(
              onPressed: () => _choose(another: has),
              icon: const Icon(Icons.add_a_photo_rounded),
              label: Text(has ? 'Change the photo' : 'Add a photo'),
            ),
        ],
      ),
    );
  }
}
