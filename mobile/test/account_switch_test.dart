import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/core/network/api_client.dart';
import 'package:insureiq/features/account/data/account_repository.dart';
import 'package:insureiq/features/auth/data/auth_controller.dart';
import 'package:insureiq/features/auth/data/auth_repository.dart';

/// Answers like the API would for whichever account is signed in.
class _ServerFake implements HttpClientAdapter {
  String account = 'asha';

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    final unread = account == 'asha' ? 7 : 0;
    return ResponseBody.fromString(
      jsonEncode({'count': unread}),
      200,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

class _FakeAuth extends AuthController {
  _FakeAuth(this._initial);
  final AuthState _initial;

  @override
  AuthState build() => _initial;

  void set(AuthState s) => state = s;
}

void main() {
  test('signing in as another account drops the previous account\'s cached data', () async {
    final server = _ServerFake();
    final auth = _FakeAuth(AuthState(AuthStatus.signedIn, AppUser(id: 'asha-id')));
    final container = ProviderContainer(
      overrides: [
        authControllerProvider.overrideWith(() => auth),
        dioProvider.overrideWithValue(Dio(BaseOptions(baseUrl: 'http://test'))..httpClientAdapter = server),
      ],
    );
    addTearDown(container.dispose);
    // Kept alive like the app shell and a screen watching them.
    container.listen(authControllerProvider, (_, _) {});
    container.listen(unreadCountProvider, (_, _) {});

    expect(await container.read(unreadCountProvider.future), 7);

    auth.set(const AuthState(AuthStatus.signedOut));
    server.account = 'ravi';
    auth.set(AuthState(AuthStatus.signedIn, AppUser(id: 'ravi-id')));

    expect(await container.read(unreadCountProvider.future), 0);
  });

  test('a profile update for the same account keeps cached data', () async {
    final server = _ServerFake();
    final auth = _FakeAuth(AuthState(AuthStatus.signedIn, AppUser(id: 'asha-id')));
    final container = ProviderContainer(
      overrides: [
        authControllerProvider.overrideWith(() => auth),
        dioProvider.overrideWithValue(Dio(BaseOptions(baseUrl: 'http://test'))..httpClientAdapter = server),
      ],
    );
    addTearDown(container.dispose);
    container.listen(authControllerProvider, (_, _) {});
    container.listen(unreadCountProvider, (_, _) {});
    expect(await container.read(unreadCountProvider.future), 7);

    server.account = 'changed';
    auth.set(AuthState(AuthStatus.signedIn, AppUser(id: 'asha-id', fullName: 'Asha Testname')));

    // Same account: no refetch, so the cached value stays.
    expect(await container.read(unreadCountProvider.future), 7);
  });
}
