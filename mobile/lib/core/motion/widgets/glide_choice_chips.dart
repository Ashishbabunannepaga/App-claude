import 'dart:ui' show lerpDouble;

import 'package:flutter/material.dart';

import '../motion_tokens.dart';

/// A single-choice row of filter chips with one shared selection pill that glides between them: its leading edge
/// sets off first and the trailing edge catches up, so the pill stretches in the direction of travel. Chip
/// outlines are painted under the pill and each label turns light only as far as the pill actually covers it.
///
/// Replaces a row of [ChoiceChip]s. Each chip is a selectable button in a mutually exclusive group, focusable and
/// at least 48 dp tall. With reduced motion the pill moves instantly. Put it in a horizontal scroll view if the
/// chips can overflow.
class GlideChoiceChips<T> extends StatefulWidget {
  const GlideChoiceChips({
    super.key,
    required this.values,
    required this.selected,
    required this.labelOf,
    required this.onSelected,
    this.spacing = 8,
  });

  final List<T> values;
  final T selected;
  final String Function(T value) labelOf;
  final ValueChanged<T> onSelected;
  final double spacing;

  @override
  State<GlideChoiceChips<T>> createState() => _GlideChoiceChipsState<T>();
}

class _GlideChoiceChipsState<T> extends State<GlideChoiceChips<T>> with SingleTickerProviderStateMixin {
  final _stackKey = GlobalKey();
  List<GlobalKey> _keys = const [];
  List<Rect>? _rects;
  Rect? _fromRect;
  late final AnimationController _c = AnimationController(vsync: this, duration: MotionDurations.short, value: 1);

  int get _index => widget.values.indexOf(widget.selected);

  @override
  void initState() {
    super.initState();
    _syncKeys();
  }

  void _syncKeys() {
    if (_keys.length != widget.values.length) {
      _keys = [for (var i = 0; i < widget.values.length; i++) GlobalKey()];
      _rects = null;
    }
  }

  @override
  void didUpdateWidget(GlideChoiceChips<T> oldWidget) {
    super.didUpdateWidget(oldWidget);
    _syncKeys();
    final oldIndex = oldWidget.values.indexOf(oldWidget.selected);
    if (oldIndex == _index) return;
    final rects = _rects;
    _fromRect = rects == null || oldIndex < 0 || oldIndex >= rects.length
        ? null
        : GlidePillPainter.pillRect(_fromRect ?? rects[oldIndex], rects[oldIndex], _c.value);
    if (reduceMotionOf(context) || _fromRect == null) {
      _c.value = 1;
    } else {
      _c.forward(from: 0);
    }
  }

  /// The pill as it is painted right now, or null before the chips are measured.
  Rect? get _pill {
    final rects = _rects;
    final to = _index;
    if (rects == null || to < 0 || to >= rects.length) return null;
    return _fromRect == null ? rects[to] : GlidePillPainter.pillRect(_fromRect!, rects[to], _c.value);
  }

  /// How much of chip [i] the pill covers (0..1), for its label colour.
  double _coverage(int i) {
    final pill = _pill;
    final rects = _rects;
    if (pill == null || rects == null || i >= rects.length) return i == _index ? 1 : 0;
    final chip = rects[i];
    final overlap =
        (pill.right < chip.right ? pill.right : chip.right) - (pill.left > chip.left ? pill.left : chip.left);
    return (overlap / chip.width).clamp(0.0, 1.0);
  }

