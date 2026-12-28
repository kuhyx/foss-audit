package com.kuhy.foss_audit

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import java.io.ByteArrayOutputStream
import java.io.File

/** Reads the installed packages. Slow with hundreds of labels, so MainActivity calls it off the main thread. */
class Packages(private val manager: PackageManager) {
    private companion object {
        const val ICON_PX = 128
        const val SYSTEM = ApplicationInfo.FLAG_SYSTEM or ApplicationInfo.FLAG_UPDATED_SYSTEM_APP
    }

    fun all(): List<Map<String, Any?>> {
        val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val launchable = manager.queryIntentActivities(launcher, PackageManager.MATCH_DISABLED_COMPONENTS)
            .mapTo(HashSet()) { it.activityInfo.packageName }
        return manager.getInstalledPackages(PackageManager.MATCH_UNINSTALLED_PACKAGES)
            .filter(::present)
            .map { row(it, it.packageName in launchable) }
    }

    /**
     * MATCH_UNINSTALLED_PACKAGES also lists apps a device owner hides (Focuser does): their APK is still there.
     * Apps that are really gone, and system apps removed for this user, are left out.
     */
    private fun present(info: PackageInfo): Boolean {
        val app = info.applicationInfo ?: return false
        val installed = app.flags and ApplicationInfo.FLAG_INSTALLED != 0
        return installed || (app.flags and SYSTEM == 0 && File(app.sourceDir ?: "").exists())
    }

    private fun row(info: PackageInfo, launchable: Boolean): Map<String, Any?> {
        val app = info.applicationInfo!!
        return mapOf(
            "id" to info.packageName,
            "label" to app.loadLabel(manager).toString(),
            "version" to (info.versionName ?: ""),
            "installer" to installer(info.packageName),
            "system" to (app.flags and SYSTEM != 0),
            "launchable" to launchable,
            "off" to !app.enabled,
        )
    }

    private fun installer(name: String): String = runCatching {
        @Suppress("DEPRECATION") // getInstallSourceInfo needs API 30.
        manager.getInstallerPackageName(name)
    }.getOrNull() ?: ""

    fun icon(name: String): ByteArray {
        val drawable = manager.getApplicationInfo(name, PackageManager.MATCH_UNINSTALLED_PACKAGES).loadIcon(manager)
        val bitmap = Bitmap.createBitmap(ICON_PX, ICON_PX, Bitmap.Config.ARGB_8888)
        drawable.setBounds(0, 0, ICON_PX, ICON_PX)
        drawable.draw(Canvas(bitmap))
        return ByteArrayOutputStream().also { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray()
    }
}
