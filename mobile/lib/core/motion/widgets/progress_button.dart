import 'package:flutter/material.dart';

import '../motion_tokens.dart';

/// A [FilledButton] that becomes its own progress bar while [busy]: the label steps back, a light band sweeps
/// across the button, and when the work ends the band fills the button and the label returns.
///
/// The label stays in the semantics tree the whole time, so a screen reader still hears what the button does
/// (the old in-button spinner had no label). With reduced motion the band does not move: the button dims and
/// shows a flat tint until the work ends.
class ProgressButton extends StatefulWidget {
  const ProgressButton({super.key, required this.onPressed, required this.busy, required this.child, this.buttonKey});

  /// Key for the inner [FilledButton], so callers and tests can keep finding the button itself.
  final Key? buttonKey;
  final VoidCallback? onPressed;
  final bool busy;
  final Widget child;

  @override
  State<ProgressButton> createState() => _ProgressButtonState();
}

class _ProgressButtonState extends State<ProgressButton> with TickerProviderStateMixin {
  late final AnimationController _phase = AnimationController(
    vsync: this,
    duration: MotionDurations.short,
    value: widget.busy ? 1 : 0,
  );
  late final AnimationController _sweep = AnimationController(vsync: this, duration: MotionDurations.sweep);
  late final AnimationController _finish = AnimationController(vsync: this, duration: MotionDurations.medium);

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncSweep();
  }

  @override
  void didUpdateWidget(ProgressButton oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.busy == widget.busy) return;
    final reduce = reduceMotionOf(context);
    if (widget.busy) {
      _finish.value = 0;
      reduce ? _phase.value = 1 : _phase.forward();
    } else if (reduce) {
      _phase.value = 0;
    } else {
      // Fill the rest of the button, then hand back to the label.
      _finish.forward(from: 0).whenCompleteOrCancel(() {
        if (mounted && !widget.busy) _phase.reverse();
      });
    }
    _syncSweep();
  }

  void _syncSweep() {
    if (widget.busy && !reduceMotionOf(context)) {
      if (!_sweep.isAnimating) _sweep.repeat();
    } else {
      _sweep.stop();
    }
  }

  @override
  void dispose() {
    _phase.dispose();
    _sweep.dispose();
    _finish.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final reduce = reduceMotionOf(context);
    final shape = theme.filledButtonTheme.style?.shape?.resolve(const <WidgetState>{}) ?? const StadiumBorder();
    // While busy the button may be disabled by its screen; keep it in its brand colour so it reads as working.
    // [widget.busy] counts too: the phase only starts moving a frame or two after busy flips, and without it the
    // button would flash grey (disabled) in between.
    final working = widget.busy || _phase.value > 0;
    final busyStyle = ButtonStyle(
      backgroundColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.disabled) && working ? scheme.primary : null,
      ),
      foregroundColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.disabled) && working ? scheme.onPrimary : null,
      ),
    );

    return AnimatedBuilder(
      animation: _phase,
      builder: (context, _) => Stack(
        children: [
          FilledButton(
            key: widget.buttonKey,
            onPressed: widget.onPressed,
            style: busyStyle,
            child: Opacity(opacity: (1 - _phase.value * (reduce ? 0.5 : 1)).clamp(0.0, 1.0), child: widget.child),
          ),
          if (_phase.value > 0)
            Positioned.fill(
              child: IgnorePointer(
                child: ClipPath(
                  clipper: ShapeBorderClipper(shape: shape, textDirection: Directionality.of(context)),
                  child: CustomPaint(
                    painter: _SweepPainter(
                      sweep: _sweep,
                      finish: _finish,
                      opacity: _phase.value,
                      color: scheme.onPrimary,
                      reduce: reduce,
                      rtl: Directionality.of(context) == TextDirection.rtl,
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

class _SweepPainter extends CustomPainter {
  _SweepPainter({
    required this.sweep,
    required this.finish,
    required this.opacity,
    required this.color,
    required this.reduce,
    required this.rtl,
  }) : super(repaint: Listenable.merge([sweep, finish]));

  final Animation<double> sweep;
  final Animation<double> finish;
  final double opacity;
  final Color color;
  final bool reduce;
  final bool rtl;

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = color.withValues(alpha: 0.24 * opacity);
    if (reduce) {
      canvas.drawRect(Offset.zero & size, paint);
      return;
    }
    const band = 0.38;
    final f = MotionCurves.standard.transform(finish.value);
    // The band travels from off the leading edge to off the trailing edge; when finishing, it grows to fill.
    final head = -band + (1 + band) * sweep.value;
    var left = head * size.width;
    var right = (head + band) * size.width;
    left = left * (1 - f);
    right = right + (size.width - right) * f;
    final rect = rtl
        ? Rect.fromLTRB(size.width - right, 0, size.width - left, size.height)
        : Rect.fromLTRB(left, 0, right, size.height);
    canvas.drawRRect(RRect.fromRectAndRadius(rect, Radius.circular(size.height / 2)), paint);
  }

  @override
  bool shouldRepaint(_SweepPainter old) =>
      old.opacity != opacity || old.color != color || old.reduce != reduce || old.rtl != rtl;
}
