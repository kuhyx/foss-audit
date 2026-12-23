/// Prompts that hand an app to a Claude session on the PC, in the shape of the desktop's `claude-prompt.ts`:
/// research, suggest, install. Removing the old app stays with kuhy.
library;

import 'package:foss_audit/audit/model.dart';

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

/// Everything that is not plain FOSS gets a prompt.
List<Item> promptable(Iterable<Item> items) => [
  for (final item in items)
    if (item.verdict != Verdict.foss) item,
];

/// One prompt for all of [items], worked through one at a time.
String buildPrompt(List<Item> items) {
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
    for (final item in items) ...['', ..._facts(item)],
  ].join('\n');
}
