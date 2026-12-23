import 'package:design_system/design_system.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/ui/marks.dart';
import 'package:material_ui/material_ui.dart';

/// "38%", and "<1%" where rounding would read as none at all.
String percent(int part, int whole) {
  if (whole == 0) return '0%';
  final value = part * 100 / whole;
  return value > 0 && value < 1 ? '<1%' : '${value.round()}%';
}

/// The numbers: one tile per verdict, then the same split for each source. A tap opens the matching list.
class SummaryView extends StatelessWidget {
  const SummaryView({required this.controller, super.key});

  final AuditController controller;

  @override
  Widget build(BuildContext context) {
    final items = controller.counted;
    final counts = countVerdicts(items);
    final sources = <String, List<Item>>{};
    for (final item in items) {
      sources.putIfAbsent(item.source, () => []).add(item);
    }
    final bySize = sources.entries.toList()..sort((a, b) => b.value.length.compareTo(a.value.length));
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        Row(
          spacing: AppSpacing.sm,
          children: [
            for (final verdict in Verdict.values)
              Expanded(
                child: _Tile(
                  verdict: verdict,
                  count: counts[verdict] ?? 0,
                  share: percent(counts[verdict] ?? 0, items.length),
                  onTap: () => controller.drill(verdict: verdict),
                ),
              ),
          ],
        ),
        const SizedBox(height: AppSpacing.md),
        VerdictBar(counts: counts, height: 20),
        const SizedBox(height: AppSpacing.lg),
        for (final MapEntry(:key, :value) in bySize)
          InkWell(
            onTap: () => controller.drill(source: key),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 10),
              child: Column(
                spacing: 6,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text(key, maxLines: 1, overflow: TextOverflow.ellipsis)),
                      Text('${value.length}'),
                    ],
                  ),
                  VerdictBar(counts: countVerdicts(value)),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _Tile extends StatelessWidget {
  const _Tile({required this.verdict, required this.count, required this.share, required this.onTap});

  final Verdict verdict;
  final int count;
  final String share;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Card(
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: AppSpacing.md),
          child: Column(
            spacing: AppSpacing.xs,
            children: [
              VerdictMark(verdict, size: 28),
              Text('$count', style: text.headlineMedium),
              Text(share, style: text.bodySmall),
            ],
          ),
        ),
      ),
    );
  }
}
