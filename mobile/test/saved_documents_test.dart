import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/features/documents/saved_documents.dart';
import 'package:insureiq/features/policy/data/models.dart';

final _pdf = Uint8List.fromList('%PDF-1.4 made-up'.codeUnits);

Policy _policy(String id, String documentId) => Policy.fromJson({
  'id': id,
  'policy_type': 'health',
  'verified': true,
  'source': 'document',
  'status': 'active',
  'field_confidence': <String, dynamic>{},
  'details': <String, dynamic>{},
  'document_id': documentId,
  'insurer': 'Made-up Insurer',
});

void main() {
  late Directory root;
  late SavedDocumentStore store;

  setUp(() {
    root = Directory.systemTemp.createTempSync('saved_docs');
    store = SavedDocumentStore(() async => root);
  });
  tearDown(() => root.deleteSync(recursive: true));

  Future<void> save(String id, {String owner = 'u1', Uint8List? bytes}) =>
      store.save(owner: owner, id: id, bytes: bytes ?? _pdf, title: 'policy.pdf');

  test('a saved file is listed and reads back', () async {
    await store.claim('u1');
    await save('d1');
    final (doc, file) = (await store.find('d1'))!;
    expect(doc.ext, 'pdf');
    expect(file.readAsBytesSync(), _pdf);
    expect((await store.list()).map((d) => d.id), ['d1']);
  });

  test('something that is not a policy file is not kept', () async {
    await store.claim('u1');
    await save('d1', bytes: Uint8List.fromList('<html>Wi-Fi sign in</html>'.codeUnits));
    expect(await store.list(), isEmpty);
  });

  test('a file cut off while saving is not listed', () async {
    await store.claim('u1');
    File('${root.path}/$savedDocumentsFolder/d1.part').writeAsBytesSync(_pdf);
    expect(await store.list(), isEmpty);
    expect(await store.find('d1'), isNull);
  });

  test('signing out deletes every file, and a late download adds nothing', () async {
    await store.claim('u1');
    await save('d1');
    await store.clear();
    await save('d2');
    expect(await store.list(), isEmpty);
    expect(Directory('${root.path}/$savedDocumentsFolder').listSync(), isEmpty);
  });

  test('another account never sees the files', () async {
    await store.claim('u1');
    await save('d1');
    await store.claim('u2');
    expect(await store.list(), isEmpty);
    expect(await store.find('d1'), isNull);
    await save('d9'); // the old account's download finishing late
    expect(await store.list(), isEmpty);
  });

  test('deleting a policy removes its file; the policy name replaces the file name', () async {
    await store.claim('u1');
    await save('d1');
    await save('d2');
    await store.reconcile([_policy('p1', 'd1'), _policy('p2', 'd2')]);
    expect((await store.find('d1'))!.$1.title, 'Made-up Insurer');
    await store.reconcile([_policy('p2', 'd2')]); // p1 was deleted
    expect((await store.list()).map((d) => d.id), ['d2']);
    await store.removeForPolicy('p2');
    expect(await store.list(), isEmpty);
  });

  test('a file whose reading failed, with no policy, is kept', () async {
    await store.claim('u1');
    await save('d1');
    await store.reconcile(const []);
    expect((await store.list()).map((d) => d.id), ['d1']);
  });
}
