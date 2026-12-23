// The shipped data files: they parse, and every alternative leads somewhere.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/audit/knowledge.dart';
import 'package:foss_audit/audit/model.dart';

Map<String, Object?> _read(String name) =>
    jsonDecode(File('assets/data/$name.json').readAsStringSync()) as Map<String, Object?>;

/// The parts of a split table, in file order.
List<String> _parts(String prefix) {
  final files = [
    for (final file in Directory('assets/data').listSync(recursive: true).whereType<File>())
      if (file.path.startsWith('assets/data/$prefix')) file.path,
  ]..sort();
  return [for (final path in files) File(path).readAsStringSync()];
}

List<Object?> _list(Object? value) => value! as List<Object?>;

void main() {
  final index = {for (final part in _parts('fdroid/')) ...jsonDecode(part) as Map<String, Object?>};
  final entries = [
    for (final part in _parts('alternatives-'))
      ..._list((jsonDecode(part) as Map<String, Object?>)['apps']).cast<Map<String, Object?>>(),
  ];

  test('the index has both repositories and only rows of the right shape', () {
    expect(index.length, greaterThan(5000));
    expect({for (final row in index.values) _list(row)[3]}, {0, 1});
    expect(index.values.where((row) => _list(row).length != 5), isEmpty);
  });

  test('every alternative has a link or is in the index', () {
    final lost = [
      for (final entry in entries)
        for (final name in _list(entry['names']))
          if (_list(name).length < 3 && !index.containsKey(_list(name)[1])) name,
    ];
    expect(lost, isEmpty);
  });

  test('the first glob of each entry leads to a full rating', () {
    final knowledge = Knowledge(
      own: jsonEncode({'prefixes': <String>[], 'repos': <String, Object?>{}}),
      verdicts: '{}',
      alternatives: _parts('alternatives-'),
      fdroid: _parts('fdroid/'),
    );
    for (final entry in entries) {
      final id = (_list(entry['match']).first! as String).replaceAll('*', 'x');
      final item = knowledge.audit([InstalledApp(id: id, label: id)]).single;
      if (item.verdict == Verdict.foss) continue;
      final alternative = item.alternative!;
      expect(alternative.why, isNotEmpty, reason: id);
      for (final candidate in alternative.candidates) {
        expect(Uri.parse(candidate.url).isScheme('https'), isTrue, reason: '$id: ${candidate.url}');
      }
    }
  });

  test("each of kuhy's apps is free: a listed one, an unlisted one, a test slot and a sandbox build", () {
    final knowledge = Knowledge(own: jsonEncode(_read('own')), verdicts: '{}', alternatives: [], fdroid: []);
    for (final id in [
      'com.kuhy.app_store',
      'com.kuhy.unlisted',
      'com.kuhy.slot10',
      'com.kuhy.workout_app.sandbox',
      'dev.kuhy.todo',
    ]) {
      final item = knowledge.audit([InstalledApp(id: id, label: id)]).single;
      expect((item.verdict, item.license, item.own), (Verdict.foss, 'MIT', true), reason: id);
    }
  });

  test('every hand-checked verdict has four fields and a known verdict', () {
    for (final MapEntry(:key, :value) in _read('verdicts').entries) {
      expect(_list(value), hasLength(4), reason: key);
      expect(['foss', 'foss-partial', 'nonfree'], contains(_list(value).first), reason: key);
    }
  });
}
