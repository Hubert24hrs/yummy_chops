import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:gud_meal_core/gud_meal_core.dart';

import 'notices.dart';
import 'providers.dart';
import 'saved_steps.dart';
import 'screens/earnings_screen.dart';
import 'screens/help_screen.dart';
import 'screens/home_screen.dart';
import 'screens/kyc_screen.dart';
import 'screens/new_request_screen.dart';
import 'screens/notices_screen.dart';
import 'screens/past_deliveries_screen.dart';
import 'screens/record_screen.dart';
import 'screens/request_screen.dart';
import 'screens/sign_in_screen.dart';
import 'screens/sign_up_screen.dart';
import 'screens/trip_screen.dart';

class _AuthListenable extends ChangeNotifier {
  _AuthListenable(Stream<GmUser?> stream) {
    _sub = stream.listen((_) => notifyListeners());
  }
  late final StreamSubscription<GmUser?> _sub;

  @override
  void dispose() {
    _sub.cancel();
    super.dispose();
  }
}

final routerProvider = Provider<GoRouter>((ref) {
  final auth = ref.watch(authRepositoryProvider);
  final listenable = _AuthListenable(auth.authStateChanges());
  ref.onDispose(listenable.dispose);
  return GoRouter(
    refreshListenable: listenable,
    redirect: (context, state) {
      final signedIn = auth.currentUser != null;
      // Signed out: sign in, or sign up as a new rider ("Become our rider").
      if (!signedIn && state.matchedLocation != '/sign-in' && state.matchedLocation != '/sign-up') return '/sign-in';
      if (signedIn && state.matchedLocation == '/sign-in') return '/';
      return null;
    },
    routes: [
      GoRoute(path: '/', builder: (_, _) => const RiderHomeScreen(), routes: [
        // Part of the dashboard: whoever arrives here (after signing up, from a notice) can go back to it.
        GoRoute(path: 'kyc', builder: (_, _) => const KycScreen()),
        GoRoute(path: 'notices', builder: (_, _) => const NoticesScreen()),
        GoRoute(path: 'record', builder: (_, _) => const RecordScreen()),
        GoRoute(path: 'past-deliveries', builder: (_, _) => const PastDeliveriesScreen()),
        GoRoute(path: 'ways-to-sign-in', builder: (_, _) => const WaysToSignInScreen()),
        GoRoute(path: 'help', builder: (_, _) => const HelpScreen(), routes: [
          GoRoute(path: 'new', builder: (_, s) => NewRequestScreen(jobId: s.uri.queryParameters['job'])),
          GoRoute(path: ':id', builder: (_, s) => RequestScreen(id: s.pathParameters['id']!)),
        ]),
      ]),
      GoRoute(path: '/sign-in', builder: (_, _) => const RiderSignInScreen()),
      GoRoute(path: '/sign-up', builder: (_, _) => const RiderSignUpScreen()),
      // An order opens the trip it belongs to (packages and interstate legs keep the delivery screen).
      GoRoute(path: '/deliveries/:id', builder: (_, s) => TripScreen(orderId: s.pathParameters['id']!)),
      GoRoute(path: '/trips/:id', builder: (_, s) => TripScreen(tripId: s.pathParameters['id']!)),
      GoRoute(path: '/earnings', builder: (_, _) => const EarningsScreen()),
    ],
  );
});

final noticeDeskProvider = Provider<NoticeDesk>((ref) {
  final desk = RiderNoticeDesk(ref, ref.watch(routerProvider));
  ref.onDispose(desk.dispose);
  return desk;
});

class RiderApp extends ConsumerWidget {
  const RiderApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(noticeDeskProvider);
    ref.watch(savedStepsProvider.notifier); // sends what was tapped without a connection, on whatever page the app opens
    return MaterialApp.router(
      title: 'Yummy Chops Rider',
      debugShowCheckedModeBanner: false,
      theme: buildGudMealTheme(Brightness.light),
      darkTheme: buildGudMealTheme(Brightness.dark),
      routerConfig: ref.watch(routerProvider),
      // Phone test builds only: says so when the test server stops answering, and finds it again.
      builder: (context, child) => TestServerWatch.wrap(ref.watch(configProvider), child),
    );
  }
}
