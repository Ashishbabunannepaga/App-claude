import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/theme/app_colors.dart';
import '../../core/locale.dart';
import '../../core/ui/pressable.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/policy_card.dart';
import '../policy/data/models.dart';
import '../policy/data/policy_repository.dart';

/// Small "Group" pill shown on employer (GMC) policies. Colour is never the only cue: it always has text,
/// and the screen-reader label includes the employer when we know it.
class GroupBadge extends StatelessWidget {
  const GroupBadge({super.key, this.employer});
  final String? employer;

  @override
  Widget build(BuildContext context) => Semantics(
    label: employer == null ? context.l10n.groupBadge : context.l10n.groupBadgeFrom(employer!),
    child: ExcludeSemantics(
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(color: AppColors.lavenderTint, borderRadius: BorderRadius.circular(20)),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.business_rounded, size: 13, color: AppColors.life),
            const SizedBox(width: 4),
            Text(
              context.l10n.groupBadge,
              style: TextStyle(color: AppColors.life, fontWeight: FontWeight.w700, fontSize: 11),
            ),
          ],
        ),
      ),
    ),
  );
}

/// Badge plus employer name, for policy cards and the policy detail header. Renders nothing for retail.
class GroupLine extends StatelessWidget {
  const GroupLine({super.key, required this.policy});
  final Policy policy;

  @override
  Widget build(BuildContext context) {
    if (!policy.isGroup) return const SizedBox.shrink();
    final employer = policy.organisationName;
    return Padding(
      padding: const EdgeInsets.only(top: 2, bottom: 2),
      child: Row(
        children: [
          GroupBadge(employer: employer),
          if (employer != null) ...[
            const SizedBox(width: 6),
            Expanded(
              child: Text(
                employer,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(color: AppColors.textSecondary, fontSize: 12),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// Home section. Shown only when the consolidated response contains group policies; while loading, on error
/// or for retail-only users it collapses to nothing so the retail home screen is unchanged.
class GroupCoverSection extends ConsumerWidget {
  const GroupCoverSection({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final data = ref.watch(consolidatedProvider).value;
    if (data == null || !data.hasGroup) return const SizedBox.shrink();
    final groups = data.groupPolicies;
    final employer = groups.map((p) => p.organisationName).whereType<String>().firstOrNull;
    final groupSi = groups.fold<double>(0, (a, p) => a + (p.sumInsured ?? 0));
    final soonest = groups
        .where((p) => p.daysToExpiry != null)
        .fold<ConsolidatedPolicy?>(null, (a, p) => a == null || p.daysToExpiry! < a.daysToExpiry! ? p : a);
    final urgent = soonest != null && soonest.daysToExpiry! <= 30;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionHeader(context.l10n.groupCoverTitle),
        Pressable(
          onTap: () => context.push('/consolidated'),
          semanticLabel: context.l10n.viewConsolidated,
          child: Container(
            padding: const EdgeInsets.all(AppSpacing.md),
            decoration: BoxDecoration(
              color: AppColors.surface,
              borderRadius: BorderRadius.circular(AppSpacing.radius),
              border: Border.all(color: AppColors.border),
              boxShadow: AppShadows.card,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      width: 44,
                      height: 44,
                      decoration: BoxDecoration(
                        color: AppColors.lavenderTint,
                        borderRadius: BorderRadius.circular(AppSpacing.radiusSm),
                      ),
                      child: Icon(Icons.business_rounded, color: AppColors.life),
                    ),
                    const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            employer == null
                                ? context.l10n.groupCoverFromEmployer
                                : context.l10n.groupCoverFrom(employer),
                            style: Theme.of(context).textTheme.titleMedium,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                          ),
                          Text(
                            [
                              context.l10n.groupPolicyCount(groups.length),
                              if (groupSi > 0) context.l10n.sumInsuredValue(formatInrCompact(groupSi)),
                            ].join(' · '),
                            style: TextStyle(color: AppColors.textSecondary, fontSize: 13),
                          ),
                        ],
                      ),
                    ),
                    Icon(Icons.chevron_right_rounded, color: AppColors.textSecondary),
                  ],
                ),
                if (soonest != null) ...[
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    context.l10n.endsInDays(soonest.daysToExpiry! < 0 ? 0 : soonest.daysToExpiry!),
                    style: TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 13,
                      color: urgent ? AppColors.warningText : AppColors.textSecondary,
                    ),
                  ),
                ],
                const SizedBox(height: AppSpacing.sm),
                Text(context.l10n.groupCoverNote, style: TextStyle(color: AppColors.textSecondary, fontSize: 12)),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  '${context.l10n.viewConsolidated} →',
                  style: TextStyle(color: AppColors.primary, fontWeight: FontWeight.w700),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}
