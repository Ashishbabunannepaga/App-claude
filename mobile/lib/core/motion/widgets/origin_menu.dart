import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';

import '../motion_tokens.dart';

/// An overflow-menu button whose menu grows out of the button that opened it (scale and fade with the transform
/// origin at the button), instead of unrolling from a corner.
///
/// Drop-in for the common [PopupMenuButton] case: an icon button with [PopupMenuItem]s. The items, their
/// semantics, keyboard focus traversal and Escape/barrier dismissal are the standard ones. With reduced motion the
/// menu fades in place.
class OriginMenuButton<T> extends StatelessWidget {
  const OriginMenuButton({
    super.key,
    required this.itemBuilder,
    required this.onSelected,
    this.icon = const Icon(Icons.more_vert),
    this.tooltip,
  });

  final List<PopupMenuEntry<T>> Function(BuildContext context) itemBuilder;
  final ValueChanged<T> onSelected;
  final Widget icon;
  final String? tooltip;

  @override
  Widget build(BuildContext context) => IconButton(
    icon: icon,
    tooltip: tooltip ?? MaterialLocalizations.of(context).showMenuTooltip,
    onPressed: () async {
      final value = await showOriginMenu<T>(context: context, items: itemBuilder(context));
      if (value != null) onSelected(value);
    },
  );
}

/// Opens [items] in a menu anchored to the widget of [context] and growing from it.
Future<T?> showOriginMenu<T>({required BuildContext context, required List<PopupMenuEntry<T>> items}) {
  final navigator = Navigator.of(context);
  final button = context.findRenderObject()! as RenderBox;
  final overlay = navigator.overlay!.context.findRenderObject()! as RenderBox;
  final anchor = button.localToGlobal(Offset.zero, ancestor: overlay) & button.size;
  return navigator.push(
    _OriginMenuRoute<T>(
      anchor: anchor,
      items: items,
      capturedThemes: InheritedTheme.capture(from: context, to: navigator.context),
      barrierLabel: MaterialLocalizations.of(context).menuDismissLabel,
      semanticLabel: MaterialLocalizations.of(context).popupMenuLabel,
    ),
  );
}

class _OriginMenuRoute<T> extends PopupRoute<T> {
  _OriginMenuRoute({
    required this.anchor,
    required this.items,
    required this.capturedThemes,
    required this.barrierLabel,
    required this.semanticLabel,
  });

  final Rect anchor;
  final List<PopupMenuEntry<T>> items;
  final CapturedThemes capturedThemes;
  final String semanticLabel;

  @override
  final String barrierLabel;

  @override
  Color? get barrierColor => null;

  @override
  bool get barrierDismissible => true;

  @override
  Duration get transitionDuration => MotionDurations.short;

  @override
  Duration get reverseTransitionDuration => MotionDurations.quick;

  @override
  Widget buildPage(BuildContext context, Animation<double> animation, Animation<double> secondaryAnimation) {
    final mq = MediaQuery.of(context);
    final placement = OriginMenuPlacement.resolve(anchor: anchor, screen: mq.size, padding: mq.padding);
    final theme = Theme.of(context);
    final menuTheme = PopupMenuTheme.of(context);
    final menu = Material(
      type: MaterialType.card,
      elevation: menuTheme.elevation ?? 3,
      color: menuTheme.color ?? theme.colorScheme.surfaceContainer,
      shadowColor: menuTheme.shadowColor ?? theme.colorScheme.shadow,
      surfaceTintColor: menuTheme.surfaceTintColor ?? Colors.transparent,
      shape: menuTheme.shape ?? const RoundedRectangleBorder(borderRadius: BorderRadius.all(Radius.circular(4))),
      clipBehavior: Clip.antiAlias,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minWidth: 112, maxWidth: 280),
        child: IntrinsicWidth(
          stepWidth: 56,
          child: Semantics(
            role: SemanticsRole.menu,
            scopesRoute: true,
            namesRoute: true,
            explicitChildNodes: true,
            label: semanticLabel,
            child: SingleChildScrollView(
              padding: menuTheme.menuPadding ?? const EdgeInsets.symmetric(vertical: 8),
              child: ListBody(children: items),
            ),
          ),
        ),
      ),
    );

    return capturedThemes.wrap(
      MediaQuery.removePadding(
        context: context,
        removeTop: true,
        removeBottom: true,
        removeLeft: true,
        removeRight: true,
        child: CustomSingleChildLayout(
          delegate: _MenuLayout(placement),
          child: _OriginTransition(animation: animation, placement: placement, child: menu),
        ),
      ),
    );
  }
}

/// Where the menu sits relative to its anchor, and the point (inside or just outside the menu) it grows from.
@immutable
class OriginMenuPlacement {
  const OriginMenuPlacement({required this.anchor, required this.alignEnd, required this.below, required this.screen});

  final Rect anchor;