  /// Chip positions are only known after layout; re-read them each frame they could have changed.
  void _measure() {
    if (!mounted) return;
    final stack = _stackKey.currentContext?.findRenderObject() as RenderBox?;
    if (stack == null || !stack.hasSize) return;
    final rects = <Rect>[];
    for (final key in _keys) {
      final box = key.currentContext?.findRenderObject() as RenderBox?;
      if (box == null || !box.hasSize) return;
      rects.add(box.localToGlobal(Offset.zero, ancestor: stack) & box.size);
    }
    final old = _rects;
    final same =
        old != null && old.length == rects.length && Iterable.generate(rects.length).every((i) => old[i] == rects[i]);
    if (!same) setState(() => _rects = rects);
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
    final scheme = Theme.of(context).colorScheme;
    final style = (Theme.of(context).textTheme.labelLarge ?? const TextStyle()).copyWith(fontWeight: FontWeight.w600);
    final measured = _rects != null;
    final index = _index;

    return Stack(
      key: _stackKey,
      children: [
        Positioned.fill(
          child: CustomPaint(
            painter: GlidePillPainter(
              animation: _c,
              rects: _rects,
              from: _fromRect,
              to: index,
              color: scheme.primary,
              outline: scheme.outlineVariant,
            ),
          ),
        ),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            for (var i = 0; i < widget.values.length; i++)
              Padding(
                padding: EdgeInsetsDirectional.only(end: i == widget.values.length - 1 ? 0 : widget.spacing),
                child: _Chip(
                  chipKey: _keys[i],
                  selected: i == index,
                  // Until the chips are measured each chip paints itself, so the first frame is already right.
                  paintSelf: !measured,
                  pillColor: scheme.primary,
                  border: scheme.outlineVariant,
                  onTap: () => widget.onSelected(widget.values[i]),
                  label: AnimatedBuilder(
                    animation: _c,
                    builder: (context, child) => DefaultTextStyle.merge(
                      style: style.copyWith(color: Color.lerp(scheme.onSurface, scheme.onPrimary, _coverage(i))),
                      child: child!,
                    ),
                    child: Text(widget.labelOf(widget.values[i])),
                  ),
                ),
              ),
          ],
        ),
      ],
    );
  }
}

class _Chip extends StatelessWidget {
  const _Chip({
    required this.chipKey,
    required this.selected,
    required this.paintSelf,
    required this.pillColor,
    required this.border,
    required this.onTap,
    required this.label,
  });

  final Key chipKey;
  final bool selected;
  final bool paintSelf;
  final Color pillColor, border;
  final VoidCallback onTap;

  /// The label, already coloured by how much of the chip the pill covers.
  final Widget label;

  @override
  Widget build(BuildContext context) => Semantics(
    selected: selected,
    button: true,
    inMutuallyExclusiveGroup: true,
    child: InkWell(
      onTap: onTap,
      customBorder: const StadiumBorder(),
      child: SizedBox(
        height: 48,
        child: Center(
          widthFactor: 1,
          child: Container(
            key: chipKey,
            height: 36,
            padding: const EdgeInsets.symmetric(horizontal: 14),
            alignment: Alignment.center,
            decoration: paintSelf
                ? ShapeDecoration(
                    color: selected ? pillColor : null,
                    shape: StadiumBorder(side: selected ? BorderSide.none : BorderSide(color: border)),
                  )
                : null,
            child: label,
          ),
        ),
      ),
    ),
  );
}

/// Paints the shared selection pill between two chip rects.
class GlidePillPainter extends CustomPainter {
  GlidePillPainter({
    required this.animation,
    required this.rects,
    required this.from,
    required this.to,
    required this.color,
    required this.outline,
  }) : super(repaint: animation);

  final Animation<double> animation;
  final List<Rect>? rects;
  final Rect? from;
  final int to;
  final Color color;
  final Color outline;

  /// The pill at time [t] between [from] and [to]: the edge on the side of travel leads, the other trails.
  /// Pure, so it is unit-tested.
  static Rect pillRect(Rect from, Rect to, double t) {
    final forward = to.center.dx >= from.center.dx;
    final lead = MotionCurves.leadingEdge.transform(t);
    final trail = MotionCurves.trailingEdge.transform(t);
    final left = lerpDouble(from.left, to.left, forward ? trail : lead)!;
    final right = lerpDouble(from.right, to.right, forward ? lead : trail)!;
    final top = lerpDouble(from.top, to.top, t)!;
    final bottom = lerpDouble(from.bottom, to.bottom, t)!;
    return Rect.fromLTRB(left, top, right, bottom);
  }

  @override
  void paint(Canvas canvas, Size size) {
    final r = rects;
    if (r == null || to < 0 || to >= r.length) return;
    // Outlines first, so the pill passes over them instead of under them.
    final stroke = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1
      ..color = outline;
    for (final chip in r) {
      canvas.drawRRect(RRect.fromRectAndRadius(chip.deflate(0.5), Radius.circular(chip.height / 2)), stroke);
    }
    final rect = from == null ? r[to] : pillRect(from!, r[to], animation.value);
    canvas.drawRRect(RRect.fromRectAndRadius(rect, Radius.circular(rect.height / 2)), Paint()..color = color);
  }

  @override
  bool shouldRepaint(GlidePillPainter old) =>
      old.rects != rects ||
      old.from != from ||
      old.to != to ||
      old.color != color ||
      old.outline != outline ||
      old.animation != animation;
}
