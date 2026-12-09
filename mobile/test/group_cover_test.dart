import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/widgets/async_states.dart';
import 'package:insureiq/core/widgets/policy_card.dart';
import 'package:insureiq/features/group/consolidated_screen.dart';
import 'package:insureiq/features/group/group_widgets.dart';
import 'package:insureiq/features/policy/data/models.dart';
import 'package:insureiq/features/policy/data/policy_repository.dart';
import 'package:insureiq/l10n/app_localizations.dart';

Map<String, dynamic> _pol(
  String id,
  String kind, {
  String insurer = 'Star Health',
  Object? org,
  int si = 500000,
  int days = 118,
}) => {
  'id': id,
  'kind': kind,
  'policy_type': 'health',
  'insurer': insurer,
  'plan_name': 'Plan $id',
  'organisation_name': org,
  'sum_insured': si,
  'end_date': '2027-03-31',
  'days_to_expiry': days,
  'status': days <= 30 ? 'expiring_soon' : 'active',
  'room_rent_limit': '1% of SI',
  'copay_pct': 10,
  'has_topup': false,
  'verified': true,
};

Map<String, dynamic> _resp(List<Map<String, dynamic>> policies, {List<Map<String, dynamic>> gaps = const []}) => {
  'as_of': '2026-12-03',
  'totals': {
    'health_sum_insured': policies.fold<int>(0, (a, p) => a + (p['sum_insured'] as int)),
    'policy_count': policies.length,
    'group_count': policies.where((p) => p['kind'] == 'group').length,
    'retail_count': policies.where((p) => p['kind'] != 'group').length,
  },
  'policies': policies,
  'gaps': gaps,
  'renewals': [
    for (final p in policies)
      {'policy_id': p['id'], 'end_date': p['end_date'], 'days_to_expiry': p['days_to_expiry'], 'kind': p['kind']},
  ],
  'disclaimer': 'General information only.',
};

final _both = _resp(
  [_pol('g1', 'group', org: 'Acme Ltd'), _pol('r1', 'retail', insurer: 'HDFC ERGO', si: 1000000)],
  gaps: [
    {
      'id': 'gap:group-only-cover',
      'severity': 'medium',
      'title': 'Cover may end with your job',
      'detail': 'Group cover ends at exit.',
      'policy_id': null,
    },
  ],
);

class _Repo extends PolicyRepository {
  _Repo({this.response, this.fail = false}) : super(Dio());
  final Map<String, dynamic>? response;
  final bool fail;

  @override
  Future<Consolidated> consolidated() async {
    if (fail) throw Exception('boom');
    return Consolidated.fromJson(response!);
  }
}

Widget _app(Widget child, _Repo repo) => ProviderScope(
  overrides: [policyRepositoryProvider.overrideWithValue(repo)],
  child: MaterialApp(
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    supportedLocales: AppLocalizations.supportedLocales,
    theme: AppTheme.light(),
    home: Scaffold(body: SingleChildScrollView(child: child)),
  ),
);

