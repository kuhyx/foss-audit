// The controller against a faked Android side.
import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/audit/filter.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/phone.dart';

import 'support.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late FakeAndroid android;
  late FakeBundle bundle;
  late AuditController c;

  setUp(() {
    android = FakeAndroid();
    bundle = FakeBundle();
    c = controllerFor(bundle);
  });

  test('before the first scan everything is empty', () {
    expect(c.items, isNull);
    expect([c.counted, c.rows, c.wins, c.selectedItems], everyElement(isEmpty));
    expect(c.view, AuditView.list);
  });

  test('a scan audits the phone; a second one meanwhile does nothing', () async {
    final first = c.scan();
    expect(c.scanning, isTrue);
    await c.scan();
    await first;
    expect(c.scanning, isFalse);
    expect(ids(c.items!), scanOrder);
    expect(android.calls, ['apps']);
  });

  test('a failed scan says why and the next one recovers', () async {
    android.broken = true;
    await c.scan();
    expect(c.error, contains('no package manager'));
    expect(c.scanning, isFalse);
    android.broken = false;
    await c.scan();
    expect(c.error, isNull);
    expect(c.items, isNotNull);
  });

  test('unreadable data files are an error too, and are read again', () async {
    bundle.broken = true;
    await c.scan();
    expect(c.error, contains('no such file'));
    bundle.broken = false;
    await c.scan();
    expect(c.error, isNull);
  });

  test('the summary counts background parts only when they are shown', () async {
    await c.scan();
    expect(c.counted, hasLength(phoneApps.length - 1));
    c.filter = const Filter(background: true, query: 'chat');
    expect(c.counted, hasLength(phoneApps.length));
    expect(ids(c.rows), [closedChat.id, freeChat.id]);
  });

  test('drilling opens the list on one verdict or one source and keeps the background choice', () async {
    await c.scan();
    c
      ..filter = const Filter(background: true, query: 'x')
      ..view = AuditView.summary
      ..drill(verdict: Verdict.partial);
    expect(c.view, AuditView.list);
    expect(ids(c.rows), [adsGame.id, half.id]);
    c.drill(source: 'system');
    expect(ids(c.rows), [camera.id, radio.id]);
  });

  test('sorting cycles', () async {
    await c.scan();
    c.sortBy(SortKey.name);
    expect(c.rows.first.id, adsGame.id);
    c.sortBy(SortKey.name);
    expect(c.rows.first.id, ownNew.id);
    c.sortBy(SortKey.name);
    expect(c.sort, isNull);
  });

  test('ticking: one, off again, all of the open tab, none', () async {
    await c.scan();
    c.toggleSelected(half.id);
    expect(c.selected, {half.id});
    c
      ..view = AuditView.wins
      ..selectAllShown();
    expect(ids(c.selectedItems), [closedChat.id, half.id]);
    c.toggleSelected(half.id);
    expect(c.selected, {closedChat.id});
    c.clearSelection();
    expect(c.selected, isEmpty);
  });

  test('uninstall asks per app, skips system apps and drops what is gone from the selection', () async {
    await c.scan();
    android.refused = {half.id};
    for (final app in [closedChat, half, camera]) {
      c.toggleSelected(app.id);
    }
    expect(await c.uninstall(c.selectedItems), isFalse);
    expect(android.calls, ['apps', 'uninstall com.closed.chat', 'uninstall org.half.app', 'apps']);
    expect(c.selected, {half.id, camera.id});
    android.refused = {};
    expect(await c.uninstall(c.selectedItems), isTrue);
    expect(c.selected, {camera.id});
  });

  test('icons are asked for once; a failure is no icon', () async {
    expect(await c.icon(closedChat.id), isNotEmpty);
    expect(c.icon(closedChat.id), same(c.icon(closedChat.id)));
    expect(await c.icon(mystery.id), isNull);
    expect(await const Phone().icon(half.id), isNull);
  });

  test('the copied prompt leaves the free apps out', () async {
    await c.scan();
    await c.copyPrompt([itemOf(closedChat), itemOf(freeChat)]);
    expect(android.clipboard, startsWith('Replace Closed Chat with'));
  });
}