  /// The menu's right edge lines up with the anchor's right edge (anchor in the right half of the screen).
  final bool alignEnd;

  /// The menu opens below the anchor (there is more room below than above).
  final bool below;
  final Size screen;

  static const gap = 4.0;
  static const margin = 8.0;

  static OriginMenuPlacement resolve({
    required Rect anchor,
    required Size screen,
    EdgeInsets padding = EdgeInsets.zero,
  }) {
    final roomBelow = screen.height - padding.bottom - anchor.bottom;
    final roomAbove = anchor.top - padding.top;
    return OriginMenuPlacement(
      anchor: anchor,
      alignEnd: anchor.center.dx > screen.width / 2,
      below: roomBelow >= roomAbove,
      screen: screen,
    );
  }

  /// Top-left of a menu of [size], kept on screen.
  Offset position(Size size) {
    final x = alignEnd ? anchor.right - size.width : anchor.left;
    final y = below ? anchor.bottom + gap : anchor.top - gap - size.height;
    return Offset(
      x.clamp(margin, math.max(margin, screen.width - size.width - margin)),
      y.clamp(margin, math.max(margin, screen.height - size.height - margin)),
    );
  }

  /// The anchor's centre in the menu's own coordinates: the transform origin.
  Offset originIn(Size size) => anchor.center - position(size);

  @override
  bool operator ==(Object other) =>
      other is OriginMenuPlacement &&
      other.anchor == anchor &&
      other.alignEnd == alignEnd &&
      other.below == below &&
      other.screen == screen;

  @override
  int get hashCode => Object.hash(anchor, alignEnd, below, screen);
}

class _MenuLayout extends SingleChildLayoutDelegate {
  _MenuLayout(this.placement);
  final OriginMenuPlacement placement;

  @override
  BoxConstraints getConstraintsForChild(BoxConstraints constraints) =>
      BoxConstraints.loose(constraints.biggest).deflate(const EdgeInsets.all(OriginMenuPlacement.margin));

  @override
  Offset getPositionForChild(Size size, Size childSize) => placement.position(childSize);

  @override
  bool shouldRelayout(_MenuLayout old) => old.placement != placement;
}

/// Scales the menu up from the anchor's centre while fading it in. Paint-only (transform and opacity).
class _OriginTransition extends StatelessWidget {
  const _OriginTransition({required this.animation, required this.placement, required this.child});

  final Animation<double> animation;
  final OriginMenuPlacement placement;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final reduce = reduceMotionOf(context);
    final opacity = CurvedAnimation(parent: animation, curve: const Interval(0, 0.6), reverseCurve: Curves.linear);
    if (reduce) return FadeTransition(opacity: opacity, child: child);
    final scale = CurvedAnimation(parent: animation, curve: MotionCurves.emphasized, reverseCurve: MotionCurves.exit);
    return FadeTransition(
      opacity: opacity,
      child: AnimatedBuilder(
        animation: scale,
        child: child,
        builder: (context, child) => _OriginScale(scale: 0.6 + 0.4 * scale.value, placement: placement, child: child),
      ),
    );
  }
}

/// Applies the scale about the anchor once the menu's size is known (needs layout, so it is a render object).
class _OriginScale extends SingleChildRenderObjectWidget {
  const _OriginScale({required this.scale, required this.placement, required super.child});
  final double scale;
  final OriginMenuPlacement placement;

  @override
  RenderObject createRenderObject(BuildContext context) => _RenderOriginScale(scale, placement);

  @override
  void updateRenderObject(BuildContext context, _RenderOriginScale renderObject) {
    renderObject
      ..scale = scale
      ..placement = placement;
  }
}

class _RenderOriginScale extends RenderProxyBox {
  _RenderOriginScale(this._scale, this._placement);

  double _scale;
  set scale(double v) {
    if (v == _scale) return;
    _scale = v;
    markNeedsPaint();
  }

  OriginMenuPlacement _placement;
  set placement(OriginMenuPlacement v) {
    if (v == _placement) return;
    _placement = v;
    markNeedsPaint();
  }

  Matrix4 get _transform {
    final o = _placement.originIn(size);
    return Matrix4.identity()
      ..translateByDouble(o.dx, o.dy, 0, 1)
      ..scaleByDouble(_scale, _scale, 1, 1)
      ..translateByDouble(-o.dx, -o.dy, 0, 1);
  }

  @override
  bool hitTestChildren(BoxHitTestResult result, {required Offset position}) => result.addWithPaintTransform(
    transform: _transform,
    position: position,
    hitTest: (result, position) => super.hitTestChildren(result, position: position),
  );

  @override
  void paint(PaintingContext context, Offset offset) {
    if (child == null) return;
    layer = context.pushTransform(
      needsCompositing,
      offset,
      _transform,
      super.paint,
      oldLayer: layer as TransformLayer?,
    );
  }

  @override
  void applyPaintTransform(RenderBox child, Matrix4 transform) => transform.multiply(_transform);
}
