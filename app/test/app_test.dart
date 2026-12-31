// The whole app on a faked phone, driven like a user would.
import 'dart:async';

import 'package:design_system/design_system.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/main.dart' as app;
import 'package:foss_audit/ui/audit_list.dart';
import 'package:foss_audit/ui/filter_bar.dart';
import 'package:foss_audit/ui/summary_view.dart';
import 'package:material_ui/material_ui.dart';

import 'drive.dart';
import 'support.dart';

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
    expect(find.byType(AppProgress), findsOneWidget);
    await controller.scan();
    await tester.pumpAndSettle();
    expect(find.byType(AppProgress), findsNothing);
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
    await press(tester, chip('Background and switched-off apps'));
    expect(rows(tester), contains('Radio Service'));
    expect(chip('Reset'), findsNothing);
  });

  testWidgets('a switched-off app shows only with the background ones, marked, without a prompt', (tester) async {
    await open(tester);
    android.apps.add(offMail);
    await controller.scan();
    await tester.pumpAndSettle();
    expect(controller.counted.map((item) => item.id), isNot(contains(offMail.id)));
    expect(rows(tester), isNot(contains('Off Mail')));
    await press(tester, chip('Background and switched-off apps'));
    final mail = find.widgetWithText(AuditRow, 'Off Mail');
    await tester.scrollUntilVisible(mail, 100, scrollable: find.byType(Scrollable).first);
    expect(tester.getSemantics(mail).label, contains('Switched off'));
    expect(find.descendant(of: mail, matching: find.byIcon(Icons.warning_amber)), findsNothing);
    await press(tester, mail);
    expect(find.bySemanticsLabel(RegExp('Switched off')), findsOneWidget);
    expect(find.byTooltip('Prompt'), findsNothing);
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

  testWidgets('nothing overflows on a small phone with big letters', (tester) async {
    await open(tester, size: const Size(320, 568), textScale: 2);
    await press(tester, find.text('Closed Chat'));
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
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
