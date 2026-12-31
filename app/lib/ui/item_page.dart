import 'dart:async';

import 'package:design_system/design_system.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/audit/prompt.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/ui/marks.dart';
import 'package:material_ui/material_ui.dart';

/// One app in full: the evidence for its verdict, each alternative with a link, and the work an own one takes.
class ItemPage extends StatelessWidget {
  const ItemPage({required this.controller, required this.id, super.key});

  final AuditController controller;
  final String id;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (context, _) {
      final item = controller.items!.where((item) => item.id == id).firstOrNull;
      // Uninstalled from outside while its page is open.
      if (item == null) return const AppPage(body: SizedBox.shrink());
      return AppPage(
        name: item.name,
        actions: _actions(context, item),
        body: ListView(
          padding: const EdgeInsets.fromLTRB(AppSpacing.md, AppSpacing.md, AppSpacing.md, 0) + AppPage.room,
          children: [
            _header(context, item),
            const SizedBox(height: AppSpacing.lg),
            _line(VerdictMark(item.verdict), item.reason),
            if (item.license.isNotEmpty)
              _line(const Mark(Icons.description, spoken: 'Licence', size: 20), item.license),
            _line(const Mark(Icons.download, spoken: 'Source', size: 20), item.source),
            if (item.url.isNotEmpty)
              _line(const Mark(Icons.link, spoken: 'Home page', size: 20), item.url, link: item.url),
            if (item.alternative case final alternative?) ..._alternative(context, alternative),
            if (item.toReplace && item.alternative == null)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.lg),
                child: Mark(
                  Icons.warning_amber,
                  spoken: 'Alternatives: not researched yet',
                  size: 32,
                  color: context.statusColors.warning,
                ),
              ),
          ],
        ),
      );
    },
  );

  List<Widget> _actions(BuildContext context, Item item) => [
    if (promptable([item]).isNotEmpty)
      IconButton(
        tooltip: 'Prompt',
        onPressed: () => controller.copyPrompt([item]),
        icon: const Icon(Icons.auto_awesome),
      ),
    IconButton(
      tooltip: 'Settings',
      onPressed: () => controller.phone.openSettings(id),
      icon: const Icon(Icons.settings),
    ),
    if (!item.app.system)
      IconButton(
        tooltip: 'Uninstall',
        onPressed: () => _uninstall(context, item),
        icon: const Icon(Icons.delete_outline),
      ),
  ];

  Future<void> _uninstall(BuildContext context, Item item) async {
    final navigator = Navigator.of(context);
    if (await controller.uninstall([item])) navigator.pop();
  }

  Widget _header(BuildContext context, Item item) {
    final text = Theme.of(context).textTheme;
    return Row(
      spacing: AppSpacing.md,
      children: [
        AppIcon(controller: controller, id: id, size: 64),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(item.name, style: text.titleLarge),
              Text(id, style: text.bodySmall),
              Text(item.app.version, style: text.bodySmall),
            ],
          ),
        ),
        if (item.off) const Mark(Icons.power_settings_new, spoken: 'Switched off', size: 24),
        if (item.own) const Mark(Icons.person, spoken: 'Own app', size: 24),
      ],
    );
  }

  Widget _line(Widget mark, String text, {String? link}) {
    if (link != null) {
      return ListTile(contentPadding: EdgeInsets.zero, leading: mark, title: Text(text), onTap: () => _open(link));
    }
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 12,
        children: [
          mark,
          Expanded(child: Text(text)),
        ],
      ),
    );
  }

  void _open(String url) => unawaited(controller.phone.openLink(url));

  List<Widget> _alternative(BuildContext context, Alternative alternative) {
    final muted = Theme.of(context).textTheme.bodySmall;
    return [
      const Divider(height: AppSpacing.xl),
      _rated(Bars.effort(alternative.effort), alternative.effort.label, alternative.why),
      _rated(Bars.fit(alternative.fit), '', alternative.lockIn),
      for (final candidate in alternative.candidates)
        AppCard(
          margin: const EdgeInsets.only(top: AppSpacing.sm),
          padding: EdgeInsets.zero,
          onTap: () => _open(candidate.url),
          child: ListTile(
            leading: candidate.installed
                ? Mark(Icons.task_alt, spoken: 'Installed', size: 24, color: context.statusColors.success)
                : const Mark(Icons.eco, spoken: 'Alternative', size: 24),
            title: Text(candidate.name),
            subtitle: Text(Uri.parse(candidate.url).host, style: muted),
            trailing: const Icon(Icons.open_in_new, size: 18),
          ),
        ),
    ];
  }

  Widget _rated(Widget bars, String label, String text) => Padding(
    padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 12,
      children: [
        SizedBox(width: 64, child: bars),
        Expanded(child: Text([label, text].where((part) => part.isNotEmpty).join('\n'))),
      ],
    ),
  );
}
