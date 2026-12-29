import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/security/app_lock.dart';
import 'package:insureiq/features/account/data/account_repository.dart';
import 'package:insureiq/features/policy/data/models.dart';
import 'package:insureiq/features/policy/data/policy_repository.dart';
import 'package:insureiq/features/policy/presentation/policy_detail_screen.dart';
import 'package:insureiq/features/policy/presentation/policy_form_screen.dart';
import 'package:insureiq/l10n/app_localizations.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

Policy _policy({required bool verified}) => Policy.fromJson({
  'id': 'p1',
  'policy_type': 'health',
  'insurer': 'Star Health',
  'plan_name': 'Family Health Optima',
  'policy_number': 'P/1',
  'verified': verified,
  'source': 'upload',
  'status': 'active',
  'field_confidence': <String, dynamic>{},
  'details': <String, dynamic>{},
  'sum_insured': 1000000,
  'premium': 24580,
  'start_date': '2026-10-01',
  'end_date': '2027-09-30',
  'days_to_expiry': 288,
});

Future<void> _pump(WidgetTester tester, Policy policy) async {
  SharedPreferences.setMockInitialValues({});
  final prefs = await SharedPreferences.getInstance();
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        sharedPrefsProvider.overrideWithValue(prefs),
        policyProvider.overrideWith((ref, id) async => policy),
        summaryProvider.overrideWith((ref, id) => Future<PolicySummary>.error(StateError('offline'))),
        healthProvider.overrideWith((ref, id) => Future<HealthCheck>.error(StateError('offline'))),
        familyProvider.overrideWith((ref) async => const <FamilyMember>[]),
      ],
      child: MaterialApp(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        theme: AppTheme.light(),
        home: const PolicyFormScreen(mode: PolicyFormMode.verify, policyId: 'p1'),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(() => initializeDateFormatting('en'));
  final verifyTitle = lookupAppLocalizations(const Locale('en')).checkPolicyDetails;

  testWidgets('a review link to a policy already confirmed opens the policy, not the review form', (tester) async {
    await _pump(tester, _policy(verified: true));
    expect(find.byType(PolicyDetailScreen), findsOneWidget);
    expect(find.text(verifyTitle), findsNothing);
  });

  testWidgets('a policy still to be reviewed shows the review form', (tester) async {
    await _pump(tester, _policy(verified: false));
    expect(find.byType(PolicyDetailScreen), findsNothing);
    expect(find.text(verifyTitle), findsOneWidget);
  });
}
