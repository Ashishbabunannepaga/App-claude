import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/appearance.dart';
import '../core/brand.dart';
import '../core/locale.dart';
import '../core/push/push_service.dart';
import '../core/resume_refresh.dart';
import '../core/security/app_lock.dart';
import '../core/strings.dart';
import '../features/account/data/account_repository.dart';
import '../features/auth/data/auth_controller.dart';
import '../features/documents/saved_documents.dart';
import '../features/gmc/gmc_repository.dart';
import '../features/policy/data/policy_repository.dart';
import 'router.dart';
import 'theme/app_theme.dart';

class InsureApp extends ConsumerWidget {
  const InsureApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final router = ref.watch(routerProvider);
    ref.listen(authControllerProvider, (prev, next) {
      if (next.status == AuthStatus.signedIn && prev?.status != AuthStatus.signedIn) {
        PushService.onForegroundMessage = () {
          ref.invalidate(unreadCountProvider);
          ref.invalidate(notificationsProvider);
          ref.invalidate(coverStatusProvider); // e.g. "your company cover is here"
        };
        PushService.registerForUser(ref.read(accountRepositoryProvider), router);
      }
    });
    // Saved policy files belong to the signed-in account: kept up to date while it is, deleted when it signs out.
    ref.listen(authControllerProvider.select((a) => (a.status, a.user?.id)), (_, next) {
      final store = ref.read(savedDocumentStoreProvider);
      final (status, userId) = next;
      if (status == AuthStatus.signedOut) store.clear();
      if (status == AuthStatus.signedIn && userId != null) store.claim(userId);
    });
    if (ref.watch(sessionUserIdProvider) != null) {
      ref.listen(policiesProvider, (_, next) {
        final policies = next.value;
        if (policies != null) ref.read(documentKeeperProvider).sync(policies);
      });
    }
    return MaterialApp.router(
      title: Brand.name,
      debugShowCheckedModeBanner: false,
      scaffoldMessengerKey: PushService.messengerKey,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: ref.watch(themeModeProvider),
      locale: ref.watch(appLocaleProvider),
      supportedLocales: AppLocaleController.supported,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: router,
      builder: (context, child) => AppThemeScope(
        child: AppStringsScope(
          child: AppLockGate(child: ResumeRefresh(child: child ?? const SizedBox.shrink())),
        ),
      ),
    );
  }
}
