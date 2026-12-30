import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/network/api_client.dart';
import '../../core/network/api_exception.dart';
import '../auth/data/auth_controller.dart';

String? _text(Object? v) {
  final s = v?.toString().trim();
  return (s == null || s.isEmpty) ? null : s;
}

DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse(v.toString());

class Company {
  Company(this.id, this.name);
  final String id;
  final String name;

  factory Company.fromJson(Map<String, dynamic> j) => Company(j['id'] as String, j['name'] as String);
}

class CoverStatus {
  CoverStatus({
    required this.linked,
    this.organisationName,
    this.policyIds = const [],
    this.attemptsLeft = 5,
    this.locked = false,
  });

  final bool linked;
  final String? organisationName;
  final List<String> policyIds;
  final int attemptsLeft;
  final bool locked;

  factory CoverStatus.fromJson(Map<String, dynamic> j) => CoverStatus(
    linked: j['linked'] as bool? ?? false,
    organisationName: _text(j['organisation_name']),
    policyIds: (j['policy_ids'] as List? ?? const []).map((e) => e.toString()).toList(),
    attemptsLeft: (j['attempts_left'] as num?)?.toInt() ?? 0,
    locked: j['locked'] as bool? ?? false,
  );
}

class ClaimResult {
  ClaimResult(this.organisationName, this.policyIds);
  final String organisationName;
  final List<String> policyIds;
}

/// A health e-card: what the hospital's insurance desk asks for at admission.
class ECard {
  ECard({
    required this.id,
    this.policyId,
    required this.memberName,
    required this.relation,
    this.dateOfBirth,
    this.gender,
    required this.employeeId,
    this.uhid,
    required this.organisationName,
    required this.insurer,
    this.tpaName,
    required this.policyNumber,
    this.policyName,
    required this.validFrom,
    required this.validTo,
    required this.sumInsured,
    required this.status,
  });

  final String id;
  final String? policyId;
  final String memberName;
  final String relation;
  final DateTime? dateOfBirth;
  final String? gender;
  final String employeeId;
  final String? uhid;
  final String organisationName;
  final String insurer;
  final String? tpaName;
  final String policyNumber;
  final String? policyName;
  final DateTime validFrom;
  final DateTime validTo;
  final double sumInsured;
  final String status;

  bool get active => status == 'active';

  factory ECard.fromJson(Map<String, dynamic> j) => ECard(
    id: j['id'] as String,
    policyId: _text(j['policy_id']),
    memberName: j['member_name'] as String,
    relation: j['relation'] as String? ?? 'self',
    dateOfBirth: _date(j['date_of_birth']),
    gender: _text(j['gender']),
    employeeId: j['employee_id'] as String,
    uhid: _text(j['uhid']),
    organisationName: j['organisation_name'] as String,
    insurer: j['insurer'] as String,
    tpaName: _text(j['tpa_name']),
    policyNumber: j['policy_number'] as String,
    policyName: _text(j['policy_name']),
    validFrom: DateTime.parse(j['valid_from'] as String),
    validTo: DateTime.parse(j['valid_to'] as String),
    sumInsured: double.tryParse(j['sum_insured'].toString()) ?? 0,
    status: j['status'] as String? ?? 'inactive',
  );
}

class LabelValue {
  LabelValue(this.label, this.value);
  final String label;
  final String value;

  factory LabelValue.fromJson(Map<String, dynamic> j) => LabelValue(j['label'].toString(), j['value'].toString());
}

class CoverGap {
  CoverGap({required this.severity, required this.title, required this.detail});
  final String severity;
  final String title;
  final String detail;

  factory CoverGap.fromJson(Map<String, dynamic> j) => CoverGap(
    severity: j['severity'] as String? ?? 'info',
    title: j['title'] as String? ?? '',
    detail: j['detail'] as String? ?? '',
  );
}

/// Rule-based analysis of one company cover (no AI involved; Ask AI is a separate, opt-in step).
class CoverAnalysis {
  CoverAnalysis({
    required this.policyId,
    this.organisationName,
    this.planName,
    this.policyNumber,
    this.validFrom,
    this.validTo,
    required this.status,
    this.daysToExpiry,
    this.coveredMembers = const [],
    this.facts = const [],
    this.subLimits = const [],
    this.score,
    this.strong = const [],
    this.weak = const [],
    this.gaps = const [],
    this.notes = const [],
    required this.disclaimer,
    this.aiAvailable = false,
  });

  final String policyId;
  final String? organisationName;
  final String? planName;
  final String? policyNumber;
  final DateTime? validFrom;
  final DateTime? validTo;
  final String status;
  final int? daysToExpiry;
  final List<LabelValue> coveredMembers;
  final List<LabelValue> facts;
  final List<LabelValue> subLimits;
  final int? score;
  final List<String> strong;
  final List<String> weak;
  final List<CoverGap> gaps;
  final List<String> notes;
  final String disclaimer;
  final bool aiAvailable;

  /// Health-check findings arrive as {label, text}; shown as "Room rent: No cap".
  static List<String> _findings(Object? list) => [
    for (final f in (list as List? ?? const []))
      if (f is Map) [f['label'], f['text']].where((v) => v != null && '$v'.isNotEmpty).join(': ') else '$f',
  ].where((s) => s.isNotEmpty).toList();

