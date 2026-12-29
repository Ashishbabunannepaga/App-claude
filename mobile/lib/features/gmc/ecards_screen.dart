import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/theme/app_colors.dart';
import '../../core/brand.dart';
import '../../core/locale.dart';
import '../../core/motion/motion_tokens.dart';
import '../../core/motion/widgets/turn_in_card.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/async_states.dart';
import 'gmc_repository.dart';

/// Health e-cards for the user's company cover, ready to show at a hospital's insurance desk.
class ECardsScreen extends ConsumerWidget {
  const ECardsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final cards = ref.watch(ecardsProvider);
    return Scaffold(
      appBar: AppBar(title: Text(context.l10n.ecardsTitle)),
      body: AsyncValueView(
        value: cards,
        // The cards turn in on their own; no shimmer sweep on top of that.
        handoff: false,
        onRetry: () => ref.invalidate(ecardsProvider),
        data: (list) => RefreshIndicator(
          onRefresh: () async => ref.invalidate(ecardsProvider),
          child: list.isEmpty
              ? ListView(
                  children: [
                    const SizedBox(height: AppSpacing.xl),
                    EmptyView(
                      icon: Icons.badge_outlined,
                      title: context.l10n.ecardsEmptyTitle,
                      message: context.l10n.ecardsEmptyBody,
                      action: FilledButton(
                        onPressed: () => context.push('/gmc/fetch'),
                        child: Text(context.l10n.gmcFetchButton),
                      ),
                    ),
                  ],
                )
              : ListView(
                  padding: const EdgeInsets.all(AppSpacing.md),
                  children: [
                    for (final (i, c) in list.indexed) ...[
                      // The card turns over to face the user as the screen opens, like one handed across a desk.
                      // Only the first few: cards further down show as they are.
                      TurnInCard(
                        key: ValueKey('turn-${c.id}'),
                        delay: MotionDurations.cardTurnStagger * i,
                        animate: i < 3,
                        front: ECardView(card: c),
                        back: ECardBack(active: c.active),
                      ),
                      const SizedBox(height: AppSpacing.md),
                    ],
                    Text(context.l10n.ecardsHowToUse, style: TextStyle(color: AppColors.textSecondary)),
                  ],
                ),
        ),
      ),
    );
  }
}

class ECardView extends StatelessWidget {
  const ECardView({super.key, required this.card});
  final ECard card;

  @override
  Widget build(BuildContext context) {
    final t = context.l10n;
    const onCard = Colors.white;
    const muted = Color(0xCCFFFFFF);
    Widget field(String label, String value, {bool copy = false}) => Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 118,
            child: Text(label, style: const TextStyle(color: muted, fontSize: 12)),
          ),
          Expanded(
            child: Text(
              value,
              style: const TextStyle(color: onCard, fontWeight: FontWeight.w600),
            ),
          ),
          if (copy)
            // A full-size, labelled target: the icon alone was 16 px and read as an unnamed button.
            IconButton(
              tooltip: '${MaterialLocalizations.of(context).copyButtonLabel} $label',
              visualDensity: VisualDensity.compact,
              icon: const Icon(Icons.copy_rounded, size: 18, color: muted),
              onPressed: () {
                Clipboard.setData(ClipboardData(text: value));
                ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(t.copied)));
              },
            ),
        ],
      ),
    );

    return Semantics(
      container: true,
      label: t.ecardFor(card.memberName),
      child: Container(
        key: Key('ecard-${card.id}'),
        padding: const EdgeInsets.all(AppSpacing.md),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(AppSpacing.radius),
          gradient: LinearGradient(
            colors: card.active
                ? [AppColors.primaryFill, AppColors.primaryDark]
                : [const Color(0xFF66706D), const Color(0xFF3F4745)],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
          boxShadow: AppShadows.card,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    card.insurer,
                    style: const TextStyle(color: onCard, fontWeight: FontWeight.w800, fontSize: 16),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(color: const Color(0x33FFFFFF), borderRadius: BorderRadius.circular(20)),
                  child: Text(
                    card.active ? t.ecardActive : t.ecardNotActive,
                    style: const TextStyle(color: onCard, fontSize: 11, fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
            Text(card.organisationName, style: const TextStyle(color: muted)),
            const SizedBox(height: AppSpacing.md),
            Text(
              card.memberName,
              style: const TextStyle(color: onCard, fontSize: 20, fontWeight: FontWeight.w800),
            ),
            Text(humanise(card.relation), style: const TextStyle(color: muted)),
            const SizedBox(height: AppSpacing.md),
            if (card.uhid != null) field(t.ecardUhid, card.uhid!, copy: true),
            field(t.ecardPolicyNo, card.policyNumber, copy: true),
            field(t.gmcEmployeeId, card.employeeId),
            if (card.dateOfBirth != null) field(t.gmcDob, formatDate(card.dateOfBirth)),
            field(t.ecardSumInsured, formatInr(card.sumInsured)),
            // The year matters at a hospital desk: a cover running April to March spans two years.
            field(t.ecardValid, formatDate(card.validTo)),
            if (card.tpaName != null) field(t.ecardTpa, card.tpaName!),
          ],
        ),
      ),
    );
  }
}

/// The reverse of an e-card: the CapitUp mark on the card's own colours, with a faint ring echoing the logo's.
/// Only seen for a moment while the card turns over; it carries no information.
class ECardBack extends StatelessWidget {
  const ECardBack({super.key, required this.active});
  final bool active;

  @override
  Widget build(BuildContext context) {
    final colors = active ? [AppColors.primaryDark, AppColors.ink] : [const Color(0xFF3F4745), const Color(0xFF2C3331)];
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(AppSpacing.radius),
        gradient: LinearGradient(colors: colors, begin: Alignment.topLeft, end: Alignment.bottomRight),
        boxShadow: AppShadows.card,
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppSpacing.radius),
        child: CustomPaint(
          painter: _RingPainter(AppColors.gold.withValues(alpha: active ? 0.14 : 0.08)),
          child: const Center(child: BrandLogo(height: 30, onDark: true)),
        ),
      ),
    );
  }
}

class _RingPainter extends CustomPainter {
  _RingPainter(this.color);
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final r = size.height * 0.62;
    final paint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = r * 0.16;
    // An open ring off the right edge, like the circle in the CapitUp mark.
    canvas.drawArc(
      Rect.fromCircle(center: Offset(size.width - r * 0.35, size.height * 0.62), radius: r),
      2.6,
      4.4,
      false,
      paint,
    );
  }

  @override
  bool shouldRepaint(_RingPainter old) => old.color != color;
}
