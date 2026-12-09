import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/api_client.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/storage/token_storage.dart';
import 'phone_gateway.dart';

class AppUser {
  AppUser({
    required this.id,
    this.phone,
    this.email,
    this.fullName,
    this.dateOfBirth,
    this.city,
    this.state,
    this.notifyRenewals = true,
    this.notifyProcessing = true,
    this.preferredLanguage = 'en',
    this.contactConsent = false,
    this.aiConsent = false,
  });

  final String id;
  final String? phone;
  final String? email;
  final String? fullName;
  final DateTime? dateOfBirth;
  final String? city;
  final String? state;
  final bool notifyRenewals;
  final bool notifyProcessing;

  /// Language for AI summaries and answers (en, hi, mr, ta, te, kn, bn, gu, ml).
  final String preferredLanguage;

  /// Optional, separate from privacy/terms: CapitUp's team may contact the user about their policies.
  final bool contactConsent;

  /// Opt-in: the user lets CapitUp send their policy text and questions to an AI model. Off by default.
  final bool aiConsent;

  factory AppUser.fromJson(Map<String, dynamic> j) => AppUser(
    id: j['id'] as String,
    phone: j['phone'] as String?,
    email: j['email'] as String?,
    fullName: j['full_name'] as String?,
    dateOfBirth: j['date_of_birth'] == null ? null : DateTime.parse(j['date_of_birth'] as String),
    city: j['city'] as String?,
    state: j['state'] as String?,
    notifyRenewals: j['notify_renewals'] as bool? ?? true,
    notifyProcessing: j['notify_processing'] as bool? ?? true,
    preferredLanguage: j['preferred_language'] as String? ?? 'en',
    contactConsent: j['contact_consent'] as bool? ?? false,
    aiConsent: j['ai_consent'] as bool? ?? false,
  );

  String get firstName => (fullName ?? '').split(' ').first;
}

class OtpChallenge {
  OtpChallenge(this.identifier, this.resendAfter, {this.channel = 'sms'});
  final String identifier;
  final int resendAfter;

  /// Where the code went: "whatsapp", "sms" or "console" (local development).
  final String channel;
}

class AuthRepository {
  AuthRepository(this._dio, this._tokens, [this._phone]);

  final Dio _dio;
  final TokenStorage _tokens;

  /// Firebase phone login when the app was built with Firebase; null = the backend's own OTP.
  final PhoneGateway? _phone;

  /// Firebase's verification id per number, from sending the code to checking it.
  final _verifications = <String, String>{};

  bool _usesFirebase(String identifier) => _phone != null && !identifier.contains('@');

  /// +91XXXXXXXXXX for a 10-digit Indian mobile; anything else as typed (Firebase checks it).
  static String e164(String raw) {
    final digits = raw.replaceAll(RegExp(r'[\s\-()]'), '');
    if (RegExp(r'^[6-9]\d{9}$').hasMatch(digits)) return '+91$digits';
    if (RegExp(r'^91[6-9]\d{9}$').hasMatch(digits)) return '+$digits';
    return digits;
  }

  Future<T> _call<T>(Future<T> Function() fn) async {
    try {
      return await fn();
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<OtpChallenge> requestOtp(String identifier) => _call(() async {
    if (_usesFirebase(identifier)) {
      final phone = e164(identifier);
      _verifications[phone] = await _phone!.sendCode(phone);
      return OtpChallenge(phone, 30);
    }
    final res = await _dio.post<Map<String, dynamic>>('/auth/otp/request', data: {'identifier': identifier});
    return OtpChallenge(
      res.data!['identifier'] as String,
      res.data!['resend_after'] as int,
      channel: res.data!['channel'] as String? ?? 'sms',
    );
  });

  Future<AppUser> verifyOtp(String identifier, String code, {required bool consent, bool contactConsent = false}) =>
      _call(() async {
        final verificationId = _verifications[identifier];
        final res = _usesFirebase(identifier) && verificationId != null
            ? await _dio.post<Map<String, dynamic>>(
                '/auth/firebase',
                data: {
                  'id_token': await _phone!.confirmCode(verificationId, code),
                  'consent': consent,
                  'contact_consent': contactConsent,
                },
              )
            : await _dio.post<Map<String, dynamic>>(
                '/auth/otp/verify',
                data: {'identifier': identifier, 'code': code, 'consent': consent, 'contact_consent': contactConsent},
              );
        _verifications.remove(identifier);
        await _tokens.save(access: res.data!['access_token'] as String, refresh: res.data!['refresh_token'] as String);
        return AppUser.fromJson(res.data!['user'] as Map<String, dynamic>);
      });

  Future<AppUser?> currentUser() async {
    if (await _tokens.refreshToken == null) return null;
    return _call(() async {
      final res = await _dio.get<Map<String, dynamic>>('/me');
      return AppUser.fromJson(res.data!);
    });
  }

  Future<AppUser> updateProfile(Map<String, dynamic> changes) => _call(() async {
    final res = await _dio.patch<Map<String, dynamic>>('/me', data: changes);
    return AppUser.fromJson(res.data!);
  });

  Future<void> logout() async {
    final refresh = await _tokens.refreshToken;
    if (refresh != null) {
      try {
        await _dio.post<void>('/auth/logout', data: {'refresh_token': refresh});
      } on DioException {
        // Best effort: local tokens are cleared regardless.
      }
    }
    await _tokens.clear();
  }

  Future<void> deleteAccount() => _call(() async {
    await _dio.delete<void>('/me');
    await _tokens.clear();
  });
}

final authRepositoryProvider = Provider<AuthRepository>(
  (ref) => AuthRepository(ref.watch(dioProvider), ref.watch(tokenStorageProvider), ref.watch(phoneGatewayProvider)),
);
