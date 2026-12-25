/// A support ticket the customer opened, with the team's answer once there is one.
class MyTicket {
  const MyTicket({
    required this.id,
    required this.category,
    required this.description,
    required this.status,
    required this.createdAt,
    this.orderId,
    this.resolution,
  });

  factory MyTicket.fromJson(Map<String, dynamic> json) => MyTicket(
        id: '${json['id']}',
        orderId: json['order_id'] as String?,
        category: '${json['category'] ?? 'other'}',
        description: '${json['description'] ?? ''}',
        status: '${json['status'] ?? 'open'}',
        resolution: json['resolution'] as String?,
        createdAt: DateTime.tryParse('${json['created_at']}'),
      );

  final String id;
  final String? orderId;
  final String category;
  final String description;

  /// open, in_progress, escalated, resolved or closed.
  final String status;

  /// What the team answered.
  final String? resolution;
  final DateTime? createdAt;

  bool get isDone => status == 'resolved' || status == 'closed';

  /// The status in the customer's words.
  String get statusLabel => switch (status) {
        'resolved' => 'Resolved',
        'closed' => 'Closed',
        'in_progress' || 'escalated' => 'Being looked into',
        _ => 'Waiting for our team',
      };
}
