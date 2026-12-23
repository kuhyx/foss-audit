import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:foss_audit/audit/model.dart';

/// Shell-style match with `*` only, the one wildcard the data files use.
class Glob {
  Glob(String pattern) : _parts = RegExp('^${pattern.split('*').map(RegExp.escape).join('.*')}\$');

  final RegExp _parts;

  bool matches(String text) => _parts.hasMatch(text);
}

class _Rule<T> {
  _Rule(String glob, this.value) : glob = Glob(glob);

  final Glob glob;
  final T value;
}

T? _first<T>(List<_Rule<T>> rules, String id) {
  for (final rule in rules) {
    if (rule.glob.matches(id)) return rule.value;
  }
  return null;
}

Map<String, Object?> _object(String json) => jsonDecode(json) as Map<String, Object?>;

List<String> _strings(Object? list) => (list! as List<Object?>).cast<String>();

/// Everything the app knows without a network: `assets/data/`, where the two big tables are split into parts.
///
/// Licence order: kuhy's own apps, then the hand-checked verdicts, then F-Droid's and IzzyOnDroid's index,
/// then "no licence found", which counts as non-free. The first glob that matches wins.
class Knowledge {
  Knowledge({
    required String own,
    required String verdicts,
    required List<String> alternatives,
    required List<String> fdroid,
  }) : _prefixes = _strings(_object(own)['prefixes']),
       _repos = [
         for (final entry in (_object(own)['repos']! as Map<String, Object?>).entries)
           _Rule(entry.key, _strings(entry.value)),
       ],
       _verdicts = [for (final entry in _object(verdicts).entries) _Rule(entry.key, _strings(entry.value))],
       _index = {for (final part in fdroid) ..._object(part)} {
    for (final part in alternatives) {
      for (final entry in (_object(part)['apps']! as List<Object?>).cast<Map<String, Object?>>()) {
        for (final glob in _strings(entry['match'])) {
          _alternatives.add(_Rule(glob, entry));
        }
      }
    }
  }

  static Future<Knowledge> load(AssetBundle bundle) async {
    final files = [...(await AssetManifest.loadFromAssetBundle(bundle)).listAssets()]..sort();
    Future<String> read(String name) => bundle.loadString('$_data$name.json', cache: false);
    Future<List<String>> parts(String prefix) => Future.wait([
      for (final file in files)
        if (file.startsWith('$_data$prefix')) bundle.loadString(file, cache: false),
    ]);
    return Knowledge(
      own: await read('own'),
      verdicts: await read('verdicts'),
      alternatives: await parts('alternatives-'),
      fdroid: await parts('fdroid/'),
    );
  }

  static const _data = 'assets/data/';

  static const _stores = {
    'com.android.vending': 'Google Play',
    'org.fdroid.fdroid': 'F-Droid',
    'org.fdroid.basic': 'F-Droid',
    'com.machiav3lli.fdroid': 'Neo Store',
    'com.looker.droidify': 'Droid-ify',
    'com.aurora.store': 'Aurora Store',
    'dev.imranr.obtainium': 'Obtainium',
    'dev.imranr.obtainium.fdroid': 'Obtainium',
    'com.kuhy.app_store': 'AppStore',
    'com.google.android.packageinstaller': 'APK',
  };

  final List<String> _prefixes;
  final List<_Rule<List<String>>> _repos;
  final List<_Rule<List<String>>> _verdicts;
  final List<_Rule<Map<String, Object?>>> _alternatives = [];
  final Map<String, Object?> _index;

  /// Audits every app; the ones to replace come first, kuhy's own last.
  List<Item> audit(List<InstalledApp> apps) {
    final installed = {for (final app in apps) app.id};
    final items = [for (final app in apps) _item(app, installed)];
    int place(Item item) => item.own ? 3 : Verdict.values.length - 1 - item.verdict.index;
    items.sort((a, b) {
      final byPlace = place(a).compareTo(place(b));
      return byPlace != 0 ? byPlace : a.name.toLowerCase().compareTo(b.name.toLowerCase());
    });
    return items;
  }

  Item _item(InstalledApp app, Set<String> installed) {
    final own = _prefixes.any(app.id.startsWith);
    final (verdict, reason, license, url) = own ? _own(app.id) : _checked(app.id) ?? _listed(app) ?? _unknown;
    return Item(
      app: app,
      verdict: verdict,
      reason: reason,
      license: license,
      url: url,
      source: _source(app),
      own: own,
      alternative: own || verdict == Verdict.foss ? null : _alternative(app.id, installed),
    );
  }

  static const _unknown = (Verdict.nonfree, 'no licence found', '', '');

  (Verdict, String, String, String) _own(String id) {
    final repo = _first(_repos, id);
    if (repo == null) return (Verdict.nonfree, 'own app, no licence', '', '');
    final [name, license] = repo;
    final url = name.isEmpty ? '' : 'https://github.com/kuhyx/$name'; // no name: the code is not public
    return license.isEmpty
        ? (Verdict.nonfree, 'own app, public code without a licence', '', url)
        : (Verdict.foss, 'own app', license, url);
  }

  (Verdict, String, String, String)? _checked(String id) {
    final row = _first(_verdicts, id);
    if (row == null) return null;
    final [verdict, reason, license, url] = row;
    return (_verdict(verdict), reason, license, url);
  }

  static Verdict _verdict(String id) => id == 'foss-partial' ? Verdict.partial : Verdict.values.byName(id);

  (Verdict, String, String, String)? _listed(InstalledApp app) {
    final row = _index[app.id] as List<Object?>?;
    if (row == null) return null;
    final [_, license, source, repo, part] = row;
    final store = repo == 0 ? 'F-Droid' : 'IzzyOnDroid';
    final copy = _source(app) == 'Google Play' ? '; this copy is the Google Play build' : '';
    final nonFree = part! as String;
    return nonFree.isEmpty
        ? (Verdict.foss, 'listed by $store$copy', license! as String, source! as String)
        : (Verdict.partial, 'listed by $store: $nonFree$copy', license! as String, source! as String);
  }

  static String _source(InstalledApp app) {
    if (app.system) return 'system';
    if (app.installer.isEmpty) return 'adb';
    return _stores[app.installer] ?? app.installer;
  }

  Alternative? _alternative(String id, Set<String> installed) {
    final entry = _first(_alternatives, id);
    if (entry == null) return null;
    return Alternative(
      candidates: [for (final name in entry['names']! as List<Object?>) ?_candidate(_strings(name), id, installed)],
      fit: Fit.parse(entry['fit']! as String),
      effort: Effort.parse(entry['effort']! as String),
      why: entry['why']! as String,
      lockIn: entry['lockIn']! as String,
    );
  }

  /// Null for the app itself: it is no alternative to itself.
  Candidate? _candidate(List<String> row, String self, Set<String> installed) {
    final id = row[1];
    if (id == self) return null;
    return Candidate(
      name: row[0],
      id: id,
      url: row.length > 2 ? row[2] : _storePage(id),
      installed: installed.contains(id),
    );
  }

  String _storePage(String id) {
    final row = _index[id]! as List<Object?>;
    return row[3] == 0 ? 'https://f-droid.org/packages/$id/' : 'https://apt.izzysoft.de/packages/$id';
  }
}
