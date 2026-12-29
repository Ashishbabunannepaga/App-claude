import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/security/app_lock.dart';
import 'package:insureiq/features/account/data/account_repository.dart';
import 'package:insureiq/features/home/home_screen.dart';
import 'package:insureiq/features/policy/data/models.dart';
import 'package:insureiq/features/policy/data/policy_repository.dart';
import 'package:insureiq/features/shell/app_shell.dart';
import 'package:insureiq/l10n/app_localizations.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

Policy _policy(String id, String insurer) => Policy.fromJson({
  'id': id,
  'policy_type': 'health',
  'insurer': insurer,
  'verified': true,
  'source': 'upload',
  'status': 'active',
  'field_confidence': <String, dynamic>{},
  'details': <String, dynamic>{},
});

/// Home inside the real tab shell, so the floating nav bar is there.
Widget _app(SharedPreferences prefs, List<Policy> policies) {
  final router = GoRouter(
    routes: [
      StatefulShellRoute.indexedStack(
        builder: (_, _, shell) => AppShell(shell: shell),
        branches: [
          for (final path in ['/', '/portfolio', '/explore', '/profile'])
            StatefulShellBranch(
              routes: [GoRoute(path: path, builder: (_, _) => path == '/' ? const HomeScreen() : const Scaffold())],
            ),
        ],
      ),
      GoRoute(path: '/policy/:id/report', builder: (_, s) => Text('report ${s.pathParameters['id']}')),
    ],
  );
  return ProviderScope(
    overrides: [
      sharedPrefsProvider.overrideWithValue(prefs),
      policiesProvider.overrideWith((ref) async => policies),
      unreadCountProvider.overrideWith((ref) async => 3),
      portfolioProvider.overrideWith(
        (ref) async => PortfolioSummary.fromJson({
          'total_policies': 2,
          'active_policies': 2,
          'expiring_soon': 0,
          'pending_verification': 0,
          'total_annual_premium': 0.0,
          'health_cover': 1000000.0,
          'life_cover': 0.0,
          'by_type': {'health': 2},
          'upcoming_renewals': <Object>[],
        }),
      ),
      insightsProvider.overrideWith((ref) async => Insights.fromJson({'insights': <Object>[], 'disclaimer': ''})),
    ],
    child: MaterialApp.router(
      routerConfig: router,
      theme: AppTheme.light(),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      locale: const Locale('en'),
    ),
  );
}

/// Home has a looping animation, so pumpAndSettle would never return.
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _open(WidgetTester tester, {List<Policy>? policies}) async {
  tester.view.physicalSize = const Size(412, 915);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({});
  await tester.pumpWidget(
    _app(await SharedPreferences.getInstance(), policies ?? [_policy('1', 'Star Health'), _policy('2', 'Care Health')]),
  );
  await _settle(tester);
}

void main() {
  setUpAll(() => initializeDateFormatting('en_IN'));

  testWidgets('the bell stays centred in its circle when there are unread notifications', (tester) async {
    await _open(tester);
    final icon = find.byIcon(Icons.notifications_none_rounded);
    final circle = find.ancestor(
      of: icon,
      matching: find.byWidgetPredicate(
        (w) =>
            w is Container &&
            w.decoration is BoxDecoration &&
            (w.decoration! as BoxDecoration).shape == BoxShape.circle,
      ),
    );
    expect(find.text('3'), findsOneWidget);
    expect(tester.getCenter(icon), tester.getCenter(circle.first));
  });

  testWidgets('the policy picker covers the nav bar and opens the chosen policy', (tester) async {
    await _open(tester);
    await tester.tap(find.text('Coverage report'));
    await _settle(tester);
    expect(find.text('Explore').hitTestable(), findsNothing);

    await tester.tap(find.text('Care Health').last);
    await _settle(tester);
    expect(find.text('report 2'), findsOneWidget);
  });

  testWidgets('closing the policy picker without a choice does nothing', (tester) async {
    await _open(tester);
    for (final tile in ['Coverage report', 'Ask AI']) {
      await tester.tap(find.text(tile));
      await _settle(tester);
      await tester.tapAt(const Offset(10, 10));
      await _settle(tester);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing);
      expect(find.textContaining('report '), findsNothing);
    }
  });

  testWidgets('with no policies, Ask AI still says to add one', (tester) async {
    await _open(tester, policies: []);
    await tester.tap(find.text('Ask AI'));
    await _settle(tester);
    expect(find.text('Add a policy first, then you can ask questions about it.'), findsOneWidget);
  });
}
