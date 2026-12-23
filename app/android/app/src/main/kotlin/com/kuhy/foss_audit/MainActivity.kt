package com.kuhy.foss_audit

import android.content.Intent
import android.net.Uri
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import kotlin.concurrent.thread

/**
 * Channel `foss_audit/pm`: what is installed, one app's icon, Android's own uninstall dialog, an app's settings
 * page and opening a link. The Dart side decides everything else.
 */
class MainActivity : FlutterActivity() {
    private companion object {
        const val UNINSTALL = 71
    }

    private var pendingUninstall: MethodChannel.Result? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "foss_audit/pm")
            .setMethodCallHandler(::handle)
    }

    private fun handle(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "apps" -> background(result) { Packages(packageManager).all() }
            "icon" -> background(result) { Packages(packageManager).icon(call.arguments as String) }
            "uninstall" -> uninstall(call.arguments as String, result)
            "settings" -> open(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, packageUri(call.arguments as String)), result)
            "open" -> open(Intent(Intent.ACTION_VIEW, Uri.parse(call.arguments as String)), result)
            else -> result.notImplemented()
        }
    }

    private fun packageUri(name: String): Uri = Uri.fromParts("package", name, null)

    private fun background(result: MethodChannel.Result, work: () -> Any?) {
        thread {
            val answer = runCatching(work)
            runOnUiThread {
                answer.fold(result::success) { result.error("pm", it.message ?: it.javaClass.simpleName, null) }
            }
        }
    }

    private fun open(intent: Intent, result: MethodChannel.Result) {
        result.success(runCatching { startActivity(intent) }.isSuccess)
    }

    /** Answers true once Android reports the app gone, false when the dialog was refused or cancelled. */
    @Suppress("DEPRECATION") // ACTION_DELETE gives no result; the PackageInstaller session needs a receiver.
    private fun uninstall(name: String, result: MethodChannel.Result) {
        pendingUninstall?.success(false)
        pendingUninstall = result
        val intent = Intent(Intent.ACTION_UNINSTALL_PACKAGE, packageUri(name)).putExtra(Intent.EXTRA_RETURN_RESULT, true)
        runCatching { startActivityForResult(intent, UNINSTALL) }.onFailure { finishUninstall(false) }
    }

    private fun finishUninstall(gone: Boolean) {
        pendingUninstall?.success(gone)
        pendingUninstall = null
    }

    @Deprecated("The activity result API needs a ComponentActivity; FlutterActivity is a plain one.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == UNINSTALL) finishUninstall(resultCode == RESULT_OK)
    }
}
