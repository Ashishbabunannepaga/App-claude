import 'package:flutter/widgets.dart';
import 'package:go_router/go_router.dart';

/// Opens a policy that was just added. The add flow (upload, processing, verify) is replaced, and the policy opens
/// on top of Home, so its back arrow and the Android back button lead home. A bare go('/policy/…') would leave the
/// policy as the only screen: no back arrow, and Android's back button closes the app.
void openAddedPolicy(BuildContext context, String policyId) {
  final router = GoRouter.of(context);
  router.go('/');
  router.push('/policy/$policyId');
}
