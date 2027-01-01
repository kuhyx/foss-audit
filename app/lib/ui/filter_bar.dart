import 'package:design_system/design_system.dart';
import 'package:foss_audit/audit/filter.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/ui/marks.dart';
import 'package:material_ui/material_ui.dart';

/// Searches name and package id.
class SearchField extends StatefulWidget {
  const SearchField({required this.controller, super.key});

  final AuditController controller;

  @override
  State<SearchField> createState() => _SearchFieldState();
}

class _SearchFieldState extends State<SearchField> {
  late final _text = TextEditingController(text: widget.controller.filter.query);

  AuditController get c => widget.controller;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  void _search(String query) => c.filter = c.filter.withQuery(query);

  @override
  Widget build(BuildContext context) => Semantics(
    label: 'Search',
    child: TextField(
      controller: _text,
      onChanged: _search,
      autocorrect: false,
      textInputAction: TextInputAction.search,
      decoration: InputDecoration(
        prefixIcon: const Icon(Icons.search),
        suffixIcon: c.filter.query.isEmpty
            ? null
            : IconButton(
                tooltip: 'Clear',
                icon: const Icon(Icons.close),
                onPressed: () {
                  _text.clear();
                  _search('');
                },
              ),
      ),
    ),
  );
}

/// The filter chips and the sort buttons, icons only.
class FilterBar extends StatelessWidget {
  const FilterBar({required this.controller, super.key});

  final AuditController controller;

  static const _verdictWords = {Verdict.foss: 'Free', Verdict.partial: 'Partly', Verdict.nonfree: 'Non-free'};

  static const _sorts = {
    SortKey.name: (Icons.sort_by_alpha, 'Name'),
    SortKey.verdict: (Icons.balance, 'Freedom'),
    SortKey.fit: (Icons.track_changes, 'Fit'),
    SortKey.effort: (Icons.handyman, 'Effort'),
  };

  @override
  Widget build(BuildContext context) {
    final filter = controller.filter;
    final counts = countVerdicts(controller.counted);
    void set(Filter next) => controller.filter = next;
    return Column(
      children: [
        _strip([
          for (final verdict in Verdict.values)
            GlyphChip(
              spoken: verdict.label,
              word: _verdictWords[verdict]!,
              selected: filter.verdicts.contains(verdict),
              onTap: () => set(filter.toggle(verdict)),
              children: [
                // On the accent fill the verdict colour is not read: the shape still says which it is.
                VerdictMark(
                  verdict,
                  size: 16,
                  color: filter.verdicts.contains(verdict) ? Theme.of(context).colorScheme.onPrimary : null,
                ),
                Text('${counts[verdict] ?? 0}'),
              ],
            ),
          GlyphChip(
            word: 'Own',
            spoken: filter.own == null
                ? 'Own apps: shown'
                : filter.own!
                ? 'Own apps: only'
                : 'Own apps: hidden',
            selected: filter.own != null,
            onTap: () => set(filter.nextOwn()),
            children: [Icon(filter.own == false ? Icons.person_off : Icons.person, size: 18)],
          ),
          GlyphChip(
            spoken: 'Has an alternative',
            word: 'Alternatives',
            selected: filter.hasAlternative,
            onTap: () => set(filter.toggleAlternative()),
            children: const [Icon(Icons.eco, size: 18)],
          ),
          GlyphChip(
            spoken: 'Background and switched-off apps',
            word: 'Background',
            selected: filter.background,
            onTap: () => set(filter.toggleBackground()),
            children: const [Icon(Icons.settings, size: 18)],
          ),
          if (filter.source case final source?)
            GlyphChip(
              spoken: 'Source: $source',
              word: 'Source',
              demo: AppDemo.close,
              selected: true,
              onTap: () => set(filter.withoutSource()),
              children: [Text(source), const Icon(Icons.close, size: 16)],
            ),
          if (filter.active)
            GlyphChip(
              spoken: 'Reset',
              word: 'Reset',
              demo: AppDemo.undo,
              selected: false,
              onTap: () => set(Filter(background: filter.background)),
              children: const [Icon(Icons.restart_alt, size: 18)],
            ),
        ]),
        _strip([
          for (final MapEntry(:key, value: (icon, word)) in _sorts.entries)
            GlyphChip(
              spoken: 'Sort: $word${_direction(key)}',
              word: word,
              demo: AppDemo.sort,
              selected: controller.sort?.key == key,
              onTap: () => controller.sortBy(key),
              children: [
                Icon(icon, size: 16),
                if (controller.sort?.key == key)
                  Icon(controller.sort!.descending ? Icons.arrow_downward : Icons.arrow_upward, size: 14),
              ],
            ),
        ]),
      ],
    );
  }

  String _direction(SortKey key) {
    final sort = controller.sort;
    if (sort?.key != key) return '';
    return sort!.descending ? ', descending' : ', ascending';
  }

  Widget _strip(List<Widget> chips) => SizedBox(
    height: 48,
    child: ListView.separated(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
      itemCount: chips.length,
      separatorBuilder: (_, _) => const SizedBox(width: AppSpacing.sm),
      itemBuilder: (_, index) => chips[index],
    ),
  );
}

/// An on/off chip of icons and numbers with a spoken name.
class GlyphChip extends StatelessWidget {
  const GlyphChip({
    required this.spoken,
    required this.word,
    this.demo = AppDemo.filter,
    required this.selected,
    required this.onTap,
    required this.children,
    super.key,
  });

  final String spoken;

  /// The one word of the bubble, drawn over [demo].
  final String word;
  final AppDemo demo;
  final bool selected;
  final VoidCallback onTap;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => AppTip(
    word: word,
    demo: demo,
    // The chip's own node stays: it is the one that says the keyboard reaches it.
    child: MergeSemantics(
      child: Semantics(
        label: spoken,
        child: FilterChip(
          selected: selected,
          showCheckmark: false,
          onSelected: (_) => onTap(),
          // Icons in the label follow the label's ink, on and off.
          label: ExcludeSemantics(
            child: Builder(
              builder: (context) => IconTheme.merge(
                data: IconThemeData(color: DefaultTextStyle.of(context).style.color),
                child: Row(mainAxisSize: MainAxisSize.min, spacing: 6, children: children),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}
