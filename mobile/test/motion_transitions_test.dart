import 'dart:math' as math;

import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:insureiq/app/router.dart';
import 'package:insureiq/core/security/app_lock.dart';
import 'package:insureiq/features/auth/data/auth_controller.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:insureiq/app/theme/app_theme.dart';
import 'package:insureiq/core/motion/motion_tokens.dart';
import 'package:insureiq/core/motion/page_transitions.dart';
import 'package:insureiq/core/motion/widgets/turn_in_card.dart';

/// A two-page app on the real theme: "First" with a button that pushes "Second".
Widget _pages({bool reduce = false, TargetPlatform platform = TargetPlatform.android}) => MaterialApp(
  theme: AppTheme.light().copyWith(platform: platform),
  builder: (context, app) => MediaQuery(
    data: MediaQuery.of(context).copyWith(disableAnimations: reduce),
    child: app!,
  ),
  home: Builder(
    builder: (context) => Scaffold(
      body: Center(
        child: TextButton(
          onPressed: () => Navigator.of(context).push(
            MaterialPageRoute<void>(
              builder: (_) => const Scaffold(body: Center(child: Text('Second'))),
            ),
          ),
          child: const Text('First'),
        ),
      ),
    ),
  ),
);

/// The calm transition wrapping the page that shows [text].
CalmPageTransition _transitionOf(WidgetTester tester, String text) => tester.widget<CalmPageTransition>(
  find.ancestor(of: find.text(text), matching: find.byType(CalmPageTransition)).first,
);

/// The opacity the calm transition gives the page that shows [text].
double _opacityOf(WidgetTester tester, String text) => tester
    .widget<FadeTransition>(
      find
          .descendant(
            of: find.ancestor(of: find.text(text), matching: find.byType(CalmPageTransition)).first,
            matching: find.byType(FadeTransition),
          )
          .first,
    )
    .opacity
    .value;

double _dxOf(WidgetTester tester, String text) => tester.getTopLeft(find.text(text)).dx;

Future<void> _backGesture(WidgetTester tester, String method, [double progress = 0]) async {
  final message = const StandardMethodCodec().encodeMethodCall(
    MethodCall(
      method,
      method == 'commitBackGesture' || method == 'cancelBackGesture'
          ? null
          : <String, Object?>{
              'touchOffset': <double>[5, 300],
              'progress': progress,
              'swipeEdge': 0,
            },
    ),
  );
  await tester.binding.defaultBinaryMessenger.handlePlatformMessage('flutter/backgesture', message, (_) {});
}

class _SignedOut extends AuthController {
  @override
  AuthState build() => const AuthState(AuthStatus.signedOut);
}

/// Every GoRoute / ShellRoute in [routes], depth first.
Iterable<RouteBase> _all(List<RouteBase> routes) sync* {
  for (final r in routes) {
    yield r;
    if (r is StatefulShellRoute) {
      for (final b in r.branches) {
        yield* _all(b.routes);
      }
    } else {
      yield* _all(r.routes);
    }
  }
}

