import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/security/app_lock.dart';
import 'package:insureiq/core/storage/token_storage.dart';
import 'package:insureiq/features/auth/data/auth_repository.dart';
import 'package:insureiq/features/auth/presentation/login_screen.dart';
import 'package:insureiq/features/auth/presentation/otp_screen.dart';
import 'package:insureiq/l10n/app_localizations.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Login codes go to WhatsApp for a mobile number, with email as the fallback. No SMS, no Firebase.
class _Tokens extends TokenStorage {
  String? access;
  @override
  Future<void> save({required String access, required String refresh}) async => this.access = access;
}

/// A Dio that records requests and answers like the backend.
(Dio, List<RequestOptions>) _backend() {
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'));
  final seen = <RequestOptions>[];
  dio.interceptors.add(
    InterceptorsWrapper(
      onRequest: (o, h) {
        seen.add(o);
        final body = o.data as Map<String, dynamic>;
        final data = switch (o.path) {
          '/auth/otp/request' => {
            'identifier': (body['identifier'] as String).contains('@') ? body['identifier'] : '+919876543210',
            'channel': (body['identifier'] as String).contains('@') ? 'email' : 'whatsapp',
            'expires_in': 300,
            'resend_after': 30,
          },
          '/me/email/request' => {'email': body['email'], 'expires_in': 300, 'resend_after': 30},
          '/me/email/verify' => {'id': 'u1', 'phone': '+919876543210', 'email': body['email']},
          _ => {
            'access_token': 'our-access',
            'refresh_token': 'our-refresh',
            'user': {'id': 'u1', 'phone': '+919876543210'},
          },
        };
        h.resolve(Response(requestOptions: o, statusCode: 200, data: data));
      },
    ),
  );
  return (dio, seen);
}

Future<void> _pump(WidgetTester tester, Widget screen) async {
  // A phone-sized screen (the default test surface is a short 800x600).
  tester.view.physicalSize = const Size(412, 915);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({});
  final prefs = await SharedPreferences.getInstance();
  await tester.pumpWidget(
    ProviderScope(
      overrides: [sharedPrefsProvider.overrideWithValue(prefs)],
      child: MaterialApp(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        locale: const Locale('en'),
        theme: AppTheme.light(),
        home: screen,
      ),
    ),
  );
  await tester.pumpAndSettle();
}

/// The switch link sits under the button, just below the fold: scroll to it as a user would.
Future<void> _tapSwitch(WidgetTester tester) async {
  final link = find.byKey(const Key('switch-channel'), skipOffstage: false);
  await tester.ensureVisible(link);
  await tester.pumpAndSettle();
  await tester.tap(link);
}

void main() {
  test('a mobile number gets its code on WhatsApp, through our backend', () async {
    final tokens = _Tokens();
    final (dio, seen) = _backend();
    final repo = AuthRepository(dio, tokens);

    final challenge = await repo.requestOtp('9876543210');
    expect(challenge.channel, OtpChannel.whatsapp);
    expect(challenge.identifier, '+919876543210');

    final user = await repo.verifyOtp(challenge.identifier, '123456', consent: true);
    expect(seen.map((o) => o.path), ['/auth/otp/request', '/auth/otp/verify']);
    expect(seen.last.data, {
      'identifier': '+919876543210',
      'code': '123456',
      'consent': true,
      'contact_consent': false,
    });
    expect(tokens.access, 'our-access');
    expect(user.phone, '+919876543210');
  });

  test('an email address gets its code by email', () async {
    final (dio, _) = _backend();
    final challenge = await AuthRepository(dio, _Tokens()).requestOtp('asha@example.com');
    expect(challenge.channel, OtpChannel.email);
    expect(challenge.identifier, 'asha@example.com');
  });

  test('an older backend without a channel is read as WhatsApp', () {
    expect(OtpChannel.parse(null), OtpChannel.whatsapp);
    expect(OtpChannel.parse('email'), OtpChannel.email);
  });

  test('adding a login email: request, then verify with the emailed code', () async {
    final (dio, seen) = _backend();
    final repo = AuthRepository(dio, _Tokens());
    final challenge = await repo.requestEmailLink('asha@example.com');
    expect(challenge.channel, OtpChannel.email);
    final user = await repo.verifyEmailLink(challenge.identifier, '654321');
    expect(seen.map((o) => o.path), ['/me/email/request', '/me/email/verify']);
    expect(seen.last.data, {'email': 'asha@example.com', 'code': '654321'});
    expect(user.email, 'asha@example.com');
  });

  testWidgets('login: WhatsApp by default, email one tap away', (tester) async {
    await _pump(tester, const LoginScreen());
    expect(find.byKey(const Key('login-phone')), findsOneWidget);
    expect(find.text('Get code on WhatsApp'), findsOneWidget);

    await _tapSwitch(tester);
    await tester.pump();
    expect(find.byKey(const Key('login-phone')), findsNothing);
    expect(find.byKey(const Key('login-email')), findsOneWidget);
    expect(find.text('Email me a code'), findsOneWidget);

    // The button waits for a valid address and the privacy/terms consent.
    await tester.enterText(find.byKey(const Key('login-email')), 'asha@example');
    await tester.tap(find.byType(Checkbox).first);
    await tester.pump();
    expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
    await tester.enterText(find.byKey(const Key('login-email')), 'asha@example.com');
    await tester.pump();
    expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNotNull);

    await _tapSwitch(tester);
    await tester.pump();
    expect(find.byKey(const Key('login-phone')), findsOneWidget);
  });

  testWidgets('login can open on the email fallback', (tester) async {
    await _pump(tester, const LoginScreen(useEmail: true));
    expect(find.byKey(const Key('login-email')), findsOneWidget);
  });

  testWidgets('code screen: WhatsApp code offers the email fallback', (tester) async {
    await _pump(tester, OtpScreen(args: OtpArgs('+919876543210', true, 30)));
    expect(find.textContaining('WhatsApp at +919876543210'), findsOneWidget);
    expect(find.byKey(const Key('use-email-instead')), findsOneWidget);
  });

  testWidgets('code screen: an emailed code has no WhatsApp text', (tester) async {
    await _pump(tester, OtpScreen(args: OtpArgs('asha@example.com', true, 30, channel: OtpChannel.email)));
    expect(find.textContaining('emailed a code to asha@example.com'), findsOneWidget);
    expect(find.byKey(const Key('use-email-instead')), findsNothing);
    expect(find.textContaining('WhatsApp'), findsNothing);
  });
}
