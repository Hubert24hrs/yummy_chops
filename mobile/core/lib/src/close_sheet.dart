import 'package:flutter/material.dart';

/// Closes a sheet or a question when it is done, with [result] for whoever opened it. Not one that is closed already, by
/// the person or by a first press: that would close the page under it.
void closeSheet(BuildContext context, [Object? result = true]) {
  if (ModalRoute.of(context)?.isCurrent ?? false) Navigator.pop(context, result);
}
