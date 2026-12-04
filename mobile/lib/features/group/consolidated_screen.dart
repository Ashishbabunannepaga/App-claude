import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/theme/app_colors.dart';
import '../../core/locale.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/async_states.dart';
import '../../core/widgets/policy_card.dart';
import '../policy/data/models.dart';
import '../policy/data/policy_repository.dart';
import 'group_widgets.dart';

(IconData, Color) _gapStyle(String severity) => switch (severity) {
  'high' => (Icons.priority_high_rounded, AppColors.error),
  'medium' => (Icons.warning_amber_rounded, AppColors.warning),
  _ => (Icons.lightbulb_outline_rounded, AppColors.secondary),
};

String _severityLabel(BuildContext context, String severity) => switch (severity) {
  'high' => context.l10n.severityHigh,
  'medium' => context.l10n.severityMedium,
  _ => context.l10n.severityInfo,
};

/// Group (GMC) and retail cover side by side: total health cover, each policy, gaps and renewal dates.
class ConsolidatedScreen extends ConsumerWidget {
  const ConsolidatedScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final value = ref.watch(consolidatedProvider);
    return Scaffold(
      appBar: AppBar(title: Text(context.l10n.consolidatedTitle)),
      body: AsyncValueView(
        value: value,
        onRetry: () => ref.invalidate(consolidatedProvider),
        data: (d) => d.policies.isEmpty
            ? EmptyView(
                icon: Icons.shield_outlined,
                title: context.l10n.consolidatedEmptyTitle,
                message: context.l10n.consolidatedEmptyBody,
              )
            : RefreshIndicator(
                onRefresh: () async => ref.invalidate(consolidatedProvider),
                child: ListView(
                  padding: const EdgeInsets.all(AppSpacing.md),
                  children: [
                    _Totals(data: d),
                    if (d.groupPolicies.isNotEmpty) ...[
                      SectionHeader(context.l10n.groupPoliciesHeader),
                      for (final p in d.groupPolicies) _PolicyRow(policy: p),
                    ],
                    if (d.retailPolicies.isNotEmpty) ...[
                      SectionHeader(context.l10n.retailPoliciesHeader),
                      for (final p in d.retailPolicies) _PolicyRow(policy: p),
                    ],
                    SectionHeader(context.l10n.gapsHeader),
                    if (d.gaps.isEmpty)
                      Text(context.l10n.noGapsConsolidated, style: TextStyle(color: AppColors.textSecondary))
                    else
                      for (final g in d.gaps) _GapTile(gap: g),
                    if (d.renewals.isNotEmpty) ...[
                      SectionHeader(context.l10n.renewalDatesHeader),
                      for (final r in d.renewals) _RenewalRow(renewal: r, policies: d.policies),
                    ],
                    if (d.disclaimer.isNotEmpty) ...[
                      const SizedBox(height: AppSpacing.md),
                      Text(d.disclaimer, style: TextStyle(color: AppColors.textSecondary, fontSize: 12)),
                    ],
                  ],
                ),
              ),
      ),
    );
  }
}

class _Totals extends StatelessWidget {
  const _Totals({required this.data});
  final Consolidated data;

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(context.l10n.totalHealthCover, style: TextStyle(color: AppColors.textSecondary)),
          Text(formatInr(data.healthSumInsured), style: Theme.of(context).textTheme.headlineMedium),
          const SizedBox(height: 2),
          Text(context.l10n.totalHealthCoverNote, style: TextStyle(color: AppColors.textSecondary, fontSize: 12)),
        ],
      ),
    ),
  );
}

class _PolicyRow extends StatelessWidget {
  const _PolicyRow({required this.policy});
  final ConsolidatedPolicy policy;

