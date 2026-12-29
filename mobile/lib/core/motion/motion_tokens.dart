import 'package:flutter/widgets.dart';

/// Shared motion language for the app: every animated primitive in `core/motion/widgets` reads its timing here,
/// so the whole app moves with one rhythm instead of each screen picking its own numbers.
abstract final class MotionDurations {
  /// Press feedback, small colour changes.
  static const quick = Duration(milliseconds: 120);

  /// Menus opening, the tab pill gliding.
  static const short = Duration(milliseconds: 220);

  /// Larger reveals (skeleton handoff), the progress button's finishing sweep.
  static const medium = Duration(milliseconds: 360);

  /// Skeleton handoff sweep across a whole page.
  static const reveal = Duration(milliseconds: 560);

  /// How long a destructive action must be held before it fires.
  static const hold = Duration(milliseconds: 1200);

  /// How quickly an unfinished hold drains back to empty.
  static const drain = Duration(milliseconds: 320);

  /// One pass of the indeterminate progress sweep.
  static const sweep = Duration(milliseconds: 1100);

  /// A page arriving (route push). Short enough that data never waits on it.
  static const page = Duration(milliseconds: 240);

  /// A page leaving (route pop): a little quicker than arriving, so going back feels immediate.
  static const pageReverse = Duration(milliseconds: 200);

  /// The e-card turning over to face the user the first time it shows.
  static const cardTurn = Duration(milliseconds: 820);

  /// Delay between consecutive e-cards turning in, so a family's cards don't move as one block.
  static const cardTurnStagger = Duration(milliseconds: 90);
}

abstract final class MotionCurves {
  /// Default for things arriving on screen.
  static const standard = Curves.easeOutCubic;

  /// Material 3 "emphasized decelerate": fast start, long soft landing.
  static const emphasized = Cubic(0.05, 0.7, 0.1, 1.0);

  /// Things leaving the screen.
  static const exit = Cubic(0.3, 0.0, 0.8, 0.15);

  /// The leading edge of a gliding pill: gets going immediately.
  static const leadingEdge = Interval(0.0, 0.75, curve: Cubic(0.2, 0.0, 0.0, 1.0));

  /// The trailing edge of a gliding pill: waits a beat, then catches up.
  static const trailingEdge = Interval(0.2, 1.0, curve: Cubic(0.4, 0.0, 0.2, 1.0));

  /// The e-card's turn: a quick first half, then a long settle with a hair of overshoot (under 2 degrees),
  /// like a card set down on a desk.
  static const cardTurn = Cubic(0.2, 0.85, 0.25, 1.06);
}

abstract final class MotionDistances {
  /// How far a page travels as it arrives; the page below drifts back by [pageUnder].
  static const page = 10.0;
  static const pageUnder = 6.0;

  /// Perspective for 3D turns: the m[3][2] entry of the transform (smaller = flatter).
  static const perspective = 0.0008;

  /// Largest hover tilt of the e-card under a mouse pointer, in radians (about 4 degrees).
  static const maxTilt = 0.07;
}

abstract final class MotionSprings {
  /// The switch thumb: quick with a small, single overshoot.
  static const toggle = SpringDescription(mass: 1, stiffness: 520, damping: 30);
}

/// True when the platform asks for reduced motion. Every primitive falls back to an instant change (or a plain
/// fade) in that case; none of them loses any function.
bool reduceMotionOf(BuildContext context) => MediaQuery.maybeDisableAnimationsOf(context) ?? false;
