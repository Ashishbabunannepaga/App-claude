/// Policy files kept on this phone, so they open with no internet or with our server down.
///
/// They live in the app's private folder (not backed up, not visible to other apps) and are deleted when the
/// account signs out.
library;

import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path_provider/path_provider.dart';

import '../../core/network/api_exception.dart';
import '../auth/data/auth_controller.dart';
import '../policy/data/models.dart';
import '../policy/data/policy_repository.dart';

/// Also named in ios/Runner/AppDelegate.swift, which keeps this folder out of iCloud backup.
const savedDocumentsFolder = 'saved_documents';

class SavedDocument {
  const SavedDocument({required this.id, required this.title, required this.ext, required this.savedAt, this.policyId});

  final String id;
  final String title;

  /// pdf | png | jpg
  final String ext;
  final DateTime savedAt;
  final String? policyId;

  SavedDocument copyWith({String? title, String? policyId}) => SavedDocument(
    id: id,
    title: title ?? this.title,
    ext: ext,
    savedAt: savedAt,
    policyId: policyId ?? this.policyId,
  );

  Map<String, dynamic> toJson() => {
    'id': id,
    'title': title,
    'ext': ext,
    'saved_at': savedAt.toIso8601String(),
    'policy_id': policyId,
  };

  factory SavedDocument.fromJson(Map<String, dynamic> j) => SavedDocument(
    id: j['id'] as String,
    title: j['title'] as String,
    ext: j['ext'] as String,
    savedAt: DateTime.parse(j['saved_at'] as String),
    policyId: j['policy_id'] as String?,
  );
}

/// The file type from its first bytes. Anything else (a Wi-Fi sign-in page, an error message) is not kept.
String? _extensionOf(Uint8List b) {
  bool starts(List<int> magic) => b.length >= magic.length && listEquals(b.sublist(0, magic.length), magic);
  if (starts(const [0x25, 0x50, 0x44, 0x46, 0x2d])) return 'pdf';
  if (starts(const [0x89, 0x50, 0x4e, 0x47])) return 'png';
  if (starts(const [0xff, 0xd8, 0xff])) return 'jpg';
  return null;
}

class SavedDocumentStore {
  SavedDocumentStore(this._root);

  final Future<Directory> Function() _root;
  Future<void> _last = Future.value();

  /// Ticks after every change, so lists on screen stay current.
  final changes = ValueNotifier(0);

  /// One change to the index at a time.
  Future<T> _locked<T>(T Function(Directory dir) action, T ifUnavailable, {bool changed = false}) {
    final result = _last.then((_) async {
      try {
        final dir = Directory('${(await _root()).path}/$savedDocumentsFolder')..createSync(recursive: true);
        final value = action(dir);
        if (changed) changes.value++;
        return value;
      } catch (e) {
        // No storage (web) or a full disk: the app still works online.
        debugPrint('saved documents: $e');
        return ifUnavailable;
      }
    });
    _last = result.then((_) {});
    return result;
  }

  static (String?, List<SavedDocument>) _read(Directory dir) {
    final index = File('${dir.path}/index.json');
    if (!index.existsSync()) return (null, []);
    try {
      final j = jsonDecode(index.readAsStringSync()) as Map<String, dynamic>;
      return (
        j['owner'] as String?,
        [for (final d in j['documents'] as List) SavedDocument.fromJson(d as Map<String, dynamic>)],
      );
    } on FormatException {
      return (null, []);
    }
  }

  static void _write(Directory dir, String? owner, List<SavedDocument> docs) {
    final tmp = File('${dir.path}/index.tmp')
      ..writeAsStringSync(
        jsonEncode({
          'owner': owner,
          'documents': [for (final d in docs) d.toJson()],
        }),
        flush: true,
      );
    tmp.renameSync('${dir.path}/index.json');
  }

  static File _fileOf(Directory dir, SavedDocument d) => File('${dir.path}/${d.id}.${d.ext}');

