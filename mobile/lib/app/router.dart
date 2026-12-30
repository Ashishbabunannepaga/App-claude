import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../core/locale.dart';
import '../core/widgets/async_states.dart';
import '../features/account/presentation/family_screen.dart';
import '../features/account/presentation/notifications_screen.dart';
import '../features/account/presentation/login_email_screen.dart';
import '../features/account/presentation/settings_screens.dart';
import '../features/assistant/ask_screen.dart';
import '../features/auth/data/auth_controller.dart';
import '../features/auth/presentation/login_screen.dart';
import '../features/auth/presentation/onboarding_screen.dart';
import '../features/auth/presentation/otp_screen.dart';
import '../features/auth/presentation/profile_setup_screen.dart';
import '../features/documents/saved_documents.dart';
import '../features/documents/saved_documents_screens.dart';
import '../features/coverage/coverage_report_screen.dart';
import '../features/emergency/emergency_screen.dart';
import '../features/explore/coming_soon_screen.dart';
import '../features/explore/explore_screen.dart';
import '../features/gmc/cover_analysis_screen.dart';
import '../features/gmc/ecards_screen.dart';
import '../features/gmc/fetch_cover_screen.dart';
import '../features/home/home_screen.dart';
import '../features/group/consolidated_screen.dart';
import '../features/insights/insights_screen.dart';
import '../features/policy/presentation/clauses_screen.dart';
import '../features/policy/presentation/nominees_screen.dart';
import '../features/portfolio/compare_screen.dart';
import '../features/policy/presentation/add_policy_screen.dart';
import '../features/policy/presentation/policy_detail_screen.dart';
import '../features/policy/presentation/policy_form_screen.dart';
import '../features/policy/presentation/policy_health_screen.dart';
import '../features/policy/presentation/processing_screen.dart';
import '../features/portfolio/portfolio_screen.dart';
import '../features/profile/profile_screen.dart';
import '../features/rewards/rewards_screen.dart';
import '../features/shell/app_shell.dart';

/// Every route gets an explicit [MaterialPage]. go_router 18 only recognises `package:material_ui`'s MaterialApp when
/// it picks a default page; with Flutter's own MaterialApp (used here) it falls back to a NoTransitionPage, which
/// means no page transition, no iOS edge swipe-back and no Android predictive-back animation. A MaterialPage takes
/// its transition from the theme (core/motion/page_transitions.dart).
Page<void> _page(GoRouterState s, Widget child) => MaterialPage<void>(
  key: s.pageKey,
  name: s.name ?? s.path,
  arguments: {...s.pathParameters, ...s.uri.queryParameters},
  restorationId: s.pageKey.value,
  child: child,
);

/// Shown while the saved session is opened, and offers a retry when the server can't be reached.
class SplashScreen extends ConsumerWidget {
  const SplashScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final auth = ref.watch(authControllerProvider);
    return Scaffold(
      body: auth.status == AuthStatus.unreachable
          ? Column(
              children: [
                Expanded(
                  child: ErrorView(
                    error: auth.error!,
                    onRetry: () => ref.read(authControllerProvider.notifier).retry(),
                  ),
                ),
                // Policy files already on this phone open without the server.
                if (ref.watch(savedDocumentsProvider).value?.isNotEmpty ?? false)
                  TextButton(onPressed: () => context.push('/saved'), child: Text(context.l10n.savedPolicies)),
                // The way out if the problem never clears.
                SafeArea(
                  child: TextButton(
                    onPressed: () => ref.read(authControllerProvider.notifier).logout(),
                    child: Text(context.l10n.logOut),
                  ),
                ),
              ],
            )
          : const LoadingView(),
    );
  }
}

