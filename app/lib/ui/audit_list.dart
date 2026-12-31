import 'dart:async';

import 'package:design_system/design_system.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/ui/item_page.dart';
import 'package:foss_audit/ui/marks.dart';
import 'package:material_ui/material_ui.dart';

/// The rows of a tab. A tap opens the app's page; a long press starts ticking, then a tap ticks.
class AuditList extends StatelessWidget {
  const AuditList({required this.controller, required this.items, this.header, super.key});

  final AuditController controller;
  final List<Item> items;

  /// What scrolls away above the rows: the search and the filters.
  final Widget? header;

  @override
  Widget build(BuildContext context) {
    final empty = Center(
      child: Mark(Icons.block, spoken: 'Nothing here', size: 48, color: Theme.of(context).colorScheme.outline),
    );
    final header = this.header;
    if (items.isEmpty && header == null) return empty;
    final above = header == null ? 0 : 1;
    return RefreshIndicator(
      onRefresh: controller.scan,
      child: ListView.builder(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: AppPage.room,
        itemCount: above + (items.isEmpty ? 1 : items.length),
        itemBuilder: (context, index) {
          if (index < above) return header!;
          if (items.isEmpty) {
            return Padding(padding: const EdgeInsets.only(top: AppSpacing.xl), child: empty);
          }
          return _row(context, items[index - above]);
        },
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
                  builder: (_) => ItemPage(controller: controller, id: item.id),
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
    final alternative = item.alternative;
    // A picked row is filled with the accent, so its marks take the ink that goes on it.
    final ink = selected ? Theme.of(context).colorScheme.onPrimary : null;
    return ListTile(
      selected: selected,
      onTap: onTap,
      onLongPress: onLongPress,
      leading: selected
          ? const SizedBox.square(dimension: 40, child: Icon(Icons.check_circle))
          : AppIcon(controller: controller, id: item.id),
      title: Text(item.name, maxLines: 1, overflow: TextOverflow.ellipsis),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 2,
        children: [
          Text(item.license.isEmpty ? item.reason : item.license, maxLines: 1, overflow: TextOverflow.ellipsis),
          if (item.hasCandidates) _candidates(ink),
        ],
      ),
      // 20 + 14 + 14 with two gaps of 4: the 56 px a row gives its trailing part.
      trailing: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.end,
        spacing: AppSpacing.xs,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            spacing: 6,
            children: [
              if (item.off) Mark(Icons.power_settings_new, spoken: 'Switched off', color: ink),
              if (item.own) Mark(Icons.person, spoken: 'Own app', color: ink),
              if (item.toReplace && alternative == null)
                Mark(Icons.warning_amber, spoken: 'Not researched yet', color: ink ?? context.statusColors.warning),
              VerdictMark(item.verdict, color: ink),
            ],
          ),
          if (alternative != null) ...[
            Bars.fit(alternative.fit, color: ink),
            Bars.effort(alternative.effort, color: ink),
          ],
        ],
      ),
    );
  }

  Widget _candidates(Color? ink) => Row(
    spacing: AppSpacing.xs,
    children: [
      Mark(
        item.hasInstalledCandidate ? Icons.task_alt : Icons.eco,
        spoken: item.hasInstalledCandidate ? 'Alternative installed' : 'Alternatives',
        size: 14,
        color: ink,
      ),
      Expanded(
        child: Text(
          item.alternative!.candidates.map((candidate) => candidate.name).join(', '),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
      ),
    ],
  );
}
