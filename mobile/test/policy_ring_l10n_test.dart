import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/widgets/policy_card.dart';
import 'package:insureiq/features/policy/data/models.dart';
import 'package:insureiq/l10n/app_localizations.dart';

Policy _policy() => Policy.fromJson({
  'id': 'p1',
  'policy_type': 'health',
  'insurer': 'Star Health',
  'plan_name': 'Family Health Optima',
  'verified': true,
  'source': 'upload',
  'status': 'active',
  'field_confidence': <String, dynamic>{},
  'details': <String, dynamic>{},
  'sum_insured': 1000000,
  'start_date': DateTime.now().subtract(const Duration(days: 200)).toIso8601String().substring(0, 10),
  'end_date': DateTime.now().add(const Duration(days: 30)).toIso8601String().substring(0, 10),
  'days_to_expiry': 30,
});

Future<void> _pump(WidgetTester tester, Locale locale) => tester.pumpWidget(
  MaterialApp(
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    locale: locale,
    theme: AppTheme.light(),
    home: Scaffold(body: PolicyCard(policy: _policy())),
  ),
);

void main() {
  testWidgets('the validity ring unit label follows the app language', (tester) async {
    tester.view.physicalSize = const Size(412, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await _pump(tester, const Locale('hi'));
    await tester.pump();
    expect(find.text(lookupAppLocalizations(const Locale('hi')).daysUnit), findsOneWidget);
    expect(find.text('days'), findsNothing);

    await _pump(tester, const Locale('en'));
    await tester.pump();
    expect(find.text('days'), findsOneWidget);
  });
}
