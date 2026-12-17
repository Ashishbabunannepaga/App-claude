import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/physics.dart';

import '../motion_tokens.dart';

/// An on/off switch whose knob stretches in the direction it is travelling (in proportion to its speed) and lands
/// round again. Driven by a spring, so it settles with one small overshoot.
///
/// Keeps the semantics of a Material switch: a toggled node with a tap action. With reduced motion the knob jumps.
class SquashSwitch extends StatefulWidget {
  const SquashSwitch({super.key, required this.value, required this.onChanged, this.focusable = true});

  final bool value;
  final ValueChanged<bool>? onChanged;

  /// False when a surrounding control (like a list tile) already takes focus and toggles on Enter/Space.
  final bool focusable;

  @override
  State<SquashSwitch> createState() => _SquashSwitchState();
}

class _SquashSwitchState extends State<SquashSwitch> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController.unbounded(vsync: this, value: widget.value ? 1 : 0);
  bool _focused = false;

  bool get _enabled => widget.onChanged != null;

  @override
  void didUpdateWidget(SquashSwitch oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.value != widget.value) _animateTo(widget.value ? 1 : 0);
  }

  void _animateTo(double target) {
    if (reduceMotionOf(context)) {
      _c.value = target;
      return;
    }
    _c.animateWith(SpringSimulation(MotionSprings.toggle, _c.value, target, _c.velocity));
  }

  void _toggle() => widget.onChanged?.call(!widget.value);

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      toggled: widget.value,
      enabled: _enabled,
      onTap: _enabled ? _toggle : null,
      child: FocusableActionDetector(
        enabled: _enabled && widget.focusable,
        mouseCursor: _enabled ? SystemMouseCursors.click : SystemMouseCursors.basic,
        onShowFocusHighlight: (v) => setState(() => _focused = v),
        actions: {ActivateIntent: CallbackAction<ActivateIntent>(onInvoke: (_) => _toggle())},
        child: GestureDetector(
          excludeFromSemantics: true,
          behavior: HitTestBehavior.opaque,
          onTap: _enabled ? _toggle : null,
          child: CustomPaint(
            size: const Size(60, 48),
            painter: SquashSwitchPainter(
              animation: _c,
              onTrack: scheme.primary,
              offTrack: scheme.surfaceContainerHighest,
              outline: scheme.outline,
              onThumb: scheme.onPrimary,
              offThumb: scheme.outline,
              focusRing: _focused ? scheme.primary : null,
              enabled: _enabled,
            ),
          ),
        ),
      ),
    );
  }
}

/// Paints the track and the knob. Only paint changes from frame to frame, never layout.
class SquashSwitchPainter extends CustomPainter {
  SquashSwitchPainter({
    required this.animation,
    required this.onTrack,
    required this.offTrack,
    required this.outline,
    required this.onThumb,
    required this.offThumb,
    required this.enabled,
    this.focusRing,
  }) : super(repaint: animation);

  final AnimationController animation;
  final Color onTrack, offTrack, outline, onThumb, offThumb;
  final Color? focusRing;
  final bool enabled;

  static const trackSize = Size(52, 32);

  /// Extra knob width (px) for a given knob speed (track lengths per second). Pure, so it is unit-tested.
  static double stretchFor(double velocity) => math.min(velocity.abs() * 1.4, 14);

  @override
  void paint(Canvas canvas, Size size) {
    final t = animation.value;
    final on = t.clamp(0.0, 1.0);
    final alpha = enabled ? 1.0 : 0.38;
    Color c(Color x) => x.withValues(alpha: x.a * alpha);

    final track = Rect.fromCenter(center: size.center(Offset.zero), width: trackSize.width, height: trackSize.height);
    final trackR = RRect.fromRectAndRadius(track, Radius.circular(track.height / 2));
    canvas.drawRRect(trackR, Paint()..color = c(Color.lerp(offTrack, onTrack, on)!));
    if (on < 1) {
      canvas.drawRRect(
        trackR.deflate(1),
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2
          ..color = c(outline.withValues(alpha: outline.a * (1 - on))),
      );
    }

    final velocity = animation.velocity;
    final stretch = stretchFor(velocity);
    final d = 16 + 8 * on;
    final travel = trackSize.width - trackSize.height; // knob centre moves from radius to width - radius
    final cx = track.left + track.height / 2 + travel * t - velocity.sign * stretch * 0.35;
    final knob = Rect.fromCenter(center: Offset(cx, track.center.dy), width: d + stretch, height: d - stretch * 0.2);
    canvas.drawRRect(
      RRect.fromRectAndRadius(knob, Radius.circular(knob.height / 2)),
      Paint()..color = c(Color.lerp(offThumb, onThumb, on)!),
    );

    if (focusRing != null) {
      canvas.drawRRect(
        trackR.inflate(3),
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2
          ..color = focusRing!,
      );
    }
  }

  @override
  bool shouldRepaint(SquashSwitchPainter old) =>
      old.animation != animation ||
      old.onTrack != onTrack ||
      old.offTrack != offTrack ||
      old.outline != outline ||
      old.onThumb != onThumb ||
      old.offThumb != offThumb ||
      old.focusRing != focusRing ||
      old.enabled != enabled;
}

/// Drop-in for [SwitchListTile] that uses [SquashSwitch]: the whole row toggles, and it reads as one switch.
class MotionSwitchTile extends StatelessWidget {
  const MotionSwitchTile({
    super.key,
    required this.value,
    required this.onChanged,
    this.title,
    this.subtitle,
    this.secondary,
  });

  final bool value;
  final ValueChanged<bool>? onChanged;
  final Widget? title;
  final Widget? subtitle;
  final Widget? secondary;

  @override
  Widget build(BuildContext context) => MergeSemantics(
    child: ListTile(
      leading: secondary,
      title: title,
      subtitle: subtitle,
      enabled: onChanged != null,
      onTap: onChanged == null ? null : () => onChanged!(!value),
      trailing: SquashSwitch(value: value, onChanged: onChanged, focusable: false),
    ),
  );
}
