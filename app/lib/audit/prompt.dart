/// Prompts that hand an app to a Claude session on the PC, in the shape of the desktop's `claude-prompt.ts`:
/// research, suggest, install. Removing the old app stays with kuhy.
///
/// The prompt becomes a todo note, and a note holds 15 KB of UTF-8. Every ticked app stays in: the more there
/// are, the less is written about each (kuhy, 2026-12-23: "compress it").
library;

import 'dart:convert';

import 'package:foss_audit/audit/model.dart';

/// Under todoImplementer's cap (15 * 1024) with room for a line of kuhy's own.
const maxPromptBytes = 15000;

const _repo = '~/src/foss-audit';
const _data = '$_repo/app/assets/data';

const _research =
    '- 0. research: find the current free Android apps that do its job (F-Droid, IzzyOnDroid, upstream), including '
    'the ones listed for it. Verify each licence from a primary source (LICENSE file or upstream page) and check '
    'the project is still maintained.';

const _suggest =
    '- 1. suggest: rank up to 3 candidates with fit (drop-in / good / partial / none), build-it effort '
    '(S / M / L / XL), lock-in and what I would lose. Update the matching entry in $_data/alternatives-*.json (or add '
    'one), run `flutter test`, commit it in that repo, then stop and ask me which one to install.';

const _install =
    '- 2. install: install the alternative I pick with adb, move the data where that is cheap, and show a '
    'screenshot of it running.';

String _or(String value, String fallback) => value.isEmpty ? fallback : value;

String _alternatives(Item item) {
  final alternative = item.alternative;
  if (alternative == null) return 'none yet';
  final names = alternative.candidates.map((candidate) => candidate.name).join(', ');
  final installed = alternative.installed.map((candidate) => candidate.name).join(', ');
  return [
    _or(names, 'none named'),
    'fit: ${alternative.fit.label}',
    'build-it effort: ${alternative.effort.label} (${alternative.why})',
    if (alternative.lockIn.isNotEmpty) 'lock-in: ${alternative.lockIn}',
    if (installed.isNotEmpty) 'already installed: $installed',
  ].join('; ');
}

List<String> _facts(Item item) => [
  '### ${item.name}',
  '- package: `${item.id}`, version ${_or(item.app.version, 'unknown')}, from: ${item.source}',
  '- verdict: ${item.verdict.label}; evidence: ${item.reason}',
  '- licence: ${_or(item.license, 'none found')}',
  '- homepage: ${_or(item.url, 'unknown')}',
  '- alternatives: ${_alternatives(item)}',
];

const _shortened =
    '(Shortened to fit a 15 KB note. What is left out about an app is in $_data, by package: verdicts.json, '
    'alternatives-*.json, fdroid/.)';

String _name(Item item) => '- ${item.name} `${item.id}`';

/// All that helps to choose, on one line.
String _row(Item item) {
  final known = [item.source, item.verdict.label, item.license, item.url].where((part) => part.isNotEmpty);
  return '${_name(item)}, ${known.join(', ')}; alternatives: ${_alternatives(item)}';
}

/// The alternatives and the two ratings, without the reasons.
String _shortRow(Item item) {
  final alternative = item.alternative;
  if (alternative == null) return '${_name(item)}: none yet';
  final names = [for (final one in alternative.candidates) one.installed ? '${one.name} (installed)' : one.name];
  return '${_name(item)}: ${_or(names.join(', '), 'none named')}; '
      'fit ${alternative.fit.label}, effort ${alternative.effort.label}';
}

bool _fits(String prompt) => utf8.encode(prompt).length <= maxPromptBytes;

/// Everything that is not plain FOSS and still runs gets a prompt.
List<Item> promptable(Iterable<Item> items) => [
  for (final item in items)
    if (item.verdict != Verdict.foss && !item.off) item,
];

/// One prompt for all of [items], worked through one at a time: the fullest one of at most [maxPromptBytes].
String buildPrompt(List<Item> items) {
  final full = _prompt(items, [
    for (final item in items) ...['', ..._facts(item)],
  ]);
  if (_fits(full)) return full;
  for (final line in [_row, _shortRow, _name]) {
    final prompt = _prompt(items, [_shortened, ...items.map(line)]);
    if (_fits(prompt)) return prompt;
  }
  // Hundreds of apps: not even the names fit.
  for (var kept = items.length - 1; ; kept--) {
    final more = '- and ${items.length - kept} more that did not fit; ask me for them after these.';
    final prompt = _prompt(items, [_shortened, ...items.take(kept).map(_name), more]);
    if (_fits(prompt)) return prompt;
  }
}

String _prompt(List<Item> items, List<String> known) {
  final title = items.length == 1 ? items.single.name : '${items.length} phone apps';
  return [
    'Replace $title with a free Android app',
    '',
    '## what',
    'For every app under `## known`: research free alternatives, suggest the best one, then install it.',
    '## where',
    'My Android phone, reached with `adb`. The app that wrote this and its data: $_repo/app.',
    '## must',
    if (items.length > 1) '- one app at a time, in the order listed: steps 0 and 1, then wait for my pick.',
    _research,
    _suggest,
    _install,
    '- must not: uninstall, disable or clear any app; tell me when it is time.',
    '- must not: install anything before I have picked from step 1.',
    '## done',
    '- every candidate is listed with its licence and a source link.',
    '- alternatives-*.json is updated and committed, `flutter test` green.',
    '- the alternative I picked runs on the phone, and foss-audit shows it as installed.',
    '## verify',
    'On the phone: open foss-audit, find the app, look at its alternatives.',
    '## known',
    ...known,
  ].join('\n');
}
