import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/theme/app_colors.dart';
import '../../core/locale.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/async_states.dart';
import '../../core/widgets/policy_card.dart';
import '../ai/ai_consent.dart';
import 'gmc_repository.dart';

/// The server writes these labels in English (the AI reads the same text), so the known ones are translated here.
String _factLabel(AppLocalizations t, String label) => switch (label) {
  'Sum insured' => t.ecardSumInsured,
  'Insurer' => t.insurer,
  'TPA (handles your claims)' => t.factTpa,
  'Room rent' => t.factRoomRent,
  'Co-payment' => t.factCopay,
  'First 30 days' => t.factFirstDays,
  'Pre-existing diseases' => t.factPreExisting,
  'Maternity waiting' => t.factMaternity,
  _ => label,
};

/// The complete picture of one company cover, in plain words. Built from the policy's terms with rules,
/// so it works without AI; "Ask AI" is optional and asks for consent first.
class CoverAnalysisScreen extends ConsumerWidget {
  const CoverAnalysisScreen({super.key, required this.policyId});
  final String policyId;

  Future<void> _askAi(BuildContext context, WidgetRef ref) async {
    if (await ensureAiConsent(context, ref) && context.mounted) context.push('/policy/$policyId/ask');
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = context.l10n;
    final analysis = ref.watch(coverAnalysisProvider(policyId));
    return Scaffold(
      appBar: AppBar(title: Text(t.gmcAnalysisTitle)),
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('gmc-ask-ai'),
        onPressed: () => _askAi(context, ref),
        icon: const Icon(Icons.auto_awesome_rounded),
        label: Text(t.askAi),
      ),
      body: AsyncValueView(
        value: analysis,
        onRetry: () => ref.invalidate(coverAnalysisProvider(policyId)),
        data: (a) => RefreshIndicator(
          onRefresh: () async => ref.invalidate(coverAnalysisProvider(policyId)),
          child: ListView(
            padding: const EdgeInsets.fromLTRB(AppSpacing.md, AppSpacing.md, AppSpacing.md, 96),
            children: [
              _Header(a: a),
              const SizedBox(height: AppSpacing.md),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: () => context.push('/gmc/ecards'),
                      icon: const Icon(Icons.badge_outlined),
                      label: Text(t.ecardsTitle),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: () => context.push('/policy/$policyId'),
                      icon: const Icon(Icons.description_outlined),
                      label: Text(t.gmcFullDetails),
                    ),
                  ),
                ],
              ),
              if (a.coveredMembers.isNotEmpty) ...[
                SectionHeader(t.whoIsCovered),
                Wrap(
                  spacing: AppSpacing.sm,
                  runSpacing: AppSpacing.sm,
                  children: [
                    for (final m in a.coveredMembers)
                      Chip(
                        avatar: const Icon(Icons.person_rounded, size: 18),
                        label: Text('${m.label} · ${humanise(m.value)}'),
                      ),
                  ],
                ),
              ],
              SectionHeader(t.keyDetails),
              _Table(rows: [for (final f in a.facts) LabelValue(_factLabel(t, f.label), f.value)]),
              if (a.subLimits.isNotEmpty) ...[SectionHeader(t.gmcSubLimits), _Table(rows: a.subLimits)],
              if (a.strong.isNotEmpty || a.weak.isNotEmpty) ...[
                SectionHeader(a.score == null ? t.gmcHowItLooks : t.gmcScore(a.score!)),
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.md),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        for (final s in a.strong) _Point(s, Icons.check_circle_rounded, AppColors.accent),
                        for (final w in a.weak) _Point(w, Icons.warning_amber_rounded, AppColors.warning),
                      ],
                    ),
                  ),
                ),
              ],
              if (a.gaps.isNotEmpty) ...[
                SectionHeader(t.gmcGaps),
                for (final g in a.gaps)
                  Card(
                    child: ListTile(
                      leading: Icon(
                        g.severity == 'high' ? Icons.error_outline_rounded : Icons.info_outline_rounded,
                        color: g.severity == 'high' ? AppColors.error : AppColors.secondary,
                      ),
                      title: Text(g.title, style: const TextStyle(fontWeight: FontWeight.w600)),
                      subtitle: Text(g.detail),
                    ),
                  ),
              ],
              SectionHeader(t.gmcGoodToKnow),
              for (final n in a.notes) _Point(n, Icons.lightbulb_outline_rounded, AppColors.secondary),
              const SizedBox(height: AppSpacing.md),
              AiConsentGate(
                message: t.gmcAiOffBody,
                child: Card(
                  color: AppColors.surfaceTint,
                  child: ListTile(
                    leading: Icon(Icons.auto_awesome_rounded, color: AppColors.secondary),
                    title: Text(t.gmcAskAiTitle, style: const TextStyle(fontWeight: FontWeight.w600)),
                    subtitle: Text(t.gmcAskAiBody),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => _askAi(context, ref),
                  ),
                ),
              ),
              const SizedBox(height: AppSpacing.md),
              Text(a.disclaimer, style: TextStyle(color: AppColors.textSecondary, fontSize: 12)),
            ],
          ),
        ),
      ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.a});
  final CoverAnalysis a;

  @override
  Widget build(BuildContext context) {
    final t = context.l10n;
    final expiring = a.daysToExpiry != null && a.daysToExpiry! >= 0 && a.daysToExpiry! <= 30;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.business_rounded, color: AppColors.life),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(
                    a.organisationName ?? t.groupBadge,
                    style: TextStyle(color: AppColors.textSecondary, fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(a.planName ?? t.gmcCompanyCover, style: Theme.of(context).textTheme.titleLarge),
            if (a.policyNumber != null) Text(a.policyNumber!, style: TextStyle(color: AppColors.textSecondary)),
            const SizedBox(height: AppSpacing.sm),
            Text(
              '${formatDate(a.validFrom)} – ${formatDate(a.validTo)}',
              style: TextStyle(color: expiring ? AppColors.warningText : AppColors.textSecondary),
            ),
            if (a.status == 'expired')
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.xs),
                child: Text(
                  t.gmcExpired,
                  style: TextStyle(color: AppColors.errorText, fontWeight: FontWeight.w600),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _Table extends StatelessWidget {
  const _Table({required this.rows});
  final List<LabelValue> rows;

  @override
  Widget build(BuildContext context) => Card(
    child: Column(
      children: [
        for (var i = 0; i < rows.length; i++) ...[
          if (i > 0) const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: 12),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Text(rows[i].label, style: TextStyle(color: AppColors.textSecondary)),
                ),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(
                    rows[i].value,
                    textAlign: TextAlign.end,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
          ),
        ],
      ],
    ),
  );
}

class _Point extends StatelessWidget {
  const _Point(this.text, this.icon, this.color);
  final String text;
  final IconData icon;
  final Color color;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: AppSpacing.sm),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 18, color: color),
        const SizedBox(width: AppSpacing.sm),
        Expanded(child: Text(text)),
      ],
    ),
  );
}