  @override
  Widget build(BuildContext context) {
    final (statusLabel, statusColor) = switch (policy.status) {
      'active' => (context.l10n.statusActive, AppColors.successText),
      'expiring_soon' => (context.l10n.endsInDays(policy.daysToExpiry ?? 0), AppColors.warningText),
      'expired' => (context.l10n.statusExpired, AppColors.errorText),
      _ => (context.l10n.datesMissing, AppColors.unknownText),
    };
    final color = AppColors.forPolicyType(policy.policyType);
    final details = [
      context.l10n.typeCover(policyTypeLabel(policy.policyType), formatInrCompact(policy.sumInsured)),
      if (policy.roomRentLimit != null) context.l10n.roomRentValue(policy.roomRentLimit!),
      if (policy.copayPct != null && policy.copayPct! > 0) context.l10n.copayValue(policy.copayPct!.toStringAsFixed(0)),
    ];
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Card(
        margin: EdgeInsets.zero,
        child: InkWell(
          borderRadius: BorderRadius.circular(AppSpacing.radius),
          onTap: () => context.push(policy.verified ? '/policy/${policy.id}' : '/policy/${policy.id}/verify'),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                CircleAvatar(
                  backgroundColor: AppColors.tintForPolicyType(policy.policyType),
                  child: Icon(policyIcon(policy.policyType), color: color),
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(policy.displayName, style: Theme.of(context).textTheme.titleMedium),
                      if (policy.planName != null)
                        Text(policy.planName!, style: TextStyle(color: AppColors.textSecondary, fontSize: 13)),
                      if (policy.isGroup) ...[
                        const SizedBox(height: 4),
                        Row(
                          children: [
                            GroupBadge(employer: policy.organisationName),
                            if (policy.organisationName != null) ...[
                              const SizedBox(width: 6),
                              Expanded(
                                child: Text(
                                  policy.organisationName!,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(color: AppColors.textSecondary, fontSize: 12),
                                ),
                              ),
                            ],
                          ],
                        ),
                      ],
                      const SizedBox(height: 4),
                      Text(details.join(' · '), style: TextStyle(color: AppColors.textSecondary, fontSize: 13)),
                      const SizedBox(height: 4),
                      Text(
                        policy.endDate == null
                            ? statusLabel
                            : '$statusLabel · ${context.l10n.endsOnDate(formatDate(policy.endDate))}',
                        style: TextStyle(color: statusColor, fontWeight: FontWeight.w700, fontSize: 12),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _GapTile extends StatelessWidget {
  const _GapTile({required this.gap});
  final ConsolidatedGap gap;

  @override
  Widget build(BuildContext context) {
    final (icon, color) = _gapStyle(gap.severity);
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Card(
        margin: EdgeInsets.zero,
        child: InkWell(
          borderRadius: BorderRadius.circular(AppSpacing.radius),
          onTap: gap.policyId == null ? null : () => context.push('/policy/${gap.policyId}'),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  label: _severityLabel(context, gap.severity),
                  child: CircleAvatar(
                    radius: 18,
                    backgroundColor: color.withValues(alpha: 0.12),
                    child: Icon(icon, color: color, size: 20),
                  ),
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(gap.title, style: const TextStyle(fontWeight: FontWeight.w600)),
                      if (gap.detail.isNotEmpty) ...[
                        const SizedBox(height: 2),
                        Text(gap.detail, style: TextStyle(color: AppColors.textSecondary)),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _RenewalRow extends StatelessWidget {
  const _RenewalRow({required this.renewal, required this.policies});
  final ConsolidatedRenewal renewal;
  final List<ConsolidatedPolicy> policies;

  @override
  Widget build(BuildContext context) {
    final policy = policies.where((p) => p.id == renewal.policyId).firstOrNull;
    final days = renewal.daysToExpiry;
    final expired = days != null && days < 0;
    final urgent = days != null && days <= 30;
    final trailing = days == null
        ? null
        : expired
        ? context.l10n.statusExpired
        : context.l10n.daysLeft(days);
    return ListTile(
      contentPadding: EdgeInsets.zero,
      onTap: () => context.push('/policy/${renewal.policyId}'),
      leading: Icon(
        renewal.kind == 'group' ? Icons.business_rounded : Icons.event_rounded,
        color: AppColors.textSecondary,
      ),
      title: Text(policy?.displayName ?? context.l10n.untitledPolicy),
      subtitle: Text(context.l10n.endsOnDate(formatDate(renewal.endDate))),
      trailing: trailing == null
          ? null
          : Text(
              trailing,
              style: TextStyle(
                fontWeight: FontWeight.w700,
                color: expired
                    ? AppColors.errorText
                    : urgent
                    ? AppColors.warningText
                    : AppColors.textSecondary,
              ),
            ),
    );
  }
}
