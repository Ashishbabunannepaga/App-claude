import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/features/gmc/cover_analysis_screen.dart';
import 'package:insureiq/features/gmc/gmc_repository.dart';
import 'package:insureiq/l10n/app_localizations.dart';
import 'package:intl/date_symbol_data_local.dart';

void main() {
  setUpAll(() => initializeDateFormatting('en_IN'));

  testWidgets('company cover labels are in Hindi, and unknown ones are shown as sent', (tester) async {
    tester.view.physicalSize = const Size(412, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    const labels = [
      'Sum insured',
      'Insurer',
      'TPA (handles your claims)',
      'Room rent',
      'Co-payment',
      'First 30 days',
      'Pre-existing diseases',
      'Maternity waiting',
    ];
    final cover = CoverAnalysis.fromJson({
      'policy_id': 'd1',
      'facts': [
        for (final l in [...labels, 'Something new']) {'label': l, 'value': 'x'},
      ],
    });
    await tester.pumpWidget(
      ProviderScope(
        overrides: [coverAnalysisProvider.overrideWith((ref, id) async => cover)],
        child: const MaterialApp(
          locale: Locale('hi'),
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: CoverAnalysisScreen(policyId: 'd1'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    for (final l in labels) {
      expect(find.text(l), findsNothing, reason: l);
    }
    expect(find.text('कमरे का किराया'), findsOneWidget);
    expect(find.text('Something new'), findsOneWidget);
  });
}
