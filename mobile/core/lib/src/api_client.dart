import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:dio/dio.dart';

import 'app_check.dart';
import 'discover.dart';
import 'models.dart';
import 'tickets.dart';
import 'preferences.dart';
import 'places.dart';

typedef TokenProvider = Future<String?> Function();

class ApiException implements Exception {
  ApiException(this.status, this.code, this.message, [this.details = const {}]);
  final int status;
  final String code;
  final String message;
  final Map<String, dynamic> details;

  factory ApiException.fromDio(DioException e) {
    final res = e.response;
    if (res == null) {
      return ApiException(0, 'network_error', "We couldn't reach Yummy Chops. Check your connection and try again.");
    }
    final data = res.data;
    final tooMany = res.statusCode == 429 ? 'Too many tries. Please wait a moment.' : null;
    if (data is Map && data['error'] is Map) {
      final err = Map<String, dynamic>.from(data['error'] as Map);
      return ApiException(res.statusCode ?? 0, '${err['code'] ?? 'error'}', tooMany ?? '${err['message'] ?? 'Something went wrong'}',
          Map<String, dynamic>.from((err['details'] as Map?) ?? const {}));
    }
    if (tooMany != null) return ApiException(429, 'rate_limited', tooMany);
    if (data is Map && data['detail'] is String) {
      return ApiException(res.statusCode ?? 0, 'error', data['detail'] as String);
    }
    return ApiException(res.statusCode ?? 0, 'error', 'Something went wrong (${res.statusCode})');
  }

  /// True when the server has answered the request, even with a "no": sending it again with the same idempotency
  /// key only gets that answer again, so the next attempt needs a new key. False when the app cannot know what
  /// happened (no connection, a timeout, a failure on the server, too many requests, or the server still working on
  /// the first attempt): the same key then makes sure the request is not carried out twice.
  bool get isFinalAnswer => status >= 400 && status < 500 && status != 401 && status != 429 && code != 'conflict';

  /// True when the price the customer was shown can no longer be used: they need a new one.
  bool get needsNewQuote => code == 'quote_expired' || code == 'price_changed';

  /// True when a rider wants to collect an order that the shop has not marked ready yet.
  bool get isNotReady => code == 'not_ready';

  /// True when the code is wrong, or when one is needed and none was sent (the message says which).
  bool get isWrongCode => code == 'incorrect_code';

  /// True when the delivery is no longer this rider's: their list of deliveries has to be loaded again.
  bool get isNotYourDelivery => code == 'not_your_delivery';

  /// True when something was sold out, or the shop closed, between the order and its payment. [unavailableItems] has the
  /// names (empty when the shop itself is closed).
  bool get isNoLongerAvailable => code == 'no_longer_available';
  List<String> get unavailableItems =>
      [for (final name in (details['items'] is List ? details['items'] as List : const [])) '$name'];

  /// True when what to do about something sold out is decided already (it was too late): the order has to be read again.
  bool get isAlreadyDecided => code == 'already_decided';

  /// True when our team has stopped this account from ordering; the message says so.
  bool get isAccountBlocked => code == 'account_blocked';

  @override
  String toString() => message;
}

/// An offer only lasts seconds, so its countdown must not depend on clocks agreeing. The API says how many seconds
/// are left (`expires_in_seconds`); the deadline is rebuilt on this device's clock from the moment the answer
/// arrived. Found on a phone test: the server's clock was 16 s slow, so a 45 s offer showed 28 s; a phone whose
/// clock runs a minute fast would have shown every offer as expired.
DeliveryOffer offerFromJson(Map<String, dynamic> json, DateTime receivedAt) {
  final offer = DeliveryOffer.fromJson(json);
  final left = json['expires_in_seconds'];
  return left is num ? offer.copyWith(expiresAt: receivedAt.add(Duration(seconds: left.toInt()))) : offer;
}

