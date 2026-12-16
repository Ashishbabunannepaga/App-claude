import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/core/motion/motion_tokens.dart';
import 'package:insureiq/core/motion/widgets/glide_choice_chips.dart';
import 'package:insureiq/core/motion/widgets/hold_to_confirm_button.dart';
import 'package:insureiq/core/motion/widgets/origin_menu.dart';
import 'package:insureiq/core/motion/widgets/progress_button.dart';
import 'package:insureiq/core/motion/widgets/skeleton_handoff.dart';
import 'package:insureiq/core/motion/widgets/squash_switch.dart';
import 'package:insureiq/core/ui/skeleton.dart';

/// Hosts [child] in a plain Material app, with or without the platform's reduced-motion setting.
Widget _host(Widget child, {bool reduce = false}) => MaterialApp(
  builder: (context, app) => MediaQuery(
    data: MediaQuery.of(context).copyWith(disableAnimations: reduce),
    child: app!,
  ),
  home: Scaffold(body: Center(child: child)),
);

const _hold = MotionDurations.hold;
Duration _part(double f) => _hold * f;

void main() {
  group('HoldToConfirmButton', () {
    Future<List<int>> pumpButton(WidgetTester tester, {bool reduce = false}) async {
      final confirmed = <int>[];
      await tester.pumpWidget(
        _host(
          HoldToConfirmButton(key: const Key('hold'), label: 'Delete', onConfirmed: () => confirmed.add(1)),
          reduce: reduce,
        ),
      );
      return confirmed;
    }

    testWidgets('confirms once the hold lasts the full duration', (tester) async {
      final confirmed = await pumpButton(tester);
      final gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.5));
      expect(confirmed, isEmpty, reason: 'half a hold is not a confirmation');
      await tester.pump(_part(0.7));
      expect(confirmed, [1]);
      await gesture.up();
      await tester.pumpAndSettle();
      expect(confirmed, [1], reason: 'fires exactly once');
    });

    testWidgets('a tap or an early release does not confirm, and the fill drains back', (tester) async {
      final confirmed = await pumpButton(tester);
      await tester.tap(find.byKey(const Key('hold')));
      await tester.pumpAndSettle();
      expect(confirmed, isEmpty);

      var gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.6));
      await gesture.up();
      await tester.pumpAndSettle(); // drained to empty
      gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.7));
      expect(confirmed, isEmpty, reason: 'the second hold starts from empty, not from 60%');
      await tester.pump(_part(0.4));
      expect(confirmed, [1]);
      await gesture.up();
    });

    testWidgets('dragging off the button cancels the hold', (tester) async {
      final confirmed = await pumpButton(tester);
      final gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.3));
      await gesture.moveBy(const Offset(0, 120));
      await tester.pump(_part(1.2));
      expect(confirmed, isEmpty);
      await gesture.up();
    });

    testWidgets('the drain is gradual with motion on', (tester) async {
      final confirmed = await pumpButton(tester);
      var gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.5));
      await gesture.up();
      await tester.pump(const Duration(milliseconds: 16)); // barely started draining
      gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.7));
      expect(confirmed, [1], reason: 'most of the earlier fill was still there');
      await gesture.up();
    });

    testWidgets('reduced motion: the fill empties instantly on release', (tester) async {
      final confirmed = await pumpButton(tester, reduce: true);
      var gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.5));
      await gesture.up();
      await tester.pump(const Duration(milliseconds: 16));
      gesture = await tester.startGesture(tester.getCenter(find.byKey(const Key('hold'))));
      await tester.pump();
      await tester.pump(_part(0.7));
      expect(confirmed, isEmpty, reason: 'nothing was left to resume from');
      await tester.pump(_part(0.4));
      expect(confirmed, [1], reason: 'holding still works with reduced motion');
      await gesture.up();
      expect(tester.takeException(), isNull);
    });

    testWidgets('keyboard: holding Space confirms, an early key-up does not', (tester) async {
      final confirmed = await pumpButton(tester);
      Focus.of(tester.element(find.text('Delete').first)).requestFocus();
      await tester.pump();

      await tester.sendKeyDownEvent(LogicalKeyboardKey.space);
      await tester.pump();
      await tester.pump(_part(0.4));
      await tester.sendKeyUpEvent(LogicalKeyboardKey.space);
      await tester.pumpAndSettle();
      expect(confirmed, isEmpty);

      await tester.sendKeyDownEvent(LogicalKeyboardKey.enter);
      await tester.pump();
      await tester.pump(_part(1.1));
      expect(confirmed, [1]);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.enter);
    });

    testWidgets('screen readers get a labelled button whose activation confirms', (tester) async {
      final handle = tester.ensureSemantics();
      final confirmed = await pumpButton(tester);
      expect(
        tester.getSemantics(find.byKey(const Key('hold'))),
        isSemantics(
          label: 'Delete',
          isButton: true,
          hasEnabledState: true,
          isEnabled: true,
          isFocusable: true,
          hasTapAction: true,
          hasLongPressAction: true,
          hasFocusAction: true,
        ),
      );
      tester.semantics.tap(find.semantics.byLabel('Delete'));
      await tester.pump();
      expect(confirmed, [1]);
      handle.dispose();
    });
  });

  testWidgets('in a confirm dialog: a tap keeps the dialog, a hold confirms it', (tester) async {
    bool? result;
    await tester.pumpWidget(
      _host(
        Builder(
          builder: (context) => TextButton(
            onPressed: () async => result = await showDialog<bool>(
              context: context,
              builder: (c) => AlertDialog(
                title: const Text('Delete this policy?'),
                content: const HoldToConfirmDialogBody(message: 'It will be gone.', hint: 'Press and hold'),
                actions: [
                  TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
                  HoldToConfirmButton(label: 'Delete', onConfirmed: () => Navigator.pop(c, true)),
                ],
              ),
            ),
            child: const Text('open'),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete').first);
    await tester.pumpAndSettle();
    expect(find.text('Delete this policy?'), findsOneWidget, reason: 'a tap alone does not delete');

    final gesture = await tester.startGesture(tester.getCenter(find.text('Delete').first));
    await tester.pump();
    await tester.pump(_part(1.2));
    await gesture.up();
    await tester.pumpAndSettle();
    expect(result, isTrue);
    expect(find.text('Delete this policy?'), findsNothing);
  });

  group('SquashSwitch', () {
    SquashSwitchPainter painter(WidgetTester tester) =>
        tester
                .widget<CustomPaint>(find.descendant(of: find.byType(SquashSwitch), matching: find.byType(CustomPaint)))
                .painter!
            as SquashSwitchPainter;

    Widget tile(bool value, ValueChanged<bool> onChanged, {bool reduce = false}) => _host(
      SizedBox(
        width: 360,
        child: MotionSwitchTile(value: value, onChanged: onChanged, title: const Text('Renewal reminders')),
      ),
      reduce: reduce,
    );

    testWidgets('the row toggles and reads as one switch', (tester) async {
      final handle = tester.ensureSemantics();
      final changes = <bool>[];
      await tester.pumpWidget(tile(false, changes.add));
      expect(
        tester.getSemantics(find.byType(MotionSwitchTile)),
        isSemantics(
          label: 'Renewal reminders',
          hasToggledState: true,
          isToggled: false,
          hasEnabledState: true,
          isEnabled: true,
          isFocusable: true,
          hasTapAction: true,
          hasFocusAction: true,
        ),
      );
      await tester.tap(find.text('Renewal reminders'));
      expect(changes, [true]);
      handle.dispose();
    });

    testWidgets('the knob springs across and stretches only while moving', (tester) async {
      await tester.pumpWidget(tile(false, (_) {}));
      await tester.pumpWidget(tile(true, (_) {}));
      await tester.pump(const Duration(milliseconds: 40));
      final moving = painter(tester).animation;
      expect(moving.value, inExclusiveRange(0, 1));
      expect(SquashSwitchPainter.stretchFor(moving.velocity), greaterThan(0));
      await tester.pumpAndSettle();
      expect(painter(tester).animation.value, closeTo(1, 0.01));
      expect(SquashSwitchPainter.stretchFor(painter(tester).animation.velocity), 0, reason: 'lands round');
    });

    testWidgets('reduced motion: the knob jumps', (tester) async {
      await tester.pumpWidget(tile(false, (_) {}, reduce: true));
      await tester.pumpWidget(tile(true, (_) {}, reduce: true));
      expect(painter(tester).animation.value, 1);
      expect(tester.hasRunningAnimations, isFalse);
    });

    test('stretch grows with speed in either direction and is capped', () {
      expect(SquashSwitchPainter.stretchFor(0), 0);
      expect(SquashSwitchPainter.stretchFor(5), SquashSwitchPainter.stretchFor(-5));
      expect(SquashSwitchPainter.stretchFor(5), greaterThan(SquashSwitchPainter.stretchFor(2)));
      expect(SquashSwitchPainter.stretchFor(1000), 14);
    });
  });

  group('GlideChoiceChips', () {
    test('the leading edge moves first, the trailing edge catches up', () {
      const a = Rect.fromLTWH(0, 0, 60, 36);
      const b = Rect.fromLTWH(200, 0, 80, 36);
      final right = GlidePillPainter.pillRect(a, b, 0.3);
      expect(right.right - a.right, greaterThan(right.left - a.left), reason: 'moving right: right edge leads');
      final left = GlidePillPainter.pillRect(b, a, 0.3);
      expect(b.left - left.left, greaterThan(b.right - left.right), reason: 'moving left: left edge leads');
      expect(GlidePillPainter.pillRect(a, b, 0), a);
      expect(GlidePillPainter.pillRect(a, b, 1), b);
    });

    testWidgets('chips are selectable buttons and report the choice', (tester) async {
      final handle = tester.ensureSemantics();
      String? picked;
      await tester.pumpWidget(
        _host(
          GlideChoiceChips<String?>(
            values: const [null, 'health', 'life'],
            selected: null,
            labelOf: (v) => v ?? 'All',
            onSelected: (v) => picked = v,
          ),
        ),
      );
      await tester.pump();
      expect(
        tester.getSemantics(find.text('All')),
        isSemantics(
          label: 'All',
          isButton: true,
          hasSelectedState: true,
          isSelected: true,
          isInMutuallyExclusiveGroup: true,
          isFocusable: true,
          hasTapAction: true,
          hasFocusAction: true,
        ),
      );
      await tester.tap(find.text('life'));
      expect(picked, 'life');
      expect(tester.getSize(find.ancestor(of: find.text('life'), matching: find.byType(InkWell))).height, 48);
      handle.dispose();
    });

    testWidgets('reduced motion: the pill moves at once', (tester) async {
      Widget row(String sel) => _host(
        GlideChoiceChips<String>(values: const ['a', 'b'], selected: sel, labelOf: (v) => v, onSelected: (_) {}),
        reduce: true,
      );
      await tester.pumpWidget(row('a'));
      await tester.pump();
      await tester.pumpWidget(row('b'));
      expect(tester.hasRunningAnimations, isFalse);
    });
  });

  group('SkeletonHandoff', () {
    testWidgets('sweeps from the skeleton to the content and keeps the content state', (tester) async {
      var inits = 0;
      Widget page(bool loading) => _host(
        SizedBox(
          width: 300,
          height: 400,
          child: SkeletonHandoff(
            loading: loading,
            child: loading ? const PageSkeleton() : _Counted(onInit: () => inits++),
          ),
        ),
      );
      await tester.pumpWidget(page(true));
      await tester.pumpWidget(page(false));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('content'), findsOneWidget);
      expect(find.byType(PageSkeleton), findsOneWidget, reason: 'the skeleton is still being swept away');
      await tester.pumpAndSettle();
      expect(find.byType(PageSkeleton), findsNothing);
      expect(find.text('content'), findsOneWidget);
      expect(inits, 1, reason: 'the content was not rebuilt from scratch when the overlay went');
    });

    testWidgets('reduced motion: instant swap', (tester) async {
      Widget page(bool loading) => _host(
        SizedBox(
          width: 300,
          height: 400,
          child: SkeletonHandoff(loading: loading, child: loading ? const PageSkeleton() : const Text('content')),
        ),
        reduce: true,
      );
      await tester.pumpWidget(page(true));
      await tester.pumpWidget(page(false));
      expect(find.byType(PageSkeleton), findsNothing);
      expect(find.text('content'), findsOneWidget);
    });

    test('the two masks meet at the sweeping edge', () {
      expect(handoffGradient(0, reveal: true).stops, [0, 0, 0, 1]);
      expect(handoffGradient(1, reveal: true).stops, [0, 1, 1, 1]);
      final mid = handoffGradient(0.5, reveal: false);
      expect(mid.stops, handoffGradient(0.5, reveal: true).stops);
      expect(mid.colors.first.a, 0);
    });
  });

  group('OriginMenuButton', () {
    Widget menu(ValueChanged<String> onSelected, {bool reduce = false}) => MaterialApp(
      builder: (context, app) => MediaQuery(
        data: MediaQuery.of(context).copyWith(disableAnimations: reduce),
        child: app!,
      ),
      home: Scaffold(
        appBar: AppBar(
          actions: [
            OriginMenuButton<String>(
              onSelected: onSelected,
              itemBuilder: (_) => const [
                PopupMenuItem(value: 'edit', child: Text('Edit details')),
                PopupMenuItem(value: 'delete', child: Text('Delete policy')),
              ],
            ),
          ],
        ),
      ),
    );

    testWidgets('opens from the button, picks an item, and closes', (tester) async {
      final picked = <String>[];
      await tester.pumpWidget(menu(picked.add));
      await tester.tap(find.byTooltip('Show menu'));
      await tester.pumpAndSettle();
      final button = tester.getRect(find.byTooltip('Show menu'));
      final item = tester.getRect(find.text('Edit details'));
      expect(item.top, greaterThan(button.bottom - 1), reason: 'opens below its button');
      expect(item.right, lessThanOrEqualTo(button.right + 1), reason: 'lines up with the button on the right');
      await tester.tap(find.text('Delete policy'));
      await tester.pumpAndSettle();
      expect(picked, ['delete']);
      expect(find.text('Edit details'), findsNothing);
    });

    testWidgets('Escape and the barrier dismiss it without a choice', (tester) async {
      final picked = <String>[];
      await tester.pumpWidget(menu(picked.add, reduce: true));
      await tester.tap(find.byTooltip('Show menu'));
      await tester.pumpAndSettle();
      expect(find.text('Edit details'), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.text('Edit details'), findsNothing);

      await tester.tap(find.byTooltip('Show menu'));
      await tester.pumpAndSettle();
      await tester.tapAt(const Offset(20, 500));
      await tester.pumpAndSettle();
      expect(find.text('Edit details'), findsNothing);
      expect(picked, isEmpty);
    });

    test('placement grows from the anchor and stays on screen', () {
      const screen = Size(360, 800);
      final p = OriginMenuPlacement.resolve(anchor: const Rect.fromLTWH(300, 40, 48, 48), screen: screen);
      expect(p.alignEnd, isTrue);
      expect(p.below, isTrue);
      const size = Size(200, 150);
      expect(p.position(size), const Offset(148, 92));
      expect(p.originIn(size), const Offset(176, -28), reason: 'the button centre, just above the menu');
      final low = OriginMenuPlacement.resolve(anchor: const Rect.fromLTWH(4, 740, 48, 48), screen: screen);
      expect(low.below, isFalse);
      expect(low.position(size).dx, OriginMenuPlacement.margin);
    });
  });

  group('ProgressButton', () {
    testWidgets('keeps its label for screen readers and its colour while busy', (tester) async {
      Widget button(bool busy, {bool reduce = false}) => _host(
        SizedBox(
          width: 300,
          child: ProgressButton(
            buttonKey: const Key('submit'),
            busy: busy,
            onPressed: busy ? null : () {},
            child: const Text('Fetch my cover'),
          ),
        ),
        reduce: reduce,
      );
      Color? background() => tester
          .widget<FilledButton>(find.byKey(const Key('submit')))
          .style!
          .backgroundColor!
          .resolve({WidgetState.disabled});
      await tester.pumpWidget(button(false));
      await tester.pumpWidget(button(true));
      final primary = Theme.of(tester.element(find.byKey(const Key('submit')))).colorScheme.primary;
      expect(background(), primary, reason: 'no grey flash on the frame busy starts, before the phase moves');
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Fetch my cover'), findsOneWidget);
      expect(tester.hasRunningAnimations, isTrue, reason: 'the band keeps sweeping');
      final ctx = tester.element(find.byKey(const Key('submit')));
      final bg = tester.widget<FilledButton>(find.byKey(const Key('submit'))).style!.backgroundColor!.resolve({
        WidgetState.disabled,
      });
      expect(bg, Theme.of(ctx).colorScheme.primary, reason: 'disabled while busy, but not greyed out');

      await tester.pumpWidget(button(false));
      await tester.pumpAndSettle();
      expect(tester.hasRunningAnimations, isFalse);

      await tester.pumpWidget(button(false, reduce: true));
      await tester.pumpWidget(button(true, reduce: true));
      await tester.pump(const Duration(milliseconds: 500)); // let the button's own colour change finish
      expect(tester.hasRunningAnimations, isFalse, reason: 'no sweeping band with reduced motion');
    });
  });
}

class _Counted extends StatefulWidget {
  const _Counted({required this.onInit});
  final VoidCallback onInit;

  @override
  State<_Counted> createState() => _CountedState();
}

class _CountedState extends State<_Counted> {
  @override
  void initState() {
    super.initState();
    widget.onInit();
  }

  @override
  Widget build(BuildContext context) => const Text('content');
}
