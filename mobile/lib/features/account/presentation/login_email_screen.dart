import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../app/theme/app_colors.dart';
import '../../../core/locale.dart';
import '../../../core/network/api_exception.dart';
import '../../auth/data/auth_controller.dart';

/// Adds (or changes) the verified email on the account. With it, the email login fallback opens this same
/// account instead of a new one. The address is only saved once the code emailed to it is entered.
class LoginEmailScreen extends ConsumerStatefulWidget {
  const LoginEmailScreen({super.key});

  @override
  ConsumerState<LoginEmailScreen> createState() => _LoginEmailScreenState();
}

class _LoginEmailScreenState extends ConsumerState<LoginEmailScreen> {
  final _email = TextEditingController();
  final _code = TextEditingController();
  static final _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]{2,}$');

  /// The address the code went to; null until a code is sent.
  String? _sentTo;
  bool _loading = false;
  String? _error;
  int _secondsLeft = 0;
  Timer? _timer;

  @override
  void dispose() {
    _timer?.cancel();
    _email.dispose();
    _code.dispose();
    super.dispose();
  }

  void _startTimer(int seconds) {
    _timer?.cancel();
    setState(() => _secondsLeft = seconds);
    _timer = Timer.periodic(const Duration(seconds: 1), (t) {
      if (_secondsLeft <= 0) return t.cancel();
      setState(() => _secondsLeft--);
    });
  }

  Future<void> _run(Future<void> Function() action) async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      await action();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _send() => _run(() async {
    final challenge = await ref.read(authControllerProvider.notifier).requestEmailLink(_email.text.trim());
    if (!mounted) return;
    setState(() {
      _sentTo = challenge.identifier;
      _code.clear();
    });
    _startTimer(challenge.resendAfter);
  });

  Future<void> _verify() => _run(() async {
    await ref.read(authControllerProvider.notifier).verifyEmailLink(_sentTo!, _code.text);
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.l10n.emailAdded)));
    Navigator.pop(context);
  });

  @override
  Widget build(BuildContext context) {
    final current = ref.watch(authControllerProvider).user?.email;
    final validEmail = _emailPattern.hasMatch(_email.text.trim());
    return Scaffold(
      appBar: AppBar(title: Text(context.l10n.addEmailTitle)),
      body: ListView(
        padding: const EdgeInsets.all(AppSpacing.md),
        children: [
          Text(context.l10n.addEmailBody, style: TextStyle(color: AppColors.textSecondary)),
          const SizedBox(height: AppSpacing.lg),
          TextField(
            key: const Key('link-email'),
            controller: _email,
            enabled: _sentTo == null && !_loading,
            keyboardType: TextInputType.emailAddress,
            autocorrect: false,
            autofillHints: const [AutofillHints.email],
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(
              labelText: context.l10n.emailAddress,
              hintText: current,
              errorText: _sentTo == null ? _error : null,
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          if (_sentTo == null)
            FilledButton(
              onPressed: validEmail && !_loading ? _send : null,
              child: _loading
                  ? const SizedBox(height: 22, width: 22, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(context.l10n.sendCode),
            )
          else ...[
            Text(context.l10n.otpSentEmail(_sentTo!), style: TextStyle(color: AppColors.textSecondary)),
            const SizedBox(height: AppSpacing.md),
            TextField(
              key: const Key('link-code'),
              controller: _code,
              autofocus: true,
              keyboardType: TextInputType.number,
              maxLength: 6,
              autofillHints: const [AutofillHints.oneTimeCode],
              inputFormatters: [FilteringTextInputFormatter.digitsOnly],
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 28, letterSpacing: 12, fontWeight: FontWeight.w600),
              onChanged: (v) {
                setState(() {});
                if (v.length == 6 && !_loading) _verify();
              },
              decoration: InputDecoration(counterText: '', errorText: _error),
            ),
            const SizedBox(height: AppSpacing.md),
            FilledButton(
              onPressed: _code.text.length == 6 && !_loading ? _verify : null,
              child: _loading
                  ? const SizedBox(height: 22, width: 22, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(context.l10n.verify),
            ),
            // Wraps instead of overflowing with large text or longer languages.
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              children: [
                TextButton(
                  onPressed: _loading
                      ? null
                      : () => setState(() {
                          _sentTo = null;
                          _error = null;
                        }),
                  child: Text(context.l10n.changeEmail),
                ),
                TextButton(
                  onPressed: _secondsLeft > 0 || _loading ? null : _send,
                  child: Text(_secondsLeft > 0 ? context.l10n.resendIn(_secondsLeft) : context.l10n.resendCode),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