final routerProvider = Provider<GoRouter>((ref) {
  final refresh = ValueNotifier(0);
  // Only a change that can move the user elsewhere. Refreshing on every profile edit made go_router restore the
  // screen that had just been closed, so Save and "add login email" never went back.
  ref.listen(authControllerProvider.select((a) => (a.status, a.needsProfile)), (_, _) => refresh.value++);
  ref.listen(onboardingDoneProvider, (_, _) => refresh.value++);
  ref.onDispose(refresh.dispose);

  return GoRouter(
    initialLocation: '/',
    refreshListenable: refresh,
    redirect: (context, state) {
      final auth = ref.read(authControllerProvider);
      final loc = state.matchedLocation;
      final onAuthPage = loc == '/login' || loc == '/otp' || loc == '/welcome';
      final onboarded = ref.read(onboardingDoneProvider);
      return switch (auth.status) {
        AuthStatus.unreachable when loc.startsWith('/saved') => null,
        AuthStatus.unknown || AuthStatus.unreachable => loc == '/splash' ? null : '/splash',
        AuthStatus.signedOut when !onboarded => loc == '/welcome' ? null : '/welcome',
        AuthStatus.signedOut => (onAuthPage && loc != '/welcome') ? null : '/login',
        AuthStatus.signedIn when auth.needsProfile => loc == '/profile-setup' ? null : '/profile-setup',
        AuthStatus.signedIn => (onAuthPage || loc == '/splash' || loc == '/profile-setup') ? '/' : null,
      };
    },
    routes: [
      GoRoute(path: '/splash', pageBuilder: (_, s) => _page(s, const SplashScreen())),
      GoRoute(path: '/welcome', pageBuilder: (_, s) => _page(s, const OnboardingScreen())),
      GoRoute(path: '/login', pageBuilder: (_, s) => _page(s, const LoginScreen())),
      GoRoute(
        path: '/otp',
        pageBuilder: (_, s) => _page(s, OtpScreen(args: s.extra! as OtpArgs)),
      ),
      GoRoute(path: '/profile-setup', pageBuilder: (_, s) => _page(s, const ProfileSetupScreen())),
      StatefulShellRoute.indexedStack(
        pageBuilder: (_, s, shell) => _page(s, AppShell(shell: shell)),
        branches: [
          StatefulShellBranch(
            routes: [GoRoute(path: '/', pageBuilder: (_, s) => _page(s, const HomeScreen()))],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/portfolio', pageBuilder: (_, s) => _page(s, const PortfolioScreen()))],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/explore', pageBuilder: (_, s) => _page(s, const ExploreScreen()))],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/profile', pageBuilder: (_, s) => _page(s, const ProfileScreen()))],
          ),
        ],
      ),
      GoRoute(
        path: '/saved',
        pageBuilder: (_, s) => _page(s, const SavedDocumentsScreen()),
        routes: [
          GoRoute(
            path: ':id',
            pageBuilder: (_, s) => _page(s, SavedDocumentScreen(documentId: s.pathParameters['id']!)),
          ),
        ],
      ),
      GoRoute(path: '/add', pageBuilder: (_, s) => _page(s, const AddPolicyScreen())),
      GoRoute(
        path: '/report/sample',
        pageBuilder: (_, s) => _page(s, CoverageReportScreen(initialType: s.uri.queryParameters['type'] ?? 'health')),
      ),
      GoRoute(path: '/rewards', pageBuilder: (_, s) => _page(s, const RewardsScreen())),
      GoRoute(path: '/emergency', pageBuilder: (_, s) => _page(s, const EmergencyScreen())),
      GoRoute(path: '/family', pageBuilder: (_, s) => _page(s, const FamilyScreen())),
      GoRoute(path: '/consolidated', pageBuilder: (_, s) => _page(s, const ConsolidatedScreen())),
      GoRoute(path: '/insights', pageBuilder: (_, s) => _page(s, const InsightsScreen())),
      GoRoute(path: '/gmc/fetch', pageBuilder: (_, s) => _page(s, const FetchCoverScreen())),
      GoRoute(path: '/gmc/ecards', pageBuilder: (_, s) => _page(s, const ECardsScreen())),
      GoRoute(
        path: '/gmc/cover/:id',
        pageBuilder: (_, s) => _page(s, CoverAnalysisScreen(policyId: s.pathParameters['id']!)),
      ),
      // Push notifications for a newly linked cover deep-link here.
      GoRoute(path: '/group/cover', redirect: (_, _) => '/gmc/ecards'),
      GoRoute(path: '/coming-soon', pageBuilder: (_, s) => _page(s, const ComingSoonScreen())),
      GoRoute(path: '/compare', pageBuilder: (_, s) => _page(s, const CompareSelectScreen())),
      GoRoute(
        path: '/compare/view',
        pageBuilder: (_, s) => _page(s, CompareScreen(ids: s.uri.queryParameters['ids'] ?? '')),
      ),
      GoRoute(path: '/notifications', pageBuilder: (_, s) => _page(s, const NotificationsScreen())),
      GoRoute(path: '/settings/notifications', pageBuilder: (_, s) => _page(s, const NotificationSettingsScreen())),
      GoRoute(path: '/settings/profile', pageBuilder: (_, s) => _page(s, const EditProfileScreen())),
      GoRoute(path: '/settings/email', pageBuilder: (_, s) => _page(s, const LoginEmailScreen())),
      GoRoute(path: '/support', pageBuilder: (_, s) => _page(s, const SupportScreen())),
      GoRoute(path: '/privacy', pageBuilder: (_, s) => _page(s, const PrivacyScreen())),
      GoRoute(
        path: '/add/manual',
        pageBuilder: (_, s) => _page(s, const PolicyFormScreen(mode: PolicyFormMode.manual)),
      ),
      GoRoute(
        path: '/add/processing/:documentId',
        pageBuilder: (_, s) => _page(s, ProcessingScreen(documentId: s.pathParameters['documentId']!)),
      ),
      GoRoute(
        path: '/policy/:id',
        pageBuilder: (_, s) => _page(s, PolicyDetailScreen(policyId: s.pathParameters['id']!)),
        routes: [
          GoRoute(
            path: 'verify',
            pageBuilder: (_, s) =>
                _page(s, PolicyFormScreen(mode: PolicyFormMode.verify, policyId: s.pathParameters['id'])),
          ),
          GoRoute(
            path: 'edit',
            pageBuilder: (_, s) =>
                _page(s, PolicyFormScreen(mode: PolicyFormMode.edit, policyId: s.pathParameters['id'])),
          ),
          GoRoute(
            path: 'ask',
            pageBuilder: (_, s) =>
                _page(s, AskScreen(policyId: s.pathParameters['id']!, initialQuestion: s.uri.queryParameters['q'])),
          ),
          GoRoute(
            path: 'health',
            pageBuilder: (_, s) => _page(s, PolicyHealthScreen(policyId: s.pathParameters['id']!)),
          ),
          GoRoute(
            path: 'report',
            pageBuilder: (_, s) => _page(s, CoverageReportScreen(policyId: s.pathParameters['id'])),
          ),
          GoRoute(
            path: 'nominees',
            pageBuilder: (_, s) => _page(s, NomineesScreen(policyId: s.pathParameters['id']!)),
          ),
          GoRoute(
            path: 'clauses',
            pageBuilder: (_, s) => _page(s, ClausesScreen(policyId: s.pathParameters['id']!)),
          ),
        ],
      ),
    ],
  );
});