  static void _wipe(Directory dir) {
    for (final entry in dir.listSync()) {
      entry.deleteSync(recursive: true);
    }
  }

  Future<List<SavedDocument>> list() => _locked(
    (dir) =>
        _read(dir).$2.where((d) => _fileOf(dir, d).existsSync()).toList()
          ..sort((a, b) => b.savedAt.compareTo(a.savedAt)),
    const [],
  );

  Future<(SavedDocument, File)?> find(String id) => _locked((dir) {
    for (final d in _read(dir).$2) {
      if (d.id == id && _fileOf(dir, d).existsSync()) return (d, _fileOf(dir, d));
    }
    return null;
  }, null);

  /// Makes [owner] the account whose files are kept, deleting anyone else's first.
  Future<void> claim(String owner) => _locked(
    (dir) {
      if (_read(dir).$1 == owner) return;
      _wipe(dir);
      _write(dir, owner, []);
    },
    null,
    changed: true,
  );

  Future<void> clear() => _locked(_wipe, null, changed: true);

  /// Ignored unless [owner] still holds the store, so a download that ends after sign-out leaves nothing behind.
  Future<void> save({
    required String owner,
    required String id,
    required Uint8List bytes,
    required String title,
    String? policyId,
  }) => _locked(
    (dir) {
      final (current, docs) = _read(dir);
      final ext = _extensionOf(bytes);
      if (current != owner || ext == null || !RegExp(r'^[\w-]+$').hasMatch(id)) return;
      final doc = SavedDocument(id: id, title: title, ext: ext, savedAt: DateTime.now(), policyId: policyId);
      // Written beside the real name and renamed, so a half-written file is never listed.
      (File('${dir.path}/$id.part')..writeAsBytesSync(bytes, flush: true)).renameSync(_fileOf(dir, doc).path);
      _write(dir, owner, [...docs.where((d) => d.id != id), doc]);
    },
    null,
    changed: true,
  );

  /// Brings titles up to date and deletes files of policies that no longer exist.
  Future<void> reconcile(List<Policy> policies) => _locked(
    (dir) {
      final (owner, docs) = _read(dir);
      if (owner == null) return;
      final byDocument = {
        for (final p in policies)
          if (p.documentId != null) p.documentId!: p,
      };
      final ids = {for (final p in policies) p.id};
      final kept = <SavedDocument>[];
      for (final d in docs) {
        final p = byDocument[d.id];
        if (p != null) {
          kept.add(d.copyWith(title: policyTitle(p, d.title), policyId: p.id));
        } else if (d.policyId != null && !ids.contains(d.policyId)) {
          if (_fileOf(dir, d).existsSync()) _fileOf(dir, d).deleteSync();
        } else {
          kept.add(d);
        }
      }
      _write(dir, owner, kept);
    },
    null,
    changed: true,
  );

  Future<void> remove(String id) => _locked(
    (dir) {
      final (owner, docs) = _read(dir);
      for (final d in docs.where((d) => d.id == id)) {
        if (_fileOf(dir, d).existsSync()) _fileOf(dir, d).deleteSync();
      }
      _write(dir, owner, docs.where((d) => d.id != id).toList());
    },
    null,
    changed: true,
  );

  Future<void> removeForPolicy(String policyId) => _locked(
    (dir) {
      final (owner, docs) = _read(dir);
      for (final d in docs.where((d) => d.policyId == policyId)) {
        if (_fileOf(dir, d).existsSync()) _fileOf(dir, d).deleteSync();
      }
      _write(dir, owner, docs.where((d) => d.policyId != policyId).toList());
    },
    null,
    changed: true,
  );
}

String policyTitle(Policy p, String fallback) {
  final title = [p.insurer, p.planName].whereType<String>().where((s) => s.trim().isNotEmpty).join(' · ');
  return title.isEmpty ? fallback : title;
}

final savedDocumentStoreProvider = Provider<SavedDocumentStore>(
  (ref) => SavedDocumentStore(getApplicationSupportDirectory),
);

