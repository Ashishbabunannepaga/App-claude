import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../motion_tokens.dart';

/// A destructive button that fires only after it has been held for [holdDuration]. The colour fills from the
/// leading edge while it is held; let go early and it drains back.
///
/// Every input keeps a way to confirm:
/// * touch and mouse: press and hold;
/// * keyboard: hold Space or Enter;
/// * screen readers (TalkBack, VoiceOver, Switch Access): the button's tap action confirms at once. A held
///   gesture is not available there, and this button only ever sits inside a confirmation step (a dialog the
///   user already opened), so a plain activation is the accessible second step.
///
/// With reduced motion the fill still shows how long is left (it is the only cue), but it empties instantly.
class HoldToConfirmButton extends StatefulWidget {
  const HoldToConfirmButton({
    super.key,
    required this.label,
    required this.onConfirmed,
    this.holdDuration = MotionDurations.hold,
    this.color,
  });

  final String label;
  final VoidCallback onConfirmed;
  final Duration holdDuration;

  /// Outline, label and fill colour. Defaults to the theme's error colour.
  final Color? color;

  @override
  State<HoldToConfirmButton> createState() => _HoldToConfirmButtonState();
}

class _HoldToConfirmButtonState extends State<HoldToConfirmButton> with TickerProviderStateMixin {
  late final AnimationController _fill = AnimationController(vsync: this, duration: widget.holdDuration)
    ..addStatusListener(_onStatus);
  late final AnimationController _nudge = AnimationController(vsync: this, duration: MotionDurations.medium);
  bool _holding = false;
  bool _done = false;
  bool _focused = false;
  bool _reduce = false; // cached: a release can arrive while the button is being torn down

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _reduce = reduceMotionOf(context);
  }

  @override
  void didUpdateWidget(HoldToConfirmButton oldWidget) {
    super.didUpdateWidget(oldWidget);
    _fill.duration = widget.holdDuration;
  }

  void _onStatus(AnimationStatus status) {
    if (status == AnimationStatus.completed) _confirm();
  }

  void _confirm() {
    if (_done) return;
    _done = true;
    _holding = false;
    HapticFeedback.heavyImpact();
    widget.onConfirmed();
  }

  void _start() {
    if (_done || _holding) return;
    _holding = true;
    HapticFeedback.selectionClick();
    _fill.forward();
  }

  void _release() {
    if (!_holding || _done) return;
    _holding = false;
    final quickTap = _fill.value < 0.15;
    if (_reduce) {
      _fill.value = 0;
      return;
    }
    _fill.animateBack(0, duration: MotionDurations.drain, curve: Curves.easeOutCubic);
    // A tap instead of a hold: a small shake says "this one needs holding".
    if (quickTap) _nudge.forward(from: 0);
  }

  /// Screen-reader activation: no hold gesture exists there, so confirm straight away.
  void _semanticConfirm() {
    if (_done) return;
    _fill.value = 1; // completes, which confirms
    _confirm();
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    final key = event.logicalKey;
    if (key != LogicalKeyboardKey.space && key != LogicalKeyboardKey.enter && key != LogicalKeyboardKey.numpadEnter) {
      return KeyEventResult.ignored;
    }
    if (event is KeyDownEvent) _start();
    if (event is KeyUpEvent) _release();
    return KeyEventResult.handled; // repeats included, so holding the key does not re-trigger anything
  }

  @override
  void dispose() {
    _fill.dispose();
    _nudge.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = widget.color ?? theme.colorScheme.error;
    final onColor = ThemeData.estimateBrightnessForColor(color) == Brightness.dark ? Colors.white : Colors.black;
    final style = (theme.textTheme.labelLarge ?? const TextStyle()).copyWith(fontWeight: FontWeight.w700);
    final rtl = Directionality.of(context) == TextDirection.rtl;
    const radius = BorderRadius.all(Radius.circular(24));
    const padding = EdgeInsets.symmetric(horizontal: 16);

    Widget label(Color c) => Padding(
      padding: padding,
      child: Text(widget.label, maxLines: 1, style: style.copyWith(color: c)),
    );

    final face = ClipRRect(
      borderRadius: radius,
      child: Stack(
        children: [
          ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 48, minWidth: 64),
            child: Center(widthFactor: 1, heightFactor: 1, child: label(color)),
          ),
          Positioned.fill(
            child: ClipRect(
              clipper: _FillClipper(_fill, rtl: rtl),
              child: ColoredBox(
                color: color,
                child: Center(child: label(onColor)),
              ),
            ),
          ),
        ],
      ),
    );

    return Focus(
      onKeyEvent: _onKey,
      onFocusChange: (focused) {
        if (!mounted) return;
        if (!focused) _release();
        setState(() => _focused = focused);
      },
      child: Semantics(
        button: true,
        enabled: true,
        label: widget.label,
        onTap: _semanticConfirm,
        onLongPress: _semanticConfirm,
        excludeSemantics: true,
        child: MouseRegion(
          cursor: SystemMouseCursors.click,
          child: GestureDetector(
            excludeFromSemantics: true,
            behavior: HitTestBehavior.opaque,
            onTapDown: (_) => _start(),
            onTapUp: (_) => _release(),
            onTapCancel: _release,
            child: AnimatedBuilder(
              animation: _nudge,
              builder: (context, child) {
                final t = _nudge.value;
                final dx = _nudge.isAnimating ? math.sin(t * math.pi * 4) * 4 * (1 - t) : 0.0;
                return Transform.translate(offset: Offset(dx, 0), child: child);
              },
              child: DecoratedBox(
                position: DecorationPosition.foreground,
                decoration: BoxDecoration(
                  borderRadius: radius,
                  border: Border.all(color: _focused ? color : color.withValues(alpha: 0.5), width: _focused ? 2 : 1.5),
                ),
                child: face,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Dialog content for a step confirmed with [HoldToConfirmButton]: the message, then a quieter line saying how to
/// confirm. That line is hidden from screen readers, where the button confirms on a normal activation instead.
class HoldToConfirmDialogBody extends StatelessWidget {
  const HoldToConfirmDialogBody({super.key, required this.message, required this.hint});
  final String message;
  final String hint;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(message),
        const SizedBox(height: 16),
        ExcludeSemantics(
          child: Text(hint, style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
        ),
      ],
    );
  }
}

/// Clips the fill layer to the held fraction, from the leading edge. Repaints only; never relayouts.
class _FillClipper extends CustomClipper<Rect> {
  _FillClipper(this.progress, {required this.rtl}) : super(reclip: progress);
  final Animation<double> progress;
  final bool rtl;

  @override
  Rect getClip(Size size) {
    final w = size.width * progress.value.clamp(0.0, 1.0);
    return rtl ? Rect.fromLTWH(size.width - w, 0, w, size.height) : Rect.fromLTWH(0, 0, w, size.height);
  }

  @override
  bool shouldReclip(_FillClipper old) => old.progress != progress || old.rtl != rtl;
}
