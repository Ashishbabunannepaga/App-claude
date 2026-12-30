import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:insureiq/core/config/env.dart';

void main() {
  test('the version shown in the app is the one in pubspec.yaml', () {
    final line = File('pubspec.yaml').readAsLinesSync().firstWhere((l) => l.startsWith('version:'));
    expect(Env.appVersion, line.split(':').last.trim().split('+').first);
  });
}