String newIdempotencyKey([String prefix = 'app']) {
  final r = Random.secure();
  final hex = List.generate(16, (_) => r.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
  return '$prefix-$hex';
}

/// The idempotency key of one request a screen can send: an order, a withdrawal, a payment.
///
/// The API carries out a key only once: it repeats its stored answer when the key comes back, and refuses a key that
/// comes back with a different request. So the key stays the same while the app does not know what happened (trying
/// again then cannot place an order or move money twice), and a new one is made once the server has answered, yes
/// or no, or the request itself has changed.
class IdempotencyKey {
  IdempotencyKey(this.prefix) : _key = newIdempotencyKey(prefix);

  final String prefix;
  String _key;
  bool _sent = false;
  Object? _request;

  /// The key to send with [request]: what is being asked (a quote's id, an amount, a bank account), as a value
  /// that is equal for equal requests, such as a string or a record.
  String keyFor(Object? request) {
    if (_sent && request != _request) renew();
    _sent = true;
    _request = request;
    return _key;
  }

  /// Makes the next attempt a new request.
  void renew() {
    _key = newIdempotencyKey(prefix);
    _sent = false;
    _request = null;
  }

  /// Sends [request] with its key, and renews the key once the server has answered
  /// (see [ApiException.isFinalAnswer]).
  Future<T> send<T>(Object? request, Future<T> Function(String key) run) async {
    try {
      final result = await run(keyFor(request));
      renew();
      return result;
    } on ApiException catch (e) {
      if (e.isFinalAnswer) renew();
      rethrow;
    }
  }
}

/// Signs every request in with the user's token. When the server refuses it (HTTP 401), asks [recheck] whether the
/// session still stands (see [AuthRepository.recheckSession]) and, given a new token, sends the request once more.
/// The server refuses before doing anything, so sending it again cannot do anything twice.
///
/// Found on 23 Dec 2026: a rider's password was reset elsewhere seconds after they signed in, which ends every session
/// of the account. Their phone asked again every five seconds for seven minutes (271 refusals) and never sent them
/// back to sign in. Now Firebase is asked, and when the session is over the app signs out and says why.
///
/// With every request goes the proof that it comes from our app, in builds that have one ([AppCheck]).
void _signRequestsIn(Dio dio, TokenProvider token, TokenProvider? recheck, AppCheck? appCheck) {
  dio.interceptors.add(InterceptorsWrapper(
    onRequest: (options, handler) async {
      final String? t;
      try {
        t = await token();
      } catch (e) {
        // An error thrown here never reaches Dio: the request would wait forever. Fail it instead.
        handler.reject(DioException(requestOptions: options, error: e));
        return;
      }
      if (t != null) options.headers['Authorization'] = 'Bearer $t';
      final proof = await (appCheck ?? AppCheck.phone)?.token();
      if (proof != null) options.headers['X-Firebase-AppCheck'] = proof;
      handler.next(options);
    },
    onError: (e, handler) async {
      final options = e.requestOptions;
      if (recheck == null || e.response?.statusCode != 401 || options.extra[_signInRetried] == true) {
        handler.next(e);
        return;
      }
      final String? fresh;
      try {
        fresh = await recheck();
      } catch (_) {
        handler.next(e); // Firebase out of reach: nobody is signed out, the request fails as it would have
        return;
      }
      // No session any more (the app is on its way to the sign-in screen), or the same token again (the server
      // refuses even a new one, e.g. it cannot reach Google right now): sending it again would not help.
      if (fresh == null || options.headers['Authorization'] == 'Bearer $fresh') {
        handler.next(e);
        return;
      }
      options.extra[_signInRetried] = true;
      options.headers['Authorization'] = 'Bearer $fresh';
      try {
        handler.resolve(await dio.fetch<dynamic>(options));
      } on DioException catch (again) {
        handler.next(again);
      }
    },
  ));
}

const _signInRetried = 'gm-sign-in-retried';

/// Typed client for gudmeal-api. Every request carries the user's Firebase ID token; [recheck] is how a refused one
/// is dealt with (see `_signRequestsIn`).
class GudMealApi {
  GudMealApi({required String baseUrl, required TokenProvider token, TokenProvider? recheck, Dio? dio, AppCheck? appCheck})
      : _dio = dio ?? Dio(BaseOptions(baseUrl: baseUrl, connectTimeout: const Duration(seconds: 10), receiveTimeout: const Duration(seconds: 20))) {
    _signRequestsIn(_dio, token, recheck, appCheck);
  }

  final Dio _dio;

  /// Sending a photo takes its time on a weak connection. When nothing moves any more it ends too, and can be sent again.
  static Options get _photo =>
      Options(sendTimeout: const Duration(minutes: 2), receiveTimeout: const Duration(minutes: 1));

  Future<T> _call<T>(Future<Response<dynamic>> Function() run, T Function(dynamic data) parse) async {
    try {
      final res = await run();
      return parse(res.data);
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Map<String, dynamic> _map(dynamic d) => Map<String, dynamic>.from(d as Map);
  List<Map<String, dynamic>> _list(dynamic d) => (d as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  /// A private photo: it needs the token in the header, so an address alone does not open it.
  Future<Uint8List> _file(String path) => _call(
      () => _dio.get<List<int>>(path, options: Options(responseType: ResponseType.bytes)),
      (d) => Uint8List.fromList((d as List).cast<int>()));

  // ------------------------------------------------------------------- catalog
  /// Merchants for a service: restaurants (`vertical: 'food'`) or beauty shops (`vertical: 'beauty'`).
  Future<List<RestaurantCard>> restaurants({
    GeoPoint? near,
    String? query,
    String? cuisine,
    String vertical = 'food',
    String? category,
    String? city,
    bool pickup = false,
    /// 'recommended', 'eta' (soonest), 'distance', 'rating' or 'delivery_fee'.
    String sort = 'recommended',
    int limit = 50,
    /// Only rated shops from here up; 1 (₦) to 4; and, only with [near], how far and how long at most.
    double? minRating,
    List<int> priceLevels = const [],
    double? maxKm,
    int? maxMinutes,
    bool openNow = false,
    /// These shops only: the customer's favourites. Null: all shops.
    List<String>? ids,
  }) =>
      _call(
          () => _dio.get('/v1/restaurants', queryParameters: {
                'min_rating': ?minRating,
                if (priceLevels.isNotEmpty) 'price_level': ListParam(priceLevels, ListFormat.multi),
                if (near != null) ...{'max_km': ?maxKm, 'max_minutes': ?maxMinutes},
                if (openNow) 'open_now': true,
                'ids': ?ids?.join(','),
                if (near != null) 'lat': near.lat,
                if (near != null) 'lng': near.lng,
                if (query != null && query.isNotEmpty) 'q': query,
                'cuisine': ?cuisine,
                'vertical': vertical,
                'category': ?category,
                'city': ?city,
                if (pickup) 'pickup': true,
                'sort': sort,
                'limit': limit,
              }),
          (d) => _list(d).map(RestaurantCard.fromJson).toList());

  Future<List<ServiceInfo>> services({String? city}) =>
      _call(() => _dio.get('/v1/services', queryParameters: {'city': ?city}), (d) => _list(d).map(ServiceInfo.fromJson).toList());

  Future<List<BrowseCategory>> categories(String vertical, {String? city}) => _call(
      () => _dio.get('/v1/services/$vertical/categories', queryParameters: {'city': ?city}),
      (d) => _list(d).map(BrowseCategory.fromJson).toList());

  /// Discover tab: most loved dishes, new kitchens and top-rated kitchens (with delivery fee/ETA near [near]).
  Future<DiscoverFeed> discover({String? city, GeoPoint? near, int limit = 6}) => _call(
      () => _dio.get('/v1/discover/dishes', queryParameters: {
            'city': ?city,
            if (near != null) 'lat': near.lat,
            if (near != null) 'lng': near.lng,
            'limit': limit,
          }),
      (d) => DiscoverFeed.fromJson(_map(d)));

  /// Dishes from what this person orders and likes; no dishes while there is nothing to go by.
  Future<DiscoverSection> forYou({String? city, GeoPoint? near, int limit = 6}) => _call(
      () => _dio.get('/v1/me/for-you', queryParameters: {
            'city': ?city,
            if (near != null) 'lat': near.lat,
            if (near != null) 'lng': near.lng,
            'limit': limit,
          }),
      (d) => DiscoverSection.fromJson(_map(d)));

  /// Items (dishes or products) and merchants matching [query].
  /// With the address, or at least its [city], only what is sold there.
  Future<({List<Map<String, dynamic>> items, List<RestaurantCard> merchants})> search(String query,
          {String? vertical, GeoPoint? near, String? city}) =>
      _call(
          () => _dio.get('/v1/search', queryParameters: {
                'q': query,
                'vertical': ?vertical,
                'city': ?city,
                if (near != null) 'lat': near.lat,
                if (near != null) 'lng': near.lng,
              }), (d) {
        final m = _map(d);
        return (items: _list(m['items']), merchants: _list(m['restaurants']).map(RestaurantCard.fromJson).toList());
      });

  Future<List<PlaceArea>> areas({String? city}) =>
      _call(() => _dio.get('/v1/places/areas', queryParameters: {'city': ?city}), (d) => _list(d).map(PlaceArea.fromJson).toList());

  // ------------------------------------------------------------------- maps (Google behind the API)
  /// Address suggestions while typing. Reuse one [session] (see [newPlacesSession]) until the user picks one.
  Future<List<PlaceSuggestion>> placeSuggestions(String query, {required String session, GeoPoint? near, String? city}) => _call(
      () => _dio.get('/v1/places/autocomplete', queryParameters: {
            'q': query,
            'session': session,
            if (near != null) 'lat': near.lat,
            if (near != null) 'lng': near.lng,
            'city': ?city,
          }),
      (d) => _list(_map(d)['suggestions']).map(PlaceSuggestion.fromJson).toList());

  /// The chosen suggestion: address, pin and whether Yummy Chops delivers there. Ends the search [session].
  Future<PlaceLookup> placeDetails(String placeId, {String? session}) => _call(
      () => _dio.get('/v1/places/details', queryParameters: {'place_id': placeId, 'session': ?session}),
      (d) => PlaceLookup.fromJson(_map(d)));

  /// "Use my location": the device's own fix plus the nearest address or neighbourhood.
  Future<PlaceLookup> reverseGeocode(GeoPoint point) => _call(
      () => _dio.get('/v1/places/reverse', queryParameters: {'lat': point.lat, 'lng': point.lng}),
      (d) => PlaceLookup.fromJson(_map(d)));

  /// Road distance, arrival time and delivery fee from up to 10 kitchens to [to].
  Future<List<DeliveryEstimate>> deliveryEstimates(List<String> restaurantIds, GeoPoint to) => _call(
      () => _dio.get('/v1/delivery/estimates', queryParameters: {'restaurant_ids': restaurantIds.take(10).join(','), 'lat': to.lat, 'lng': to.lng}),
      (d) => _list(_map(d)['estimates']).map(DeliveryEstimate.fromJson).toList());

  /// Restaurants or shops around [near], closest first, with their public pins (for the nearby map).
  Future<List<MapPlace>> nearbyOnMap({required GeoPoint near, String vertical = 'food', bool openNow = false, int limit = 30}) => _call(
      () => _dio.get('/v1/restaurants', queryParameters: {
            'lat': near.lat,
            'lng': near.lng,
            'vertical': vertical,
            if (openNow) 'open_now': true,
            'sort': 'distance',
            'limit': limit,
          }),
      (d) => [for (final card in _list(d)) ?MapPlace.fromCard(card)]);

  /// Live delivery map data (rider position and route only while a rider is on this delivery).
  Future<LiveTracking> liveTracking(String orderId) =>
      _call(() => _dio.get('/v1/orders/$orderId/tracking'), (d) => LiveTracking.fromJson(_map(d)));

  /// How the fees work, with the rates the settings charge now. Null when the server does not say.
  Future<String?> feesText() => _call(() => _dio.get('/v1/config/public'), (d) {
        final text = _map(d)['fees_text'];
        return text is String && text.isNotEmpty ? text : null;
      });

  /// Orders below this amount pay the small order fee. Null when the server does not say.
  Future<int?> smallOrderBelowKobo() => _call(() => _dio.get('/v1/config/public'), (d) {
        final kobo = _map(d)['small_order_threshold_kobo'];
        return kobo is int && kobo > 0 ? kobo : null;
      });

  /// Whether customers can order from pharmacies: closed until Yummy Chops has its licence (Command Centre → Config).
  /// Open when the server does not say.
  Future<bool> pharmaciesOpen() => _call(() => _dio.get('/v1/config/public'), (d) {
        final features = _map(d)['features'];
        return !(features is Map && features['pharmacies'] == false);
      });

  Future<SupportContacts> supportContacts() =>
      _call(() => _dio.get('/v1/config/public'), (d) => SupportContacts.fromJson(Map<String, dynamic>.from(_map(d)['support'] as Map)));

  Future<RestaurantDetail> restaurant(String id, {GeoPoint? near}) => _call(
      () => _dio.get('/v1/restaurants/$id', queryParameters: {if (near != null) 'lat': near.lat, if (near != null) 'lng': near.lng}),
      (d) => RestaurantDetail.fromJson(_map(d)));

  // ------------------------------------------------------------------- ordering
  /// [scheduledFor]: a later delivery or pickup time (30 minutes to 7 days ahead); null = as soon as possible.
  Future<Quote> quote({
    required String restaurantId,
    required List<CartLine> lines,
    required String fulfillment,
    DeliveryAddress? address,
    String? voucher,
    DateTime? scheduledFor,
    /// One of [ifUnavailableChoices]; null: what they chose the last time (`Quote.ifUnavailable` says which one counts).
    String? ifUnavailable,
  }) =>
      _call(
          () => _dio.post('/v1/quotes', data: {
                'if_unavailable': ?ifUnavailable,
                'restaurant_id': restaurantId,
                'lines': lines.map((l) => l.toJson()).toList(),
                'fulfillment': fulfillment,
                if (address != null) 'delivery_address': address.toJson(),
                if (voucher != null && voucher.isNotEmpty) 'voucher_code': voucher,
                if (scheduledFor != null) 'scheduled_for': scheduledFor.toUtc().toIso8601String(),
              }),
          (d) => Quote.fromJson(_map(d)));

  Future<Order> createOrder(String quoteId, String idempotencyKey, {String? contactPhone}) => _call(
      () => _dio.post('/v1/orders',
          data: {'quote_id': quoteId, 'channel': 'app', 'contact_phone': ?contactPhone},
          options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => Order.fromJson(_map(d)));

  /// The order that was made for this price, for when the answer to [createOrder] never arrived. Null: there is none.
  Future<String?> orderOfQuote(String quoteId) =>
      _call(() => _dio.get('/v1/quotes/$quoteId'), (d) => _map(d)['order_id'] as String?);

  /// Starts the payment of an order. The customer pays by card, bank transfer or USSD on the page the answer gives
  /// (the server picks the gateway, with failover).
  Future<CheckoutResult> checkout(String orderId, String idempotencyKey) => _call(
      () => _dio.post('/v1/orders/$orderId/checkout',
          data: const <String, dynamic>{}, options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => CheckoutResult.fromJson(_map(d)));

  /// One payment for several orders (a mixed cart: one order per shop).
  Future<MultiCheckoutResult> checkoutMany(List<String> orderIds, String idempotencyKey) => _call(
      () => _dio.post('/v1/checkouts',
          data: {'order_ids': orderIds}, options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => MultiCheckoutResult.fromJson(_map(d)));

  Future<String> verifyPayment(String reference) =>
      _call(() => _dio.post('/v1/payments/verify', data: {'reference': reference}), (d) => '${_map(d)['status']}');

  // ------------------------------------------------------------------- package delivery
  Future<ParcelQuote> parcelQuote({
    required ParcelStop pickup,
    required ParcelStop dropoff,
    required String size,
    required String category,
    String description = '',
    DateTime? scheduledFor,
  }) =>
      _call(
          () => _dio.post('/v1/parcels/quotes', data: {
                'pickup': pickup.toJson(),
                'dropoff': dropoff.toJson(),
                'size': size,
                'category': category,
                'description': description,
                if (scheduledFor != null) 'scheduled_for': scheduledFor.toUtc().toIso8601String(),
              }),
          (d) => ParcelQuote.fromJson(_map(d)));

  Future<Order> createParcel(String quoteId, String idempotencyKey) => _call(
      () => _dio.post('/v1/parcels', data: {'quote_id': quoteId, 'channel': 'app'}, options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => Order.fromJson(_map(d)));

  Future<OrderSummary> orderSummary() => _call(() => _dio.get('/v1/me/order-summary'), (d) => OrderSummary.fromJson(_map(d)));

  // ------------------------------------------------------------------- requests to our team (ADR-0042)
  /// [category]: one of `ticketCategories`. [lines]: which things of the order, as place in `Order.lines` → how many.
  /// [role]: 'rider' in the rider app. Sent twice within ten minutes it is the same request.
  Future<MyTicket> openSupportTicket({
    required String category,
    required String description,
    String? orderId,
    Map<int, int> lines = const {},
    String? paymentReference,
    String? role,
  }) =>
      _call(
          () => _dio.post('/v1/support/tickets', data: {
                'category': category,
                'description': description,
                'order_id': ?orderId,
                if (lines.isNotEmpty) 'lines': [for (final e in lines.entries) {'line': e.key, 'quantity': e.value}],
                'payment_reference': ?paymentReference,
                'role': ?role,
                'channel': 'app',
              }),
          (d) => MyTicket.fromJson(_map(d)));

  Future<MyTicket> ticket(String id) => _call(() => _dio.get('/v1/support/tickets/$id'), (d) => MyTicket.fromJson(_map(d)));
  Future<MyTicket> replyToTicket(String id, String text) =>
      _call(() => _dio.post('/v1/support/tickets/$id/reply', data: {'text': text}), (d) => MyTicket.fromJson(_map(d)));

  /// JPEG, PNG or WebP, at most 5 MB: make a photo smaller first.
  Future<MyTicket> addTicketPhoto(String id, Uint8List photo) => _call(
      () => _dio.post('/v1/support/tickets/$id/photos', data: {'data': base64Encode(photo)}, options: _photo),
      (d) => MyTicket.fromJson(_map(d)));

  /// [number] counts from 0.
  Future<Uint8List> ticketPhoto(String id, int number) => _file('/v1/support/tickets/$id/photos/$number');
  Future<MyTicket> escalateTicket(String id, String reason) =>
      _call(() => _dio.post('/v1/support/tickets/$id/escalate', data: {'reason': reason}), (d) => MyTicket.fromJson(_map(d)));
  Future<MyTicket> reopenTicket(String id, String text) =>
      _call(() => _dio.post('/v1/support/tickets/$id/reopen', data: {'text': text}), (d) => MyTicket.fromJson(_map(d)));
  Future<MyTicket> rateTicket(String id, int stars, {String? comment}) => _call(
      () => _dio.post('/v1/support/tickets/$id/rating', data: {'stars': stars, 'comment': ?comment}),
      (d) => MyTicket.fromJson(_map(d)));

  /// Reports something Yummy, the AI assistant, wrote ('offensive', 'wrong' or 'other'): the team gets the answer with
  /// the question.
  Future<void> reportAnswer({required String reason, required String answer, String? question}) => _call(
      () => _dio.post('/v1/support/answer-reports',
          data: {'reason': reason, 'answer': answer, 'question': ?question, 'channel': 'app'}),
      (_) {});

  /// A person's own requests, newest first. Somebody can order and ride: [role] ('customer', 'rider') keeps it apart.
  Future<List<MyTicket>> myTickets({String? role}) => _call(
      () => _dio.get('/v1/support/tickets', queryParameters: {'role': ?role}), (d) => _list(d).map(MyTicket.fromJson).toList());

  /// Rates a finished order (once): the shop, and the rider when it was delivered.
  Future<void> reviewOrder(String id, {required int foodRating, int? deliveryRating, String? comment}) => _call(
      () => _dio.post('/v1/orders/$id/review',
          data: {'food_rating': foodRating, 'delivery_rating': ?deliveryRating, 'comment': ?comment}),
      (_) {});

  Future<List<Order>> myOrders() => _call(() => _dio.get('/v1/orders'), (d) => _list(d).map(Order.fromJson).toList());

  /// The last [count] orders, at most 100: further back than [myOrders], which has the last 20.
  Future<List<Order>> lastOrders(int count) =>
      _call(() => _dio.get('/v1/orders', queryParameters: {'limit': count}), (d) => _list(d).map(Order.fromJson).toList());
  Future<Order> order(String id) => _call(() => _dio.get('/v1/orders/$id'), (d) => Order.fromJson(_map(d)));

  /// What happened with an order, the oldest first.
  Future<List<OrderEvent>> orderEvents(String id) =>
      _call(() => _dio.get('/v1/orders/$id/events'), (d) => _list(d).map(OrderEvent.fromJson).toList());

  /// How the rider finds the customer, until the order is delivered; the rider who has it is told. What is left out
  /// stays as it is, an empty text clears the instructions.
  Future<Order> updateInstructions(String id,
          {String? instructions, String? contactPhone, String? estate, String? building, String? gate}) =>
      _call(
          () => _dio.patch('/v1/orders/$id/instructions', data: {
                'instructions': ?instructions,
                'contact_phone': ?contactPhone,
                'estate': ?estate,
                'building': ?building,
                'gate': ?gate,
              }),
          (d) => Order.fromJson(_map(d)));

  /// What comes back of an order, one row per refund (in a split bill only the reader's own). Empty when there is none.
  Future<List<CustomerRefund>> refunds(String orderId) =>
      _call(() => _dio.get('/v1/orders/$orderId/refunds'), (d) => _list(d).map(CustomerRefund.fromJson).toList());

  /// The banks an account can be at.
  Future<List<BankOption>> banks() => _call(() => _dio.get('/v1/banks'), (d) => _list(d).map(BankOption.fromJson).toList());

  /// Where a refund goes that the bank could not send by itself (`CustomerRefund.needsDetails`): first whose account it is,
  /// then with [confirm] it is sent.
  Future<RefundAccount> refundBankDetails(String orderId, String refundId,
          {required String bankCode, required String accountNumber, bool confirm = false}) =>
      _call(
          () => _dio.post('/v1/orders/$orderId/refunds/$refundId/bank-details',
              data: {'bank_code': bankCode, 'account_number': accountNumber, 'confirm': confirm}),
          (d) => RefundAccount.fromJson(_map(d)));

  /// What to do about something that is sold out: the `answer` of one of its choices. See [ApiException.isAlreadyDecided].
  Future<Order> answerChange(String orderId, String changeId, String answer) =>
      _call(() => _dio.post('/v1/orders/$orderId/changes/$changeId', data: {'answer': answer}), (d) => Order.fromJson(_map(d)));

  /// The rider's photo of what they handed over (`Order.photoAt`).
  Future<Uint8List> orderPhoto(String orderId) => _file('/v1/orders/$orderId/photo');

  /// "I did not receive this order".
  Future<Order> dispute(String id, {String? reason}) =>
      _call(() => _dio.post('/v1/orders/$id/dispute', data: {'reason': ?reason}), (d) => Order.fromJson(_map(d)));

  /// The same items again, at today's prices, to the same address unless [address] is given.
  Future<Quote> reorder(String id, {DeliveryAddress? address}) => _call(
      () => _dio.post('/v1/orders/$id/reorder', data: {'delivery_address': ?address?.toJson()}), (d) => Quote.fromJson(_map(d)));

  /// The same items for the cart: nothing is quoted, so it also works while the shop is closed.
  Future<ReorderLines> reorderLines(String id) =>
      _call(() => _dio.post('/v1/orders/$id/reorder', data: {'cart_only': true}), (d) => ReorderLines.fromJson(_map(d)));

  /// The receipt of an order that has been paid for (ADR-0019); `order_not_paid` until then.
  Future<Receipt> receipt(String orderId) =>
      _call(() => _dio.get('/v1/orders/$orderId/receipt'), (d) => Receipt.fromJson(_map(d)));

  /// The customer pressed PRINT: keeps the receipt under "My receipts" and counts the print.
  Future<Receipt> printReceipt(String orderId) =>
      _call(() => _dio.post('/v1/orders/$orderId/receipt'), (d) => Receipt.fromJson(_map(d)));

  /// The receipts the customer has printed, newest first.
  Future<List<Receipt>> receipts() => _call(() => _dio.get('/v1/receipts'), (d) => _list(d).map(Receipt.fromJson).toList());

  Future<Tracking> tracking(String id) => _call(() => _dio.get('/v1/orders/$id/tracking'), (d) => Tracking.fromJson(_map(d)));
  Future<String?> deliveryCode(String id) => _call(() => _dio.get('/v1/orders/$id/codes'), (d) => _map(d)['delivery_code'] as String?);
  /// Collection code for hub pickups (and pickup orders).
  Future<String?> pickupCode(String id) => _call(() => _dio.get('/v1/orders/$id/codes'), (d) => _map(d)['pickup_code'] as String?);

  // ------------------------------------------------------------------- interstate waybill
  Future<List<WaybillOrigin>> waybillOrigins() =>
      _call(() => _dio.get('/v1/waybill/origins'), (d) => _list(d).map(WaybillOrigin.fromJson).toList());

  Future<WaybillDestinations> waybillDestinations(String origin) => _call(
      () => _dio.get('/v1/waybill/destinations', queryParameters: {'origin': origin}),
      (d) => WaybillDestinations.fromJson(_map(d)));

  /// Whether interstate waybills can be booked, as the server publishes it (`waybills.bookable`): false while every
  /// route still runs through sample hubs or carriers. Null when the server does not say (it could book every route).
  Future<bool?> waybillsBookable() => _call(() => _dio.get('/v1/config/public'), (d) {
        final waybills = _map(d)['waybills'];
        final open = waybills is Map ? waybills['bookable'] : null;
        return open is bool ? open : null;
      });

  Future<WaybillQuote> waybillQuote({
    required String originCity,
    required String destinationCity,
    required String firstMile,
    required String lastMile,
    String? originHubId,
    String? destinationHubId,
    required WaybillParty sender,
    required WaybillParty recipient,
    required String size,
    required double weightKg,
    required String category,
    String description = '',
  }) =>
      _call(
          () => _dio.post('/v1/waybills/quotes', data: {
                'origin_city': originCity,
                'destination_city': destinationCity,
                'first_mile': firstMile,
                'last_mile': lastMile,
                'origin_hub_id': ?originHubId,
                'destination_hub_id': ?destinationHubId,
                'sender': sender.toJson(),
                'recipient': recipient.toJson(),
                'size': size,
                'weight_kg': weightKg,
                'category': category,
                'description': description,
              }),
          (d) => WaybillQuote.fromJson(_map(d)));

  Future<Order> bookWaybill(String quoteId, String idempotencyKey) => _call(
      () => _dio.post('/v1/waybills', data: {'quote_id': quoteId, 'channel': 'app'}, options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => Order.fromJson(_map(d)));

  // ------------------------------------------------------------------- WhatsApp (Yummy)
  Future<WhatsAppStatus> whatsAppStatus() =>
      _call(() => _dio.get('/v1/me/whatsapp'), (d) => WhatsAppStatus.fromJson(_map(d)));
  Future<WhatsAppLinkCode> whatsAppLinkCode() =>
      _call(() => _dio.post('/v1/me/whatsapp/link-code'), (d) => WhatsAppLinkCode.fromJson(_map(d)));
  Future<WhatsAppStatus> disconnectWhatsApp() =>
      _call(() => _dio.delete('/v1/me/whatsapp'), (d) => WhatsAppStatus.fromJson(_map(d)));

  // ------------------------------------------------------------------- Yummy Chops Plus
  Future<PlusOverview> plus() => _call(() => _dio.get('/v1/plus'), (d) => PlusOverview.fromJson(_map(d)));

  /// Starts the payment for one period; the membership starts, or runs on, once that payment is confirmed.
  Future<({StartedPayment payment, PlusOverview plus})> subscribePlus(String idempotencyKey) => _call(
      () => _dio.post('/v1/plus/subscribe',
          data: const <String, dynamic>{}, options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => (payment: StartedPayment.fromJson(Map<String, dynamic>.from(_map(d)['payment'] as Map)), plus: PlusOverview.fromJson(_map(d))));

  // ------------------------------------------------------------------- rewards
  Future<RewardsOverview> rewards() => _call(() => _dio.get('/v1/rewards'), (d) => RewardsOverview.fromJson(_map(d)));
  Future<List<RewardVoucher>> myVouchers() =>
      _call(() => _dio.get('/v1/rewards/vouchers'), (d) => _list(d).map(RewardVoucher.fromJson).toList());
  Future<RewardVoucher?> applyReferral(String code) => _call(() => _dio.post('/v1/rewards/referral', data: {'code': code}), (d) {
        final v = _map(d)['voucher'];
        return v == null ? null : RewardVoucher.fromJson(Map<String, dynamic>.from(v as Map));
      });
  Future<RewardVoucher> redeemPoints(int points, String idempotencyKey) => _call(
      () => _dio.post('/v1/rewards/redeem', data: {'points': points}, options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => RewardVoucher.fromJson(Map<String, dynamic>.from(_map(d)['voucher'] as Map)));

  // ------------------------------------------------------------------- group orders
  Future<List<GroupOrder>> myGroups() => _call(() => _dio.get('/v1/group-orders'), (d) => _list(d).map(GroupOrder.fromJson).toList());
  Future<GroupOrder> group(String id) => _call(() => _dio.get('/v1/group-orders/$id'), (d) => GroupOrder.fromJson(_map(d)));

  /// [name], here and when joining: what the others call somebody whose account has no name.
  Future<GroupOrder> createGroup(
          {required String restaurantId, required String fulfillment, DeliveryAddress? address, String splitMode = 'each', String? name}) =>
      _call(
          () => _dio.post('/v1/group-orders', data: {
                'restaurant_id': restaurantId,
                'fulfillment': fulfillment,
                'delivery_address': ?address?.toJson(),
                'split_mode': splitMode,
                'name': ?name,
              }),
          (d) => GroupOrder.fromJson(_map(d)));
  Future<GroupOrder> joinGroup(String code, {String? name}) =>
      _call(() => _dio.post('/v1/group-orders/join', data: {'code': code, 'name': ?name}), (d) => GroupOrder.fromJson(_map(d)));
  Future<GroupOrder> setGroupLines(String id, List<CartLine> lines) => _call(
      () => _dio.put('/v1/group-orders/$id/lines', data: {'lines': [for (final l in lines) l.toJson()]}),
      (d) => GroupOrder.fromJson(_map(d)));
  Future<GroupOrder> setGroupReady(String id, bool ready) =>
      _call(() => _dio.put('/v1/group-orders/$id/ready', data: {'ready': ready}), (d) => GroupOrder.fromJson(_map(d)));
  Future<GroupOrder> setGroupSplitMode(String id, String mode) =>
      _call(() => _dio.put('/v1/group-orders/$id/settings', data: {'split_mode': mode}), (d) => GroupOrder.fromJson(_map(d)));
  Future<GroupOrder> lockGroup(String id, bool locked) =>
      _call(() => _dio.post('/v1/group-orders/$id/${locked ? 'lock' : 'unlock'}'), (d) => GroupOrder.fromJson(_map(d)));
  Future<void> leaveGroup(String id, String uid) => _call(() => _dio.delete('/v1/group-orders/$id/members/$uid'), (_) {});
  /// [contactPhone]: for a group that collects its order. A delivery has its number with the address.
  Future<GroupOrder> checkoutGroup(String id, String idempotencyKey, {String? voucher, String? ifUnavailable, String? contactPhone}) => _call(
      () => _dio.post('/v1/group-orders/$id/checkout',
          data: {'voucher_code': ?voucher, 'if_unavailable': ?ifUnavailable, 'contact_phone': ?contactPhone, 'channel': 'app'},
          options: Options(headers: {'Idempotency-Key': idempotencyKey})),
      (d) => GroupOrder.fromJson(_map(d)));
  Future<({StartedPayment payment, GroupOrder group})> payGroupShare(String id, String idempotencyKey, {bool coverRest = false}) =>
      _call(
          () => _dio.post('/v1/group-orders/$id/pay',
              data: {'cover_rest': coverRest}, options: Options(headers: {'Idempotency-Key': idempotencyKey})),
          (d) => (
                payment: StartedPayment.fromJson(Map<String, dynamic>.from(_map(d)['payment'] as Map)),
                group: GroupOrder.fromJson(Map<String, dynamic>.from(_map(d)['group'] as Map)),
              ));
  Future<GroupOrder> cancelGroup(String id) => _call(() => _dio.post('/v1/group-orders/$id/cancel'), (d) => GroupOrder.fromJson(_map(d)));

  Future<WaybillTracking> trackWaybill(String code) =>
      _call(() => _dio.get('/v1/track/${Uri.encodeComponent(code)}'), (d) => WaybillTracking.fromJson(_map(d)));
  /// [reason]: why, in the customer's words, when they said it (up to 300 letters are kept). Our team reads it.
  Future<Order> cancel(String id, {String? reason}) =>
      _call(() => _dio.post('/v1/orders/$id/cancel', data: {'reason': reason ?? 'Cancelled in app'}), (d) => Order.fromJson(_map(d)));

  /// Food preferences kept on the customer's profile: allergies, diet, and whether orders may shape
  /// recommendations.
  Future<FoodPreferences> foodPreferences() =>
      _call(() => _dio.get('/v1/me/profile'), (d) => FoodPreferences.fromJson(_map(d)));
  Future<FoodPreferences> saveFoodPreferences(FoodPreferences preferences) =>
      _call(() => _dio.patch('/v1/me/profile', data: preferences.toJson()), (d) => FoodPreferences.fromJson(_map(d)));

  /// Their favourite shops, what they want to hear and where, and what happens when something is sold out.
  Future<ProfileChoices> profileChoices() =>
      _call(() => _dio.get('/v1/me/profile'), (d) => ProfileChoices.fromJson(_map(d)));

  /// Only what is given changes. [notices]: 'rewards', 'email', 'sms' or 'whatsapp' → on or off. [name]: what our team
  /// finds them by; the one that others read belongs to the sign-in (see [AuthRepository.rename]).
  Future<ProfileChoices> saveProfileChoices({String? ifUnavailable, Map<String, bool>? notices, String? name}) => _call(
      () => _dio.patch('/v1/me/profile', data: {'if_unavailable': ?ifUnavailable, 'notices': ?notices, 'display_name': ?name}),
      (d) => ProfileChoices.fromJson(_map(d)));
  Future<ProfileChoices> setFavourite(String restaurantId, bool favourite) => _call(
      () => _dio.put('/v1/me/favourites/$restaurantId', data: {'favourite': favourite}), (d) => ProfileChoices.fromJson(_map(d)));

  /// Ways besides the app that notices can take on this server ('email', 'sms', 'whatsapp'); none when it does not say.
  Future<Set<String>> otherNoticeWays() => _call(() => _dio.get('/v1/config/public'), (d) {
        final ways = _map(d)['notices'];
        return {if (ways is Map) for (final e in ways.entries) if (e.value == true) '${e.key}'};
      });

  /// The newest 50 notices of one app ('customer' or 'rider'), and how many were not opened yet (up to 100).
  Future<List<PersonalNotice>> notices(String app) => _call(
      () => _dio.get('/v1/me/notifications', queryParameters: {'app': app}), (d) => _list(d).map(PersonalNotice.fromJson).toList());
  Future<int> unreadNotices(String app) => _call(
      () => _dio.get('/v1/me/notifications/unread', queryParameters: {'app': app}), (d) => (_map(d)['unread'] as num?)?.toInt() ?? 0);

  /// Without [ids]: all of them.
  Future<int> readNotices(String app, {List<String>? ids}) => _call(
      () => _dio.post('/v1/me/notifications/read', data: {'app': app, 'ids': ?ids}), (d) => (_map(d)['unread'] as num?)?.toInt() ?? 0);

  /// Everything Yummy Chops holds about the signed-in customer (their right under the NDPA).
  Future<Map<String, dynamic>> exportMyData() => _call(() => _dio.get('/v1/me/export'), (d) => _map(d));

  /// Completes when the account could be deleted now; throws the API's reason (409) when it cannot be yet. Asked
  /// before anything is erased.
  Future<void> checkAccountDeletion() => _call(() => _dio.get('/v1/me/deletion-check'), (_) {});

  /// Asks customer care to close an account that cannot be deleted from the app (a rider's, a shop's).
  Future<void> requestAccountClosure() => _call(() => _dio.post('/v1/me/closure-request'), (_) {});

  /// Deletes the signed-in customer's account (docs/adr/0035-account-deletion-and-privacy-policy.md). Refused with
  /// a 409 [ApiException] whose message says why in plain English (an unfinished order, an open group order...).
  Future<void> deleteAccount() => _call(() => _dio.delete('/v1/me'), (_) {});

  /// Applications to sell on Yummy Chops or to ride with it; the Yummy Chops team reviews them.
  Future<void> applyAsBusiness(Map<String, dynamic> application) =>
      _call(() => _dio.post('/v1/applications/restaurant', data: application), (_) {});
  Future<void> applyAsRider(Map<String, dynamic> application) =>
      _call(() => _dio.post('/v1/applications/rider', data: application), (_) {});

  Future<List<DeliveryAddress>> addresses() => _call(() => _dio.get('/v1/me/addresses'), (d) => _list(d).map(DeliveryAddress.fromJson).toList());

  /// Puts an address into the address book. The answer is the address as it is there, with its id.
  Future<DeliveryAddress> saveAddress(DeliveryAddress a) =>
      _call(() => _dio.post('/v1/me/addresses', data: a.toJson()), (d) => DeliveryAddress.fromJson(_map(d)));

  /// Changes an address already in the address book (for example the phone number the rider calls).
  Future<void> updateAddress(String id, DeliveryAddress a) => _call(() => _dio.put('/v1/me/addresses/$id', data: a.toJson()), (_) {});
  Future<void> deleteAddress(String id) => _call(() => _dio.delete('/v1/me/addresses/$id'), (_) {});

  /// This phone may be sent the signed-in person's notices ([address]: see `NoticePhone.addresses`), and no longer.
  Future<void> registerPhone(String address, String app) => _call(
      () => _dio.post('/v1/me/devices', data: {'installation_id': address, 'app': app, 'platform': 'android'}), (_) {});
  Future<void> forgetPhone(String address) =>
      _call(() => _dio.post('/v1/me/devices/forget', data: {'installation_id': address}), (_) {});

  /// Why notices cannot reach this phone, for our log.
  Future<void> phoneProblem(String app, String reason) => _call(
      () => _dio.post('/v1/me/devices/problem',
          data: {'app': app, 'platform': 'android', 'reason': reason.length > 300 ? reason.substring(0, 300) : reason}),
      (_) {});

  // ------------------------------------------------------------------- rider
  Future<RiderProfile> riderProfile() => _call(() => _dio.get('/v1/rider/profile'), (d) => RiderProfile.fromJson(_map(d)));
  Future<RiderProfile> setOnline(bool online) =>
      _call(() => _dio.put('/v1/rider/availability', data: {'online': online}), (d) => RiderProfile.fromJson(_map(d)));
  Future<void> sendLocation(GeoPoint p, {double? accuracyM}) => _call(
      () => _dio.post('/v1/rider/location', data: {'lat': p.lat, 'lng': p.lng, 'accuracy_m': ?accuracyM}), (_) {});
  Future<List<DeliveryOffer>> offers() => _call(() => _dio.get('/v1/rider/offers'), (d) {
        final receivedAt = DateTime.now().toUtc();
        return _list(d).map((json) => offerFromJson(json, receivedAt)).toList();
      });
  Future<Order> acceptOffer(String id) => _call(() => _dio.post('/v1/rider/offers/$id/accept'), (d) => Order.fromJson(_map(d)));

  /// [code]: one of `declineReasons`; [reason]: what the rider writes next to it.
  Future<void> declineOffer(String id, String? reason, {String? code}) =>
      _call(() => _dio.post('/v1/rider/offers/$id/decline', data: {'reason_code': ?code, 'reason': ?reason}), (_) {});
  Future<List<Order>> activeDeliveries() => _call(() => _dio.get('/v1/rider/deliveries'), (d) => _list(d).map(Order.fromJson).toList());

  /// The rider's earlier jobs, the latest first: without the customer's number and address.
  Future<List<Order>> pastDeliveries() => _call(
      () => _dio.get('/v1/rider/deliveries', queryParameters: {'active': false}), (d) => _list(d).map(Order.fromJson).toList());

  /// The rider's planned trips (shops in the fastest order, then the customer); empty when nothing is active.
  Future<List<RiderTrip>> riderTrips() => _call(
      () => _dio.get('/v1/rider/trip'), (d) => _list(_map(d)['trips'] ?? const []).map(RiderTrip.fromJson).toList());

  /// Gives a job back that is not collected yet; another rider is looked for. [code]: one of `handBackReasons`;
  /// [reason]: what the rider writes next to it. In a trip this gives back every order that is not collected yet, but
  /// only this one for 'shop_closed' and without a code.
  Future<void> handBack(String orderId, {String? code, String? reason}) =>
      _call(() => _dio.post('/v1/rider/deliveries/$orderId/unassign', data: {'reason_code': ?code, 'reason': ?reason}), (_) {});

  /// The rider is at the shop or the sender's ([where] 'shop'), or outside the customer's door ('door'): they hear of it.
  Future<Order> arrived(String orderId, String where) =>
      _call(() => _dio.post('/v1/rider/deliveries/$orderId/arrived', data: {'where': where}), (d) => Order.fromJson(_map(d)));

  /// The rider has collected the order. [code]: what the shop reads to them, when `Order.pickupCodeRequired`. [at]:
  /// when they tapped, for a tap that could not be sent at once (the server uses the last 30 minutes).
  /// See [ApiException.isNotReady] and [ApiException.isWrongCode].
  Future<Order> pickup(String orderId, {String? code, DateTime? at}) => _call(
      () => _dio.post('/v1/rider/deliveries/$orderId/pickup', data: {'code': ?code, 'at': ?at?.toUtc().toIso8601String()}),
      (d) => Order.fromJson(_map(d)));
  Future<Order> inTransit(String orderId) => _call(() => _dio.post('/v1/rider/deliveries/$orderId/in-transit'), (d) => Order.fromJson(_map(d)));

  /// The customer has it: [code] is theirs, [at] as for [pickup].
  Future<Order> deliver(String orderId, String code, {DateTime? at}) => _call(
      () => _dio.post('/v1/rider/deliveries/$orderId/deliver', data: {'code': code, 'at': ?at?.toUtc().toIso8601String()}),
      (d) => Order.fromJson(_map(d)));

  /// Something is in the way ([kind]: one of `problemReports`): the team sees it at once. Returns what to do next.
  Future<String> reportProblem(String orderId, String kind, {String? note}) => _call(
      () => _dio.post('/v1/rider/deliveries/$orderId/report', data: {'kind': kind, 'note': ?note}), (d) => '${_map(d)['text'] ?? ''}');

  /// A photo of what was handed over (JPEG, PNG or WebP, at most 5 MB), also up to an hour after. A second one takes the
  /// place of the first. The customer's code is needed all the same.
  Future<void> addDeliveryPhoto(String orderId, Uint8List photo) =>
      _call(() => _dio.post('/v1/rider/deliveries/$orderId/photo', data: {'data': base64Encode(photo)}, options: _photo), (_) {});

  /// The rider's own figures over [days] (1 to 90).
  Future<RiderRecord> riderRecord({int days = 30}) =>
      _call(() => _dio.get('/v1/rider/record', queryParameters: {'days': days}), (d) => RiderRecord.fromJson(_map(d)));
  Future<Earnings> earnings() => _call(() => _dio.get('/v1/rider/earnings'), (d) => Earnings.fromJson(_map(d)));
  Future<List<BankOption>> riderBanks() => _call(() => _dio.get('/v1/rider/banks'), (d) => _list(d).map(BankOption.fromJson).toList());

  /// Sets where withdrawals are paid; the answer carries the name the bank has on the account.
  Future<RiderBank> saveRiderBank(String bankCode, String accountNumber) => _call(
      () => _dio.put('/v1/rider/bank', data: {'bank_code': bankCode, 'account_number': accountNumber}),
      (d) => RiderBank.fromJson(_map(d)));
  Future<void> requestPayout(int amountKobo, String key) => _call(
      () => _dio.post('/v1/rider/payouts', data: {'amount_kobo': amountKobo}, options: Options(headers: {'Idempotency-Key': key})), (_) {});
  // ------------------------------------------------------------------- rider KYC (docs/adr/0039-riders-one-id-card.md)
  /// The rider's KYC: status, the kinds of ID to choose from, the one chosen, whether its photo is there, what is still
  /// missing and the team's note. Every change answers with the same.
  Future<Map<String, dynamic>> riderKyc() => _call(() => _dio.get('/v1/rider/kyc'), (d) => _map(d));
  /// Saves which ID it is: the key of one of the `id_types`.
  Future<Map<String, dynamic>> updateRiderKyc(String idType) =>
      _call(() => _dio.put('/v1/rider/kyc', data: {'id_type': idType}), (d) => _map(d));
  /// The photo of the ID card, base64-encoded (at most 5 MB once decoded); the API checks what it really is.
  Future<Map<String, dynamic>> uploadIdCard(String base64Data) =>
      _call(() => _dio.post('/v1/rider/kyc/documents/id_card', data: {'data': base64Data}, options: _photo), (d) => _map(d));
  /// The photo of the ID card the rider sent.
  Future<Uint8List> idCardPhoto() => _call(
      () => _dio.get('/v1/rider/kyc/documents/id_card', options: Options(responseType: ResponseType.bytes)),
      (d) => d as Uint8List);
  Future<Map<String, dynamic>> submitRiderKyc() => _call(() => _dio.post('/v1/rider/kyc/submit'), (d) => _map(d));

  /// Alerts the team at once, with the position the phone has and how old it is; returns the alert's id.
  Future<String> emergency(String description, GeoPoint? at, {Duration? age}) => _call(
      () => _dio.post('/v1/rider/emergency', data: {
            'description': description,
            if (at != null) ...{'lat': at.lat, 'lng': at.lng, 'location_age_seconds': ?age?.inSeconds},
          }),
      (d) => '${_map(d)['id']}');

  /// Where the rider is now, sent after [emergency] once the phone has found itself.
  Future<void> emergencyLocation(String id, GeoPoint at) =>
      _call(() => _dio.put('/v1/rider/emergency/$id/location', data: {'lat': at.lat, 'lng': at.lng}), (_) {});
}

/// Client for gudmeal-agents (the LangGraph AI service).
class GudMealAgentsApi {
  GudMealAgentsApi({required String baseUrl, required TokenProvider token, TokenProvider? recheck, Dio? dio, AppCheck? appCheck})
      : _dio = dio ?? Dio(BaseOptions(baseUrl: baseUrl, connectTimeout: const Duration(seconds: 10), receiveTimeout: const Duration(seconds: 60))) {
    _signRequestsIn(_dio, token, recheck, appCheck);
  }

  final Dio _dio;

  Future<ChatResponse> chat(String message, {String? threadId, DeliveryAddress? address}) async {
    try {
      final res = await _dio.post('/v1/chat', data: {
        'message': message,
        'channel': 'app',
        'thread_id': ?threadId,
        'delivery_address': ?address?.toJson(),
      });
      return ChatResponse.fromJson(Map<String, dynamic>.from(res.data as Map));
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  /// Every conversation of the signed-in person with Yummy (used when they delete their account).
  Future<void> deleteAllThreads() async {
    try {
      await _dio.delete('/v1/threads');
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<ChatResponse> decide(String threadId, {required bool approved, required String toolCallId}) async {
    try {
      final res = await _dio.post('/v1/chat/$threadId/approval', data: {'approved': approved, 'tool_call_id': toolCallId});
      return ChatResponse.fromJson(Map<String, dynamic>.from(res.data as Map));
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
