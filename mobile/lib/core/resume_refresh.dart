import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../features/account/data/account_repository.dart';
import '../features/auth/data/auth_controller.dart';
import '../features/gmc/gmc_repository.dart';
import '../features/policy/data/policy_repository.dart';

/// Keeps the app current without a manual pull-to-refresh: when it comes back to the foreground after a
/// while, it re-reads the profile (AI consent can change on another device), policies, cover and badges.
class ResumeRefresh extends ConsumerStatefulWidget {
  const ResumeRefresh({super.key, required this.child, this.minAway = const Duration(seconds: 30)});
  final Widget child;
  final Duration minAway;

  @override
  ConsumerState<ResumeRefresh> createState() => _ResumeRefreshState();
}

class _ResumeRefreshState extends ConsumerState<ResumeRefresh> with WidgetsBindingObserver {
  DateTime? _leftAt;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused || state == AppLifecycleState.hidden) {
      _leftAt ??= DateTime.now();
    } else if (state == AppLifecycleState.resumed) {
      final left = _leftAt;
      _leftAt = null;
      if (left != null && DateTime.now().difference(left) >= widget.minAway) refreshAll();
    }
  }

  void refreshAll() {
    if (ref.read(authControllerProvider).status != AuthStatus.signedIn) return;
    ref.read(authControllerProvider.notifier).refreshUser();
    ref.invalidate(policiesProvider);
    ref.invalidate(portfolioProvider);
    ref.invalidate(insightsProvider);
    ref.invalidate(consolidatedProvider);
    ref.invalidate(coverStatusProvider);
    ref.invalidate(unreadCountProvider);
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
