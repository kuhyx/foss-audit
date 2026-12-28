// Opens the whole app on the faked phone and drives it like a user would; shared by the widget tests.
import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/main.dart' as app;
import 'package:foss_audit/ui/audit_list.dart';
import 'package:foss_audit/ui/filter_bar.dart';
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
