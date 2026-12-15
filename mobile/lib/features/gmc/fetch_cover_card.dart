import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/theme/app_colors.dart';
import '../../core/locale.dart';
import '../../core/ui/pressable.dart';
import 'gmc_repository.dart';

/// Home card. Before the cover is linked: "Fetch your company health policy". After: quick links to the
/// analysis and the e-card. Collapses while loading or on error so the home screen never shows a broken card.
class FetchCoverCard extends ConsumerWidget {
  const FetchCoverCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final status = ref.watch(coverStatusProvider).value;
    if (status == null) return const SizedBox.shrink();
    final t = context.l10n;
    if (status.linked) {
      return Padding(
        padding: const EdgeInsets.only(top: AppSpacing.md),
        child: Card(
          key: const Key('gmc-linked-card'),
          child: Column(
            children: [
              ListTile(
                leading: Icon(Icons.business_rounded, color: AppColors.life),
                title: Text(t.gmcYourCover, style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: status.organisationName == null ? null : Text(status.organisationName!),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(AppSpacing.md, 0, AppSpacing.md, AppSpacing.md),
                child: Row(
                  children: [
                    Expanded(
                      child: FilledButton.tonalIcon(
                        onPressed: () => context.push('/gmc/ecards'),
                        icon: const Icon(Icons.badge_outlined),
                        label: Text(t.ecardsShort),
                      ),
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    Expanded(
                      child: FilledButton.tonalIcon(
                        onPressed: status.policyIds.isEmpty
                            ? null
                            : () => context.push('/gmc/cover/${status.policyIds.first}'),
                        icon: const Icon(Icons.insights_rounded),
                        label: Text(t.gmcAnalysisShort),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.md),
      child: Pressable(
        key: const Key('gmc-fetch-card'),
        onTap: () => context.push('/gmc/fetch'),
        child: Container(
          padding: const EdgeInsets.all(AppSpacing.md),
          decoration: BoxDecoration(
            color: AppColors.lavenderTint,
            borderRadius: BorderRadius.circular(AppSpacing.radius),
          ),
          child: Row(
            children: [
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(color: AppColors.surface, shape: BoxShape.circle),
                child: Icon(Icons.business_center_rounded, color: AppColors.life),
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(t.gmcFetchCardTitle, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                    const SizedBox(height: 2),
                    Text(t.gmcFetchCardBody, style: TextStyle(color: AppColors.textSecondary, fontSize: 13)),
                  ],
                ),
              ),
              Icon(Icons.chevron_right_rounded, color: AppColors.life),
            ],
          ),
        ),
      ),
    );
  }
}
