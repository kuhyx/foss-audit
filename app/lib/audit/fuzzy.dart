/// Typo-tolerant search, the same rules as the desktop's `src/lib/fuzzy.ts`: a query matches when it is a
/// substring of a field, or when each of its words is within a few edits of some substring of one.
/// Per word this is Myers' bit-parallel approximate substring matching.
library;

/// 0: the whole query is a substring. 1: every word matched within its typo budget, starting on the word's first
/// letter. 2: the same, with some match starting elsewhere.
typedef Rank = int;

/// Myers' bit vectors hold one bit per pattern character.
const _maxPattern = 32;

/// The edit budget for one word. Short words get none: one edit on three letters matches nearly anything.
int maxTypos(String word) {
  if (word.length >= 8) return 2;
  return word.length >= 4 ? 1 : 0;
}

class _Pattern {
  _Pattern(this.text, this.typos) {
    for (var i = 0; i < text.length; i++) {
      final code = text.codeUnitAt(i);
      _bits[code] = (_bits[code] ?? 0) | (1 << i);
    }
  }

  final String text;
  final int typos;
  final Map<int, int> _bits = {};

  /// No budget, or longer than the bit vectors: only an exact hit counts.
  bool get exactOnly => typos == 0 || text.length > _maxPattern;

  /// True when the pattern is within its budget of a substring of [field] from [start] on; [anchored] matches
  /// must begin exactly at [start].
  bool near(String field, {int start = 0, bool anchored = false}) {
    final carry = anchored ? 1 : 0;
    final high = 1 << (text.length - 1);
    var pv = -1;
    var mv = 0;
    var score = text.length;
    for (var i = start; i < field.length; i++) {
      final eq = _bits[field.codeUnitAt(i)] ?? 0;
      final xv = eq | mv;
      final xh = (((eq & pv) + pv) ^ pv) | eq;
      var ph = mv | ~(xh | pv);
      var mh = pv & xh;
      if (ph & high != 0) {
        score++;
      } else if (mh & high != 0) {
        score--;
      }
      if (score <= typos) return true;
      ph = (ph << 1) | carry;
      mh <<= 1;
      pv = mh | ~(xv | ph);
      mv = ph & xv;
    }
    return false;
  }
}

class _Word {
  _Word(String text)
    : whole = _Pattern(text, maxTypos(text)),
      tail = _Pattern(text.isEmpty ? '' : text.substring(1), maxTypos(text));

  final _Pattern whole;

  /// The word minus its first letter, for the anchored check.
  final _Pattern tail;

  bool matches(String field) => whole.exactOnly ? field.contains(whole.text) : whole.near(field);

  /// A match that starts on the word's first letter, typos only after it.
  bool matchesAnchored(String field) {
    if (whole.exactOnly) return field.contains(whole.text);
    final first = whole.text[0];
    for (var i = field.indexOf(first); i != -1; i = field.indexOf(first, i + 1)) {
      if (tail.near(field, start: i + 1, anchored: true)) return true;
    }
    return false;
  }
}

/// A query made ready to run over many rows.
class Query {
  Query(String text) : this._(text.trim().toLowerCase());

  Query._(this._whole) : _words = [for (final word in _whole.split(RegExp(r'\s+'))) _Word(word)];

  final String _whole;
  final List<_Word> _words;

  /// The rank of the best match over [fields], or null for no match.
  Rank? rank(List<String> fields) {
    if (_whole.isEmpty) return 0;
    final lowered = [for (final field in fields) field.toLowerCase()];
    if (lowered.any((field) => field.contains(_whole))) return 0;
    if (_words.any((word) => !lowered.any(word.matches))) return null;
    return _words.every((word) => lowered.any(word.matchesAnchored)) ? 1 : 2;
  }
}
