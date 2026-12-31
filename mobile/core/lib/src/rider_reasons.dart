// Why a rider says no to a job, gives one back or needs help with one: the code that is sent, and what the rider reads.
// The server has the same codes (services/api/src/gudmeal_api/domain/rider_reasons.py; a test compares them).

/// For `GudMealApi.declineOffer`.
const declineReasons = <String, String>{
  'too_far': 'Too far away',
  'busy': 'Busy with something else',
  'low_pay': 'The pay is too low',
  'bike_problem': 'A problem with the bike',
  'other': 'Something else',
};

/// For `GudMealApi.handBack`. The two about the shop don't fit a package.
const handBackReasons = <String, String>{
  'bike_problem': 'A problem with the bike',
  'accident': 'An accident',
  'too_far': 'Too far away',
  'shop_too_slow': 'The shop takes too long',
  'shop_closed': 'The shop is closed',
  'personal': 'A personal reason',
  'other': 'Something else',
};

/// For `GudMealApi.reportProblem`: the first two before the order is collected, the next three after.
const problemReports = <String, String>{
  'shop_not_ready': 'The order is not ready yet',
  'shop_closed': 'The shop is closed',
  'customer_unreachable': "I can't reach the customer",
  'wrong_address': "I can't find the address",
  'customer_refused': "The customer won't take it",
  'other': 'Something else',
};
