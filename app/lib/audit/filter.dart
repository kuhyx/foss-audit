import 'package:foss_audit/audit/fuzzy.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:fuzzy_search/fuzzy_search.dart';

/// What the list shows.
class Filter {
  const Filter({
    this.query = '',
    this.verdicts = const {},
    this.source,
    this.own,
    this.hasAlternative = false,
    this.background = false,
  });

  final String query;

  /// Empty = all of them.
  final Set<Verdict> verdicts;

  /// One source only (tapped in the summary's chart).
  final String? source;

  /// True = only kuhy's own, false = none of them, null = both.
  final bool? own;

  /// Only apps with a named alternative.
  final bool hasAlternative;

  /// Also Android's background parts, which have no icon, and switched-off apps.
  final bool background;

  /// True when it hides rows; showing the background parts only adds some.
  bool get active => query.isNotEmpty || verdicts.isNotEmpty || source != null || own != null || hasAlternative;

  Filter withQuery(String query) => _with(query: query);

  Filter toggle(Verdict verdict) =>
      _with(verdicts: verdicts.contains(verdict) ? ({...verdicts}..remove(verdict)) : {...verdicts, verdict});

  /// both -> only his -> none of his -> both.
  Filter nextOwn() => _with(
    own: () => switch (own) {
      null => true,
      true => false,
      false => null,
    },
  );

  Filter toggleAlternative() => _with(hasAlternative: !hasAlternative);

  Filter toggleBackground() => _with(background: !background);

  Filter withoutSource() => _with(source: () => null);

  Filter _with({
    String? query,
    Set<Verdict>? verdicts,
    String? Function()? source,
    bool? Function()? own,
    bool? hasAlternative,
    bool? background,
  }) => Filter(
    query: query ?? this.query,
    verdicts: verdicts ?? this.verdicts,
    source: source == null ? this.source : source(),
    own: own == null ? this.own : own(),
    hasAlternative: hasAlternative ?? this.hasAlternative,
    background: background ?? this.background,
  );

  bool _passes(Item item) =>
      (background || !item.background) &&
      (verdicts.isEmpty || verdicts.contains(item.verdict)) &&
      (source == null || source == item.source) &&
      (own == null || own == item.own) &&
      (!hasAlternative || item.hasCandidates);

  /// The rows that pass, in scan order. Typo hits show only when no row has the query as it is written, and the
  /// one closest row when there is no typo hit either: a search never comes up empty.
  List<Item> apply(List<Item> items) {
    final compiled = Query(query);
    final buckets = [<Item>[], <Item>[], <Item>[]];
    final passed = [...items.where(_passes)];
    for (final item in passed) {
      final rank = compiled.rank([item.name, item.id]);
      if (rank != null) buckets[rank].add(item);
    }
    final [exact, anchored, loose] = buckets;
    if (exact.isNotEmpty) return exact;
    if (anchored.isNotEmpty || loose.isNotEmpty) return [...anchored, ...loose];
    return [
      ...fuzzySearch(query, passed, (item) => [item.name, item.id]).take(1),
    ];
  }
}

/// The list's sort keys. Rows without a key stay last in both directions.
enum SortKey {
  name,
  verdict,
  fit,
  effort;

  Comparable<Object>? of(Item item) => switch (this) {
    name => item.name.toLowerCase(),
    verdict => item.verdict.index,
    fit => item.alternative?.fit.index,
    effort => item.alternative?.effort.index,
  };
}

/// One key and its direction.
class Sort {
  const Sort(this.key, {this.descending = false});

  final SortKey key;
  final bool descending;

  /// up -> down -> scan order.
  static Sort? next(Sort? current, SortKey key) {
    if (current?.key != key) return Sort(key);
    return current!.descending ? null : Sort(key, descending: true);
  }

  static List<Item> apply(List<Item> items, Sort? sort) {
    if (sort == null) return items;
    final rows = [for (final (index, item) in items.indexed) (index, item, sort.key.of(item))];
    final sign = sort.descending ? -1 : 1;
    rows.sort((a, b) {
      final (indexA, _, keyA) = a;
      final (indexB, _, keyB) = b;
      if (keyA == null || keyB == null) {
        if (keyA == keyB) return indexA.compareTo(indexB);
        return keyA == null ? 1 : -1;
      }
      final order = keyA.compareTo(keyB) * sign;
      return order != 0 ? order : indexA.compareTo(indexB);
    });
    return [for (final (_, item, _) in rows) item];
  }
}
