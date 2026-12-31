// One app's page and ticking several, driven like a user would.
import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/ui/audit_list.dart';
import 'package:material_ui/material_ui.dart';

import 'drive.dart';
import 'support.dart';

void main() {
  group('item page', () {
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
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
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
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.byType(AuditRow), findsWidgets);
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
}
