import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:pdfrx/pdfrx.dart';

import '../../core/locale.dart';
import '../../core/widgets/async_states.dart';
import 'saved_documents.dart';

class SavedDocumentsScreen extends ConsumerWidget {
  const SavedDocumentsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final docs = ref.watch(savedDocumentsProvider);
    return Scaffold(
      appBar: AppBar(title: Text(context.l10n.savedPolicies)),
      body: docs.when(
        loading: () => const LoadingView(),
        error: (e, _) => ErrorView(error: e),
        data: (list) => list.isEmpty
            ? EmptyView(
                icon: Icons.description_outlined,
                title: context.l10n.savedPolicies,
                message: context.l10n.savedPoliciesEmpty,
              )
            : ListView(
                children: [
                  for (final d in list)
                    ListTile(
                      leading: Icon(d.ext == 'pdf' ? Icons.picture_as_pdf_rounded : Icons.image_rounded),
                      title: Text(d.title),
                      subtitle: Text(context.l10n.savedOn(DateFormat.yMMMd().format(d.savedAt))),
                      onTap: () => context.push('/saved/${d.id}'),
                    ),
                ],
              ),
      ),
    );
  }
}

/// Draws a saved file. Replaced in tests, which have no PDF engine.
final documentViewProvider = Provider<Widget Function(BuildContext, SavedDocument, File)>(
  (ref) =>
      (context, doc, file) => doc.ext == 'pdf'
      ? _PdfView(path: file.path)
      : InteractiveViewer(maxScale: 6, child: Center(child: Image.file(file))),
);

class _PdfView extends StatefulWidget {
  const _PdfView({required this.path});
  final String path;

  @override
  State<_PdfView> createState() => _PdfViewState();
}

class _PdfViewState extends State<_PdfView> {
  int _attempt = 0;

  @override
  Widget build(BuildContext context) => PdfViewer.file(
    widget.path,
    key: ValueKey(_attempt),
    passwordProvider: () => _askPassword(context),
    // A cancelled password or a damaged file: say so plainly and allow another go.
    params: PdfViewerParams(
      errorBannerBuilder: (context, error, stackTrace, documentRef) =>
          DocumentNotOpened(onRetry: () => setState(() => _attempt++)),
    ),
  );
}

class DocumentNotOpened extends StatelessWidget {
  const DocumentNotOpened({super.key, required this.onRetry});
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Center(
    child: SingleChildScrollView(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(context.l10n.documentNotOpened, textAlign: TextAlign.center),
          const SizedBox(height: 16),
          OutlinedButton(onPressed: onRetry, child: Text(context.l10n.tryAgain)),
        ],
      ),
    ),
  );
}

/// Some insurers lock their PDFs. Cancelling leaves the file unopened.
Future<String?> _askPassword(BuildContext context) async {
  var typed = '';
  return showDialog<String>(
    context: context,
    builder: (c) => AlertDialog(
      title: Text(context.l10n.pdfPasswordTitle),
      content: TextField(
        autofocus: true,
        obscureText: true,
        onChanged: (v) => typed = v,
        onSubmitted: (v) => Navigator.pop(c, v),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(c), child: Text(context.l10n.cancel)),
        FilledButton(onPressed: () => Navigator.pop(c, typed), child: Text(context.l10n.openDocument)),
      ],
    ),
  );
}

class SavedDocumentScreen extends ConsumerStatefulWidget {
  const SavedDocumentScreen({super.key, required this.documentId});
  final String documentId;

  @override
  ConsumerState<SavedDocumentScreen> createState() => _SavedDocumentScreenState();
}

class _SavedDocumentScreenState extends ConsumerState<SavedDocumentScreen> {
  late final Future<(SavedDocument, File)?> _found = ref.read(savedDocumentStoreProvider).find(widget.documentId);

  @override
  Widget build(BuildContext context) => FutureBuilder(
    future: _found,
    builder: (context, snapshot) {
      final found = snapshot.data;
      return Scaffold(
        appBar: AppBar(title: Text(found?.$1.title ?? context.l10n.savedPolicies)),
        body: snapshot.connectionState != ConnectionState.done
            ? const LoadingView()
            : found == null
            ? Center(child: Text(context.l10n.savedPoliciesEmpty, textAlign: TextAlign.center))
            : ref.watch(documentViewProvider)(context, found.$1, found.$2),
      );
    },
  );
}
