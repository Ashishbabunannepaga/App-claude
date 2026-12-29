import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/router.dart';
import 'package:insureiq/core/network/api_exception.dart';
import 'package:insureiq/core/security/app_lock.dart';
import 'package:insureiq/features/auth/data/auth_controller.dart';
import 'package:insureiq/features/auth/data/auth_repository.dart';
import 'package:insureiq/l10n/app_localizations.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A saved session whose server answers with [failure] until it is cleared.
class _Repo implements AuthRepository {
  ApiException? failure;
  int calls = 0;

  @override
  Future<AppUser?> currentUser() async {
    calls++;
    if (failure != null) throw failure!;
    return AppUser(id: 'u1', fullName: 'Asha', phone: '+919000000001');
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<ProviderContainer> _container(_Repo repo) async {
  SharedPreferences.setMockInitialValues({'onboarding_done': true});
  final container = ProviderContainer(
    overrides: [
      sharedPrefsProvider.overrideWithValue(await SharedPreferences.getInstance()),
      authRepositoryProvider.overrideWithValue(repo),
    ],
  );
  addTearDown(container.dispose);
  return container;
}

void main() {
  testWidgets('no connection at start-up offers a retry instead of the login screen', (tester) async {
    final repo = _Repo()..failure = ApiException('offline', "Can't reach the server");
    final container = await _container(repo);
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp.router(
          routerConfig: container.read(routerProvider),
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byType(SplashScreen), findsOneWidget);
    expect(find.text("Can't reach the server"), findsOneWidget);

    // Back online: the retry opens the session and lands on Home.
    repo.failure = null;
    await tester.tap(find.text('Try again'));
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(repo.calls, 2);
    expect(find.byType(SplashScreen), findsNothing);
    expect(container.read(routerProvider).routerDelegate.currentConfiguration.uri.path, '/');
    await tester.pumpWidget(const SizedBox());
  });

  for (final (name, error, status) in [
    ('a timeout', ApiException('timeout', 'slow'), AuthStatus.unreachable),
    ('a server fault', ApiException('error', 'oops', statusCode: 503), AuthStatus.unreachable),
    ('a rejected session', ApiException('unauthorized', 'no', statusCode: 401), AuthStatus.signedOut),
  ]) {
    test('$name at start-up leaves the user $status', () async {
      final container = await _container(_Repo()..failure = error);
      container.listen(authControllerProvider, (_, _) {});
      await Future<void>.delayed(Duration.zero);
      expect(container.read(authControllerProvider).status, status);
    });
  }
}
