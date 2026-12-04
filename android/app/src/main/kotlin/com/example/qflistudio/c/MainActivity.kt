package com.azurekiln.qfli.json

import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private var workerHost: JsonWorkerHost? = null
    private var workerChannel: MethodChannel? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        workerChannel?.setMethodCallHandler(null)
        workerHost?.close()
        val host = JsonWorkerHost(applicationContext)
        workerHost = host
        workerChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            JsonWorkerHost.CHANNEL,
        ).also { it.setMethodCallHandler(host) }
    }

    override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
        workerChannel?.setMethodCallHandler(null)
        workerChannel = null
        workerHost?.close()
        workerHost = null
        super.cleanUpFlutterEngine(flutterEngine)
    }
}
