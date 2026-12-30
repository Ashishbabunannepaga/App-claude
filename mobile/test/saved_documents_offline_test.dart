import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/app/app.dart';
import 'package:insureiq/app/router.dart';
import 'package:insureiq/core/network/api_exception.dart';
import 'package:insureiq/core/security/app_lock.dart';
import 'package:insureiq/features/auth/data/auth_controller.dart';
import 'package:insureiq/features/auth/data/auth_repository.dart';
import 'package:insureiq/features/documents/saved_documents.dart';
import 'package:insureiq/features/documents/saved_documents_screens.dart';
import 'package:insureiq/features/policy/data/policy_repository.dart';
import 'package:insureiq/l10n/app_localizations.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Offline implements AuthRepository {
  @override
  Future<AppUser?> currentUser() async => throw ApiException('offline', "Can't reach the server");

  @override
  Future<void> logout() async {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Policies implements PolicyRepository {
  bool online = true;
  int links = 0;

  @override
  Future<Uri> documentUrl(String documentId) async {
    if (!online) throw ApiException('offline', "Can't reach the server");
    links++;
    return Uri.parse('https://files.example.test/$documentId');
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _SignedIn extends AuthController {
  void signOut() => state = const AuthState(AuthStatus.signedOut);
  void signIn(String id) => state = AuthState(AuthStatus.signedIn, AppUser(id: id, fullName: 'Ravi'));

  @override
  AuthState build() => AuthState(AuthStatus.signedIn, AppUser(id: 'u1', fullName: 'Asha'));
}

final _png = Uint8List.fromList(const [0x89, 0x50, 0x4e, 0x47, 1, 2, 3]);

void main() {
  late Directory root;
  setUp(() => root = Directory.systemTemp.createTempSync('saved_docs'));
  tearDown(() => root.deleteSync(recursive: true));

  test('a document fetched once opens again with the server gone', () async {
    final repo = _Policies();
    final container = ProviderContainer(
      overrides: [
        authControllerProvider.overrideWith(_SignedIn.new),
        policyRepositoryProvider.overrideWithValue(repo),
        savedDocumentStoreProvider.overrideWithValue(SavedDocumentStore(() async => root)),
        documentDownloadProvider.overrideWithValue((url) async => _png),
      ],
    );
    addTearDown(container.dispose);
    final keeper = container.read(documentKeeperProvider);

    expect((await keeper.fetch('d1', title: 'Health'))!.$2.readAsBytesSync(), _png);
    repo.online = false;
    expect((await keeper.fetch('d1', title: 'Health'))!.$2.readAsBytesSync(), _png);
    expect(repo.links, 1);
    await expectLater(keeper.fetch('d2', title: 'Other'), throwsA(isA<ApiException>()));
    await keeper.keep('d2', title: 'Other'); // in the background the failure is swallowed
  });

  for (final next in [null, 'u2']) {
    test('a download that ends after sign-out keeps nothing (then ${next ?? 'nobody'} signs in)', () async {
      final gate = Completer<Uint8List>();
      final started = Completer<void>();
      final store = SavedDocumentStore(() async => root);
      final container = ProviderContainer(
        overrides: [
          authControllerProvider.overrideWith(_SignedIn.new),
          policyRepositoryProvider.overrideWithValue(_Policies()),
          savedDocumentStoreProvider.overrideWithValue(store),
          documentDownloadProvider.overrideWithValue((url) {
            started.complete();
            return gate.future;
          }),
        ],
      );
      addTearDown(container.dispose);
      final auth = container.read(authControllerProvider.notifier) as _SignedIn;
      final keeper = container.read(documentKeeperProvider);

      final fetching = keeper.fetch('d1', title: 'Health');
      await started.future;
      auth.signOut();
      await store.clear();
      if (next != null) {
        auth.signIn(next);
        await store.claim(next);
        await store.save(owner: next, id: 'd2', bytes: _png, title: 'Theirs');
      }
      gate.complete(_png);

      expect(await fetching, isNull);
      expect((await store.list()).map((d) => d.id), next == null ? isEmpty : ['d2']);
    });
  }

  testWidgets('the app lock covers saved policies when the server is unreachable', (tester) async {
    SharedPreferences.setMockInitialValues({'onboarding_done': true, 'app_lock_enabled': true});
    final store = SavedDocumentStore(() async => root);
    await store.claim('u1');
    await store.save(owner: 'u1', id: 'd1', bytes: _png, title: 'Made-up Insurer');
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          sharedPrefsProvider.overrideWithValue(await SharedPreferences.getInstance()),
          authRepositoryProvider.overrideWithValue(_Offline()),
          savedDocumentStoreProvider.overrideWithValue(store),
        ],
        child: const InsureApp(),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('CapitUp is locked'), findsOneWidget);
    await tester.tap(find.text('Saved policies'), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(find.byType(SavedDocumentsScreen), findsNothing);
  });

  test('an e-card is fetched afresh, kept for when the server is gone, and removed when withdrawn', () async {
    final store = SavedDocumentStore(() async => root);
    final container = ProviderContainer(
      overrides: [
        authControllerProvider.overrideWith(_SignedIn.new),
        savedDocumentStoreProvider.overrideWithValue(store),
      ],
    );
    addTearDown(container.dispose);
    final keeper = container.read(documentKeeperProvider);
    Future<Uint8List> card(int version) async => Uint8List.fromList([..._png, version]);
    Future<Uint8List> fail(int? status) async => throw ApiException('x', 'x', statusCode: status);

    expect((await keeper.ecard('c1', () => card(1), title: 'Card'))!.$2.readAsBytesSync().last, 1);
    expect((await keeper.ecard('c1', () => card(2), title: 'Card'))!.$2.readAsBytesSync().last, 2);
    for (final status in [null, 503]) {
      expect((await keeper.ecard('c1', () => fail(status), title: 'Card'))!.$2.readAsBytesSync().last, 2);
    }
    await expectLater(keeper.ecard('c2', () => fail(null), title: 'Card'), throwsA(isA<ApiException>()));
    await expectLater(keeper.ecard('c1', () => fail(404), title: 'Card'), throwsA(isA<ApiException>()));
    expect(await store.list(), isEmpty);
  });

  testWidgets('starting with no connection still reaches the saved policy', (tester) async {
    SharedPreferences.setMockInitialValues({'onboarding_done': true});
    final store = SavedDocumentStore(() async => root);
    await store.claim('u1');
    await store.save(owner: 'u1', id: 'd1', bytes: _png, title: 'Made-up Insurer');
    final container = ProviderContainer(
      overrides: [
        sharedPrefsProvider.overrideWithValue(await SharedPreferences.getInstance()),
        authRepositoryProvider.overrideWithValue(_Offline()),
        savedDocumentStoreProvider.overrideWithValue(store),
        documentViewProvider.overrideWithValue((context, doc, file) => Text('showing ${doc.id}')),
      ],
    );
    addTearDown(container.dispose);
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

    await tester.tap(find.text('Saved policies'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Made-up Insurer'));
    await tester.pumpAndSettle();
    expect(find.text('showing d1'), findsOneWidget);
  });

  testWidgets('logging out while offline deletes the files from the phone', (tester) async {
    SharedPreferences.setMockInitialValues({'onboarding_done': true});
    final store = SavedDocumentStore(() async => root);
    await store.claim('u1');
    await store.save(owner: 'u1', id: 'd1', bytes: _png, title: 'Made-up Insurer');
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          sharedPrefsProvider.overrideWithValue(await SharedPreferences.getInstance()),
          authRepositoryProvider.overrideWithValue(_Offline()),
          savedDocumentStoreProvider.overrideWithValue(store),
        ],
        child: const InsureApp(),
      ),
    );
    await tester.pumpAndSettle();
    expect(await store.list(), hasLength(1));

    await tester.tap(find.text('Log out'));
    await tester.pumpAndSettle();
    expect(await store.list(), isEmpty);
    expect(Directory('${root.path}/$savedDocumentsFolder').listSync(), isEmpty);
  });
}
