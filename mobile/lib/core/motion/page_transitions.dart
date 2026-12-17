import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';

import 'motion_tokens.dart';

/// The app's page transitions, per platform.
///
/// Every route goes through go_router's default [MaterialPage], which asks the theme for its transition, so one
/// entry here covers all screens without wrapping each route in a custom page.
///
/// - Android, web, Windows, Linux: [CalmPageTransitionsBuilder] (a short fade with a 10 px drift).
/// - iOS, macOS: the platform's own slide, which is what makes the edge swipe-back gesture feel native.
const appPageTransitions = PageTransitionsTheme(
  builders: {
    TargetPlatform.android: CalmPageTransitionsBuilder(),
    TargetPlatform.fuchsia: CalmPageTransitionsBuilder(),
    TargetPlatform.linux: CalmPageTransitionsBuilder(),
    TargetPlatform.windows: CalmPageTransitionsBuilder(),
    TargetPlatform.iOS: CupertinoPageTransitionsBuilder(),
    TargetPlatform.macOS: CupertinoPageTransitionsBuilder(),
  },
);

/// A quiet, fast page transition: the new page fades in while drifting [MotionDistances.page] px from the right,
/// and the page below drifts [MotionDistances.pageUnder] px the other way. Going back runs the same motion in
/// reverse, a little quicker and moving from the very first frame, so back never feels like it lags.
///
/// Android's predictive back gesture keeps the system's own shared-element animation: while a back swipe is in
/// progress this builder hands the route to [PredictiveBackPageTransitionsBuilder], exactly as the framework's
/// default would. With reduced motion the pages only cross-fade, over the first half of the duration.
class CalmPageTransitionsBuilder extends PageTransitionsBuilder {
  const CalmPageTransitionsBuilder();

  static const _predictiveBack = PredictiveBackPageTransitionsBuilder();

  @override
  Duration get transitionDuration => MotionDurations.page;

  @override
  Duration get reverseTransitionDuration => MotionDurations.pageReverse;

  @override
  Widget buildTransitions<T>(
    PageRoute<T> route,
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) {
    final calm = CalmPageTransition(animation: animation, secondaryAnimation: secondaryAnimation, child: child);
    if (Theme.of(context).platform != TargetPlatform.android) return calm;

    // The predictive-back builder listens for the system back gesture. Outside a gesture it would play its own
    // fade, so it gets settled animations (a no-op) and the calm transition does the work; during a gesture it
    // gets the real ones and the calm transition steps aside.
    final gesture = route.popGestureInProgress;
    return _predictiveBack.buildTransitions(
      route,
      context,
      gesture ? animation : kAlwaysCompleteAnimation,
      gesture ? secondaryAnimation : kAlwaysDismissedAnimation,
      gesture ? CalmPageTransition.idle(child: child) : calm,
    );
  }
}

/// The calm transition itself, usable outside the theme (e.g. a custom route).
class CalmPageTransition extends StatelessWidget {
  const CalmPageTransition({super.key, required this.animation, required this.secondaryAnimation, required this.child});

  /// Same widget shape, no motion: keeps the page's element tree stable when the transition switches off.
  const CalmPageTransition.idle({super.key, required this.child})
    : animation = kAlwaysCompleteAnimation,
      secondaryAnimation = kAlwaysDismissedAnimation;

  final Animation<double> animation;
  final Animation<double> secondaryAnimation;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final reduce = reduceMotionOf(context);
    // The fade is short and plain; the drift carries the feel. Arriving, the page is opaque by 45% of the way (so
    // the two pages overlap only briefly); leaving, it is gone by 65%.
    final opacity = DirectionalCurveAnimation(
      parent: animation,
      forward: reduce ? const Interval(0, 0.5) : const Interval(0, 0.45, curve: Curves.easeOut),
      reverse: reduce ? const Interval(0.5, 1) : const Interval(0.35, 1, curve: Curves.easeIn),
    );
    final faded = FadeTransition(opacity: opacity, child: child);
    if (reduce) return faded;

    final enter = DirectionalCurveAnimation(
      parent: animation,
      forward: MotionCurves.emphasized,
      reverse: MotionCurves.exit,
    );
    final under = DirectionalCurveAnimation(
      parent: secondaryAnimation,
      forward: MotionCurves.emphasized,
      reverse: MotionCurves.exit,
    );
    final rtl = Directionality.of(context) == TextDirection.rtl;
    return AnimatedBuilder(
      animation: Listenable.merge([enter, under]),
      child: faded,
      builder: (context, page) {
        final dx = (1 - enter.value) * MotionDistances.page - under.value * MotionDistances.pageUnder;
        return Transform.translate(offset: Offset(rtl ? -dx : dx, 0), child: page);
      },
    );
  }
}

/// [parent] run through [forward] while it plays forward and [reverse] while it plays back, so arriving and
/// leaving can have different feel. Holds no listeners of its own (they go straight to [parent]), so creating one
/// per build is free and nothing needs disposing.
class DirectionalCurveAnimation extends Animation<double> with AnimationWithParentMixin<double> {
  DirectionalCurveAnimation({required this.parent, required this.forward, Curve? reverse})
    : reverse = reverse ?? forward;

  @override
  final Animation<double> parent;
  final Curve forward;
  final Curve reverse;

  @override
  double get value {
    final t = parent.value.clamp(0.0, 1.0);
    final curve = parent.status == AnimationStatus.reverse ? reverse : forward;
    return curve.transform(t);
  }
}
