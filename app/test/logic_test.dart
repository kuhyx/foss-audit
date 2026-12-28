// The audit itself: verdicts, alternatives, search, filter, sort and the prompt.
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/audit/filter.dart';
import 'package:foss_audit/audit/fuzzy.dart';
import 'package:foss_audit/audit/knowledge.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/audit/prompt.dart';

import 'support.dart';

void main() {
  group('knowledge', () {
    test('a glob matches the whole id and only * is special', () {
      expect(Glob('com.a.*').matches('com.a.b.c'), isTrue);
      expect(Glob('com.a.*').matches('comXa.b'), isFalse);
      expect(Glob('com.a').matches('com.a.b'), isFalse);
      expect(Glob('*').matches(''), isTrue);
    });

    test('what to replace comes first, own apps last, each part by name', () {
      expect(ids(audited()), scanOrder);
    });

    test('the verdict comes with its evidence', () {
      (Verdict, String, String, String, String) facts(InstalledApp app) {
        final item = itemOf(app);
        return (item.verdict, item.reason, item.license, item.url, item.source);
      }

      expect(facts(closedChat), (Verdict.nonfree, 'no licence found', '', '', 'Google Play'));
      expect(facts(half), (
        Verdict.partial,
        'free code; closed libraries',
        'GPL-3.0-only',
        'https://example.org/half',
        'com.some.store',
      ));
      expect(facts(checked), (Verdict.foss, 'read by hand', 'MIT', 'https://example.org/checked', 'adb'));
      expect(facts(freeChat), (
        Verdict.foss,
        'listed by F-Droid',
        'GPL-3.0-only',
        'https://example.org/free-chat',
        'F-Droid',
      ));
      expect(facts(adsGame), (
        Verdict.partial,
        'listed by IzzyOnDroid: Ads; this copy is the Google Play build',
        'MIT',
        'https://example.org/ads',
        'Google Play',
      ));
      expect(facts(camera), (Verdict.nonfree, 'no licence found', '', '', 'system'));
      expect(facts(ownFree), (Verdict.foss, 'own app', 'MIT', 'https://github.com/kuhyx/free', 'adb'));
      expect(facts(ownBare), (
        Verdict.nonfree,
        'own app, public code without a licence',
        '',
        'https://github.com/kuhyx/bare',
        'adb',
      ));
      expect(facts(ownNew), (Verdict.nonfree, 'own app, no licence', '', '', 'adb'));
      const slot = InstalledApp(id: 'com.kuhy.slot3', label: 'Test Build');
      final build = knowledge().audit([slot]).single;
      expect((build.verdict, build.reason, build.license, build.url), (Verdict.foss, 'own app', 'MIT', ''));
    });

    test('alternatives carry their page and whether they are installed', () {
      final alternative = itemOf(closedChat).alternative!;
      expect(
        [for (final it in alternative.candidates) (it.name, it.id, it.url, it.installed)],
        [
          ('Free Chat', 'org.free.chat', 'https://f-droid.org/packages/org.free.chat/', true),
          ('Izzy Chat', 'org.izzy.chat', 'https://apt.izzysoft.de/packages/org.izzy.chat', false),
          ('Web Chat', '', 'https://chat.example.org/start', false),
        ],
      );
      expect(alternative.fit, Fit.good);
      expect(alternative.effort, Effort.l);
      expect(alternative.why, 'calls and groups');
      expect(alternative.lockIn, 'the friends stay behind');
    });

    test('an app is no alternative to itself; free, own and unknown apps have none', () {
      expect(itemOf(half).alternative!.candidates, isEmpty);
      for (final app in [mystery, freeChat, ownBare]) {
        expect(itemOf(app).alternative, isNull, reason: app.id);
      }
    });
  });

  test('item flags', () {
    expect(ids(audited().where((item) => item.toReplace)), scanOrder.take(6));
    expect(ids(audited().where((item) => item.background)), [radio.id]);
    expect(ids(audited().where((item) => item.hasCandidates)), [closedChat.id]);
    expect(ids(audited().where((item) => item.easyWin)), [closedChat.id]);
    // Without the free app on the phone there is no easy win.
    expect(audited([closedChat]).single.easyWin, isFalse);
  });

  test('a switched-off app is nothing to replace: hidden, not counted, no prompt', () {
    final items = audited([closedChat, offMail]);
    final off = items.singleWhere((item) => item.off);
    expect((off.id, off.verdict, off.toReplace, off.background), (offMail.id, Verdict.nonfree, false, true));
    expect(ids(const Filter().apply(items)), [closedChat.id]);
    expect(ids(const Filter(background: true).apply(items)), [closedChat.id, offMail.id]);
    expect(ids(promptable(items)), [closedChat.id]);
  });

  test('a drop-in alternative is an easy win, a partial one is not', () {
    Item withFit(Fit fit) => Item(
      app: closedChat,
      verdict: Verdict.nonfree,
      reason: '',
      license: '',
      url: '',
      source: '',
      alternative: Alternative(
        candidates: const [Candidate(name: 'Free', url: 'https://example.org', installed: true)],
        fit: fit,
        effort: Effort.s,
        why: '',
        lockIn: '',
      ),
    );
    expect([for (final fit in Fit.values) withFit(fit).easyWin], [false, false, true, true]);
  });

  group('fuzzy', () {
    int? rank(String query, String field) => Query(query).rank([field]);

    test('typo budget grows with the word', () {
      expect(
        [
          for (final word in ['abc', 'abcd', 'abcdefg', 'abcdefgh']) maxTypos(word),
        ],
        [0, 1, 1, 2],
      );
    });

    test('an empty query and a substring rank 0', () {
      expect(rank('  ', 'anything'), 0);
      expect(rank('SPOT', 'Spotify'), 0);
    });

    test('a typo after the first letter ranks 1, before it 2', () {
      expect(rank('spotfy', 'Spotify'), 1);
      expect(rank('spootify', 'the Spotify app'), 1);
      expect(rank('xpotify', 'Spotify'), 2);
    });

    test('every word must match, short words exactly', () {
      expect(rank('chat free', 'Free Chat'), 1);
      expect(rank('chat fre', 'Free Chat'), 1);
      expect(rank('chat fxe', 'Free Chat'), isNull);
      expect(rank('wallet', 'Spotify'), isNull);
    });

    test('a word too long for the bit vectors matches exactly only', () {
      final long = 'a' * 40;
      expect(rank('$long b', 'b $long'), 1);
      expect(rank('$long b', 'b ${long.substring(1)}'), isNull);
    });
  });

  group('filter', () {
    final items = audited();
    List<String> pass(Filter filter) => ids(filter.apply(items));

    test('background parts are hidden until asked for', () {
      expect(pass(const Filter()), scanOrder.where((id) => id != radio.id));
      expect(pass(const Filter().toggleBackground()), scanOrder);
      expect(const Filter(background: true).active, isFalse);
    });

    test('verdicts add up and toggle off again', () {
      final partial = const Filter().toggle(Verdict.partial);
      expect(pass(partial), [adsGame.id, half.id]);
      expect(pass(partial.toggle(Verdict.foss)), [adsGame.id, half.id, checked.id, freeChat.id, ownFree.id]);
      expect(partial.toggle(Verdict.partial).active, isFalse);
    });

    test('own apps: both, only, none, both', () {
      final only = const Filter().nextOwn();
      expect(pass(only), [ownBare.id, ownFree.id, ownNew.id]);
      final without = only.nextOwn();
      expect(pass(without), isNot(contains(ownFree.id)));
      expect(without.nextOwn().own, isNull);
    });

    test('source and has-an-alternative', () {
      const play = Filter(source: 'Google Play');
      expect(pass(play), [closedChat.id, adsGame.id]);
      expect(play.active, isTrue);
      expect(play.withoutSource().active, isFalse);
      expect(pass(const Filter().toggleAlternative()), [closedChat.id]);
    });

    test('typo hits show only when nothing has the query as written', () {
      expect(pass(const Filter().withQuery('chat')), [closedChat.id, freeChat.id]);
      expect(pass(const Filter().withQuery('mistery')), [mystery.id]);
      // Closed and checked are both near: the one that starts on the right letter comes first.
      expect(pass(const Filter().withQuery('zystery')), [mystery.id]);
      // Nothing is near: the one closest row stays.
      expect(pass(const Filter().withQuery('xqzwxqzw')), hasLength(1));
      expect(const Filter(query: 'chat').apply(const []), isEmpty);
    });
  });

  group('sort', () {
    final items = audited([closedChat, half, mystery, freeChat]);
    List<String> by(Sort? sort) => ids(Sort.apply(items, sort));

    test('the same key goes up, down, off; another key starts up', () {
      final up = Sort.next(null, SortKey.name)!;
      expect((up.key, up.descending), (SortKey.name, false));
      final down = Sort.next(up, SortKey.name)!;
      expect((down.key, down.descending), (SortKey.name, true));
      expect(Sort.next(down, SortKey.name), isNull);
      expect(Sort.next(down, SortKey.fit)!.descending, isFalse);
    });

    test('orders both ways and keeps the scan order for ties', () {
      expect(by(null), [closedChat.id, mystery.id, half.id, freeChat.id]);
      expect(by(const Sort(SortKey.name)), [closedChat.id, freeChat.id, half.id, mystery.id]);
      expect(by(const Sort(SortKey.name, descending: true)), [mystery.id, half.id, freeChat.id, closedChat.id]);
      expect(by(const Sort(SortKey.verdict)), [freeChat.id, half.id, closedChat.id, mystery.id]);
    });

    test('rows without a rating stay last in both directions', () {
      expect(by(const Sort(SortKey.fit)), [half.id, closedChat.id, mystery.id, freeChat.id]);
      expect(by(const Sort(SortKey.effort, descending: true)), [half.id, closedChat.id, mystery.id, freeChat.id]);
      expect(by(const Sort(SortKey.effort)), [closedChat.id, half.id, mystery.id, freeChat.id]);
    });
  });

  group('prompt', () {
    test('free apps need none', () {
      expect(ids(promptable(audited([closedChat, freeChat, ownBare]))), [closedChat.id, ownBare.id]);
    });

    test('one app: its name on top and every fact', () {
      final prompt = buildPrompt([itemOf(closedChat)]);
      expect(prompt, startsWith('Replace Closed Chat with a free Android app\n'));
      expect(prompt, isNot(contains('one app at a time')));
      expect(prompt, contains('- package: `com.closed.chat`, version 4.2, from: Google Play'));
      expect(prompt, contains('- licence: none found'));
      expect(
        prompt,
        contains(
          '- alternatives: Free Chat, Izzy Chat, Web Chat; fit: Good; '
          'build-it effort: L · 1–6 months (calls and groups); '
          'lock-in: the friends stay behind; already installed: Free Chat',
        ),
      );
    });

    test('several apps: counted, in order, gaps spelled out', () {
      final prompt = buildPrompt([itemOf(half), itemOf(mystery)]);
      expect(prompt, startsWith('Replace 2 phone apps with a free Android app\n'));
      expect(prompt, contains('one app at a time'));
      expect(
        prompt,
        contains('- alternatives: none named; fit: None; build-it effort: XL · infeasible (a whole network)'),
      );
      expect(prompt, contains('- alternatives: none yet'));
      expect(prompt, contains('version unknown'));
      expect(prompt.indexOf('### Half'), lessThan(prompt.indexOf('### Mystery')));
    });
  });

  group('the 15 KB note cap', () {
    /// [count] apps with Polish names (two bytes a letter); every third has no alternative yet.
    List<Item> many(int count) => [
      for (var i = 0; i < count; i++)
        Item(
          app: InstalledApp(id: 'pl.zolw.app$i.', label: 'Żółw śpi $i', version: '4.2'),
          verdict: Verdict.nonfree,
          reason: 'closed client and server',
          license: 'Proprietary',
          url: '',
          source: 'Google Play',
          alternative: i % 3 == 2 ? null : itemOf(i % 3 == 0 ? closedChat : half).alternative,
        ),
    ];
    int bytes(String text) => utf8.encode(text).length;
    int named(String prompt, List<Item> items) => items.where((item) => prompt.contains('`${item.id}`')).length;

    test('any number of apps fits, and up to 200 of them are all in it', () {
      for (var count = 1; count <= 200; count++) {
        final items = many(count);
        final prompt = buildPrompt(items);
        expect(bytes(prompt), lessThanOrEqualTo(maxPromptBytes), reason: '$count apps');
        expect(named(prompt, items), count);
      }
    });

    test('the more apps, the less about each', () {
      expect(buildPrompt(many(20)), allOf(contains('- licence: Proprietary'), isNot(contains('Shortened'))));
      final rows = buildPrompt(many(60));
      expect(rows, contains('(Shortened to fit a 15 KB note.'));
      expect(
        rows,
        contains(
          '- Żółw śpi 0 `pl.zolw.app0.`, Google Play, Non-free, Proprietary; '
          'alternatives: Free Chat, Izzy Chat, Web Chat; fit: Good; '
          'build-it effort: L · 1–6 months (calls and groups); '
          'lock-in: the friends stay behind; already installed: Free Chat\n',
        ),
      );
      final short = buildPrompt(many(120));
      expect(
        short,
        contains(
          '- Żółw śpi 0 `pl.zolw.app0.`: Free Chat (installed), Izzy Chat, Web Chat; '
          'fit Good, effort L · 1–6 months\n'
          '- Żółw śpi 1 `pl.zolw.app1.`: none named; fit None, effort XL · infeasible\n'
          '- Żółw śpi 2 `pl.zolw.app2.`: none yet\n',
        ),
      );
      expect(buildPrompt(many(200)), contains('- Żółw śpi 0 `pl.zolw.app0.`\n- Żółw śpi 1 `pl.zolw.app1.`\n'));
    });

    test('hundreds: the first ones, and how many are missing', () {
      final items = many(900);
      final prompt = buildPrompt(items);
      expect(bytes(prompt), inInclusiveRange(maxPromptBytes - 100, maxPromptBytes));
      final kept = named(prompt, items);
      expect(kept, greaterThan(200));
      expect(prompt, endsWith('\n- and ${900 - kept} more that did not fit; ask me for them after these.'));
    });
  });
}
