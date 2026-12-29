import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/network/api_exception.dart';
import 'package:insureiq/features/auth/data/auth_controller.dart';
import 'package:insureiq/features/auth/data/auth_repository.dart';
import 'package:insureiq/features/auth/presentation/login_screen.dart';
import 'package:insureiq/features/auth/presentation/otp_screen.dart';
import 'package:insureiq/features/explore/coming_soon_screen.dart';
import 'package:insureiq/features/gmc/cover_analysis_screen.dart';
import 'package:insureiq/features/gmc/ecards_screen.dart';
import 'package:insureiq/features/gmc/fetch_cover_card.dart';
import 'package:insureiq/features/gmc/fetch_cover_screen.dart';
import 'package:insureiq/features/gmc/gmc_repository.dart';
import 'package:insureiq/l10n/app_localizations.dart';

/// Synthetic data only: no real employee, company or policy appears in these tests.
class _FakeGmc extends GmcRepository {
  _FakeGmc({this.claimError, this.cover, this.cards = const []}) : super(Dio());
  final ApiException? claimError;
  final CoverStatus? cover;
  final List<ECard> cards;
  final claims = <Map<String, Object>>[];

  @override
  Future<List<Company>> companies(String query) async => [
    Company('org-1', 'Acme Test Industries'),
    Company('org-2', 'Acme Demo Labs'),
  ];

  @override
  Future<CoverStatus> status() async => cover ?? CoverStatus(linked: false);

  @override
  Future<ClaimResult> claim({
    required String organisationId,
    required String employeeId,
    required DateTime dateOfBirth,
  }) async {
    claims.add({'org': organisationId, 'emp': employeeId, 'dob': dateOfBirth});
    if (claimError != null) throw claimError!;
    return ClaimResult('Acme Test Industries', ['pol-1']);
  }

  @override
  Future<List<ECard>> ecards() async => cards;

  @override
  Future<CoverAnalysis> analysis(String policyId) async => CoverAnalysis.fromJson({
    'policy_id': policyId,
    'organisation_name': 'Acme Test Industries',
    'plan_name': 'Group Mediclaim',
    'policy_number': 'GMC/TEST/001',
    'valid_from': '2026-04-01',
    'valid_to': '2027-03-31',
    'status': 'active',
    'covered_members': [
      {'name': 'Test Employee', 'relation': 'self'},
    ],
    'facts': [
      {'label': 'Sum insured', 'value': '₹5,00,000'},
    ],
    'sub_limits': [
      {'label': 'Room rent', 'value': '1% of sum insured'},
    ],
    'health': {'available': false},
    'gaps': [],
    'notes': ['Maternity is covered after 9 months.'],
    'disclaimer': 'For information only.',
    'ai_available': false,
  });

  @override
  Future<FeatureFlags> features() async => const FeatureFlags();
}

class _Auth extends AuthController {
  _Auth({this.consent = false});
  final bool consent;

  @override
  AuthState build() => AuthState(
    AuthStatus.signedIn,
    AppUser(
      id: 'u1',
      fullName: 'Test Employee',
      phone: '+919000000001',
      dateOfBirth: DateTime(1994, 5, 17),
      aiConsent: consent,
    ),
  );

  @override
  Future<void> refreshUser() async {}

  @override
  Future<void> updateProfile(Map<String, dynamic> changes) async {
    final u = state.user!;
    state = AuthState(
      AuthStatus.signedIn,
      AppUser(
        id: u.id,
        fullName: u.fullName,
        phone: u.phone,
        dateOfBirth: u.dateOfBirth,
        aiConsent: changes['ai_consent'] as bool? ?? u.aiConsent,
      ),
    );
  }
}

ECard _card() => ECard.fromJson({
  'id': 'c1',
  'policy_id': 'pol-1',
  'member_name': 'Test Employee',
  'relation': 'self',
  'employee_id': 'EMP001',
  'uhid': 'UHID-TEST-42',
  'organisation_name': 'Acme Test Industries',
  'insurer': 'Test Insurance Co',
  'tpa_name': 'Test TPA',
  'policy_number': 'GMC/TEST/001',
  'valid_from': '2026-04-01',
  'valid_to': '2027-03-31',
  'sum_insured': '500000',
  'status': 'active',
});

