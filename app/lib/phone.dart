import 'package:flutter/services.dart';
import 'package:foss_audit/audit/model.dart';

/// The Android half, `MainActivity.kt`.
class Phone {
  const Phone();

  static const channel = MethodChannel('foss_audit/pm');

  Future<List<InstalledApp>> apps() async {
    final rows = await channel.invokeListMethod<Map<Object?, Object?>>('apps');
    return [for (final row in rows!) InstalledApp.fromMap(row)];
  }

  /// The app's launcher icon as PNG bytes, null when Android has none to give.
  Future<Uint8List?> icon(String id) async {
    try {
      return await channel.invokeMethod<Uint8List>('icon', id);
    } on PlatformException {
      return null;
    }
  }

  /// Shows Android's uninstall dialog; true once the app is gone.
  Future<bool> uninstall(String id) async => (await channel.invokeMethod<bool>('uninstall', id))!;

  /// Android's own page of the app, where a system app can be disabled.
  Future<void> openSettings(String id) => channel.invokeMethod('settings', id);

  Future<void> openLink(String url) => channel.invokeMethod('open', url);

  Future<void> copy(String text) => Clipboard.setData(ClipboardData(text: text));
}
