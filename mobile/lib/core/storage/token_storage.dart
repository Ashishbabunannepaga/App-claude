import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Tokens live only in the platform keystore (iOS Keychain / Android Keystore).
class TokenStorage {
  TokenStorage([FlutterSecureStorage? storage]) : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;
  static const _access = 'access_token';
  static const _refresh = 'refresh_token';
  @visibleForTesting
  static const installMarker = 'installed_v1';

  Future<String?> get accessToken => _storage.read(key: _access);
  Future<String?> get refreshToken => _storage.read(key: _refresh);

  Future<void> save({required String access, required String refresh}) async {
    await _storage.write(key: _access, value: access);
    await _storage.write(key: _refresh, value: refresh);
  }

  Future<void> clear() async {
    await _storage.delete(key: _access);
    await _storage.delete(key: _refresh);
  }

  /// iOS keeps Keychain items after the app is deleted, so a reinstall (or a new owner of a second-hand phone
  /// restored from backup) would open signed in to the old account. Shared preferences are deleted with the app,
  /// so a missing marker means a fresh install: drop any tokens left behind, then set the marker. iOS only: on other
  /// platforms an existing install has no marker yet, and clearing would sign it out on update.
  Future<void> clearIfFreshInstall(SharedPreferences prefs) async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.iOS) return;
    if (prefs.getBool(installMarker) ?? false) return;
    try {
      await clear();
    } catch (e) {
      // The Keychain can be unavailable for a moment (e.g. before first unlock). Try again next launch.
      debugPrint('Could not clear old sign-in: $e');
      return;
    }
    await prefs.setBool(installMarker, true);
  }
}
