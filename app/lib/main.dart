import 'dart:async';

import 'package:design_system/design_system.dart';
import 'package:flutter/services.dart';
import 'package:foss_audit/controller.dart';
import 'package:foss_audit/phone.dart';
import 'package:foss_audit/ui/home_page.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final controller = AuditController(phone: const Phone(), bundle: rootBundle);
  runApp(FossAuditApp(controller: controller));
  unawaited(controller.scan());
}

class FossAuditApp extends StatelessWidget {
  const FossAuditApp({required this.controller, super.key});

  final AuditController controller;

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'FossAudit',
    theme: buildLightTheme(),
    darkTheme: buildDarkTheme(),
    debugShowCheckedModeBanner: false,
    home: HomePage(controller: controller),
  );
}
