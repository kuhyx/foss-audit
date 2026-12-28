import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:foss_audit/audit/filter.dart';
import 'package:foss_audit/audit/knowledge.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/audit/prompt.dart';
import 'package:foss_audit/phone.dart';

/// The three tabs, in bar order.
enum AuditView { summary, list, wins }

/// All state of the app; the widgets only read it and call its methods.
class AuditController extends ChangeNotifier {
  AuditController({required this.phone, required this.bundle});

  final Phone phone;
  final AssetBundle bundle;
  final Map<String, Future<Uint8List?>> _icons = {};
  Knowledge? _knowledge;

  /// Every audited app, null until the first scan is done.
  List<Item>? get items => _items;
  List<Item>? _items;

  /// Why the last scan failed.
  String? get error => _error;
  String? _error;

  bool get scanning => _scanning;
  bool _scanning = false;

  AuditView get view => _view;
  AuditView _view = AuditView.list;
  set view(AuditView view) => _change(() => _view = view);

  Filter get filter => _filter;
  Filter _filter = const Filter();
  set filter(Filter filter) => _change(() => _filter = filter);

  Sort? get sort => _sort;
  Sort? _sort;

  /// Ids of the ticked apps.
  Set<String> get selected => _selected;
  Set<String> _selected = {};

  void _change(void Function() change) {
    change();
    notifyListeners();
  }

  /// Reads the installed apps again. A second call during a scan does nothing.
  Future<void> scan() async {
    if (_scanning) return;
    _change(() => _scanning = true);
    try {
      final knowledge = _knowledge ??= await Knowledge.load(bundle);
      final items = knowledge.audit(await phone.apps());
      _items = items;
      _selected = _selected.intersection({for (final item in items) item.id});
      _error = null;
    } on Exception catch (e) {
      _error = '$e';
    } finally {
      _change(() => _scanning = false);
    }
  }

  /// What the summary counts: all apps, without background parts and switched-off apps unless they are shown.
  List<Item> get counted => Filter(background: _filter.background).apply(_items ?? const []);

  /// The list's rows.
  List<Item> get rows => Sort.apply(_filter.apply(_items ?? const []), _sort);

  /// Apps whose good free alternative is already installed.
  List<Item> get wins => [
    for (final item in _items ?? const <Item>[])
      if (item.easyWin) item,
  ];

  void sortBy(SortKey key) => _change(() => _sort = Sort.next(_sort, key));

  /// From the summary into the matching part of the list.
  void drill({Verdict? verdict, String? source}) => _change(() {
    _filter = Filter(verdicts: {?verdict}, source: source, background: _filter.background);
    _view = AuditView.list;
  });

  void toggleSelected(String id) =>
      _change(() => _selected = _selected.contains(id) ? ({..._selected}..remove(id)) : {..._selected, id});

  void clearSelection() => _change(() => _selected = {});

  /// The rows of the open tab.
  List<Item> get shown => _view == AuditView.wins ? wins : rows;

  void selectAllShown() => _change(() => _selected = {..._selected, for (final item in shown) item.id});

  List<Item> get selectedItems => [
    for (final item in _items ?? const <Item>[])
      if (_selected.contains(item.id)) item,
  ];

  Future<Uint8List?> icon(String id) => _icons[id] ??= phone.icon(id);

  Future<void> copyPrompt(Iterable<Item> items) => phone.copy(buildPrompt(promptable(items)));

  /// One Android dialog per app, one after the other; system apps have no uninstall. True when all are gone.
  Future<bool> uninstall(Iterable<Item> items) async {
    var all = true;
    for (final item in items) {
      if (item.app.system) continue;
      all = await phone.uninstall(item.id) && all;
    }
    await scan();
    return all;
  }
}
