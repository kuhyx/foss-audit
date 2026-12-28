/// How free an app is; the same three verdicts as the desktop tool.
enum Verdict {
  foss('FOSS'),
  partial('FOSS (partial)'),
  nonfree('Non-free');

  const Verdict(this.label);

  final String label;
}

/// How well the free alternative does the job. More bars = better.
enum Fit {
  none('None', 'none'),
  partial('Partial', 'partial'),
  good('Good', 'good'),
  dropIn('Drop-in', 'drop-in');

  const Fit(this.label, this.id);

  final String label;
  final String id;

  static Fit parse(String id) => values.firstWhere((fit) => fit.id == id);
}

/// How much work an own version would be. More bars = more work.
enum Effort {
  s('S · under a week'),
  m('M · 1–4 weeks'),
  l('L · 1–6 months'),
  xl('XL · infeasible');

  const Effort(this.label);

  final String label;

  static Effort parse(String id) => values.byName(id.toLowerCase());
}

/// One free app that can stand in for another.
class Candidate {
  const Candidate({required this.name, required this.url, this.id = '', this.installed = false});

  final String name;

  /// Its package id, or '' when it is not an app (a whole Android system, a website).
  final String id;
  final String url;
  final bool installed;
}

/// The curated answer to "what instead, and how hard would our own be".
class Alternative {
  const Alternative({
    required this.candidates,
    required this.fit,
    required this.effort,
    required this.why,
    required this.lockIn,
  });

  final List<Candidate> candidates;
  final Fit fit;
  final Effort effort;

  /// Why the effort is what it is.
  final String why;

  /// What is lost or still tied to the old app.
  final String lockIn;

  List<Candidate> get installed => [
    for (final candidate in candidates)
      if (candidate.installed) candidate,
  ];
}

/// One installed package as Android reports it.
class InstalledApp {
  const InstalledApp({
    required this.id,
    required this.label,
    this.version = '',
    this.installer = '',
    this.system = false,
    this.launchable = true,
    this.off = false,
  });

  factory InstalledApp.fromMap(Map<Object?, Object?> map) => InstalledApp(
    id: map['id']! as String,
    label: map['label']! as String,
    version: map['version']! as String,
    installer: map['installer']! as String,
    system: map['system']! as bool,
    launchable: map['launchable']! as bool,
    off: map['off']! as bool,
  );

  final String id;
  final String label;
  final String version;

  /// The package that installed it, '' for the factory image and for adb.
  final String installer;
  final bool system;

  /// Has an icon in the launcher.
  final bool launchable;

  /// Switched off in Android's settings or with adb: it can not run. Without root a system app can not go further.
  final bool off;
}

/// One audited app.
class Item {
  const Item({
    required this.app,
    required this.verdict,
    required this.reason,
    required this.license,
    required this.url,
    required this.source,
    this.own = false,
    this.alternative,
  });

  final InstalledApp app;
  final Verdict verdict;

  /// The evidence for the verdict.
  final String reason;
  final String license;

  /// Source code or home page, '' when unknown.
  final String url;

  /// Where it came from: a store's name, "system" or "adb".
  final String source;

  /// kuhy's own app.
  final bool own;

  /// Null when nobody looked into it yet, and for apps that need no replacement.
  final Alternative? alternative;

  String get id => app.id;
  String get name => app.label;

  bool get off => app.off;

  /// Not fully free, not kuhy's own and not switched off: the apps that are worth replacing.
  bool get toReplace => verdict != Verdict.foss && !own && !off;

  /// A background part of Android with no icon, or a switched-off app: hidden until asked for.
  bool get background => off || (app.system && !app.launchable);

  bool get hasCandidates => alternative?.candidates.isNotEmpty ?? false;

  bool get hasInstalledCandidate => alternative?.installed.isNotEmpty ?? false;

  /// A drop-in or good alternative that is already on the phone.
  bool get easyWin =>
      toReplace && hasInstalledCandidate && (alternative!.fit == Fit.dropIn || alternative!.fit == Fit.good);
}
