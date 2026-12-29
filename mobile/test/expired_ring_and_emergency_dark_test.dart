import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/theme/app_colors.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/widgets/policy_card.dart';
import 'package:insureiq/features/emergency/emergency_screen.dart';
import 'package:insureiq/features/policy/data/models.dart';
import 'package:insureiq/features/policy/data/policy_repository.dart';
import 'package:insureiq/l10n/app_localizations.dart';

String _d(int days) => DateTime.now().add(Duration(days: days)).toIso8601String().substring(0, 10);

Policy _policy(int days) => Policy.fromJson({
  'id': 'p1',
  'policy_type': 'health',
  'insurer': 'Star Health',
  'plan_name': 'Family Health Optima',
  'verified': true,
  'source': 'upload',
  'status': days < 0 ? 'expired' : 'active',
  'field_confidence': <String, dynamic>{},
  'details': <String, dynamic>{},
  'sum_insured': 1000000,
  'start_date': _d(days - 365),
  'end_date': _d(days),
  'days_to_expiry': days,
});

Widget _app(Widget home, {bool dark = false, List overrides = const []}) => ProviderScope(
  overrides: [...overrides],
  child: MaterialApp(
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    locale: const Locale('en'),
    theme: dark ? AppTheme.dark() : AppTheme.light(),
    home: home,
  ),
);

void main() {
  setUp(() => AppColors.dark = false);
  tearDown(() => AppColors.dark = false);

  testWidgets('an expired policy ring never shows a negative day count', (tester) async {
    tester.view.physicalSize = const Size(412, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(_app(Scaffold(body: PolicyCard(policy: _policy(-12)))));
    await tester.pump();
    expect(find.text('-12'), findsNothing);
    expect(find.textContaining('-'), findsNothing);
    expect(find.byIcon(Icons.event_busy_rounded), findsOneWidget);
    expect(find.byWidgetPredicate((w) => w is Semantics && w.properties.label == 'Expired'), findsOneWidget);
  });

  testWidgets('a policy ending today still counts down, not expired', (tester) async {
    tester.view.physicalSize = const Size(412, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(_app(Scaffold(body: PolicyCard(policy: _policy(0)))));
    await tester.pump();
    expect(find.byIcon(Icons.event_busy_rounded), findsNothing);
    expect(find.text('0'), findsOneWidget);
  });

  testWidgets('emergency call buttons stay readable in dark mode', (tester) async {
    tester.view.physicalSize = const Size(412, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    AppColors.dark = true;
    await tester.pumpWidget(
      _app(const EmergencyScreen(), dark: true, overrides: [policiesProvider.overrideWith((ref) async => <Policy>[])]),
    );
    await tester.pumpAndSettle();

    Color colorOf(String text) => tester.widget<Text>(find.text(text)).style!.color!;
    double contrast(Color a, Color b) {
      final la = a.computeLuminance(), lb = b.computeLuminance();
      return (la > lb ? la + 0.05 : lb + 0.05) / (la > lb ? lb + 0.05 : la + 0.05);
    }

    // The buttons are white in both themes, so every label on them must meet WCAG AA (4.5:1) against white.
    for (final t in ['Emergency', 'Ambulance', '112', '108']) {
      expect(contrast(colorOf(t), Colors.white), greaterThanOrEqualTo(4.5), reason: t);
    }
  });
}
