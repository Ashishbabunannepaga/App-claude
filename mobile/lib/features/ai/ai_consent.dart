import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/theme/app_colors.dart';
import '../../core/locale.dart';
import '../../core/motion/widgets/squash_switch.dart';
import '../../core/network/api_exception.dart';
import '../auth/data/auth_controller.dart';

/// AI is opt-in. Until the user turns it on, the server reads uploads with local rules only and refuses
/// summaries, questions and analysis with `ai_consent_required`. This file is the one place the app asks.
bool hasAiConsent(WidgetRef ref) => ref.read(authControllerProvider).user?.aiConsent ?? false;

/// Returns true when AI is (now) on. Shows the explanation sheet first when it is off.
Future<bool> ensureAiConsent(BuildContext context, WidgetRef ref) async {
  if (hasAiConsent(ref)) return true;
  final yes = await showModalBottomSheet<bool>(
    context: context,
    useRootNavigator: true,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (c) => const _AiConsentSheet(),
  );
  if (yes != true || !context.mounted) return false;
  return setAiConsent(context, ref, true);
}

Future<bool> setAiConsent(BuildContext context, WidgetRef ref, bool on) async {
  try {
    await ref.read(authControllerProvider.notifier).updateProfile({'ai_consent': on});
    return on;
  } on ApiException catch (e) {
    if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
    return false;
  }
}

class _AiConsentSheet extends StatelessWidget {
  const _AiConsentSheet();

  @override
  Widget build(BuildContext context) {
    final t = context.l10n;
    Widget point(IconData icon, String text) => Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 20, color: AppColors.secondary),
          const SizedBox(width: AppSpacing.sm),
          Expanded(child: Text(text)),
        ],
      ),
    );
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, AppSpacing.lg),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(t.aiConsentTitle, style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: AppSpacing.md),
            point(Icons.description_outlined, t.aiConsentWhat),
            point(Icons.lock_outline_rounded, t.aiConsentNotSold),
            point(Icons.toggle_on_outlined, t.aiConsentOff),
            const SizedBox(height: AppSpacing.md),
            FilledButton(
              key: const Key('ai-consent-yes'),
              onPressed: () => Navigator.pop(context, true),
              child: Text(t.aiTurnOn),
            ),
            const SizedBox(height: AppSpacing.xs),
            Center(
              child: TextButton(onPressed: () => Navigator.pop(context, false), child: Text(t.notNow)),
            ),
          ],
        ),
      ),
    );
  }
}

/// Shows [child] when AI is on; otherwise a card that explains and offers to turn it on.
class AiConsentGate extends ConsumerWidget {
  const AiConsentGate({super.key, required this.child, this.message});
  final Widget child;
  final String? message;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final on = ref.watch(authControllerProvider.select((s) => s.user?.aiConsent ?? false));
    if (on) return child;
    return Card(
      key: const Key('ai-consent-gate'),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.auto_awesome_outlined, color: AppColors.secondary),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(context.l10n.aiOffTitle, style: const TextStyle(fontWeight: FontWeight.w700)),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(message ?? context.l10n.aiOffBody, style: TextStyle(color: AppColors.textSecondary)),
            const SizedBox(height: AppSpacing.sm),
            OutlinedButton(onPressed: () => ensureAiConsent(context, ref), child: Text(context.l10n.aiTurnOn)),
          ],
        ),
      ),
    );
  }
}

/// Switch for the Privacy screen.
class AiConsentTile extends ConsumerWidget {
  const AiConsentTile({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final on = ref.watch(authControllerProvider.select((s) => s.user?.aiConsent ?? false));
    return MotionSwitchTile(
      key: const Key('ai-consent-switch'),
      value: on,
      secondary: const Icon(Icons.auto_awesome_outlined),
      title: Text(context.l10n.aiFeatures),
      subtitle: Text(on ? context.l10n.aiFeaturesOnHelp : context.l10n.aiFeaturesOffHelp),
      onChanged: (v) => v ? ensureAiConsent(context, ref) : setAiConsent(context, ref, false),
    );
  }
}