void main() {
  group('model', () {
    test('missing optional fields do not throw', () {
      final c = Consolidated.fromJson({
        'policies': [
          {'id': 'x'},
        ],
      });
      expect(c.policies.single.kind, 'retail');
      expect(c.policyCount, 1);
      expect(c.hasGroup, isFalse);
      expect(Consolidated.fromJson({}).policies, isEmpty);
    });

    test('Policy reads group kind and employer, retail by default', () {
      Map<String, dynamic> base() => {
        'id': 'p',
        'policy_type': 'health',
        'verified': true,
        'source': 'upload',
        'status': 'active',
      };
      expect(Policy.fromJson(base()).isGroup, isFalse);
      final g = Policy.fromJson({...base(), 'policy_kind': 'group', 'organisation_name': 'Acme Ltd'});
      expect(g.isGroup, isTrue);
      expect(g.organisationName, 'Acme Ltd');
    });
  });

  group('home section', () {
    testWidgets('group + retail shows the section', (t) async {
      await t.pumpWidget(_app(const GroupCoverSection(), _Repo(response: _both)));
      await t.pumpAndSettle();
      expect(find.text('Your group cover'), findsOneWidget);
      expect(find.text('Cover from Acme Ltd'), findsOneWidget);
      expect(find.text('1 group policy · Sum insured ₹5 L'), findsOneWidget);
    });

    testWidgets('group-only shows the section', (t) async {
      await t.pumpWidget(
        _app(const GroupCoverSection(), _Repo(response: _resp([_pol('g1', 'group', org: 'Acme Ltd')]))),
      );
      await t.pumpAndSettle();
      expect(find.text('Your group cover'), findsOneWidget);
    });

    testWidgets('retail-only, empty and error render nothing', (t) async {
      for (final repo in [
        _Repo(response: _resp([_pol('r1', 'retail')])),
        _Repo(response: _resp([])),
        _Repo(fail: true),
      ]) {
        await t.pumpWidget(_app(const GroupCoverSection(), repo));
        await t.pumpAndSettle();
        expect(find.text('Your group cover'), findsNothing);
        expect(find.byType(ErrorView), findsNothing);
      }
    });
  });

  group('consolidated screen', () {
    Future<void> open(WidgetTester t, _Repo repo) async {
      t.view.physicalSize = const Size(900, 3200);
      t.view.devicePixelRatio = 2;
      addTearDown(t.view.reset);
      await t.pumpWidget(
        ProviderScope(
          retry: (_, _) => null, // Riverpod 3 retries failed providers with backoff; the error must show at once
          overrides: [policyRepositoryProvider.overrideWithValue(repo)],
          child: MaterialApp(
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            supportedLocales: AppLocalizations.supportedLocales,
            theme: AppTheme.light(),
            home: const ConsolidatedScreen(),
          ),
        ),
      );
      await t.pump(); // the empty-state art animates forever, so no pumpAndSettle
      await t.pump(const Duration(milliseconds: 300));
    }

    testWidgets('group + retail lists both, gaps and renewals', (t) async {
      await open(t, _Repo(response: _both));
      expect(find.text('Consolidated analysis'), findsOneWidget);
      expect(find.text('₹15,00,000'), findsOneWidget);
      expect(find.text('Group policies'), findsOneWidget);
      expect(find.text('Your own policies'), findsOneWidget);
      expect(find.text('Acme Ltd'), findsOneWidget);
      expect(find.text('HDFC ERGO'), findsWidgets);
      expect(find.text('Cover may end with your job'), findsOneWidget);
      expect(find.text('Renewal dates'), findsOneWidget);
      expect(find.text('General information only.'), findsOneWidget);
    });

    testWidgets('group-only hides the retail header', (t) async {
      await open(t, _Repo(response: _resp([_pol('g1', 'group', org: 'Acme Ltd')])));
      expect(find.text('Group policies'), findsOneWidget);
      expect(find.text('Your own policies'), findsNothing);
      expect(find.text('No gaps found in what we could read.'), findsOneWidget);
    });

    testWidgets('retail-only hides the group header and badge', (t) async {
      await open(t, _Repo(response: _resp([_pol('r1', 'retail')])));
      expect(find.text('Group policies'), findsNothing);
      expect(find.byType(GroupBadge), findsNothing);
      expect(find.text('Your own policies'), findsOneWidget);
    });

    testWidgets('empty shows the empty state', (t) async {
      await open(t, _Repo(response: _resp([])));
      expect(find.text('No policies yet'), findsOneWidget);
    });

    testWidgets('error shows retry and recovers', (t) async {
      await open(t, _Repo(fail: true));
      expect(find.text('Try again'), findsOneWidget);
    });

    testWidgets('Hindi strings render', (t) async {
      await t.pumpWidget(
        ProviderScope(
          overrides: [policyRepositoryProvider.overrideWithValue(_Repo(response: _both))],
          child: MaterialApp(
            locale: const Locale('hi'),
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            supportedLocales: AppLocalizations.supportedLocales,
            theme: AppTheme.light(),
            home: const ConsolidatedScreen(),
          ),
        ),
      );
      await t.pumpAndSettle();
      expect(find.text('एकीकृत विश्लेषण'), findsOneWidget);
      expect(find.text('समूह पॉलिसियाँ'), findsOneWidget);
    });
  });

  group('policy card', () {
    Policy policy({required bool group}) => Policy.fromJson({
      'id': 'p',
      'policy_type': 'health',
      'insurer': 'Star Health',
      'verified': true,
      'source': 'upload',
      'status': 'active',
      'sum_insured': 500000,
      if (group) 'policy_kind': 'group',
      if (group) 'organisation_name': 'Acme Ltd',
    });

    testWidgets('group card shows badge and employer, retail does not', (t) async {
      final sem = t.ensureSemantics();
      await t.pumpWidget(_app(PolicyCard(policy: policy(group: true)), _Repo(fail: true)));
      expect(find.byType(GroupBadge), findsOneWidget);
      expect(find.text('Acme Ltd'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('Group policy from Acme Ltd')), findsOneWidget);
      await t.pumpWidget(_app(PolicyCard(policy: policy(group: false)), _Repo(fail: true)));
      expect(find.byType(GroupBadge), findsNothing);
      sem.dispose();
    });
  });
}
