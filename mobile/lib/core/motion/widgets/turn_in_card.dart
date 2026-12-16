import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';

import '../motion_tokens.dart';

/// A two-sided card in real 3D: it appears showing its [back], turns over once to face the user, and lands on
/// its [front]. Under a mouse pointer (web, desktop) it then leans a few degrees toward the pointer; touch gets no
/// tilt, only the one-time turn.
///
/// The front sizes the card and is always in the semantics tree, so screen readers read the card from the first
/// frame; the back is decoration and is excluded. Taps are ignored only while the card is turning (under a
/// second). With reduced motion, or with [animate] false, the front shows at once and never tilts. Give the card a
/// key and it turns only once per page, even if a lazy list rebuilds it after it scrolled away.
///
/// Pure transform: a perspective [Matrix4] (see [MotionDistances.perspective]) on a [Transform]; no packages and
/// no extra layout.
class TurnInCard extends StatefulWidget {
  const TurnInCard({
    super.key,
    required this.front,
    required this.back,
    this.delay = Duration.zero,
    this.animate = true,
  });

  final Widget front;

  /// Painted only while the card faces away; it is stretched to the front's size.
  final Widget back;

  /// Wait before turning, to stagger several cards.
  final Duration delay;

  /// False shows the front straight away (e.g. cards far down a list).
  final bool animate;

  @override
  State<TurnInCard> createState() => _TurnInCardState();
}

class _TurnInCardState extends State<TurnInCard> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: widget.delay + MotionDurations.cardTurn,
    value: 1,
  );
  bool _started = false;
  Offset _tilt = Offset.zero;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    // A lazy list drops cards that scroll far off screen and rebuilds them on the way back; a card that has
    // already turned on this page stays turned (remembered per route by its key, when it has one).
    final storage = PageStorage.maybeOf(context);
    final id = widget.key;
    if (id != null && storage?.readState(context, identifier: _storageId(id)) == true) return;
    if (widget.animate && !reduceMotionOf(context)) {
      _c.forward(from: 0);
      if (id != null) storage?.writeState(context, true, identifier: _storageId(id));
    }
  }

  static Object _storageId(Key key) => ('TurnInCard', key);

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  /// The turn's progress after the delay, 0 (facing away) to 1 (facing the user), with the curve applied.
  double get _progress {
    final total = _c.duration!.inMicroseconds;
    final start = total == 0 ? 0.0 : widget.delay.inMicroseconds / total;
    return Interval(start, 1, curve: MotionCurves.cardTurn).transform(_c.value);
  }

  void _hover(PointerHoverEvent e, Size size) {
    if (_c.isAnimating || reduceMotionOf(context) || size.isEmpty) return;
    // -1..1 across the card, from its centre.
    final nx = (e.localPosition.dx / size.width * 2 - 1).clamp(-1.0, 1.0);
    final ny = (e.localPosition.dy / size.height * 2 - 1).clamp(-1.0, 1.0);
    setState(() => _tilt = tiltFor(nx, ny));
  }

  @override
  Widget build(BuildContext context) {
    return MouseRegion(
      onHover: (e) => _hover(e, context.size ?? Size.zero),
      onExit: (_) => setState(() => _tilt = Offset.zero),
      child: TweenAnimationBuilder<Offset>(
        tween: Tween(end: _tilt),
        duration: MotionDurations.short,
        curve: MotionCurves.standard,
        builder: (context, tilt, _) => AnimatedBuilder(
          animation: _c,
          builder: (context, _) {
            final p = _progress;
            final angle = turnAngleFor(p);
            final facingAway = angle.abs() > math.pi / 2;
            final transform = Matrix4.identity()
              ..setEntry(3, 2, MotionDistances.perspective)
              ..rotateX(tilt.dy)
              ..rotateY(angle + tilt.dx);
            final scale = 0.94 + 0.06 * p.clamp(0.0, 1.0);
            return IgnorePointer(
              ignoring: _c.isAnimating,
              child: Transform(
                alignment: Alignment.center,
                transform: transform..scaleByDouble(scale, scale, 1, 1),
                child: Stack(
                  children: [
                    Opacity(opacity: facingAway ? 0 : 1, alwaysIncludeSemantics: true, child: widget.front),
                    if (facingAway)
                      Positioned.fill(
                        child: ExcludeSemantics(
                          // The back is drawn turned around so it reads correctly when it faces the user.
                          child: Transform(
                            alignment: Alignment.center,
                            transform: Matrix4.rotationY(math.pi),
                            child: widget.back,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

/// The card's Y rotation for a turn progress [p] (0..1, may overshoot slightly): -180 degrees (back to the user)
/// to 0 (front to the user).
double turnAngleFor(double p) => -math.pi * (1 - p);

/// Hover tilt for a pointer at ([nx], [ny]), each -1..1 from the card's centre: the near edge dips toward the
/// pointer, never more than [MotionDistances.maxTilt] on either axis. Returns (y-rotation, x-rotation).
Offset tiltFor(double nx, double ny) {
  const max = MotionDistances.maxTilt;
  return Offset((nx * max).clamp(-max, max), (-ny * max).clamp(-max, max));
}
