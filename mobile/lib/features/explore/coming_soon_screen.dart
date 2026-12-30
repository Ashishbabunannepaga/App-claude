import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/theme/app_colors.dart';
import '../../core/locale.dart';
import '../gmc/gmc_repository.dart';

/// What's on the way, with a plain reason for each. Items switch on from the server's feature flags, so the
/// app doesn't need an update when an integration goes live.
class ComingSoonScreen extends ConsumerWidget {
  const ComingSoonScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = context.l10n;
    final flags = ref.watch(featureFlagsProvider).value ?? const FeatureFlags();
    final items = [
      (Icons.forward_to_inbox_rounded, t.soonEmailForward, t.soonEmailForwardBody, flags.emailForwardImport),
      (Icons.mail_outline_rounded, t.gmailImport, t.soonGmailBody, flags.gmailImport),
      (Icons.account_balance_wallet_outlined, t.digiLocker, t.soonDigiLockerBody, flags.digilocker),
      (Icons.track_changes_rounded, t.claimTracking, t.soonClaimsBody, false),
      (Icons.local_hospital_outlined, t.soonHospitals, t.soonHospitalsBody, false),
      (Icons.family_restroom_rounded, t.soonFamilyCards, t.soonFamilyCardsBody, false),
    ];
    return Scaffold(
      appBar: AppBar(title: Text(t.comingSoon)),
      body: ListView(
        padding: const EdgeInsets.all(AppSpacing.md),
        children: [
          Text(t.soonIntro, style: TextStyle(color: AppColors.textSecondary)),
          const SizedBox(height: AppSpacing.md),
          for (final (icon, title, body, live) in items)
            Card(
              child: ListTile(
                leading: Icon(icon, color: live ? AppColors.accent : AppColors.textSecondary),
                title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
                subtitle: Text(body),
                // Capped so large text can't take the whole row.
                trailing: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 80),
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text(
                      live ? t.soonLive : t.comingSoon,
                      style: TextStyle(
                        color: live ? AppColors.successText : AppColors.textSecondary,
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}
