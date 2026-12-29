
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/core/network/api_client.dart';
import 'package:insureiq/core/storage/token_storage.dart';
import 'package:insureiq/features/auth/data/auth_controller.dart';

/// The real repository and token refresh, against a server whose answers each test chooses.
class _Server implements HttpClientAdapter {
  _Server(this.answer);
  final (int, String) Function(String path) answer;

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    final (status, text) = answer(o.path);
    if (status == 0) throw DioException.connectionError(requestOptions: o, reason: 'no network');
    return ResponseBody.fromString(
      text,
      status,
      headers: {
        Headers.contentTypeHeader: [text.startsWith('<') ? 'text/html' : Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

class _Tokens implements TokenStorage {
  String? access = 'old-access';
  String? refresh = 'old-refresh';

  @override
  Future<String?> get accessToken async => access;
  @override
  Future<String?> get refreshToken async => refresh;
  @override
  Future<void> save({required String access, required String refresh}) async {
    this.access = access;
    this.refresh = refresh;
  }

  @override
  Future<void> clear() async => access = refresh = null;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<(AuthStatus, String?)> _launch((int, String) Function(String) answer) async {
  final tokens = _Tokens();
  final container = ProviderContainer(
    overrides: [
      tokenStorageProvider.overrideWithValue(tokens),
      dioProvider.overrideWith((ref) {
        final dio = Dio(BaseOptions(baseUrl: 'http://test'))..httpClientAdapter = _Server(answer);
        dio.interceptors.add(AuthInterceptor(dio, tokens, ref.read(sessionEventsProvider)));
        return dio;
      }),
    ],
  );
  addTearDown(container.dispose);
  container.listen(authControllerProvider, (_, _) {});
  for (var i = 0; i < 50 && container.read(authControllerProvider).status == AuthStatus.unknown; i++) {
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }
  return (container.read(authControllerProvider).status, tokens.refresh);
}

const _denied = (401, '{"error":{"code":"unauthorized","message":"Sign in again"}}');

void main() {
  test('an expired access token is renewed and the session opens', () async {
    var calls = 0;
    final result = await _launch((path) {
      if (path == '/auth/refresh') return (200, '{"access_token":"new-access","refresh_token":"new-refresh"}');
      return calls++ == 0 ? _denied : (200, '{"id":"u1","full_name":"Asha"}');
    });
    expect(result, (AuthStatus.signedIn, 'new-refresh'));
  });

  for (final (name, answer) in <(String, (int, String))>[
    ('no network', (0, '')),
    ('a server fault', (503, '{}')),
    ('a rate limit', (429, '{}')),
    ('a Wi-Fi sign-in page', (200, '<html>accept the terms</html>')),
  ]) {
    test('$name at start-up keeps the session', () async {
      expect(await _launch((_) => answer), (AuthStatus.unreachable, 'old-refresh'));
    });
  }

  for (final (name, refreshAnswer) in <(String, (int, String))>[
    ('no network', (0, '')),
    ('a server fault', (503, '{}')),
  ]) {
    test('an expired access token and $name on refresh keeps the session', () async {
      final result = await _launch((path) => path == '/auth/refresh' ? refreshAnswer : _denied);
      expect(result, (AuthStatus.unreachable, 'old-refresh'));
    });
  }

  test('a rejected refresh token signs out and clears it', () async {
    expect(await _launch((_) => _denied), (AuthStatus.signedOut, null));
  });
}
