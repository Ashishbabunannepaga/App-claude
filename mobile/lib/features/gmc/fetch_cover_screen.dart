import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/theme/app_colors.dart';
import '../../core/locale.dart';
import '../../core/network/api_exception.dart';
import '../../core/utils/formatters.dart';
import '../auth/data/auth_controller.dart';
import '../policy/data/policy_repository.dart';
import 'gmc_repository.dart';

/// "Fetch your GMC policy within CapitUp": pick your company, then your employee ID and date of birth.
/// When they match your company's records, the cover appears in the app with its analysis and e-card.
class FetchCoverScreen extends ConsumerStatefulWidget {
  const FetchCoverScreen({super.key});

  @override
  ConsumerState<FetchCoverScreen> createState() => _FetchCoverScreenState();
}

class _FetchCoverScreenState extends ConsumerState<FetchCoverScreen> {
  final _company = TextEditingController();
  final _employeeId = TextEditingController();
  Timer? _debounce;
  List<Company> _matches = const [];
  bool _searching = false;
  Company? _picked;
  DateTime? _dob;
  bool _submitting = false;
  String? _error;
  int _searchSeq = 0;

  @override
  void initState() {
    super.initState();
    // Start from the date of birth on the profile, if there is one; the user can change it.
    _dob = ref.read(authControllerProvider).user?.dateOfBirth;
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _company.dispose();
    _employeeId.dispose();
    super.dispose();
  }

  void _onCompanyChanged(String q) {
    if (_picked != null && q != _picked!.name) setState(() => _picked = null);
    _debounce?.cancel();
    if (q.trim().length < 3) {
      setState(() => _matches = const []);
      return;
    }
    _debounce = Timer(const Duration(milliseconds: 300), () => _search(q));
  }

  Future<void> _search(String q) async {
    final seq = ++_searchSeq;
    setState(() => _searching = true);
    try {
      final found = await ref.read(gmcRepositoryProvider).companies(q);
      if (!mounted || seq != _searchSeq) return; // a newer search is on its way
      setState(() => _matches = found);
    } on ApiException catch (e) {
      if (mounted && seq == _searchSeq) setState(() => _error = e.message);
    } finally {
      if (mounted && seq == _searchSeq) setState(() => _searching = false);
    }
  }

  void _pick(Company c) {
    FocusScope.of(context).nextFocus();
    setState(() {
      _picked = c;
      _company.text = c.name;
      _matches = const [];
      _error = null;
    });
  }

  Future<void> _pickDob() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: _dob ?? DateTime(now.year - 30),
      firstDate: DateTime(now.year - 100),
      lastDate: DateTime(now.year - 16, now.month, now.day),
      helpText: context.l10n.gmcDob,
    );
    if (picked != null) setState(() => _dob = picked);
  }

  bool get _ready => _picked != null && _employeeId.text.trim().isNotEmpty && _dob != null && !_submitting;

  Future<void> _submit() async {
    setState(() {
      _submitting = true;
      _error = null;
    });
    try {
      final result = await ref
          .read(gmcRepositoryProvider)
          .claim(organisationId: _picked!.id, employeeId: _employeeId.text, dateOfBirth: _dob!);
      invalidatePolicies(ref);
      ref.invalidate(coverStatusProvider);
      ref.invalidate(ecardsProvider);
      // The account now belongs to the company: refresh it so the profile shows the link.
      unawaited(ref.read(authControllerProvider.notifier).refreshUser());
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(context.l10n.gmcFound(result.organisationName))));
      if (result.policyIds.isNotEmpty) {
        context.pushReplacement('/gmc/cover/${result.policyIds.first}');
      } else {
        context.pop();
      }
    } on ApiException catch (e) {
      ref.invalidate(coverStatusProvider);
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = context.l10n;
    final status = ref.watch(coverStatusProvider).value;
    final locked = status?.locked ?? false;
    return Scaffold(
      appBar: AppBar(title: Text(t.gmcFetchTitle)),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(AppSpacing.md),
          children: [
            Text(t.gmcFetchIntro, style: TextStyle(color: AppColors.textSecondary)),
            const SizedBox(height: AppSpacing.lg),
            if (locked)
              Card(
                color: AppColors.warningTint,
                child: ListTile(
                  key: const Key('gmc-locked'),
                  leading: const Icon(Icons.lock_clock_rounded, color: AppColors.warning),
                  title: Text(t.gmcLockedTitle),
                  subtitle: Text(t.gmcLockedBody),
                ),
              ),
            TextField(
              key: const Key('gmc-company'),
              controller: _company,
              enabled: !locked,
              textInputAction: TextInputAction.next,
              textCapitalization: TextCapitalization.words,
              onChanged: _onCompanyChanged,
              decoration: InputDecoration(
                labelText: t.gmcCompany,
                hintText: t.gmcCompanyHint,
                prefixIcon: const Icon(Icons.business_rounded),
                suffixIcon: _searching
                    ? const Padding(
                        padding: EdgeInsets.all(14),
                        child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                      )
                    : (_picked != null ? Icon(Icons.check_circle_rounded, color: AppColors.accent) : null),
              ),
            ),
            if (_matches.isNotEmpty)
              Card(
                margin: const EdgeInsets.only(top: AppSpacing.xs),
                child: Column(
                  children: [
                    for (final c in _matches)
                      ListTile(
                        key: Key('gmc-company-${c.id}'),
                        dense: true,
                        leading: const Icon(Icons.apartment_rounded),
                        title: Text(c.name),
                        onTap: () => _pick(c),
                      ),
                  ],
                ),
              )
            else if (_company.text.trim().length >= 3 && _picked == null && !_searching)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.xs),
                child: Text(t.gmcNoCompany, style: TextStyle(color: AppColors.textSecondary, fontSize: 12)),
              ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              key: const Key('gmc-employee-id'),
              controller: _employeeId,
              enabled: !locked,
              textCapitalization: TextCapitalization.characters,
              inputFormatters: [LengthLimitingTextInputFormatter(60)],
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                labelText: t.gmcEmployeeId,
                hintText: t.gmcEmployeeIdHint,
                prefixIcon: const Icon(Icons.badge_outlined),
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            InkWell(
              key: const Key('gmc-dob'),
              onTap: locked ? null : _pickDob,
              borderRadius: BorderRadius.circular(AppSpacing.radiusSm),
              child: InputDecorator(
                decoration: InputDecoration(labelText: t.gmcDob, prefixIcon: const Icon(Icons.cake_outlined)),
                child: Text(_dob == null ? t.gmcDobPick : formatDate(_dob)),
              ),
            ),
            if (_error != null) ...[
              const SizedBox(height: AppSpacing.md),
              Text(
                _error!,
                key: const Key('gmc-error'),
                style: TextStyle(color: AppColors.errorText),
              ),
              if (status != null && !status.locked && status.attemptsLeft <= 3)
                Text(t.gmcAttemptsLeft(status.attemptsLeft), style: TextStyle(color: AppColors.textSecondary)),
            ],
            const SizedBox(height: AppSpacing.lg),
            FilledButton(
              key: const Key('gmc-submit'),
              onPressed: _ready && !locked ? _submit : null,
              child: _submitting
                  ? const SizedBox(height: 22, width: 22, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(t.gmcFetchButton),
            ),
            const SizedBox(height: AppSpacing.md),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.verified_user_outlined, size: 18, color: AppColors.textSecondary),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(t.gmcPrivacyNote, style: TextStyle(color: AppColors.textSecondary, fontSize: 12)),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
