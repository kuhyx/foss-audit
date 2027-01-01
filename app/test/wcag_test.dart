// WCAG 2.2 level AAA on every screen and state of the app.
import 'dart:async';

import 'package:design_system/testing.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/ui/audit_list.dart';
import 'package:material_ui/material_ui.dart';

import 'drive.dart';

void main() {
  testWidgets('the three tabs', (tester) async {
    await open(tester);
    await expectWcagAaa(tester);
    await tab(tester, Icons.bar_chart);
    await expectWcagAaa(tester);
    await tab(tester, Icons.bolt);
    await expectWcagAaa(tester);
  });

  testWidgets('the first scan, then a rescan over the list', (tester) async {
    await open(tester, scan: false);
    await expectWcagAaa(tester);
    await controller.scan();
    await tester.pumpAndSettle();
    android.slow = Completer();
    final scan = controller.scan();
    await tester.pump();
    await expectWcagAaa(tester);
    android.slow!.complete();
    await scan;
    await tester.pumpAndSettle();
  });

  testWidgets('a failed scan', (tester) async {
    await open(tester);
    android.broken = true;
    await press(tester, find.byTooltip('Rescan'));
    await expectWcagAaa(tester);
  });

  testWidgets('search, filters, sorting and an empty list', (tester) async {
    await open(tester);
    await press(tester, chip('Non-free'));
    await press(tester, chip('Own apps: shown'));
    await press(tester, chip('Sort: Name'));
    await expectWcagAaa(tester);
    await tester.enterText(find.byType(TextField), 'nothing has this name');
    await tester.pumpAndSettle();
    await expectWcagAaa(tester);
  });

  testWidgets('a list narrowed to one source', (tester) async {
    await open(tester);
    controller.drill(source: controller.items!.first.source);
    await tester.pumpAndSettle();
    await expectWcagAaa(tester);
  });

  testWidgets('ticked rows', (tester) async {
    await open(tester);
    await tester.longPress(find.byType(AuditRow).first);
    await tester.pumpAndSettle();
    await expectWcagAaa(tester);
  });

  for (final row in ['Camera', 'Closed Chat', 'Mystery', 'Free Chat']) {
    testWidgets('the page of $row', (tester) async {
      await open(tester);
      await press(tester, find.widgetWithText(AuditRow, row));
      await expectWcagAaa(tester);
    });
  }
}
