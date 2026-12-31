/// What can happen when something is sold out after the order, as the server names it (ADR-0046): we ask, take it off, or
/// cancel the whole order.
const ifUnavailableChoices = ['ask', 'remove', 'cancel'];

/// The other choices kept with a customer's account: what they want to hear and where, their favourite shops, and what
/// happens when something is sold out.
class ProfileChoices {
  const ProfileChoices({
    this.favourites = const [],
    this.ifUnavailable = 'ask',
    this.rewards = true,
    this.email = true,
    this.sms = true,
    this.whatsapp = false,
  });

  /// Ids of shops.
  final List<String> favourites;

  /// One of [ifUnavailableChoices].
  final String ifUnavailable;

  /// Points and Plus on this phone; and news by e-mail, text message and WhatsApp. News about an order, their money or an
  /// answer from us always comes in the app.
  final bool rewards;
  final bool email;
  final bool sms;
  final bool whatsapp;

  factory ProfileChoices.fromJson(Map<String, dynamic> json) {
    final notices = json['notices'] is Map ? json['notices'] as Map : const {};
    final choice = json['if_unavailable'];
    return ProfileChoices(
      favourites: FoodPreferences._words(json['favourite_restaurant_ids']),
      ifUnavailable: ifUnavailableChoices.contains(choice) ? choice as String : 'ask',
      rewards: notices['rewards'] != false,
      email: notices['email'] != false,
      sms: notices['sms'] != false,
      whatsapp: notices['whatsapp'] == true,
    );
  }
}

/// What a customer told Yummy Chops about how they eat (the "Food preferences" part of the profile).
class FoodPreferences {
  const FoodPreferences({this.allergens = const [], this.dietary = const [], this.personalise = false});

  /// Things the customer must not eat; Yummy never recommends dishes that list them.
  final List<String> allergens;

  /// "vegetarian", "halal" ...
  final List<String> dietary;

  /// The customer agreed that their orders and preferences may shape recommendations.
  final bool personalise;

  static List<String> _words(Object? value) => [for (final v in (value as List? ?? const [])) '$v'];

  /// "Peanuts, shellfish ,  " becomes ["peanuts", "shellfish"].
  static List<String> split(String text) =>
      [for (final part in text.split(',')) if (part.trim().isNotEmpty) part.trim().toLowerCase()];

  factory FoodPreferences.fromJson(Map<String, dynamic> json) => FoodPreferences(
        allergens: _words(json['allergens']),
        dietary: _words(json['dietary']),
        personalise: json['personalisation_consent'] == true,
      );

  Map<String, dynamic> toJson() => {'allergens': allergens, 'dietary': dietary, 'personalisation_consent': personalise};
}
