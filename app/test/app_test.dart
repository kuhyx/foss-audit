// The whole app on a faked phone, driven like a user would.
import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/main.dart' as app;
import 'package:foss_audit/ui/audit_list.dart';
import 'package:foss_audit/ui/filter_bar.dart';
import 'package:foss_audit/ui/summary_view.dart';
import 'package:material_ui/material_ui.dart';

import 'support.dart';

late FakeAndroid android;
late AuditController controller;

Future<void> open(
  WidgetTester tester, {
  Size size = const Size(412, 915),
  double textScale = 1,
  bool scan = true,
}) async {
  tester.view
    ..physicalSize = size
    ..devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = textScale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);
  android = FakeAndroid();
  controller = controllerFor(FakeBundle());
  await tester.pumpWidget(app.FossAuditApp(controller: controller));
  if (!scan) return;
  await controller.scan();
  await tester.pumpAndSettle();
}

/// The names in the list, top to bottom.
List<String> rows(WidgetTester tester) => [
  for (final row in tester.widgetList<AuditRow>(find.byType(AuditRow))) row.item.name,
];

Finder chip(String spoken) => find.byWidgetPredicate((widget) => widget is GlyphChip && widget.spoken == spoken);

Future<void> press(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> tab(WidgetTester tester, IconData icon) => press(tester, find.byIcon(icon));

const _tabs = ['Summary', 'List', 'Wins'];

/// Every text on screen that is not in [allowed]: the app itself shows no words, like the desktop UI.
/// The tab bar builds its labels but never paints them.
List<String> strayWords(WidgetTester tester, Iterable<String> allowed) => [
  for (final text in tester.widgetList<Text>(find.byType(Text)))
    if (text.data case final data? when RegExp('[a-zA-Z]').hasMatch(data) && ![...allowed, ..._tabs].contains(data))
      data,
];

void main() {
  testWidgets('opens on the list: what each app is, what could replace it, how hard an own one is', (tester) async {
    await open(tester);
    expect(rows(tester).take(3), ['Camera', 'Closed Chat', 'Mystery']);
    final chat = find.widgetWithText(AuditRow, 'Closed Chat');
    expect(find.descendant(of: chat, matching: find.text('Free Chat, Izzy Chat, Web Chat')), findsOneWidget);
    for (final spoken in ['Non-free', 'Fit: Good', 'Effort: L · 1–6 months', 'Alternative installed']) {
      expect(tester.getSemantics(chat).label, contains(spoken));
    }
    final mystery = find.widgetWithText(AuditRow, 'Mystery');
    expect(find.descendant(of: mystery, matching: find.byIcon(Icons.warning_amber)), findsOneWidget);
  });

  testWidgets('shows a spinner until the first scan is done', (tester) async {
    await open(tester, scan: false);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    await controller.scan();
    await tester.pumpAndSettle();
    expect(find.byType(CircularProgressIndicator), findsNothing);
  });

  testWidgets('a failed scan shows the reason and Rescan recovers', (tester) async {
    await open(tester);
    android.broken = true;
    await press(tester, find.byTooltip('Rescan'));
    expect(find.textContaining('no package manager'), findsOneWidget);
    android.broken = false;
    await press(tester, find.byTooltip('Rescan'));
    expect(find.byType(AuditRow), findsWidgets);
  });

  testWidgets('a rescan keeps the list and shows a thin bar', (tester) async {
    await open(tester);
    android.slow = Completer();
    final scan = controller.scan();
    await tester.pump();
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    expect(find.byType(AuditRow), findsWidgets);
    android.slow!.complete();
    await scan;
    await tester.pumpAndSettle();
    expect(find.byType(LinearProgressIndicator), findsNothing);
  });

  testWidgets('coming back to the app rescans; leaving it does not', (tester) async {
    await open(tester);
    android.apps.remove(closedChat);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    await tester.pumpAndSettle();
    expect(find.text('Closed Chat'), findsOneWidget);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(find.text('Closed Chat'), findsNothing);
  });

  testWidgets('pulling the list down rescans', (tester) async {
    await open(tester);
    await tester.fling(find.text('Camera'), const Offset(0, 400), 1200);
    await tester.pumpAndSettle();
    expect(android.calls, ['apps', 'apps']);
  });

  testWidgets('search narrows the list and its cross clears it', (tester) async {
    await open(tester);
    await tester.enterText(find.byType(TextField), 'mistery');
    await tester.pumpAndSettle();
    expect(rows(tester), ['Mystery']);
    await tester.enterText(find.byType(TextField), 'xqzwxqzw');
    await tester.pumpAndSettle();
    expect(rows(tester), hasLength(1));
    await press(tester, find.byTooltip('Clear'));
    expect(rows(tester).length, greaterThan(5));
    expect(find.byTooltip('Clear'), findsNothing);
  });

  testWidgets('chips that share no row leave the list empty', (tester) async {
    await open(tester);
    await press(tester, chip('FOSS (partial)'));
    await press(tester, chip('Own apps: shown'));
    expect(rows(tester), isEmpty);
    expect(find.bySemanticsLabel('Nothing here'), findsOneWidget);
  });

  testWidgets('chips filter, count and reset', (tester) async {
    await open(tester);
    expect(find.descendant(of: chip('FOSS (partial)'), matching: find.text('2')), findsOneWidget);
    await press(tester, chip('FOSS (partial)'));
    expect(rows(tester), ['Ads Game', 'Half']);
    await press(tester, chip('Reset'));
    await press(tester, chip('Own apps: shown'));
    expect(rows(tester), ['Own Bare', 'Own Free', 'Own New']);
    await press(tester, chip('Own apps: only'));
    expect(find.descendant(of: chip('Own apps: hidden'), matching: find.byIcon(Icons.person_off)), findsOneWidget);
    await press(tester, chip('Own apps: hidden'));
    await press(tester, chip('Has an alternative'));
    expect(rows(tester), ['Closed Chat']);
    await press(tester, chip('Has an alternative'));
    await press(tester, chip('Background system apps'));
    expect(rows(tester), contains('Radio Service'));
    expect(chip('Reset'), findsNothing);
  });

  testWidgets('sort buttons show their direction', (tester) async {
    await open(tester);
    await press(tester, chip('Sort: Name'));
    expect(rows(tester).first, 'Ads Game');
    await press(tester, chip('Sort: Name, ascending'));
    expect(rows(tester).first, 'Own New');
    await press(tester, chip('Sort: Name, descending'));
    expect(rows(tester).first, 'Camera');
  });

  testWidgets('summary: counts and shares, and a tap opens the matching list', (tester) async {
    await open(tester);
    await tab(tester, Icons.bar_chart);
    expect(find.byType(TextField), findsNothing);
    // 10 apps are counted: 5 non-free, 2 partly free, 3 free.
    expect(find.text('50%'), findsOneWidget);
    expect(find.text('20%'), findsOneWidget);
    expect(find.text('30%'), findsOneWidget);
    await press(tester, find.text('20%'));
    expect(rows(tester), ['Ads Game', 'Half']);
    await tab(tester, Icons.bar_chart);
    await press(tester, find.text('Google Play'));
    expect(rows(tester), ['Closed Chat', 'Ads Game']);
    // The chips of the set are wider, so the source one starts off the end of the strip.
    await tester.scrollUntilVisible(
      chip('Source: Google Play'),
      100,
      scrollable: find.descendant(of: find.byType(FilterBar), matching: find.byType(Scrollable)).first,
    );
    await press(tester, chip('Source: Google Play'));
    expect(rows(tester).first, 'Camera');
  });

  test('percent never rounds something down to nothing', () {
    expect([percent(0, 0), percent(0, 9), percent(1, 999), percent(1, 3)], ['0%', '0%', '<1%', '33%']);
  });

  testWidgets('wins: apps whose good alternative is already installed', (tester) async {
    await open(tester);
    await tab(tester, Icons.bolt);
    expect(rows(tester), ['Closed Chat']);
  });

  testWidgets('no words of its own on any tab', (tester) async {
    await open(tester);
    final content = {
      for (final item in controller.items!) ...[item.name, item.reason, item.license, item.source],
      'Free Chat, Izzy Chat, Web Chat',
    };
    expect(strayWords(tester, content), isEmpty);
    await tab(tester, Icons.bar_chart);
    expect(strayWords(tester, content), isEmpty);
    await tab(tester, Icons.bolt);
    expect(strayWords(tester, content), isEmpty);
  });

  group('app page', () {
    testWidgets('evidence, ratings and alternatives with working links', (tester) async {
      await open(tester);
      await press(tester, find.text('Closed Chat'));
      for (final text in ['com.closed.chat', '4.2', 'no licence found', 'Google Play']) {
        expect(find.text(text), findsOneWidget, reason: text);
      }
      expect(find.text('L · 1–6 months\ncalls and groups'), findsOneWidget);
      expect(find.text('the friends stay behind'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('^Installed')), findsOneWidget);
      await press(tester, find.text('Web Chat'));
      expect(android.calls.last, 'open https://chat.example.org/start');
      await press(tester, find.byTooltip('Settings'));
      expect(android.calls.last, 'settings com.closed.chat');
      await press(tester, find.byTooltip('Prompt'));
      expect(android.clipboard, contains('com.closed.chat'));
    });

    testWidgets('a free app: licence and home page, no prompt', (tester) async {
      await open(tester);
      controller.filter = controller.filter.withQuery('org.free');
      await tester.pumpAndSettle();
      await press(tester, find.text('Free Chat'));
      expect(find.byTooltip('Prompt'), findsNothing);
      expect(find.text('GPL-3.0-only'), findsOneWidget);
      await press(tester, find.text('https://example.org/free-chat'));
      expect(android.calls.last, 'open https://example.org/free-chat');
    });

    testWidgets('an unresearched app says so; an own app is marked; a system app has no uninstall', (tester) async {
      await open(tester);
      await press(tester, find.text('Camera'));
      expect(find.bySemanticsLabel('Alternatives: not researched yet'), findsOneWidget);
      expect(find.byTooltip('Uninstall'), findsNothing);
      await press(tester, find.byType(BackButton));
      controller.filter = controller.filter.withQuery('own bare');
      await tester.pumpAndSettle();
      await press(tester, find.text('Own Bare'));
      expect(find.bySemanticsLabel(RegExp('Own app')), findsOneWidget);
    });

    testWidgets('uninstall: refused stays on the page, done goes back to the list', (tester) async {
      await open(tester);
      await press(tester, find.text('Closed Chat'));
      android.refused = {closedChat.id};
      await press(tester, find.byTooltip('Uninstall'));
      expect(find.text('com.closed.chat'), findsOneWidget);
      android.refused = {};
      await press(tester, find.byTooltip('Uninstall'));
      expect(find.byType(AuditRow), findsWidgets);
      expect(find.text('Closed Chat'), findsNothing);
    });

    testWidgets('an app that vanishes under its page leaves an empty page with a way back', (tester) async {
      await open(tester);
      await press(tester, find.text('Closed Chat'));
      android.apps.remove(closedChat);
      await controller.scan();
      await tester.pumpAndSettle();
      expect(find.text('com.closed.chat'), findsNothing);
      expect(find.byType(BackButton), findsOneWidget);
    });
  });

  group('ticking', () {
    testWidgets('a long press starts it, taps go on, back ends it', (tester) async {
      await open(tester);
      await tester.longPress(find.text('Closed Chat'));
      await tester.pumpAndSettle();
      await press(tester, find.text('Mystery'));
      expect(controller.selected, {closedChat.id, mystery.id});
      expect(find.byIcon(Icons.check_circle), findsNWidgets(2));
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(controller.selected, isEmpty);
      expect(find.byType(TextField), findsOneWidget);
    });

    testWidgets('one prompt for all of them, and uninstall one after the other', (tester) async {
      await open(tester);
      await tester.longPress(find.text('Closed Chat'));
      await tester.pumpAndSettle();
      await press(tester, find.text('Mystery'));
      await press(tester, find.byTooltip('Prompt'));
      expect(android.clipboard, startsWith('Replace 2 phone apps'));
      await press(tester, find.byTooltip('Uninstall'));
      expect(android.calls.where((call) => call.startsWith('uninstall')), hasLength(2));
      expect(controller.selected, isEmpty);
    });

    testWidgets('all, then none; buttons that would do nothing are off', (tester) async {
      await open(tester);
      await tester.longPress(find.text('Camera'));
      await tester.pumpAndSettle();
      IconButton button(String tooltip) =>
          tester.widget(find.ancestor(of: find.byTooltip(tooltip), matching: find.byType(IconButton)).first);
      expect(button('Uninstall').onPressed, isNull);
      expect(button('Prompt').onPressed, isNotNull);
      await press(tester, find.byTooltip('All'));
      expect(controller.selected, hasLength(phoneApps.length - 1));
      await press(tester, find.byTooltip('Clear'));
      controller.toggleSelected(freeChat.id);
      await tester.pumpAndSettle();
      expect(button('Prompt').onPressed, isNull);
    });
  });

  testWidgets('nothing overflows on a small phone with big letters', (tester) async {
    await open(tester, size: const Size(320, 568), textScale: 2);
    await press(tester, find.text('Closed Chat'));
    await press(tester, find.byType(BackButton));
    await tab(tester, Icons.bar_chart);
    await tab(tester, Icons.bolt);
    expect(tester.takeException(), isNull);
  });

  testWidgets('main starts on the real data files', (tester) async {
    final phone = FakeAndroid();
    // runApp's warm-up frame reuses the last frame's time. Without a frame of this test's own, that is the
    // previous test's, later than this one's restarted clock, and the spinner asserts that time ran backwards.
    await tester.pumpWidget(const SizedBox());
    app.main();
    for (var i = 0; i < 100 && find.text('Closed Chat').evaluate().isEmpty; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(find.text('Closed Chat'), findsOneWidget);
    expect(phone.calls.first, 'apps');
  });
}
