import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/api_client.dart';
import '../../../core/network/api_exception.dart';
import 'auth_repository.dart';

enum AuthStatus { unknown, signedOut, signedIn }

class AuthState {
  const AuthState(this.status, [this.user]);
  final AuthStatus status;
  final AppUser? user;

  bool get needsProfile => status == AuthStatus.signedIn && (user?.fullName ?? '').trim().isEmpty;
}

class AuthController extends Notifier<AuthState> {
  AuthRepository get _repo => ref.read(authRepositoryProvider);

  @override
  AuthState build() {
    ref.read(sessionEventsProvider).onExpired = () => state = const AuthState(AuthStatus.signedOut);
    _restore();
    return const AuthState(AuthStatus.unknown);
  }

  Future<void> _restore() async {
    try {
      final user = await _repo.currentUser();
      state = user == null ? const AuthState(AuthStatus.signedOut) : AuthState(AuthStatus.signedIn, user);
    } on ApiException {
      // Stored tokens are kept, so the next launch with connectivity restores the session.
      // TODO(Week 9): offline-friendly launch screen instead of falling back to login.
      state = const AuthState(AuthStatus.signedOut);
    }
  }

  Future<OtpChallenge> requestOtp(String identifier) => _repo.requestOtp(identifier);

  Future<void> verifyOtp(String identifier, String code, {required bool consent, bool contactConsent = false}) async {
    final user = await _repo.verifyOtp(identifier, code, consent: consent, contactConsent: contactConsent);
    state = AuthState(AuthStatus.signedIn, user);
  }

  Future<OtpChallenge> requestEmailLink(String email) => _repo.requestEmailLink(email);

  /// Adds a verified email to the account, so the email login fallback opens this same account.
  Future<void> verifyEmailLink(String email, String code) async {
    final user = await _repo.verifyEmailLink(email, code);
    state = AuthState(AuthStatus.signedIn, user);
  }

  Future<void> updateProfile(Map<String, dynamic> changes) async {
    final user = await _repo.updateProfile(changes);
    state = AuthState(AuthStatus.signedIn, user);
  }

  /// Re-reads the profile (e.g. when the app comes back to the foreground). Errors keep the current state.
  Future<void> refreshUser() async {
    if (state.status != AuthStatus.signedIn) return;
    try {
      final user = await _repo.currentUser();
      if (user != null) state = AuthState(AuthStatus.signedIn, user);
    } on ApiException {
      // Offline or a blip: keep what we have.
    }
  }

  Future<void> logout() async {
    await _repo.logout();
    state = const AuthState(AuthStatus.signedOut);
  }

  Future<void> deleteAccount() async {
    await _repo.deleteAccount();
    state = const AuthState(AuthStatus.signedOut);
  }
}

final authControllerProvider = NotifierProvider<AuthController, AuthState>(AuthController.new);

/// The signed-in account's id, or null when signed out. The API repositories watch it, so every provider of
/// account data is rebuilt when the account changes: the next account signed in on this device never sees the
/// previous one's policies, coins or company cover.
final sessionUserIdProvider = Provider<String?>((ref) => ref.watch(authControllerProvider.select((s) => s.user?.id)));