void main() {
  test('every app route has its own page builder (go_router would otherwise fall back to no transition)', () async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final container = ProviderContainer(
      overrides: [sharedPrefsProvider.overrideWithValue(prefs), authControllerProvider.overrideWith(_SignedOut.new)],
    );
    addTearDown(container.dispose);
    final routes = _all(container.read(routerProvider).configuration.routes).toList();
    expect(routes, isNotEmpty);
    for (final r in routes) {
      switch (r) {
        case GoRoute(:final path, :final builder, :final pageBuilder, :final redirect):
          // A pure redirect has nothing to show.
          if (redirect != null && builder == null && pageBuilder == null) continue;
          expect(pageBuilder, isNotNull, reason: path);
          expect(builder, isNull, reason: path);
        case StatefulShellRoute(:final pageBuilder):
          expect(pageBuilder, isNotNull);
        default:
      }
    }
  });

  group('page transitions', () {
    testWidgets('a pushed page fades in while drifting from the right, then sits still', (tester) async {
      await tester.pumpWidget(_pages());
      await tester.tap(find.text('First'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 40));
      final midOpacity = _opacityOf(tester, 'Second');
      final midX = _dxOf(tester, 'Second');
      expect(midOpacity, inExclusiveRange(0, 1));
      await tester.pumpAndSettle();
      expect(_opacityOf(tester, 'Second'), 1);
      final restX = _dxOf(tester, 'Second');
      expect(midX - restX, inExclusiveRange(0, MotionDistances.page + 0.01));
    });

    testWidgets('it finishes within the page duration and back is quicker', (tester) async {
      await tester.pumpWidget(_pages());
      await tester.tap(find.text('First'));
      await tester.pump();
      await tester.pump(MotionDurations.page);
      expect(_opacityOf(tester, 'Second'), 1);
      expect(find.text('First', skipOffstage: false), findsOneWidget);

      tester.state<NavigatorState>(find.byType(Navigator)).pop();
      await tester.pump();
      await tester.pump(MotionDurations.pageReverse * 0.5);
      expect(_opacityOf(tester, 'Second'), inExclusiveRange(0, 1));
      await tester.pump(MotionDurations.pageReverse * 0.5);
      await tester.pump(const Duration(milliseconds: 1));
      await tester.pump();
      expect(find.text('Second'), findsNothing);
      expect(MotionDurations.pageReverse, lessThan(MotionDurations.page));
    });

    testWidgets('reduced motion only cross-fades, over half the time, with no drift', (tester) async {
      await tester.pumpWidget(_pages(reduce: true));
      await tester.tap(find.text('First'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 40));
      expect(_opacityOf(tester, 'Second'), inExclusiveRange(0, 1));
      final midX = _dxOf(tester, 'Second');
      await tester.pump(MotionDurations.page * 0.5);
      expect(_opacityOf(tester, 'Second'), 1);
      await tester.pumpAndSettle();
      expect(_dxOf(tester, 'Second'), midX);
    });

    testWidgets('iOS keeps the native slide (and with it the edge swipe back)', (tester) async {
      await tester.pumpWidget(_pages(platform: TargetPlatform.iOS));
      await tester.tap(find.text('First'));
      await tester.pumpAndSettle();
      expect(find.byType(CupertinoPageTransition), findsWidgets);
      expect(find.byType(CalmPageTransition), findsNothing);
    });

    testWidgets('Android predictive back hands the page to the system animation and still pops', (tester) async {
      await tester.pumpWidget(_pages());
      await tester.tap(find.text('First'));
      await tester.pumpAndSettle();
      expect(identical(_transitionOf(tester, 'Second').animation, kAlwaysCompleteAnimation), isFalse);

      await _backGesture(tester, 'startBackGesture');
      await _backGesture(tester, 'updateBackGestureProgress', 0.4);
      await tester.pump();
      // While the finger is down the calm transition is idle and the page follows the gesture.
      expect(identical(_transitionOf(tester, 'Second').animation, kAlwaysCompleteAnimation), isTrue);
      expect(find.text('Second'), findsOneWidget);

      await _backGesture(tester, 'commitBackGesture');
      await tester.pumpAndSettle();
      expect(find.text('Second'), findsNothing);
      expect(find.text('First'), findsOneWidget);
    });

    test('arriving and leaving use their own curves', () {
      final c = AnimationController(vsync: const TestVSync(), duration: const Duration(seconds: 1), value: 0.5);
      final a = DirectionalCurveAnimation(parent: c, forward: Curves.easeOut, reverse: Curves.easeIn);
      c.forward(from: 0.5);
      expect(a.value, closeTo(Curves.easeOut.transform(0.5), 1e-9));
      c.reverse(from: 0.5);
      expect(a.value, closeTo(Curves.easeIn.transform(0.5), 1e-9));
      c.dispose();
    });
  });

  group('TurnInCard', () {
    Widget host({bool reduce = false, bool animate = true}) => MaterialApp(
      builder: (context, app) => MediaQuery(
        data: MediaQuery.of(context).copyWith(disableAnimations: reduce),
        child: app!,
      ),
      home: Scaffold(
        body: Center(
          child: SizedBox(
            width: 300,
            child: TurnInCard(
              animate: animate,
              front: Semantics(
                label: 'Front face',
                child: const SizedBox(height: 180, child: Text('front')),
              ),
              back: const ColoredBox(color: Colors.black, child: Text('back')),
            ),
          ),
        ),
      ),
    );

    double frontOpacity(WidgetTester tester) =>
        tester.widget<Opacity>(find.ancestor(of: find.text('front'), matching: find.byType(Opacity)).first).opacity;

    testWidgets('starts facing away, turns over, and lands on the front', (tester) async {
      final semantics = tester.ensureSemantics();
      await tester.pumpWidget(host());
      expect(find.text('back'), findsOneWidget);
      expect(frontOpacity(tester), 0);
      // The back is never in the semantics tree.
      expect(find.bySemanticsLabel(RegExp('back')), findsNothing);
      expect(find.bySemanticsLabel(RegExp('Front face')), findsOneWidget);

      await tester.pump(MotionDurations.cardTurn * 0.6);
      expect(find.text('back'), findsNothing);
      expect(frontOpacity(tester), 1);
      expect(find.bySemanticsLabel(RegExp('Front face')), findsOneWidget);

      await tester.pumpAndSettle();
      expect(find.text('back'), findsNothing);
      final m = tester
          .widget<Transform>(find.ancestor(of: find.text('front'), matching: find.byType(Transform)).first)
          .transform;
      // At rest the card faces straight ahead at full size.
      expect(m.getRotation().entry(0, 0), closeTo(1, 1e-6));
      semantics.dispose();
    });

    testWidgets('reduced motion shows the front at once', (tester) async {
      await tester.pumpWidget(host(reduce: true));
      expect(find.text('back'), findsNothing);
      expect(frontOpacity(tester), 1);
      expect(tester.hasRunningAnimations, isFalse);
    });

    testWidgets('animate: false shows the front at once', (tester) async {
      await tester.pumpWidget(host(animate: false));
      expect(find.text('back'), findsNothing);
      expect(tester.hasRunningAnimations, isFalse);
    });

    testWidgets('a keyed card that already turned does not turn again when rebuilt on the same page', (tester) async {
      Widget page(bool show) => MaterialApp(
        home: Scaffold(
          body: show
              ? const TurnInCard(
                  key: ValueKey('card-1'),
                  front: SizedBox(height: 100, child: Text('front')),
                  back: Text('back'),
                )
              : const SizedBox(),
        ),
      );
      await tester.pumpWidget(page(true));
      expect(find.text('back'), findsOneWidget);
      await tester.pumpAndSettle();
      // Dropped (as a lazy list does off screen) and built again: it shows its front straight away.
      await tester.pumpWidget(page(false));
      await tester.pumpWidget(page(true));
      expect(find.text('back'), findsNothing);
      expect(tester.hasRunningAnimations, isFalse);
    });

    test('turn angle runs from -180 degrees to flat', () {
      expect(turnAngleFor(0), closeTo(-math.pi, 1e-9));
      expect(turnAngleFor(1), 0);
      expect(turnAngleFor(0.5), closeTo(-math.pi / 2, 1e-9));
    });

    test('the turn curve overshoots by under 2 degrees', () {
      var peak = 0.0;
      for (var i = 0; i <= 1000; i++) {
        peak = math.max(peak, MotionCurves.cardTurn.transform(i / 1000));
      }
      expect(peak, greaterThan(1));
      expect((peak - 1) * 180, lessThan(2));
    });

    test('hover tilt is clamped to the maximum on both axes', () {
      expect(tiltFor(0, 0), Offset.zero);
      expect(tiltFor(1, -1), const Offset(MotionDistances.maxTilt, MotionDistances.maxTilt));
      expect(tiltFor(5, 5), const Offset(MotionDistances.maxTilt, -MotionDistances.maxTilt));
    });
  });
}
