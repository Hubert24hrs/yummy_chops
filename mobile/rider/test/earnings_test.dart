import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gud_meal_core/gud_meal_core.dart';
import 'package:gud_meal_rider/job_widgets.dart' show ProblemNote;
import 'package:gud_meal_rider/providers.dart';
import 'package:gud_meal_rider/screens/earnings_screen.dart';

/// Being paid (audit of 24 December 2026): the app promised a bank transfer without ever asking for a bank account.
class _Api extends GudMealApi {
  _Api({this.bank, this.delivered = 640}) : super(baseUrl: 'http://fake', token: () async => 't');
  RiderBank? bank;
  final int delivered;
  Object? bankError;
  Object? payoutError;
  final saved = <(String, String)>[];
  final payouts = <(int, String)>[];

  @override
  Future<Earnings> earnings() async => Earnings(
        balanceKobo: 800000, pendingPayoutsKobo: 0, availableKobo: 800000, deliveriesCompleted: delivered, earnedLast7DaysKobo: 350000, bank: bank,
        payouts: [
          RiderPayout(id: 'p2', amountKobo: 200000, status: 'paid', requestedAt: DateTime.utc(2026, 12, 20, 9), bankName: 'Zenith Bank', accountLast4: '4321'),
          RiderPayout(id: 'p1', amountKobo: 150000, status: 'rejected', requestedAt: DateTime.utc(2026, 12, 18, 9)),
        ],
      );

  @override
  Future<List<BankOption>> riderBanks() async =>
      const [BankOption(code: '058', name: 'Guaranty Trust Bank', also: ['GTB', 'GTBank']), BankOption(code: '057', name: 'Zenith Bank')];

  @override
  Future<RiderBank> saveRiderBank(String bankCode, String accountNumber) async {
    if (bankError != null) throw bankError!;
    saved.add((bankCode, accountNumber));
    return bank = RiderBank(
        bankCode: bankCode, bankName: 'Guaranty Trust Bank', accountName: 'CHIDI OKAFOR', accountLast4: accountNumber.substring(6));
  }

  @override
  Future<void> requestPayout(int amountKobo, String key) async {
    payouts.add((amountKobo, key));
    if (payoutError != null) throw payoutError!;
  }
}

const _gtb = RiderBank(bankCode: '058', bankName: 'Guaranty Trust Bank', accountName: 'CHIDI OKAFOR', accountLast4: '6789');

Future<void> _open(WidgetTester tester, _Api api) async {
  tester.view.physicalSize = const Size(1080, 2800);
  tester.view.devicePixelRatio = 2.6;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(ProviderScope(
    overrides: [
      authRepositoryProvider.overrideWithValue(FakeAuthRepository(const GmUser(uid: 'r1'))),
      apiProvider.overrideWithValue(api),
    ],
    child: const MaterialApp(home: EarningsScreen()),
  ));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('says how many deliveries it was in all, also after the first one', (tester) async {
    for (final (delivered, words) in [(1, '1 delivery in all'), (640, '640 deliveries in all')]) {
      await _open(tester, _Api(delivered: delivered));
      expect(find.textContaining(' · $words'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('withdrawing without a bank account asks for one first, and shows whose account the bank says it is',
      (tester) async {
    final api = _Api();
    await _open(tester, api);
    await tester.tap(find.widgetWithText(FilledButton, 'Withdraw ₦8,000'));
    await tester.pumpAndSettle();
    expect(api.payouts, isEmpty);
    expect(find.text('Where should we pay you?'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('bank')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).first, 'guar'); // type to find it in a long list
    await tester.pumpAndSettle();
    expect(find.text('Zenith Bank'), findsNothing);
    await tester.enterText(find.byType(TextField).first, 'gtbank'); // or what people call it
    await tester.pumpAndSettle();
    expect(find.text('Zenith Bank'), findsNothing);
    await tester.tap(find.text('Guaranty Trust Bank').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('account-number')), '012345');
    await tester.tap(find.byKey(const ValueKey('save-bank')));
    await tester.pumpAndSettle();
    expect(find.text('The account number has 10 digits'), findsOneWidget);
    expect(api.saved, isEmpty);
    await tester.enterText(find.byKey(const ValueKey('account-number')), '0123456789');
    await tester.tap(find.byKey(const ValueKey('save-bank')));
    // Two quick presses save it once, and close only the sheet.
    await tester.tap(find.byKey(const ValueKey('save-bank')), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(api.saved.single, ('058', '0123456789'));
    expect(find.text('Where should we pay you?'), findsNothing);
    expect(find.text('CHIDI OKAFOR'), findsOneWidget); // to check that it is really theirs
    expect(find.textContaining('6789'), findsOneWidget);

    await tester.tap(find.widgetWithText(FilledButton, 'Withdraw ₦8,000'));
    await tester.tap(find.widgetWithText(FilledButton, 'Withdraw ₦8,000'));
    await tester.pumpAndSettle();
    expect(api.payouts.single.$1, 800000);
  });

  testWidgets('an account the bank does not know is not saved, and says so', (tester) async {
    final api = _Api()..bankError = ApiException(422, 'validation_failed', 'The bank did not recognise that account.');
    await _open(tester, api);
    await tester.tap(find.byKey(const ValueKey('change-bank')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('bank')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Zenith Bank').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('account-number')), '0123456789');
    await tester.tap(find.byKey(const ValueKey('save-bank')));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(ProblemNote, 'The bank did not recognise that account.'), findsOneWidget); // also said aloud
    expect(find.text('Where should we pay you?'), findsOneWidget); // still open, to correct it
  });

  testWidgets('trying again: the same withdrawal after no answer, a new one after a refusal', (tester) async {
    final api = _Api(bank: _gtb)..payoutError = ApiException(0, 'network_error', 'No connection');
    await _open(tester, api);
    final button = find.widgetWithText(FilledButton, 'Withdraw ₦8,000');
    await tester.tap(button);
    await tester.pumpAndSettle();
    api.payoutError = ApiException(422, 'validation_failed', 'Amount exceeds your available balance');
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(find.text('Amount exceeds your available balance'), findsOneWidget);
    api.payoutError = null;
    await tester.tap(button);
    await tester.pumpAndSettle();
    final keys = [for (final p in api.payouts) p.$2];
    expect(keys[1], keys[0]); // the first may have got through: it must not become two withdrawals
    expect(keys[2], isNot(keys[1])); // refused: the server would only repeat that refusal for the old key
  });

  testWidgets('shows what became of earlier withdrawals', (tester) async {
    await _open(tester, _Api(bank: _gtb));
    expect(find.text('₦2,000'), findsOneWidget);
    expect(find.textContaining('Paid'), findsWidgets);
    expect(find.textContaining('4321'), findsOneWidget);
    expect(find.text('₦1,500'), findsOneWidget);
    expect(find.textContaining('Not paid'), findsOneWidget);
  });
}
