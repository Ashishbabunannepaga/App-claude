import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/router.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/security/app_lock.dart';
import 'package:insureiq/features/account/presentation/login_email_screen.dart';
import 'package:insureiq/features/account/presentation/settings_screens.dart';
import 'package:insureiq/features/auth/data/auth_controller.dart';
import 'package:insureiq/features/auth/data/auth_repository.dart';
import 'package:insureiq/features/profile/profile_screen.dart';
import 'package:insureiq/l10n/app_localizations.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Changes the signed-in user the way the real controller does after the server answers.
class _FakeAuth extends AuthController {
  @override
  AuthState build() => AuthState(AuthStatus.signedIn, AppUser(id: 'u1', fullName: 'Asha', phone: '+919000000001'));

  @override
  Future<void> updateProfile(Map<String, dynamic> changes) async {
    await Future<void>.delayed(const Duration(milliseconds: 50));
    state = AuthState(AuthStatus.signedIn, AppUser(id: 'u1', fullName: changes['full_name'] as String));
  }

  @override
  Future<OtpChallenge> requestEmailLink(String email) async => OtpChallenge(email, 30, OtpChannel.email);

  @override
  Future<void> verifyEmailLink(String email, String code) async {
    await Future<void>.delayed(const Duration(milliseconds: 50));
    state = AuthState(AuthStatus.signedIn, AppUser(id: 'u1', fullName: 'Asha', email: email));
  }
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 20; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _openEditProfile(WidgetTester tester) async {
  tester.view.physicalSize = const Size(412, 915);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({'onboarding_done': true});
  final container = ProviderContainer(
    overrides: [
      sharedPrefsProvider.overrideWithValue(await SharedPreferences.getInstance()),
      authControllerProvider.overrideWith(_FakeAuth.new),
    ],
  );
  addTearDown(container.dispose);
  final router = container.read(routerProvider);
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp.router(
        routerConfig: router,
        theme: AppTheme.light(),
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        locale: const Locale('en'),
      ),
    ),
  );
  router.go('/profile');
  await _settle(tester);
  router.push('/settings/profile');
  await _settle(tester);
  expect(find.byType(EditProfileScreen), findsOneWidget);
}

void main() {
  setUpAll(() => initializeDateFormatting('en_IN'));

  testWidgets('saving profile details goes back to the Profile tab', (tester) async {
    await _openEditProfile(tester);
    await tester.tap(find.widgetWithText(FilledButton, 'Save'));
    await _settle(tester);
    expect(find.byType(EditProfileScreen), findsNothing);
    expect(find.byType(ProfileScreen), findsOneWidget);
  });

  testWidgets('adding a login email goes back to Personal details', (tester) async {
    await _openEditProfile(tester);
    await tester.tap(find.byKey(const Key('login-email-edit')));
    await _settle(tester);
    await tester.enterText(find.byKey(const Key('link-email')), 'asha@example.com');
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Send code'));
    await _settle(tester);
    await tester.enterText(find.byKey(const Key('link-code')), '123456');
    await _settle(tester);
    expect(find.byType(LoginEmailScreen), findsNothing);
    expect(find.byType(EditProfileScreen), findsOneWidget);
    expect(find.text('asha@example.com'), findsOneWidget);
  });
}
