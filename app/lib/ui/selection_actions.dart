import 'package:foss_audit/audit/prompt.dart';
import 'package:foss_audit/controller.dart';
import 'package:material_ui/material_ui.dart';

/// The page's buttons while apps are ticked: end it (badged with how many), and what to do with them.
List<Widget> selectionActions(AuditController controller) {
  final items = controller.selectedItems;
  final canCopy = promptable(items).isNotEmpty;
  final canUninstall = items.any((item) => !item.app.system);
  return [
    IconButton(
      tooltip: 'Clear',
      onPressed: controller.clearSelection,
      icon: Badge.count(count: items.length, maxCount: 9999, child: const Icon(Icons.close)),
    ),
    IconButton(tooltip: 'All', onPressed: controller.selectAllShown, icon: const Icon(Icons.select_all)),
    IconButton(
      tooltip: 'Prompt',
      onPressed: canCopy ? () => controller.copyPrompt(items) : null,
      icon: const Icon(Icons.auto_awesome),
    ),
    IconButton(
      tooltip: 'Uninstall',
      onPressed: canUninstall ? () => controller.uninstall(items) : null,
      icon: const Icon(Icons.delete_outline),
    ),
  ];
}
