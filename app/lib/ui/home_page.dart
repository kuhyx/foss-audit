import 'dart:async';

import 'package:foss_audit/controller.dart';
import 'package:foss_audit/ui/audit_list.dart';
import 'package:foss_audit/ui/filter_bar.dart';
import 'package:foss_audit/ui/selection_bar.dart';
import 'package:foss_audit/ui/summary_view.dart';
import 'package:material_ui/material_ui.dart';

/// The one screen: search on top, the open tab, the tab bar.
class HomePage extends StatefulWidget {
  const HomePage({required this.controller, super.key});

  final AuditController controller;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> with WidgetsBindingObserver {
  AuditController get c => widget.controller;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  // Back from a store or from Android's settings: apps may have come or gone.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(c.scan());
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: c,
    builder: (context, _) => PopScope(
      canPop: c.selected.isEmpty,
      onPopInvokedWithResult: (popped, _) {
        if (!popped) c.clearSelection();
      },
      child: Scaffold(
        appBar: c.selected.isEmpty ? _searchBar() : SelectionBar(controller: c),
        body: _body(context),
        bottomNavigationBar: NavigationBar(
          height: 56,
          labelBehavior: NavigationDestinationLabelBehavior.alwaysHide,
          selectedIndex: c.view.index,
          onDestinationSelected: (index) => c.view = AuditView.values[index],
          destinations: [
            const NavigationDestination(icon: Icon(Icons.bar_chart), label: 'Summary'),
            NavigationDestination(icon: _count(c.rows.length, Icons.view_list), label: 'List'),
            NavigationDestination(icon: _count(c.wins.length, Icons.bolt), label: 'Wins'),
          ],
        ),
      ),
    ),
  );

  Widget _count(int count, IconData icon) => Badge.count(
    count: count,
    maxCount: 9999,
    isLabelVisible: c.items != null,
    backgroundColor: Theme.of(context).colorScheme.surfaceContainerHighest,
    textColor: Theme.of(context).colorScheme.onSurface,
    child: Icon(icon),
  );

  PreferredSizeWidget _searchBar() => AppBar(
    title: c.view == AuditView.list ? SearchField(controller: c) : null,
    actions: [IconButton(tooltip: 'Rescan', onPressed: c.scanning ? null : c.scan, icon: const Icon(Icons.refresh))],
    bottom: c.scanning && c.items != null
        ? const PreferredSize(preferredSize: Size.fromHeight(2), child: LinearProgressIndicator(minHeight: 2))
        : null,
  );

  Widget _body(BuildContext context) {
    final error = c.error;
    if (error != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.warning_amber, size: 48, color: Theme.of(context).colorScheme.error, semanticLabel: 'Failed'),
            Padding(
              padding: const EdgeInsets.all(16),
              child: SelectableText(error, textAlign: TextAlign.center),
            ),
          ],
        ),
      );
    }
    if (c.items == null) return const Center(child: CircularProgressIndicator(semanticsLabel: 'Scanning'));
    return switch (c.view) {
      AuditView.summary => SummaryView(controller: c),
      AuditView.list => Column(
        children: [
          FilterBar(controller: c),
          Expanded(
            child: AuditList(controller: c, items: c.rows),
          ),
        ],
      ),
      AuditView.wins => AuditList(controller: c, items: c.wins),
    };
  }
}
