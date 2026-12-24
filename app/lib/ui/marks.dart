import 'package:design_system/design_system.dart';
import 'package:flutter/foundation.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/controller.dart';
import 'package:material_ui/material_ui.dart';

/// The app's picture vocabulary: no visible words of its own, like the desktop UI. What a mark means is its
/// spoken label; the names, licences and reasons around it are the content.
const verdictColors = {
  Verdict.foss: Color(0xFFC57293),
  Verdict.partial: Color(0xFF398FC0),
  Verdict.nonfree: Color(0xFFC85A32),
};

/// Fullness is freeness: the shape says the verdict without its colour.
const verdictIcons = {
  Verdict.foss: Icons.circle,
  Verdict.partial: Icons.contrast,
  Verdict.nonfree: Icons.circle_outlined,
};

class VerdictMark extends StatelessWidget {
  const VerdictMark(this.verdict, {this.size = 20, this.color, super.key});

  final Verdict verdict;
  final double size;

  /// Replaces the verdict's own colour where that would not be read (on the accent fill).
  final Color? color;

  @override
  Widget build(BuildContext context) =>
      Icon(verdictIcons[verdict], color: color ?? verdictColors[verdict], size: size, semanticLabel: verdict.label);
}

/// A muted icon with a spoken name.
class Mark extends StatelessWidget {
  const Mark(this.icon, this.spoken, {this.color, this.size = 16, super.key});

  final IconData icon;
  final String spoken;
  final Color? color;
  final double size;

  @override
  Widget build(BuildContext context) =>
      Icon(icon, size: size, color: color ?? Theme.of(context).colorScheme.onSurfaceVariant, semanticLabel: spoken);
}

/// [filled] of [total] little bars behind an icon.
class Bars extends StatelessWidget {
  const Bars({
    required this.icon,
    required this.filled,
    required this.total,
    required this.spoken,
    this.color,
    super.key,
  });

  /// More bars = the alternative fits better.
  Bars.fit(Fit fit, {Color? color, Key? key})
    : this(icon: Icons.track_changes, filled: fit.index, total: 3, spoken: 'Fit: ${fit.label}', color: color, key: key);

  /// More bars = more work to build an own one.
  Bars.effort(Effort effort, {Color? color, Key? key})
    : this(
        icon: Icons.handyman,
        filled: effort.index + 1,
        total: 4,
        spoken: 'Effort: ${effort.label}',
        color: color,
        key: key,
      );

  final IconData icon;
  final int filled;
  final int total;
  final String spoken;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final ink = color ?? scheme.onSurface;
    final muted = color ?? scheme.onSurfaceVariant;
    return Semantics(
      label: spoken,
      child: ExcludeSemantics(
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 14, color: muted),
            const SizedBox(width: AppSpacing.xs),
            for (var i = 0; i < total; i++)
              Container(
                width: 5,
                height: 12,
                margin: const EdgeInsets.only(right: 2),
                decoration: BoxDecoration(
                  color: i < filled ? ink : null,
                  border: Border.all(color: muted),
                  borderRadius: BorderRadius.circular(1),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// The app's launcher icon, a plain square until it is read.
class AppIcon extends StatelessWidget {
  const AppIcon({required this.controller, required this.id, this.size = 40, super.key});

  final AuditController controller;
  final String id;
  final double size;

  @override
  Widget build(BuildContext context) => SizedBox.square(
    dimension: size,
    child: FutureBuilder<Uint8List?>(
      future: controller.icon(id),
      builder: (context, snapshot) {
        final bytes = snapshot.data;
        if (bytes == null) return Icon(Icons.android, size: size * 0.7, color: Theme.of(context).colorScheme.outline);
        return Image.memory(bytes, gaplessPlayback: true, excludeFromSemantics: true);
      },
    ),
  );
}

/// The verdicts as one stacked bar.
class VerdictBar extends StatelessWidget {
  const VerdictBar({required this.counts, this.height = 12, super.key});

  final Map<Verdict, int> counts;
  final double height;

  @override
  Widget build(BuildContext context) => ClipRRect(
    borderRadius: BorderRadius.circular(AppRadius.sm / 2),
    child: SizedBox(
      height: height,
      child: Row(
        spacing: 2,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final verdict in Verdict.values)
            if (counts[verdict] case final count?)
              Expanded(
                flex: count,
                child: ColoredBox(color: verdictColors[verdict]!),
              ),
        ],
      ),
    ),
  );
}

/// How many items each verdict has; verdicts with none are absent.
Map<Verdict, int> countVerdicts(Iterable<Item> items) {
  final counts = <Verdict, int>{};
  for (final item in items) {
    counts.update(item.verdict, (count) => count + 1, ifAbsent: () => 1);
  }
  return counts;
}
