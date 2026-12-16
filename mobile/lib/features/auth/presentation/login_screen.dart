import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../core/locale.dart';
import '../../../app/theme/app_colors.dart';
import '../../../core/brand.dart';
import '../../../core/config/env.dart';
import '../../../core/network/api_exception.dart';
import '../data/auth_controller.dart';
import '../data/auth_repository.dart';

/// Sign in with a code sent to WhatsApp (mobile number), or by email when WhatsApp isn't available.
class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key, this.useEmail = false});

  /// Start on the email fallback instead of the mobile number.
  final bool useEmail;

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _phone = TextEditingController();
  final _email = TextEditingController();
  late bool _useEmail = widget.useEmail;
  bool _consent = false;
  bool _contactConsent = false;
  bool _loading = false;
  String? _error;

  @override
  void dispose() {
    _phone.dispose();
    _email.dispose();
    super.dispose();
  }

  static final _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]{2,}$');

  bool get _valid =>
      _useEmail ? _emailPattern.hasMatch(_email.text.trim()) : RegExp(r'^[6-9]\d{9}$').hasMatch(_phone.text);

  void _switchChannel(bool useEmail) => setState(() {
    _useEmail = useEmail;
    _error = null;
  });

  Future<void> _submit() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final identifier = _useEmail ? _email.text.trim() : _phone.text;
      final challenge = await ref.read(authControllerProvider.notifier).requestOtp(identifier);
      if (!mounted) return;
      final next = await context.push<String>(
        '/otp',
        extra: OtpArgs(
          challenge.identifier,
          _consent,
          challenge.resendAfter,
          contactConsent: _contactConsent,
          channel: challenge.channel,
        ),
      );
      // The code screen's "Use email instead" comes back here, on the email field.
      if (next == 'email' && mounted) _switchChannel(true);
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(AppSpacing.lg),
          children: [
            const SizedBox(height: AppSpacing.xl),
            const Align(alignment: Alignment.centerLeft, child: BrandLogo(height: 64)),
            const SizedBox(height: AppSpacing.lg),
            Text(context.l10n.loginHeadline, style: theme.textTheme.headlineMedium),
            const SizedBox(height: AppSpacing.sm),
            Text(context.l10n.loginSubhead, style: TextStyle(color: AppColors.textSecondary, fontSize: 16)),
            const SizedBox(height: AppSpacing.xl),
            if (_useEmail)
              TextField(
                key: const Key('login-email'),
                controller: _email,
                keyboardType: TextInputType.emailAddress,
                autocorrect: false,
                autofillHints: const [AutofillHints.email],
                onChanged: (_) => setState(() {}),
                decoration: InputDecoration(labelText: context.l10n.emailAddress, errorText: _error),
              )
            else
              TextField(
                key: const Key('login-phone'),
                controller: _phone,
                keyboardType: TextInputType.phone,
                maxLength: 10,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                autofillHints: const [AutofillHints.telephoneNumberNational],
                onChanged: (_) => setState(() {}),
                decoration: InputDecoration(
                  labelText: context.l10n.mobileNumber,
                  prefixText: '+91  ',
                  counterText: '',
                  errorText: _error,
                ),
              ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              _useEmail ? context.l10n.emailLoginHint : context.l10n.whatsappLoginHint,
              style: TextStyle(color: AppColors.textSecondary),
            ),
            const SizedBox(height: AppSpacing.md),
            MergeSemantics(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Checkbox(value: _consent, onChanged: (v) => setState(() => _consent = v ?? false)),
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: Text.rich(
                        TextSpan(
                          style: TextStyle(color: AppColors.textSecondary),
                          children: [
                            TextSpan(text: context.l10n.consentStart),
                            _link(context.l10n.privacyPolicy, Env.privacyPolicyUrl),
                            TextSpan(text: context.l10n.consentAnd),
                            _link(context.l10n.terms, Env.termsUrl),
                            TextSpan(text: context.l10n.consentEnd),
                          ],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            // Optional and separate from the terms above: the user can sign up without it
            // and change it later in Profile > Notifications & privacy.
            MergeSemantics(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Checkbox(
                    key: const Key('contact-consent'),
                    value: _contactConsent,
                    onChanged: (v) => setState(() => _contactConsent = v ?? false),
                  ),
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: Text(context.l10n.contactConsentLabel, style: TextStyle(color: AppColors.textSecondary)),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            FilledButton(
              onPressed: _valid && _consent && !_loading ? _submit : null,
              child: _loading
                  ? const SizedBox(height: 22, width: 22, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(_useEmail ? context.l10n.emailMeCode : context.l10n.getCodeOnWhatsApp),
            ),
            const SizedBox(height: AppSpacing.sm),
            Align(
              alignment: Alignment.center,
              child: TextButton(
                key: const Key('switch-channel'),
                onPressed: _loading ? null : () => _switchChannel(!_useEmail),
                child: Text(_useEmail ? context.l10n.useMobileInstead : context.l10n.useEmailInstead),
              ),
            ),
          ],
        ),
      ),
    );
  }

  TextSpan _link(String text, String url) => TextSpan(
    text: text,
    style: TextStyle(color: AppColors.secondary, fontWeight: FontWeight.w600),
    recognizer: TapGestureRecognizer()..onTap = () => launchUrl(Uri.parse(url)),
  );
}

class OtpArgs {
  OtpArgs(
    this.identifier,
    this.consent,
    this.resendAfter, {
    this.contactConsent = false,
    this.channel = OtpChannel.whatsapp,
  });
  final String identifier;
  final bool consent;
  final bool contactConsent;
  final int resendAfter;

  /// Where the code went: WhatsApp for a mobile number, email for an email address.
  final OtpChannel channel;
}
