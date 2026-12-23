import 'package:foss_audit/audit/prompt.dart';
import 'package:foss_audit/controller.dart';
import 'package:material_ui/material_ui.dart';

/// Takes the search bar's place while apps are ticked: how many, and what to do with them.
class SelectionBar extends StatelessWidget implements PreferredSizeWidget {
  const SelectionBar({required this.controller, super.key});

  final AuditController controller;

  @override
  Size get preferredSize => const Size.fromHeight(kToolbarHeight);

  @override
  Widget build(BuildContext context) {
    final items = controller.selectedItems;
    final canCopy = promptable(items).isNotEmpty;
    final canUninstall = items.any((item) => !item.app.system);
    return AppBar(
      backgroundColor: Theme.of(context).colorScheme.surfaceContainerHighest,
      leading: IconButton(tooltip: 'Clear', onPressed: controller.clearSelection, icon: const Icon(Icons.close)),
      title: Text('${items.length}'),
      actions: [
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
      ],
    );
  }
}
