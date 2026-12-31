import 'dart:async';

import 'package:design_system/design_system.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/ui/audit_list.dart';
import 'package:foss_audit/ui/filter_bar.dart';
import 'package:foss_audit/ui/selection_actions.dart';
import 'package:foss_audit/ui/summary_view.dart';
import 'package:material_ui/material_ui.dart';

/// The one screen: the open tab and the tab bar; the page's buttons float in the corner.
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
      child: AppPage(
        name: 'FOSS audit',
        actions: c.selected.isEmpty ? [_rescan()] : selectionActions(c),
        body: Stack(
          children: [
            Positioned.fill(child: _body(context)),
            if (c.scanning && c.items != null)
              const Positioned(top: 0, left: 0, right: 0, child: LinearProgressIndicator()),
          ],
        ),
        bottomNavigationBar: NavigationBar(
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

  Widget _count(int count, IconData icon) =>
      Badge.count(count: count, maxCount: 9999, isLabelVisible: c.items != null, child: Icon(icon));

  Widget _rescan() =>
      IconButton(tooltip: 'Rescan', onPressed: c.scanning ? null : c.scan, icon: const Icon(Icons.refresh));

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
    if (c.items == null) return const Center(child: AppProgress(semanticsLabel: 'Scanning'));
    return switch (c.view) {
      AuditView.summary => SummaryView(controller: c),
      AuditView.list => AuditList(
        controller: c,
        items: c.rows,
        header: Column(
          children: [
            Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: SearchField(controller: c),
            ),
            FilterBar(controller: c),
          ],
        ),
      ),
      AuditView.wins => AuditList(controller: c, items: c.wins),
    };
  }
}
