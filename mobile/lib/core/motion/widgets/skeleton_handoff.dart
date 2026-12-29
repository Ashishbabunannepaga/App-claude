import 'package:flutter/material.dart';

import '../motion_tokens.dart';

/// Hands a loading skeleton over to the loaded content with one last shimmer pass: a soft diagonal edge sweeps
/// across the page, the content appears behind it and the skeleton disappears ahead of it. No hard swap.
///
/// Give it [loading] and the widget for the current state. It only animates on a loading -> loaded change it saw
/// itself (content that is already cached shows at once). The content keeps its state across the handoff. With
/// reduced motion the swap is instant.
class SkeletonHandoff extends StatefulWidget {
  const SkeletonHandoff({super.key, required this.loading, required this.child});

  final bool loading;
  final Widget child;

  @override
  State<SkeletonHandoff> createState() => _SkeletonHandoffState();
}

class _SkeletonHandoffState extends State<SkeletonHandoff> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: MotionDurations.reveal, value: 1)
    ..addStatusListener((s) {
      if (s == AnimationStatus.completed && _outgoing != null) setState(() => _outgoing = null);
    });
  final _contentKey = GlobalKey();
  Widget? _outgoing;

  @override
  void didUpdateWidget(SkeletonHandoff oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.loading && !widget.loading && !reduceMotionOf(context)) {
      _outgoing = oldWidget.child;
      _c.forward(from: 0);
    } else if (widget.loading && _outgoing != null) {
      _c.value = 1;
      _outgoing = null;
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // A GlobalKey keeps the content's state (scroll position, controllers) when the overlay is removed.
    final content = KeyedSubtree(key: _contentKey, child: widget.child);
    final outgoing = _outgoing;
    if (outgoing == null) return content;
    return Stack(
      fit: StackFit.passthrough,
      children: [
        AnimatedBuilder(
          animation: _c,
          child: content,
          builder: (context, child) => ShaderMask(
            blendMode: BlendMode.dstIn,
            shaderCallback: (bounds) => handoffGradient(_curved, reveal: true).createShader(bounds),
            child: child,
          ),
        ),
        Positioned.fill(
          child: IgnorePointer(
            child: ExcludeSemantics(
              child: AnimatedBuilder(
                animation: _c,
                child: outgoing,
                builder: (context, child) => ShaderMask(
                  blendMode: BlendMode.dstIn,
                  shaderCallback: (bounds) => handoffGradient(_curved, reveal: false).createShader(bounds),
                  child: child,
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }

  double get _curved => Curves.easeInOutCubic.transform(_c.value);
}

/// The mask at progress [t] (0..1): with [reveal] it is opaque behind the sweeping edge (content shown there),
/// otherwise opaque ahead of it (skeleton still shown there). The two always add up to a full page.
LinearGradient handoffGradient(double t, {required bool reveal}) {
  const soft = 0.22; // width of the shimmering edge
  final edge = -soft + (1 + 2 * soft) * t; // the edge travels from fully before to fully after the box
  final a = (edge - soft).clamp(0.0, 1.0);
  final b = edge.clamp(0.0, 1.0);
  const on = Color(0xFFFFFFFF);
  const off = Color(0x00FFFFFF);
  return LinearGradient(
    begin: const Alignment(-1, -0.35),
    end: const Alignment(1, 0.35),
    colors: reveal ? const [on, on, off, off] : const [off, off, on, on],
    stops: [0, a, b, 1],
  );
}