Widget _app(Widget home, _FakeGmc repo, {bool consent = false, String initial = '/'}) {
  final router = GoRouter(
    initialLocation: initial,
    routes: [
      GoRoute(path: '/', builder: (_, _) => home),
      GoRoute(path: '/gmc/fetch', builder: (_, _) => const FetchCoverScreen()),
      GoRoute(path: '/gmc/ecards', builder: (_, _) => const ECardsScreen()),
      GoRoute(
        path: '/gmc/cover/:id',
        builder: (_, s) => CoverAnalysisScreen(policyId: s.pathParameters['id']!),
      ),
      GoRoute(
        path: '/policy/:id/ask',
        builder: (_, _) => const Scaffold(body: Text('ask-screen')),
      ),
    ],
  );
  return ProviderScope(
    overrides: [
      gmcRepositoryProvider.overrideWithValue(repo),
      authControllerProvider.overrideWith(() => _Auth(consent: consent)),
    ],
    child: MaterialApp.router(
      routerConfig: router,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      theme: AppTheme.light(),
    ),
  );
}

void main() {
  setUp(() {});

  group('fetch your company cover', () {
    Future<void> fill(WidgetTester tester) async {
      await tester.enterText(find.byKey(const Key('gmc-company')), 'acme');
      await tester.pump(const Duration(milliseconds: 350));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmc-company-org-1')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('gmc-employee-id')), ' emp001 ');
      await tester.pumpAndSettle();
    }

    testWidgets('matching details open the cover analysis', (tester) async {
      final repo = _FakeGmc();
      await tester.pumpWidget(_app(const FetchCoverScreen(), repo));
      await tester.pumpAndSettle();
      // Date of birth is prefilled from the profile, so three details are enough.
      await fill(tester);
      await tester.tap(find.byKey(const Key('gmc-submit')));
      await tester.pumpAndSettle();

      expect(repo.claims.single['org'], 'org-1');
      expect(repo.claims.single['dob'], DateTime(1994, 5, 17));
      expect(find.byType(CoverAnalysisScreen), findsOneWidget);
      expect(find.text('Room rent'), findsOneWidget);
    });

    testWidgets('submit stays disabled until a company is picked', (tester) async {
      await tester.pumpWidget(_app(const FetchCoverScreen(), _FakeGmc()));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('gmc-employee-id')), 'EMP001');
      await tester.pumpAndSettle();
      final button = tester.widget<FilledButton>(find.byKey(const Key('gmc-submit')));
      expect(button.onPressed, isNull);
    });

    testWidgets('a mismatch shows one generic error and stays on the form', (tester) async {
      final repo = _FakeGmc(
        claimError: ApiException('gmc_claim_no_match', "We couldn't match those details.", statusCode: 400),
      );
      await tester.pumpWidget(_app(const FetchCoverScreen(), repo));
      await tester.pumpAndSettle();
      await fill(tester);
      await tester.tap(find.byKey(const Key('gmc-submit')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmc-error')), findsOneWidget);
      expect(find.byType(CoverAnalysisScreen), findsNothing);
    });

    testWidgets('a locked account cannot try again', (tester) async {
      final repo = _FakeGmc(cover: CoverStatus(linked: false, attemptsLeft: 0, locked: true));
      await tester.pumpWidget(_app(const FetchCoverScreen(), repo));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmc-locked')), findsOneWidget);
      expect(tester.widget<TextField>(find.byKey(const Key('gmc-company'))).enabled, isFalse);
      final button = tester.widget<FilledButton>(find.byKey(const Key('gmc-submit')));
      expect(button.onPressed, isNull);
    });
  });

  group('home card', () {
    testWidgets('unlinked users see the fetch card', (tester) async {
      await tester.pumpWidget(_app(const Scaffold(body: FetchCoverCard()), _FakeGmc()));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmc-fetch-card')), findsOneWidget);
      expect(find.byKey(const Key('gmc-linked-card')), findsNothing);
    });

    testWidgets('linked users see e-card and analysis shortcuts', (tester) async {
      final repo = _FakeGmc(
        cover: CoverStatus(linked: true, organisationName: 'Acme Test Industries', policyIds: ['pol-1']),
      );
      await tester.pumpWidget(_app(const Scaffold(body: FetchCoverCard()), repo));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmc-linked-card')), findsOneWidget);
    });
  });

  group('e-cards', () {
    testWidgets('shows the member card with UHID and policy number', (tester) async {
      await tester.pumpWidget(_app(const ECardsScreen(), _FakeGmc(cards: [_card()])));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ecard-c1')), findsOneWidget);
      expect(find.text('UHID-TEST-42'), findsOneWidget);
      expect(find.text('GMC/TEST/001'), findsOneWidget);
    });

    testWidgets('shows the end date with its year and labels the copy buttons', (tester) async {
      await tester.pumpWidget(_app(const ECardsScreen(), _FakeGmc(cards: [_card()])));
      await tester.pumpAndSettle();
      expect(find.text('31 Mar 2027'), findsOneWidget);
      expect(find.byTooltip('Copy Member ID (UHID)'), findsOneWidget);
      expect(find.byTooltip('Copy Policy number'), findsOneWidget);
      await tester.tap(find.byTooltip('Copy Policy number'));
      await tester.pump();
      expect(find.text('Copied'), findsOneWidget);
    });

    testWidgets('empty state offers to fetch the cover', (tester) async {
      await tester.pumpWidget(_app(const ECardsScreen(), _FakeGmc()));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('No e-cards yet'), findsOneWidget);
    });
  });

  group('cover analysis and AI consent', () {
    testWidgets('AI off: analysis still shows, Ask AI is gated', (tester) async {
      await tester.pumpWidget(_app(const CoverAnalysisScreen(policyId: 'pol-1'), _FakeGmc()));
      await tester.pumpAndSettle();
      expect(find.text('Room rent'), findsOneWidget);
      await tester.scrollUntilVisible(find.byKey(const Key('ai-consent-gate')), 300);
      expect(find.byKey(const Key('ai-consent-gate')), findsOneWidget);
    });

    testWidgets('Ask AI asks for consent first, then opens the chat', (tester) async {
      await tester.pumpWidget(_app(const CoverAnalysisScreen(policyId: 'pol-1'), _FakeGmc()));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmc-ask-ai')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ai-consent-yes')), findsOneWidget);
      expect(find.text('ask-screen'), findsNothing);
      await tester.tap(find.byKey(const Key('ai-consent-yes')));
      await tester.pumpAndSettle();
      expect(find.text('ask-screen'), findsOneWidget);
    });

    testWidgets('declining consent keeps the user on the analysis', (tester) async {
      await tester.pumpWidget(_app(const CoverAnalysisScreen(policyId: 'pol-1'), _FakeGmc()));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmc-ask-ai')));
      await tester.pumpAndSettle();
      await tester.tapAt(const Offset(10, 10)); // dismiss the sheet
      await tester.pumpAndSettle();
      expect(find.text('ask-screen'), findsNothing);
      expect(find.byType(CoverAnalysisScreen), findsOneWidget);
    });

    testWidgets('AI on: no gate, Ask AI goes straight to the chat', (tester) async {
      await tester.pumpWidget(_app(const CoverAnalysisScreen(policyId: 'pol-1'), _FakeGmc(), consent: true));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ai-consent-gate')), findsNothing);
      await tester.tap(find.byKey(const Key('gmc-ask-ai')));
      await tester.pumpAndSettle();
      expect(find.text('ask-screen'), findsOneWidget);
    });
  });

  testWidgets('coming soon lists Gmail and DigiLocker as not live yet', (tester) async {
    await tester.pumpWidget(_app(const ComingSoonScreen(), _FakeGmc()));
    await tester.pumpAndSettle();
    expect(find.text('Gmail import'), findsWidgets);
    expect(find.text('DigiLocker'), findsWidgets);
    expect(find.text('Live'), findsNothing);
  });

  group('OTP channel', () {
    for (final (channel, expected) in const [(OtpChannel.whatsapp, 'WhatsApp'), (OtpChannel.email, 'emailed')]) {
      testWidgets('says where the code went: $channel', (tester) async {
        await tester.pumpWidget(
          _app(OtpScreen(args: OtpArgs('+919000000001', true, 30, channel: channel)), _FakeGmc()),
        );
        await tester.pump();
        final text = tester.widget<Text>(find.byKey(const Key('otp-sent-to'))).data!;
        expect(text, contains(expected));
        await tester.pumpWidget(const SizedBox()); // stop the resend countdown
      });
    }
  });
}
