// A small invented phone and its knowledge files, shared by all tests.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:foss_audit/audit/knowledge.dart';
import 'package:foss_audit/audit/model.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/phone.dart';

const _own = {
  'prefixes': ['com.kuhy.'],
  'repos': {
    'com.kuhy.free': ['free', 'MIT'],
    'com.kuhy.bare': ['bare', ''],
    'com.kuhy.slot*': ['', 'MIT'],
  },
};

const _verdicts = {
  'org.half.*': ['foss-partial', 'free code; closed libraries', 'GPL-3.0-only', 'https://example.org/half'],
  'org.checked': ['foss', 'read by hand', 'MIT', 'https://example.org/checked'],
};

const _alternatives = {
  'apps': [
    {
      'match': ['com.closed.chat', 'com.closed.chat.*'],
      'names': [
        ['Free Chat', 'org.free.chat'],
        ['Izzy Chat', 'org.izzy.chat'],
        ['Web Chat', '', 'https://chat.example.org/start'],
      ],
      'fit': 'good',
      'effort': 'L',
      'why': 'calls and groups',
      'lockIn': 'the friends stay behind',
    },
  ],
};

const _moreAlternatives = {
  'apps': [
    {
      'match': ['org.half.*'],
      'names': [
        ['Half', 'org.half.app', 'https://example.org/half'],
      ],
      'fit': 'none',
      'effort': 'XL',
      'why': 'a whole network',
      'lockIn': '',
    },
  ],
};

const _fdroid = {
  'org.free.chat': ['Free Chat', 'GPL-3.0-only', 'https://example.org/free-chat', 0, ''],
  'org.izzy.chat': ['Izzy Chat', 'MIT', 'https://example.org/izzy-chat', 1, ''],
};

const _moreFdroid = {
  'org.ads.game': ['Ads Game', 'MIT', 'https://example.org/ads', 1, 'Ads'],
};

Knowledge knowledge() => Knowledge(
  own: jsonEncode(_own),
  verdicts: jsonEncode(_verdicts),
  alternatives: [jsonEncode(_alternatives), jsonEncode(_moreAlternatives)],
  fdroid: [jsonEncode(_fdroid), jsonEncode(_moreFdroid)],
);

const _files = {
  'assets/data/alternatives-01.json': _alternatives,
  'assets/data/alternatives-02.json': _moreAlternatives,
  'assets/data/fdroid/00.json': _fdroid,
  'assets/data/fdroid/01.json': _moreFdroid,
  'assets/data/own.json': _own,
  'assets/data/verdicts.json': _verdicts,
};

/// The same files as an asset bundle; [broken] makes every data file fail.
class FakeBundle extends CachingAssetBundle {
  bool broken = false;

  @override
  Future<ByteData> load(String key) async {
    if (key == 'AssetManifest.bin') {
      return const StandardMessageCodec().encodeMessage({for (final file in _files.keys) file: <Object?>[]})!;
    }
    if (broken) throw const FormatException('no such file');
    return ByteData.sublistView(utf8.encode(jsonEncode(_files[key])));
  }
}

const closedChat = InstalledApp(
  id: 'com.closed.chat',
  label: 'Closed Chat',
  version: '4.2',
  installer: 'com.android.vending',
);
const mystery = InstalledApp(id: 'net.mystery', label: 'Mystery', installer: 'com.aurora.store');
const half = InstalledApp(id: 'org.half.app', label: 'Half', installer: 'com.some.store');
const freeChat = InstalledApp(id: 'org.free.chat', label: 'Free Chat', version: '1.0', installer: 'org.fdroid.fdroid');
const adsGame = InstalledApp(id: 'org.ads.game', label: 'Ads Game', installer: 'com.android.vending');
const checked = InstalledApp(id: 'org.checked', label: 'Checked');
const camera = InstalledApp(id: 'com.vendor.camera', label: 'Camera', system: true);
const radio = InstalledApp(id: 'com.vendor.radio', label: 'Radio Service', system: true, launchable: false);

/// Like Gmail after `pm disable-user`: still in the system image, never runs. Not one of [phoneApps].
const offMail = InstalledApp(id: 'com.vendor.mail', label: 'Off Mail', system: true, off: true);
const ownFree = InstalledApp(id: 'com.kuhy.free', label: 'Own Free');
const ownBare = InstalledApp(id: 'com.kuhy.bare', label: 'Own Bare');
const ownNew = InstalledApp(id: 'com.kuhy.unborn', label: 'Own New');

const phoneApps = [
  closedChat, mystery, half, freeChat, adsGame, checked, camera, radio, ownFree, ownBare, ownNew, //
];

/// The scan order [Knowledge.audit] gives [phoneApps]: non-free, partly free, free, own; by name in each.
const scanOrder = [
  'com.vendor.camera', 'com.closed.chat', 'net.mystery', 'com.vendor.radio', //
  'org.ads.game', 'org.half.app', //
  'org.checked', 'org.free.chat', //
  'com.kuhy.bare', 'com.kuhy.free', 'com.kuhy.unborn', //
];

List<Item> audited([List<InstalledApp> apps = phoneApps]) => knowledge().audit(apps);

Item itemOf(InstalledApp app) => audited().singleWhere((item) => item.id == app.id);

List<String> ids(Iterable<Item> items) => [for (final item in items) item.id];

final _pixel = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
);

/// Answers the channel like `MainActivity.kt` and remembers what was asked.
class FakeAndroid {
  FakeAndroid() {
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger
      ..setMockMethodCallHandler(Phone.channel, _answer)
      ..setMockMethodCallHandler(SystemChannels.platform, _platform);
    addTearDown(() {
      messenger
        ..setMockMethodCallHandler(Phone.channel, null)
        ..setMockMethodCallHandler(SystemChannels.platform, null);
    });
  }

  List<InstalledApp> apps = [...phoneApps];

  /// Ids whose uninstall dialog gets a "cancel".
  Set<String> refused = {};
  bool broken = false;

  /// Holds the answer to `apps` back until it completes.
  Completer<void>? slow;

  String? clipboard;
  final List<String> calls = [];

  Future<Object?> _answer(MethodCall call) async {
    if (call.method == 'icon') {
      if (call.arguments == mystery.id) throw PlatformException(code: 'pm');
      return call.arguments == closedChat.id ? _pixel : null;
    }
    calls.add([call.method, ?call.arguments].join(' '));
    switch (call.method) {
      case 'apps':
        await slow?.future;
        if (broken) throw PlatformException(code: 'pm', message: 'no package manager');
        return [
          for (final app in apps)
            {
              'id': app.id,
              'label': app.label,
              'version': app.version,
              'installer': app.installer,
              'system': app.system,
              'launchable': app.launchable,
              'off': app.off,
            },
        ];
      case 'uninstall':
        if (refused.contains(call.arguments)) return false;
        apps.removeWhere((app) => app.id == call.arguments);
        return true;
    }
    return true;
  }

  Future<Object?> _platform(MethodCall call) async {
    if (call.method == 'Clipboard.setData') clipboard = (call.arguments as Map<Object?, Object?>)['text']! as String;
    return null;
  }
}

AuditController controllerFor(FakeBundle bundle) => AuditController(phone: const Phone(), bundle: bundle);