final savedDocumentsProvider = FutureProvider.autoDispose<List<SavedDocument>>((ref) {
  final store = ref.watch(savedDocumentStoreProvider);
  void reload() => ref.invalidateSelf();
  store.changes.addListener(reload);
  ref.onDispose(() => store.changes.removeListener(reload));
  return store.list();
});

/// Fetches the bytes behind a signed link. No login token goes with it: the link may point at file storage.
final documentDownloadProvider = Provider<Future<Uint8List> Function(Uri)>(
  (ref) => (url) async {
    final res = await Dio(
      BaseOptions(connectTimeout: const Duration(seconds: 15), receiveTimeout: const Duration(seconds: 60)),
    ).getUri<List<int>>(url, options: Options(responseType: ResponseType.bytes));
    return Uint8List.fromList(res.data!);
  },
);

class DocumentKeeper {
  DocumentKeeper(this._ref);

  final Ref _ref;

  SavedDocumentStore get _store => _ref.read(savedDocumentStoreProvider);

  /// The copy on this phone, downloading it first if needed. Null if it could not be stored. Network and server
  /// errors are thrown.
  Future<(SavedDocument, File)?> fetch(String documentId, {required String title, String? policyId}) async {
    final kept = await _store.find(documentId);
    if (kept != null) return kept;
    final owner = _ref.read(sessionUserIdProvider);
    if (owner == null) return null;
    // Claimed before the download, never after it: a sign-out while it runs must leave nothing behind.
    await _store.claim(owner);
    final url = await _ref.read(policyRepositoryProvider).documentUrl(documentId);
    final bytes = await _ref.read(documentDownloadProvider)(url);
    await _store.save(owner: owner, id: documentId, bytes: bytes, title: title, policyId: policyId);
    return _store.find(documentId);
  }

  /// [fetch] in the background: a failure is retried the next time the policies load.
  Future<void> keep(String documentId, {required String title, String? policyId}) async {
    try {
      await fetch(documentId, title: title, policyId: policyId);
    } catch (e) {
      debugPrint('saved documents: could not save $documentId: $e');
    }
  }

  /// Keeps a file just uploaded from the bytes already in hand, with no second download.
  Future<void> keepUploaded(String documentId, Uint8List bytes, {required String title}) async {
    final owner = _ref.read(sessionUserIdProvider);
    if (owner == null) return;
    await _store.claim(owner);
    await _store.save(owner: owner, id: documentId, bytes: bytes, title: title);
  }

  /// The insurer's e-card PDF. Asked for afresh each time, because cards get reissued; the copy on this phone is
  /// used only when the server can't be reached. Null if there is no card, or nowhere to keep it.
  Future<(SavedDocument, File)?> ecard(
    String certificateId,
    Future<Uint8List> Function() download, {
    required String title,
    String? policyId,
  }) async {
    final owner = _ref.read(sessionUserIdProvider);
    if (owner == null) return null;
    final id = 'ecard-$certificateId';
    await _store.claim(owner);
    try {
      final bytes = await download();
      await _store.save(owner: owner, id: id, bytes: bytes, title: title, policyId: policyId);
    } on ApiException catch (e) {
      if (e.statusCode == 404) {
        await _store.remove(id); // withdrawn: an old card must not be shown at a hospital
        rethrow;
      }
      final kept = await _store.find(id);
      if (kept == null) rethrow;
      return kept;
    }
    return _store.find(id);
  }

  Future<void> sync(List<Policy> policies) async {
    final owner = _ref.read(sessionUserIdProvider);
    for (final p in policies) {
      if (p.documentId != null) {
        await keep(p.documentId!, title: policyTitle(p, p.policyType), policyId: p.id);
      }
    }
    // One account's list must never prune another's files.
    if (_ref.read(sessionUserIdProvider) == owner) await _store.reconcile(policies);
  }
}

final documentKeeperProvider = Provider<DocumentKeeper>(DocumentKeeper.new);
