import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:insureiq/core/utils/navigation.dart';

void main() {
  testWidgets('a newly added policy opens over Home, so back leads home', (tester) async {
    final router = GoRouter(
      initialLocation: '/add',
      routes: [
        GoRoute(
          path: '/',
          builder: (_, _) => const Scaffold(body: Text('HOME')),
        ),
        GoRoute(
          path: '/add',
          builder: (context, _) => Scaffold(
            body: TextButton(onPressed: () => openAddedPolicy(context, 'p1'), child: const Text('SAVE')),
          ),
        ),
        GoRoute(
          path: '/policy/:id',
          builder: (_, s) => Scaffold(appBar: AppBar(), body: Text('POLICY ${s.pathParameters['id']}')),
        ),
      ],
    );
    await tester.pumpWidget(MaterialApp.router(routerConfig: router));
    await tester.tap(find.text('SAVE'));
    await tester.pumpAndSettle();
    expect(find.text('POLICY p1'), findsOneWidget);
    expect(find.byType(BackButton), findsOneWidget);
    expect(router.canPop(), isTrue);
    await tester.tap(find.byType(BackButton));
    await tester.pumpAndSettle();
    expect(find.text('HOME'), findsOneWidget);
  });
}