  factory CoverAnalysis.fromJson(Map<String, dynamic> j) {
    final health = (j['health'] as Map?)?.cast<String, dynamic>() ?? const {};
    return CoverAnalysis(
      policyId: j['policy_id'] as String,
      organisationName: _text(j['organisation_name']),
      planName: _text(j['plan_name']),
      policyNumber: _text(j['policy_number']),
      validFrom: _date(j['valid_from']),
      validTo: _date(j['valid_to']),
      status: j['status'] as String? ?? 'active',
      daysToExpiry: (j['days_to_expiry'] as num?)?.toInt(),
      coveredMembers: [
        for (final m in (j['covered_members'] as List? ?? const []))
          LabelValue((m as Map)['name'].toString(), m['relation'].toString()),
      ],
      facts: [for (final f in (j['facts'] as List? ?? const [])) LabelValue.fromJson(f as Map<String, dynamic>)],
      subLimits: [
        for (final f in (j['sub_limits'] as List? ?? const [])) LabelValue.fromJson(f as Map<String, dynamic>),
      ],
      score: (health['available'] == true) ? (health['score'] as num?)?.toInt() : null,
      strong: _findings(health['strong']),
      weak: [..._findings(health['attention']), ..._findings(health['not_covered'])],
      gaps: [for (final g in (j['gaps'] as List? ?? const [])) CoverGap.fromJson(g as Map<String, dynamic>)],
      notes: [for (final n in (j['notes'] as List? ?? const [])) n.toString()],
      disclaimer: j['disclaimer'] as String? ?? '',
      aiAvailable: j['ai_available'] as bool? ?? false,
    );
  }
}

class FeatureFlags {
  const FeatureFlags({this.gmailImport = false, this.digilocker = false, this.emailForwardImport = false});
  final bool gmailImport;
  final bool digilocker;
  final bool emailForwardImport;

  factory FeatureFlags.fromJson(Map<String, dynamic> j) => FeatureFlags(
    gmailImport: j['gmail_import'] as bool? ?? false,
    digilocker: j['digilocker'] as bool? ?? false,
    emailForwardImport: j['email_forward_import'] as bool? ?? false,
  );
}

class GmcRepository {
  GmcRepository(this._dio);
  final Dio _dio;

  Future<T> _call<T>(Future<T> Function() fn) async {
    try {
      return await fn();
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<Company>> companies(String query) => _call(() async {
    if (query.trim().length < 3) return <Company>[];
    final res = await _dio.get<List<dynamic>>('/gmc/companies', queryParameters: {'q': query.trim()});
    return res.data!.map((c) => Company.fromJson(c as Map<String, dynamic>)).toList();
  });

  Future<CoverStatus> status() => _call(() async {
    final res = await _dio.get<Map<String, dynamic>>('/gmc/status');
    return CoverStatus.fromJson(res.data!);
  });

  Future<ClaimResult> claim({
    required String organisationId,
    required String employeeId,
    required DateTime dateOfBirth,
  }) => _call(() async {
    final dob =
        '${dateOfBirth.year.toString().padLeft(4, '0')}-'
        '${dateOfBirth.month.toString().padLeft(2, '0')}-${dateOfBirth.day.toString().padLeft(2, '0')}';
    final res = await _dio.post<Map<String, dynamic>>(
      '/gmc/claim',
      data: {'organisation_id': organisationId, 'employee_id': employeeId.trim(), 'date_of_birth': dob},
    );
    return ClaimResult(
      res.data!['organisation_name'] as String,
      (res.data!['policy_ids'] as List).map((e) => e.toString()).toList(),
    );
  });

  Future<List<ECard>> ecards() => _call(() async {
    final res = await _dio.get<List<dynamic>>('/gmc/ecards');
    return res.data!.map((c) => ECard.fromJson(c as Map<String, dynamic>)).toList();
  });

  /// The insurer's own PDF of one card. A 404 means there isn't one.
  Future<Uint8List> ecardPdf(String certificateId) => _call(() async {
    final res = await _dio.get<List<int>>(
      '/gmc/ecards/$certificateId/pdf',
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(res.data!);
  });

  Future<CoverAnalysis> analysis(String policyId) => _call(() async {
    final res = await _dio.get<Map<String, dynamic>>('/gmc/policies/$policyId/analysis');
    return CoverAnalysis.fromJson(res.data!);
  });

  Future<FeatureFlags> features() => _call(() async {
    final res = await _dio.get<Map<String, dynamic>>('/features');
    return FeatureFlags.fromJson(res.data!);
  });
}

final gmcRepositoryProvider = Provider<GmcRepository>((ref) {
  ref.watch(sessionUserIdProvider);
  return GmcRepository(ref.watch(dioProvider));
});

final coverStatusProvider = FutureProvider<CoverStatus>((ref) => ref.watch(gmcRepositoryProvider).status());

final ecardsProvider = FutureProvider.autoDispose<List<ECard>>((ref) => ref.watch(gmcRepositoryProvider).ecards());

final coverAnalysisProvider = FutureProvider.autoDispose.family<CoverAnalysis, String>(
  (ref, id) => ref.watch(gmcRepositoryProvider).analysis(id),
);

final featureFlagsProvider = FutureProvider<FeatureFlags>((ref) => ref.watch(gmcRepositoryProvider).features());
