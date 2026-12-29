import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/core/push/push_service.dart';
import 'package:insureiq/core/storage/token_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('fresh install (iOS keeps Keychain items after the app is deleted)', () {
    setUp(() => debugDefaultTargetPlatformOverride = TargetPlatform.iOS);
    tearDown(() => debugDefaultTargetPlatformOverride = null);

    test('an Android update keeps the user signed in', () async {
      debugDefaultTargetPlatformOverride = TargetPlatform.android;
      FlutterSecureStorage.setMockInitialValues({'access_token': 'a', 'refresh_token': 'r'});
      SharedPreferences.setMockInitialValues({});
      final storage = TokenStorage();

      await storage.clearIfFreshInstall(await SharedPreferences.getInstance());

      expect(await storage.accessToken, 'a');
      expect(await storage.refreshToken, 'r');
    });

    test('tokens left behind by an earlier install are dropped', () async {
      FlutterSecureStorage.setMockInitialValues({'access_token': 'old-a', 'refresh_token': 'old-r'});
      SharedPreferences.setMockInitialValues({});
      final prefs = await SharedPreferences.getInstance();
      final storage = TokenStorage();

      await storage.clearIfFreshInstall(prefs);

      expect(await storage.accessToken, isNull);
      expect(await storage.refreshToken, isNull);
      expect(prefs.getBool(TokenStorage.installMarker), isTrue);
    });

    test('a normal launch keeps the user signed in', () async {
      FlutterSecureStorage.setMockInitialValues({'access_token': 'a', 'refresh_token': 'r'});
      SharedPreferences.setMockInitialValues({TokenStorage.installMarker: true});
      final prefs = await SharedPreferences.getInstance();
      final storage = TokenStorage();

      await storage.clearIfFreshInstall(prefs);

      expect(await storage.accessToken, 'a');
      expect(await storage.refreshToken, 'r');
    });
  });

  group('APNs token wait', () {
    test('returns as soon as the token arrives', () async {
      var calls = 0;
      final ok = await PushService.waitForApnsToken(() async => ++calls >= 3 ? 'apns' : null, interval: Duration.zero);
      expect(ok, isTrue);
      expect(calls, 3);
    });

    test('gives up after the attempts without throwing, even if the plugin throws', () async {
      var calls = 0;
      final ok = await PushService.waitForApnsToken(() async {
        calls++;
        throw Exception('apns-token-not-set');
      }, interval: Duration.zero);
      expect(ok, isFalse);
      expect(calls, 10);
    });
  });
}
