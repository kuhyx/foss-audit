import 'dart:async';

import 'package:design_system/design_system.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/ui/app_page.dart';
import 'package:foss_audit/ui/marks.dart';
import 'package:material_ui/material_ui.dart';

/// The rows of a tab. A tap opens the app's page; a long press starts ticking, then a tap ticks.
class AuditList extends StatelessWidget {
  const AuditList({required this.controller, required this.items, super.key});

  final AuditController controller;
  final List<Item> items;

  @override
  Widget build(BuildContext context) {
    if (items.isEmpty) {
      return Center(child: Mark(Icons.block, 'Nothing here', size: 48, color: Theme.of(context).colorScheme.outline));
    }
    return RefreshIndicator(
      onRefresh: controller.scan,
      child: ListView.builder(
        physics: const AlwaysScrollableScrollPhysics(),
        itemCount: items.length,
        itemBuilder: (context, index) => _row(context, items[index]),
      ),
    );
  }

  Widget _row(BuildContext context, Item item) {
    final ticking = controller.selected.isNotEmpty;
    return AuditRow(
      controller: controller,
      item: item,
      selected: controller.selected.contains(item.id),
      onTap: ticking
          ? () => controller.toggleSelected(item.id)
          : () => unawaited(
              Navigator.of(context).push(
                MaterialPageRoute<void>(
                  builder: (_) => AppPage(controller: controller, id: item.id),
                ),
              ),
            ),
      onLongPress: () => controller.toggleSelected(item.id),
    );
  }
}

/// One app: what it is, what could replace it, how well, and how hard an own one would be.
class AuditRow extends StatelessWidget {
  const AuditRow({
    required this.controller,
    required this.item,
    required this.selected,
    required this.onTap,
    required this.onLongPress,
    super.key,
  });

  final AuditController controller;
  final Item item;
  final bool selected;
  final VoidCallback onTap;
  final VoidCallback onLongPress;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    final alternative = item.alternative;
    return Semantics(
      selected: selected,
      child: Material(
        color: selected ? theme.colorScheme.primaryContainer : Colors.transparent,
        child: InkWell(
          onTap: onTap,
          onLongPress: onLongPress,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: 10),
            child: Row(
              spacing: 12,
              children: [
                if (selected)
                  const SizedBox.square(dimension: 40, child: Icon(Icons.check_circle))
                else
                  AppIcon(controller: controller, id: item.id),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    spacing: 2,
                    children: [
                      Text(item.name, maxLines: 1, overflow: TextOverflow.ellipsis, style: theme.textTheme.titleSmall),
                      Text(
                        item.license.isEmpty ? item.reason : item.license,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: muted,
                      ),
                      if (item.hasCandidates) _candidates(theme),
                    ],
                  ),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  spacing: 6,
                  children: [
                    Row(
                      spacing: 6,
                      children: [
                        if (item.own) const Mark(Icons.person, 'Own app'),
                        if (item.toReplace && alternative == null)
                          Mark(Icons.warning_amber, 'Not researched yet', color: context.statusColors.warning),
                        VerdictMark(item.verdict),
                      ],
                    ),
                    if (alternative != null) ...[Bars.fit(alternative.fit), Bars.effort(alternative.effort)],
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _candidates(ThemeData theme) => Row(
    spacing: AppSpacing.xs,
    children: [
      Mark(
        item.hasInstalledCandidate ? Icons.task_alt : Icons.eco,
        item.hasInstalledCandidate ? 'Alternative installed' : 'Alternatives',
        size: 14,
      ),
      Expanded(
        child: Text(
          item.alternative!.candidates.map((candidate) => candidate.name).join(', '),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.bodySmall,
        ),
      ),
    ],
  );
}
