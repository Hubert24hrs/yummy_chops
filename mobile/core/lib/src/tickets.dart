/// What a request to our team can be about (ADR-0042). The server sends the words with every request
/// ([MyTicket.categoryLabel]); these are for the form. [aboutThings]: it can say which things of the order.
/// [needsOrder]: it is always about an order.
class TicketCategory {
  const TicketCategory(this.id, this.label, {this.aboutThings = false, this.needsOrder = false});

  final String id;
  final String label;
  final bool aboutThings;
  final bool needsOrder;
}

const ticketCategories = [
  TicketCategory('missing_item', 'Something is missing', aboutThings: true, needsOrder: true),
  TicketCategory('wrong_order', 'I got the wrong thing', aboutThings: true, needsOrder: true),
  TicketCategory('damaged', 'Damaged or spilled', aboutThings: true, needsOrder: true),
  TicketCategory('quality', 'Bad or spoiled food', aboutThings: true, needsOrder: true),
  TicketCategory('substitution', 'Something was replaced', aboutThings: true, needsOrder: true),
  TicketCategory('late_delivery', 'It came late', needsOrder: true),
  TicketCategory('not_received', 'I did not receive it', needsOrder: true),
  TicketCategory('payment', 'Payment or refund'),
  TicketCategory('rider', 'About the rider'),
  TicketCategory('shop', 'About the shop'),
  TicketCategory('account', 'My account'),
  TicketCategory('other', 'Something else'),
];

/// One thing of the order a request is about.
class TicketLine {
  const TicketLine({required this.name, required this.quantity, this.line});

  factory TicketLine.fromJson(Map<String, dynamic> json) => TicketLine(
        line: (json['line'] as num?)?.toInt(),
        name: '${json['name'] ?? ''}',
        quantity: (json['quantity'] as num?)?.toInt() ?? 1,
      );

  /// Its place in `Order.lines`.
  final int? line;
  final String name;
  final int quantity;
}

/// Something that was written in a request. [from]: 'customer', 'rider', 'shop' or 'team'.
class TicketMessage {
  const TicketMessage({required this.from, required this.text, this.at});

  factory TicketMessage.fromJson(Map<String, dynamic> json) => TicketMessage(
        from: '${json['from'] ?? 'team'}',
        text: '${json['text'] ?? ''}',
        at: DateTime.tryParse('${json['at']}'),
      );

  final String from;
  final String text;
  final DateTime? at;

  bool get isFromTeam => from == 'team';
}

/// What came of a request's refund, in the server's words (see `CustomerRefund`).
class TicketRefund {
  const TicketRefund({required this.id, required this.amountKobo, required this.status, required this.text});

  factory TicketRefund.fromJson(Map<String, dynamic> json) => TicketRefund(
        id: '${json['id']}',
        amountKobo: (json['amount_kobo'] as num?)?.toInt() ?? 0,
        status: '${json['status'] ?? ''}',
        text: '${json['text'] ?? ''}',
      );

  final String id;
  final int amountKobo;
  final String status;
  final String text;
}

/// What can be done with a request now: a button is shown only for what is true.
class TicketActions {
  const TicketActions({this.reply = false, this.photo = false, this.escalate = false, this.reopen = false, this.rate = false});

  factory TicketActions.fromJson(Map<String, dynamic> json) => TicketActions(
        reply: json['reply'] == true,
        photo: json['photo'] == true,
        escalate: json['escalate'] == true,
        reopen: json['reopen'] == true,
        rate: json['rate'] == true,
      );

  final bool reply;
  final bool photo;

  /// "This is not solved: ask a manager."
  final bool escalate;

  /// "It is not solved."
  final bool reopen;
  final bool rate;
}

/// A person's own request to our team, with what was written since (ADR-0042).
class MyTicket {
  const MyTicket({
    required this.id,
    required this.category,
    required this.description,
    required this.status,
    required this.createdAt,
    this.orderId,
    this.resolution,
    this.reference = '',
    this.orderCode,
    this.restaurantName,
    this.categoryLabel = '',
    this.statusWords = '',
    this.lines = const [],
    this.photos = 0,
    this.paymentReference,
    this.messages = const [],
    this.answerText,
    this.refund,
    this.rating,
    this.updatedAt,
    this.can = const TicketActions(),
  });

  factory MyTicket.fromJson(Map<String, dynamic> json) {
    List<T> list<T>(String key, T Function(Map<String, dynamic>) of) =>
        [for (final e in (json[key] as List? ?? const [])) of(Map<String, dynamic>.from(e as Map))];
    return MyTicket(
      id: '${json['id']}',
      orderId: json['order_id'] as String?,
      category: '${json['category'] ?? 'other'}',
      description: '${json['description'] ?? ''}',
      status: '${json['status'] ?? 'open'}',
      resolution: json['resolution'] as String?,
      createdAt: DateTime.tryParse('${json['created_at']}'),
      reference: '${json['reference'] ?? ''}',
      orderCode: json['order_code'] as String?,
      restaurantName: json['restaurant_name'] as String?,
      categoryLabel: '${json['category_label'] ?? ''}',
      statusWords: '${json['status_label'] ?? ''}',
      lines: list('lines', TicketLine.fromJson),
      photos: (json['photos'] as num?)?.toInt() ?? 0,
      paymentReference: json['payment_reference'] as String?,
      messages: list('messages', TicketMessage.fromJson),
      answerText: json['answer_text'] as String?,
      refund: json['refund'] is Map ? TicketRefund.fromJson(Map<String, dynamic>.from(json['refund'] as Map)) : null,
      rating: (json['rating'] as num?)?.toInt(),
      updatedAt: DateTime.tryParse('${json['updated_at']}'),
      can: json['can'] is Map ? TicketActions.fromJson(Map<String, dynamic>.from(json['can'] as Map)) : const TicketActions(),
    );
  }

  final String id;
  final String? orderId;
  final String category;
  final String description;

  /// open, in_progress, escalated, resolved or closed.
  final String status;

  /// What the team answered last.
  final String? resolution;
  final DateTime? createdAt;

  /// "HELP-7K2M9Q": what somebody says on the phone. Empty on servers from before ADR-0042.
  final String reference;
  final String? orderCode;
  final String? restaurantName;
  final String categoryLabel;
  final String statusWords;

  /// The things of the order it is about.
  final List<TicketLine> lines;

  /// How many photos there are; they are numbered from 0 (`GudMealApi.ticketPhoto`).
  final int photos;

  /// Which payment it is about, when they said so.
  final String? paymentReference;

  /// What was written since; [description] is not repeated in it.
  final List<TicketMessage> messages;

  /// "We usually answer within 2 hours."; null when nothing is to be waited for.
  final String? answerText;
  final TicketRefund? refund;

  /// The stars they gave for the help, once they did.
  final int? rating;
  final DateTime? updatedAt;
  final TicketActions can;

  bool get isDone => status == 'resolved' || status == 'closed';

  /// Our team has written or decided something. That we have the request is news to its owner too, but no answer; nor is
  /// "escalated" without a word: that also happens by itself when a request waits too long.
  bool get isAnswered =>
      const {'in_progress', 'resolved', 'closed'}.contains(status) || messages.any((m) => m.isFromTeam);

  /// The status in the reader's words.
  String get statusLabel => statusWords.isNotEmpty
      ? statusWords
      : switch (status) {
          'resolved' => 'Resolved',
          'closed' => 'Closed',
          'in_progress' || 'escalated' => 'Being looked into',
          _ => 'Waiting for our team',
        };
}
