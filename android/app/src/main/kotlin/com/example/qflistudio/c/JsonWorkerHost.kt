package com.azurekiln.qfli.json

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.system.Os
import android.system.OsConstants
import android.util.JsonReader
import android.util.JsonToken
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileDescriptor
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.InputStream
import java.io.StringReader
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.Executors
import java.util.concurrent.Future
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import org.json.JSONObject

/** Product host for the same installed PIE/runtime/worker bytes as the extension. */
internal class JsonWorkerHost(context: Context) : MethodChannel.MethodCallHandler {
    private val context = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val executor = Executors.newSingleThreadExecutor()
    private val streams = Executors.newFixedThreadPool(2)
    private var closed = false

    internal class Session(
        val owner: JsonWorkerHost,
        val id: String,
        val action: String,
        val source: ByteArray,
        @Volatile var deadline: Long,
        val result: MethodChannel.Result,
    ) {
        val startedAt = SystemClock.elapsedRealtime()
        @Volatile var stop: String? = null
        @Volatile var process: Process? = null
        val cancellationReplies = mutableListOf<MethodChannel.Result>()
        var directory: File? = null
        var confirmedStop = true
        var committed = false
        var declaredOutputs: Set<String> = emptySet()
    }

    // A Flutter engine owns callbacks, not the native process lifetime. Keep
    // this slot after an engine replacement and after unconfirmed cleanup.
    internal object Ownership {
        val lock = Any()
        var active: Session? = null
    }

    internal fun reserve(session: Session) = synchronized(Ownership.lock) {
        requireHost(!closed, "toolchain_unavailable")
        requireHost(Ownership.active == null, "busy")
        Ownership.active = session
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "resolveProductRoute" -> resolveProductRoute(call.arguments, result)
            "execute" -> execute(call.arguments, result)
            "cancel" -> cancel(call.arguments, result)
            else -> result.notImplemented()
        }
    }

    private fun resolveProductRoute(arguments: Any?, result: MethodChannel.Result) {
        try {
            val args = channelMap(arguments, setOf("processAbi"))
            val dartAbi = args["processAbi"] as? String ?: fail("bad_request")
            synchronized(Ownership.lock) {
                requireHost(!closed, "toolchain_unavailable")
                requireHost(Ownership.active == null, "busy")
                executor.execute {
                    try {
                        val selection = JsonProductRoute.resolve(context, dartAbi)
                        main.post { result.success(selection.route.channelValue) }
                    } catch (error: HostFailure) {
                        main.post { result.error(error.code, error.message, null) }
                    } catch (_: Exception) {
                        main.post { result.error("abi_unsupported", "Could not read the running JSON product ABI.", null) }
                    }
                }
            }
        } catch (error: HostFailure) {
            result.error(error.code, error.message, null)
        }
    }

    private fun execute(arguments: Any?, result: MethodChannel.Result) {
        try {
            val args = channelMap(arguments, setOf("id", "action", "source", "timeoutMs"))
            val id = args["id"] as? String ?: fail("bad_request", "Invalid session identifier.")
            val action = args["action"] as? String ?: fail("bad_request", "Invalid JSON action.")
            val source = args["source"] as? ByteArray ?: fail("bad_request", "Source bytes are required.")
            val timeout = channelInteger(args["timeoutMs"])
            requireHost(ID.matches(id) && action in setOf("validate", "format"), "bad_request")
            requireHost(timeout in 1000L..120000L, "bad_request")
            requireHost(source.size <= MAX_INPUT, "payload_too_large")
            val session = Session(this, id, action, source.copyOf(), SystemClock.elapsedRealtime() + timeout, result)
            synchronized(Ownership.lock) {
                reserve(session)
                executor.execute { run(session) }
            }
        } catch (error: HostFailure) {
            result.error(error.code, error.message, null)
        }
    }

    private fun cancel(arguments: Any?, result: MethodChannel.Result) {
        try {
            val args = channelMap(arguments, setOf("id"))
            val id = args["id"] as? String ?: fail("bad_request", "Invalid session identifier.")
            requireHost(ID.matches(id), "bad_request")
            synchronized(Ownership.lock) {
                val session = Ownership.active
                if (session == null || session.id != id) {
                    result.success(mapOf("confirmedStop" to false, "reason" to "session_not_active"))
                } else if (session.committed) {
                    result.success(mapOf("confirmedStop" to false, "reason" to "stop_unconfirmed"))
                } else {
                    requestStop(session, "cancelled")
                    session.cancellationReplies.add(result)
                    // The execution thread owns signalling, drain and cleanup.
                }
            }
        } catch (error: HostFailure) {
            result.error(error.code, error.message, null)
        }
    }

    fun close() {
        synchronized(Ownership.lock) {
            closed = true
            val session = Ownership.active?.takeIf { it.owner === this && !it.committed }
            session?.let { requestStop(it, "cancelled") }
            if (session == null) streams.shutdown()
            executor.shutdown()
        }
    }

    private fun run(session: Session) {
        var response: Map<String, Any?>? = null
        var failure: HostFailure? = null
        try {
            checkLive(session)
            val selection = JsonProductRoute.resolve(context)
            requireHost(selection.route == JsonProductRoute.SHARED, "toolchain_unavailable")
            val abi = selection.abi
            val nativeDir = File(context.applicationInfo.nativeLibraryDir).canonicalFile
            val manifestBytes = context.assets.open("qfli-toolchain/manifest.json").use {
                readBounded(it, MAX_MANIFEST, session)
            }
            val manifest = objectValue(parseJson(manifestBytes))
            val capabilityBytes = context.assets.open("qfli-toolchain/capabilities.json").use {
                readBounded(it, MAX_CAPABILITIES, session)
            }
            session.declaredOutputs = validateCapabilities(manifest, capabilityBytes, session.action)
            val limits = readLimits(objectValue(manifest["limits"]))
            session.deadline = minOf(session.deadline, session.startedAt + limits.timeoutMs)
            verifyNativePayload(nativeDir, manifest, abi, session)
            val root = sessionDirectory(session)
            val project = mkdir(File(root, "project"))
            val output = mkdir(File(root, "output"))
            val assets = mkdir(File(root, "assets"))
            val home = mkdir(File(root, "home"))
            val temporary = mkdir(File(root, "tmp"))
            val bin = mkdir(File(root, "bin"))
            prepareAssets(manifest, abi, nativeDir, assets, session, limits)
            writePrivate(File(project, "source.json"), session.source)
            checkLive(session)
            val remaining = session.deadline - SystemClock.elapsedRealtime()
            requireHost(remaining >= 1000L, "timeout")
            val lease = mapOf(
                "packageName" to text(manifest, "packageName"),
                "longVersionCode" to versionCode(),
                "abi" to abi,
                "manifestSha256" to sha256(manifestBytes),
            )
            val request = mapOf(
                "protocol" to PROTOCOL,
                "sessionId" to session.id,
                "action" to session.action,
                "language" to "json",
                "projectRoot" to project.path,
                "entry" to "source.json",
                "outputDir" to output.path,
                "assetsRoot" to assets.path,
                "timeoutMs" to remaining,
                "stdinPresent" to false,
                "argv" to emptyList<String>(),
                "options" to emptyMap<String, Any>(),
                "lease" to lease,
            )
            val requestFile = File(root, "request.json")
            writePrivate(requestFile, JSONObject(request).toString().toByteArray(Charsets.UTF_8))
            val builder = ProcessBuilder(File(nativeDir, DRIVER).path, "--qfli-request", requestFile.path)
                .directory(project)
            builder.environment().apply {
                clear()
                put("HOME", home.path)
                put("TMPDIR", temporary.path)
                put("PATH", bin.path)
                put("LD_LIBRARY_PATH", nativeDir.path)
                put("LANG", "C.UTF-8")
                put("LC_ALL", "C.UTF-8")
                for (key in BOOTSTRAP_ENV) {
                    System.getenv(key)?.let { put(key, it) }
                }
            }
            checkLive(session)
            val process = builder.start()
            session.process = process
            session.confirmedStop = false
            process.outputStream.close()
            response = supervise(process, session, lease, output, limits)
        } catch (error: HostFailure) {
            failure = error
        } catch (_: Exception) {
            failure = HostFailure("toolchain_unavailable", "The shared JSON worker could not run.")
        } finally {
            val process = session.process
            if (process != null && process.isAlive) {
                try {
                    process.destroy()
                    if (!process.waitFor(DRIVER_GRACE_MS, TimeUnit.MILLISECONDS)) process.destroyForcibly()
                    process.waitFor(2, TimeUnit.SECONDS)
                } catch (_: Exception) { /* No cleanup acknowledgement was received. */ }
                session.confirmedStop = false
            }
            if (!session.confirmedStop) {
                failure = HostFailure("stop_unconfirmed", "JSON worker cleanup was not confirmed.")
                response = null
            }
            if (session.confirmedStop) {
                try {
                    session.directory?.let { removeOwned(it) }
                } catch (_: Exception) {
                    failure = HostFailure("internal", "JSON session cleanup failed.")
                    response = null
                }
            }
            session.source.fill(0)
            complete(session, response, failure)
        }
    }

    internal fun complete(session: Session, response: Map<String, Any?>?, failure: HostFailure?) {
        main.post {
            synchronized(Ownership.lock) {
                requireHost(Ownership.active === session && !session.committed, "internal")
                // Cleanup and artifact import have finished, but cancellation
                // still wins until this exact main-thread response commitment.
                val stop = stopReason(session)
                val finalFailure = if (!session.confirmedStop) {
                    closed = true
                    executor.shutdown()
                    HostFailure("stop_unconfirmed", "JSON worker cleanup was not confirmed.")
                } else if (stop != null) HostFailure(stop, "JSON operation stopped.") else failure
                session.committed = true
                try {
                    if (finalFailure != null) session.result.error(finalFailure.code, finalFailure.message, null)
                    else session.result.success(response)
                    for (reply in session.cancellationReplies) {
                        reply.success(mapOf("confirmedStop" to session.confirmedStop,
                            "reason" to if (session.confirmedStop) "cancelled" else "stop_unconfirmed"))
                    }
                } finally {
                    session.cancellationReplies.clear()
                    if (session.confirmedStop) Ownership.active = null
                    if (closed) streams.shutdown()
                }
            }
        }
    }

    internal fun supervise(
        process: Process,
        session: Session,
        lease: Map<String, Any>,
        output: File,
        limits: RuntimeLimits,
    ): Map<String, Any?> {
        val readFailure = AtomicReference<Throwable?>(null)
        val protocol = streams.submit<DriverReply> {
            try { readEvents(process.inputStream, session, lease, limits) }
            catch (error: Throwable) { readFailure.set(error); throw error }
        }
        val diagnostics = streams.submit {
            try {
                val buffer = ByteArray(4096)
                while (process.errorStream.read(buffer) != -1) { /* Drain, never log source. */ }
            } catch (error: Throwable) { readFailure.set(error); throw error }
        }
        var stopAt: Long? = null
        var forced = false
        try {
            while (!process.waitFor(25, TimeUnit.MILLISECONDS)) {
                val now = SystemClock.elapsedRealtime()
                if (readFailure.get() != null) requestStop(session, "protocol_error")
                if (stopReason(session) != null && stopAt == null) {
                    stopAt = now
                    process.destroy()
                }
                if (stopAt != null && now - stopAt >= DRIVER_GRACE_MS && !forced) {
                    forced = true
                    process.destroyForcibly()
                }
                if (stopAt != null && now - stopAt >= DRIVER_GRACE_MS + 2000L) {
                    fail("stop_unconfirmed", "JSON worker did not stop within its cleanup deadline.")
                }
            }
            val reply = awaitReader(protocol)
            awaitReader(diagnostics)
            requireHost(!forced && reply.exitCode == process.exitValue(), "stop_unconfirmed")
            session.confirmedStop = true
            checkLive(session)
            requireSemanticArtifacts(reply, session.action)
            var remainingArtifactBytes = limits.artifactBytes
            val payloads = linkedMapOf<String, ByteArray>()
            for ((type, descriptor) in reply.artifacts) {
                checkLive(session)
                requireHost(payloads.size.toLong() < limits.artifactFiles, "output_limit")
                val bytes = readArtifact(output, descriptor, limits, remainingArtifactBytes, session)
                remainingArtifactBytes -= bytes.size.toLong()
                payloads[type] = bytes
            }
            return semanticArtifacts(reply, payloads, session.action)
        } finally {
            process.inputStream.close()
            process.errorStream.close()
            protocol.cancel(true)
            diagnostics.cancel(true)
        }
    }

    internal class DriverReply {
        val artifacts = linkedMapOf<String, Map<String, Any?>>()
        var exitCode = -1
        var errorCode: String? = null
    }

    internal fun readEvents(input: InputStream, session: Session, lease: Map<String, Any>, limits: RuntimeLimits): DriverReply {
        val result = DriverReply()
        val frame = ByteArrayOutputStream()
        var sequence = 1L
        var total = 0
        var retainedBytes = 0
        var artifactBytes = 0L
        val artifactIds = mutableSetOf<String>()
        val artifactPaths = mutableSetOf<String>()
        while (true) {
            val byte = input.read()
            if (byte == -1) break
            total++
            requireHost(total <= 1024 * 1024 && frame.size() < limits.eventLineBytes, "protocol_error")
            if (byte != 10) {
                frame.write(byte)
                continue
            }
            requireHost(frame.size() > 0 && result.exitCode == -1 && sequence <= 8192, "protocol_error")
            val event = objectValue(parseJson(frame.toByteArray()))
            frame.reset()
            requireHost(text(event, "protocol") == PROTOCOL && text(event, "sessionId") == session.id, "protocol_error")
            requireHost(number(event, "seq") == sequence++, "protocol_error")
            val kind = text(event, "event")
            val base = setOf("protocol", "sessionId", "seq", "event")
            if (sequence == 2L) requireHost(kind == "accepted", "protocol_error")
            when (kind) {
                "accepted" -> {
                    exactKeys(event, base + "lease")
                    requireHost(sequence == 2L && objectValue(event["lease"]) == lease, "protocol_error")
                }
                "stdout", "stderr" -> {
                    exactKeys(event, base + "text")
                    val chunkBytes = text(event, "text").toByteArray(Charsets.UTF_8).size
                    retainedBytes += chunkBytes
                    requireHost(chunkBytes <= 4096 && retainedBytes <= limits.retainedOutputBytes, "protocol_error")
                }
                "artifact" -> {
                    exactKeys(event, base + "artifact")
                    val artifact = objectValue(event["artifact"])
                    val type = validateArtifactDescriptor(artifact, session.declaredOutputs)
                    requireHost(type !in result.artifacts && artifactIds.add(text(artifact, "id")) &&
                        artifactPaths.add(text(artifact, "path")), "protocol_error")
                    artifactBytes += number(artifact, "size")
                    requireHost(artifactBytes <= limits.artifactBytes &&
                        result.artifacts.size + 1 <= limits.artifactFiles, "output_limit")
                    result.artifacts[type] = artifact
                }
                "done", "error" -> {
                    exactKeys(event, base + if (kind == "done") setOf("exitCode", "outputTruncated")
                        else setOf("code", "text", "exitCode", "outputTruncated"))
                    val exitCode = number(event, "exitCode")
                    requireHost(exitCode in 0L..255L && event["outputTruncated"] == false, "protocol_error")
                    result.exitCode = exitCode.toInt()
                    if (kind == "error") {
                        val code = text(event, "code")
                        requireHost(code in ERROR_CODES && exitCode != 0L, "protocol_error")
                        if (code == "cancelled") requireHost(exitCode == 130L, "protocol_error")
                        if (code == "timeout") requireHost(exitCode == 124L, "protocol_error")
                        result.errorCode = code
                        val errorBytes = text(event, "text").toByteArray(Charsets.UTF_8).size
                        retainedBytes += errorBytes
                        requireHost(errorBytes <= 4096 && retainedBytes <= limits.retainedOutputBytes, "protocol_error")
                    }
                }
                else -> fail("protocol_error", "Unexpected JSON worker event.")
            }
        }
        requireHost(frame.size() == 0 && result.exitCode != -1, "protocol_error")
        return result
    }

    internal fun semanticReply(bytes: ByteArray, exitCode: Int): MutableMap<String, Any?> {
        val value = objectValue(parseJson(bytes, allowDiagnosticNul = true))
        exactKeys(value, setOf("valid", "failure", "message", "problems"))
        val valid = value["valid"]
        val failure = value["failure"]
        requireHost(valid == null || valid is Boolean, "protocol_error")
        requireHost(if (exitCode == 0) value["message"] == null else value["message"] is String, "protocol_error")
        val expected = mapOf(0 to null, 1 to "invalidJson", 2 to "invalidUtf8", 3 to "inputTooLarge", 4 to "outputTooLarge", 70 to "internal")
        requireHost(expected.containsKey(exitCode) && failure == expected[exitCode], "protocol_error")
        requireHost(if (exitCode == 0 || exitCode == 4) valid == true else if (exitCode == 1) valid == false else valid == null, "protocol_error")
        val problems = arrayValue(value["problems"])
        requireHost(problems.size <= 50000, "protocol_error")
        for (item in problems) {
            val problem = objectValue(item)
            exactKeys(problem, setOf("message", "startOffset", "endOffset", "line", "column"))
            text(problem, "message")
            val start = number(problem, "startOffset")
            val end = number(problem, "endOffset")
            requireHost(start in 0L..MAX_INPUT.toLong() && end in start..minOf(start + 1L, MAX_INPUT.toLong()), "protocol_error")
            requireHost(number(problem, "line") in 1L..(MAX_INPUT + 1L) && number(problem, "column") in 1L..(MAX_INPUT + 1L), "protocol_error")
        }
        requireHost(if (exitCode == 1) problems.isNotEmpty() else problems.isEmpty(), "protocol_error")
        // Exit 70 still carries a verified typed diagnostics artifact, but
        // "internal" is not part of the product's JsonSharedResult schema.
        if (exitCode == 70) fail("internal", "Shared JSON worker failed.")
        return value.toMutableMap()
    }

    internal fun requireSemanticArtifacts(reply: DriverReply, action: String) {
        if (reply.errorCode != null) {
            // A stop may arrive after an artifact event. Keep the terminal and
            // discard its already bounded descriptors without importing output.
            if (SEMANTIC_ERRORS[reply.exitCode] != reply.errorCode || "diagnostics" !in reply.artifacts) {
                fail(reply.errorCode!!, "Shared JSON worker returned ${reply.errorCode}.")
            }
        } else requireHost(reply.exitCode == 0 || reply.exitCode == 1, "protocol_error")
        val required = if (action == "format" && reply.exitCode == 0) {
            setOf("diagnostics", "formatted-document")
        } else setOf("diagnostics")
        requireHost(reply.artifacts.keys == required, "protocol_error")
    }

    internal fun semanticArtifacts(reply: DriverReply, payloads: Map<String, ByteArray>, action: String): Map<String, Any?> {
        requireSemanticArtifacts(reply, action)
        requireHost(payloads.keys == reply.artifacts.keys, "protocol_error")
        val result = semanticReply(payloads.getValue("diagnostics"), reply.exitCode)
        result["formattedBytes"] = payloads["formatted-document"]
        return result
    }

    internal fun validateArtifactDescriptor(value: Map<String, Any?>, declaredOutputs: Set<String>): String {
        exactKeys(value, setOf("id", "path", "type", "size", "sha256", "abi", "runMode"))
        val type = text(value, "type")
        requireHost(type in setOf("diagnostics", "formatted-document") && type in declaredOutputs, "protocol_error")
        requireHost(text(value, "abi") == "none" && text(value, "runMode") == "none", "protocol_error")
        requireHost(OPAQUE_TOKEN.matches(text(value, "id")), "protocol_error")
        if (type == "diagnostics") requireHost(text(value, "id") == "json-diagnostics", "protocol_error")
        val path = relativePath(text(value, "path"))
        val filename = if (type == "diagnostics") "json-diagnostics.json" else "formatted-document.json"
        requireHost(path.substringAfterLast('/') == filename, "protocol_error")
        val ceiling = if (type == "diagnostics") MAX_REPLY else MAX_FORMAT
        requireHost(number(value, "size") in 1L..ceiling.toLong(), "output_limit")
        digest(value, "sha256")
        return type
    }

    internal fun verifyArtifactBytes(value: Map<String, Any?>, bytes: ByteArray): ByteArray {
        requireHost(bytes.size.toLong() == number(value, "size") && sha256(bytes) == digest(value, "sha256"), "payload_integrity")
        decodeUtf8(bytes)
        return bytes
    }

    internal fun readArtifact(root: File, value: Map<String, Any?>, limits: RuntimeLimits, remainingBytes: Long, session: Session): ByteArray {
        checkLive(session)
        val type = validateArtifactDescriptor(value, session.declaredOutputs)
        val path = relativePath(text(value, "path"))
        val expectedSize = number(value, "size")
        val ceiling = if (type == "diagnostics") MAX_REPLY else MAX_FORMAT
        val maximum = minOf(ceiling.toLong(), limits.artifactBytes, remainingBytes)
        requireHost(expectedSize in 1L..maximum && limits.artifactFiles >= 1, "output_limit")
        val file = ownedFile(root, path)
        val bytes = readOwnedArtifact(file, expectedSize, maximum, session)
        val verified = verifyArtifactBytes(value, bytes)
        checkLive(session)
        return verified
    }

    private fun verifyNativePayload(nativeDir: File, manifest: Map<String, Any?>, selected: String, session: Session) {
        exactKeys(manifest, setOf("schema", "platform", "packageName", "languages", "toolchainVersion", "capabilities", "actions", "commands", "driver", "nativeFiles", "assets", "limits"))
        requireHost(number(manifest, "schema") == 1L && text(manifest, "platform") == "android", "manifest_invalid")
        requireHost(text(manifest, "packageName") == "com.azurekiln.qfli.json.toolchain", "manifest_invalid")
        requireHost(arrayValue(manifest["languages"]) == listOf("json"), "manifest_invalid")
        requireHost(arrayValue(manifest["actions"]).all { it == "validate" || it == "format" }, "manifest_invalid")
        requireHost(text(manifest, "toolchainVersion").matches(Regex("^[\\x20-\\x7e]{1,128}$")), "manifest_invalid")
        requireHost(objectValue(manifest["commands"]).isEmpty(), "manifest_invalid")
        requireHost(objectValue(manifest["driver"]) == mapOf("file" to DRIVER, "kind" to "pie"), "manifest_invalid")
        val records = arrayValue(manifest["nativeFiles"])
        requireHost(records.size in 2..4096, "manifest_invalid")
        val seen = mutableSetOf<Pair<String, String>>()
        val executables = mutableSetOf<Pair<String, String>>()
        val abis = mutableSetOf<String>()
        var driverFound = false
        var vmFound = false
        for (item in records) {
            val row = objectValue(item)
            exactKeys(row, setOf("file", "abi", "kind", "size", "sha256"))
            val abi = text(row, "abi")
            val filename = text(row, "file")
            requireHost(abi in ABIS && NATIVE_NAME.matches(filename) && seen.add(abi to filename), "manifest_invalid")
            requireHost(text(row, "kind") in setOf("pie", "shared", "data"), "manifest_invalid")
            val size = number(row, "size")
            requireHost(size in 1L..2147483648L, "manifest_invalid")
            val hash = digest(row, "sha256")
            if (text(row, "kind") == "pie") executables.add(abi to filename)
            abis.add(abi)
            if (abi != selected) continue
            checkLive(session)
            val file = File(nativeDir, filename)
            val fd = Os.open(file.path, OsConstants.O_RDONLY or OsConstants.O_NOFOLLOW or OsConstants.O_CLOEXEC, 0)
            FileInputStream(fd).use {
                val stat = Os.fstat(fd)
                requireHost(OsConstants.S_ISREG(stat.st_mode) && stat.st_size == size, "payload_integrity")
                requireHost(hashStream(it, size, session) == hash, "payload_integrity")
            }
            if (filename == DRIVER) { requireHost(text(row, "kind") == "pie", "manifest_invalid"); driverFound = true }
            if (filename == VM) { requireHost(text(row, "kind") == "pie", "manifest_invalid"); vmFound = true }
        }
        requireHost(abis == ABIS && driverFound && vmFound && ABIS.all {
            (it to DRIVER) in executables && (it to VM) in executables
        }, "manifest_invalid")
    }

    private fun prepareAssets(manifest: Map<String, Any?>, abi: String, nativeDir: File, root: File, session: Session, limits: RuntimeLimits) {
        val assets = objectValue(manifest["assets"])
        exactKeys(assets, setOf("version", "archives", "files", "links"))
        requireHost(TOKEN.matches(text(assets, "version")), "manifest_invalid")
        // Initial producer uses only direct APK data. Unsupported layouts fail closed.
        requireHost(arrayValue(assets["archives"]).isEmpty(), "manifest_invalid")
        val rows = arrayValue(assets["files"])
        requireHost(rows.size <= 100000, "manifest_invalid")
        val layouts = ABIS.associateWith { mutableSetOf<String>() }
        val selected = mutableListOf<Map<String, Any?>>()
        val selectedLinks = mutableListOf<Map<String, Any?>>()
        var total = 0L
        for (item in rows) {
            val row = objectValue(item)
            exactKeys(row, setOf("path", "size", "sha256", "abi", "source"))
            val path = relativePath(text(row, "path"))
            val rowAbi = text(row, "abi")
            requireHost(rowAbi in ABIS || rowAbi == "common", "manifest_invalid")
            val size = number(row, "size")
            requireHost(size in 0L..2147483648L, "manifest_invalid")
            digest(row, "sha256")
            val source = objectValue(row["source"])
            exactKeys(source, setOf("assetPath"))
            val assetPath = relativePath(text(source, "assetPath"))
            requireHost(assetPath.startsWith("qfli-toolchain/"), "manifest_invalid")
            for ((layoutAbi, paths) in layouts) {
                if (rowAbi == "common" || rowAbi == layoutAbi) {
                    requireHost(paths.add(path), "manifest_invalid")
                }
            }
            if (rowAbi == "common" || rowAbi == abi) { selected.add(row); total += size }
        }
        val native = arrayValue(manifest["nativeFiles"]).map { objectValue(it) }
            .associateBy { text(it, "abi") to text(it, "file") }
        val links = arrayValue(assets["links"])
        requireHost(links.size <= 4096, "manifest_invalid")
        for (item in links) {
            val row = objectValue(item)
            exactKeys(row, setOf("path", "nativeFile", "abi"))
            val path = relativePath(text(row, "path"))
            val rowAbi = text(row, "abi")
            val filename = text(row, "nativeFile")
            requireHost(rowAbi in ABIS && NATIVE_NAME.matches(filename), "manifest_invalid")
            requireHost((rowAbi to filename) in native && layouts.getValue(rowAbi).add(path), "manifest_invalid")
            if (rowAbi == abi) selectedLinks.add(row)
        }
        for (paths in layouts.values) {
            for (path in paths) {
                var prefix = path.substringBeforeLast('/', "")
                while (prefix.isNotEmpty()) {
                    requireHost(prefix !in paths, "manifest_invalid")
                    prefix = prefix.substringBeforeLast('/', "")
                }
            }
        }
        requireHost(total <= limits.assetBytes && selected.size + selectedLinks.size <= limits.assetFiles, "manifest_invalid")
        requireHost(root.usableSpace >= total + maxOf(64L * 1024L * 1024L, total / 10L), "insufficient_space")
        val regularPaths = selected.map { text(it, "path") }.toSet()
        requireHost(listOf("worker/toolchain/json_worker.dart", "worker/lib/json/json_toolchain_adapter.dart", "worker/lib/json/json_workbench.dart").all { it in regularPaths }, "manifest_invalid")
        for (row in selected) {
            checkLive(session)
            val destination = createParents(root, relativePath(text(row, "path")))
            val expected = number(row, "size")
            val source = text(objectValue(row["source"]), "assetPath")
            val hash = MessageDigest.getInstance("SHA-256")
            val fd = Os.open(destination.path, OsConstants.O_WRONLY or OsConstants.O_CREAT or OsConstants.O_EXCL or OsConstants.O_NOFOLLOW or OsConstants.O_CLOEXEC, 0x180)
            FileOutputStream(fd).use { output ->
                context.assets.open(source).use { input ->
                    val prefix = ByteArray(4)
                    var prefixCount = 0
                    var count = 0L
                    val buffer = ByteArray(65536)
                    while (true) {
                        checkLive(session)
                        val read = input.read(buffer)
                        if (read < 0) break
                        requireHost(count + read <= expected, "payload_integrity")
                        if (prefixCount < 4) {
                            val copied = minOf(4 - prefixCount, read)
                            buffer.copyInto(prefix, prefixCount, 0, copied)
                            prefixCount += copied
                            if (prefixCount == 4) requireHost(!prefix.contentEquals(byteArrayOf(0x7f, 0x45, 0x4c, 0x46)), "payload_integrity")
                        }
                        output.write(buffer, 0, read)
                        hash.update(buffer, 0, read)
                        count += read
                    }
                    requireHost(count == expected && hex(hash.digest()) == digest(row, "sha256"), "payload_integrity")
                }
                output.fd.sync()
            }
        }
        for (row in selectedLinks) {
            checkLive(session)
            val filename = text(row, "nativeFile")
            val target = File(nativeDir, filename)
            val record = native.getValue(abi to filename)
            val fd = Os.open(target.path, OsConstants.O_RDONLY or OsConstants.O_NOFOLLOW or OsConstants.O_CLOEXEC, 0)
            FileInputStream(fd).use { input ->
                val info = Os.fstat(fd)
                requireHost(OsConstants.S_ISREG(info.st_mode) && info.st_size == number(record, "size"), "payload_integrity")
                requireHost(hashStream(input, info.st_size, session) == digest(record, "sha256"), "payload_integrity")
            }
            val destination = createParents(root, relativePath(text(row, "path")))
            Os.symlink(target.path, destination.path)
        }
    }

    private fun versionCode(): String {
        val value = context.packageManager.getPackageInfo(context.packageName, 0).longVersionCode
        requireHost(value > 0, "manifest_invalid")
        return value.toString()
    }

    internal data class RuntimeLimits(
        val assetBytes: Long,
        val assetFiles: Long,
        val timeoutMs: Long,
        val eventLineBytes: Long,
        val retainedOutputBytes: Long,
        val artifactBytes: Long,
        val artifactFiles: Long,
    )

    private fun readLimits(value: Map<String, Any?>): RuntimeLimits {
        val bounds = mapOf(
            "assetBytes" to 0L..2147483648L,
            "assetFiles" to 0L..100000L,
            "stdinBytes" to 0L..1048576L,
            "argvCount" to 0L..64L,
            "argvBytes" to 0L..16384L,
            "timeoutMs" to 1000L..120000L,
            "eventLineBytes" to 1024L..65536L,
            "retainedOutputBytes" to 1024L..131072L,
            "artifactBytes" to 0L..33554432L,
            "artifactFiles" to 0L..64L,
        )
        exactKeys(value, bounds.keys)
        for ((name, bound) in bounds) requireHost(number(value, name) in bound, "manifest_invalid")
        return RuntimeLimits(number(value, "assetBytes"), number(value, "assetFiles"),
            number(value, "timeoutMs"), number(value, "eventLineBytes"), number(value, "retainedOutputBytes"),
            number(value, "artifactBytes"), number(value, "artifactFiles"))
    }

    private fun sessionDirectory(session: Session): File {
        val base = context.filesDir.canonicalFile
        val root = File(base, "json-worker-${randomHex()}")
        mkdir(root)
        session.directory = root
        return root
    }

    private fun checkLive(session: Session) {
        stopReason(session)?.let { fail(it, "JSON operation stopped.") }
    }

    private fun stopReason(session: Session): String? = synchronized(Ownership.lock) {
        if (!session.committed && session.stop == null && SystemClock.elapsedRealtime() >= session.deadline) {
            session.stop = "timeout"
        }
        session.stop
    }

    private fun requestStop(session: Session, reason: String) = synchronized(Ownership.lock) {
        if (!session.committed && stopReason(session) == null) session.stop = reason
    }

    private fun mkdir(file: File): File {
        Os.mkdir(file.path, 0x1c0)
        val info = Os.lstat(file.path)
        requireHost(OsConstants.S_ISDIR(info.st_mode) && info.st_uid == android.os.Process.myUid() && (info.st_mode and 0x1ff) == 0x1c0, "payload_integrity")
        return file
    }

    private fun createParents(root: File, path: String): File {
        var parent = root
        val parts = path.split('/')
        for (part in parts.dropLast(1)) {
            val next = File(parent, part)
            if (!next.exists()) mkdir(next) else checkOwnedDirectory(next)
            parent = next
        }
        return File(parent, parts.last())
    }

    private fun ownedFile(root: File, path: String): File {
        var parent = root
        checkOwnedDirectory(parent)
        val parts = path.split('/')
        for (part in parts.dropLast(1)) { parent = File(parent, part); checkOwnedDirectory(parent) }
        return File(parent, parts.last())
    }

    private fun checkOwnedDirectory(file: File) {
        val info = Os.lstat(file.path)
        requireHost(OsConstants.S_ISDIR(info.st_mode) && info.st_uid == android.os.Process.myUid() && (info.st_mode and 0x1ff) == 0x1c0, "payload_integrity")
    }

    internal fun readOwnedArtifact(file: File, expectedSize: Long, maximum: Long, session: Session): ByteArray {
        checkLive(session)
        requireHost(expectedSize in 1L..minOf(maximum, Int.MAX_VALUE.toLong()), "output_limit")
        // O_NOFOLLOW alone does not stop O_RDONLY from waiting for a FIFO
        // writer. Admit nonblocking, then verify the opened descriptor.
        val fd = Os.open(file.path, OsConstants.O_RDONLY or OsConstants.O_NONBLOCK or OsConstants.O_NOFOLLOW or OsConstants.O_CLOEXEC, 0)
        try {
            checkLive(session)
            requireOwnedArtifact(fd, expectedSize, maximum)
            checkLive(session)
        } catch (error: Exception) { Os.close(fd); throw error }
        return FileInputStream(fd).use { input ->
            val bytes = readExactArtifact(input, expectedSize, maximum, session)
            // Detect growth/shrinkage without reading a byte beyond the exact
            // declaration or the remaining aggregate quota to probe for EOF.
            requireOwnedArtifact(fd, expectedSize, maximum)
            checkLive(session)
            bytes
        }
    }

    private fun requireOwnedArtifact(fd: FileDescriptor, expectedSize: Long, maximum: Long) {
        val info = Os.fstat(fd)
        requireHost(OsConstants.S_ISREG(info.st_mode) && info.st_uid == android.os.Process.myUid() && (info.st_mode and 0x1ff) == 0x180 && info.st_nlink == 1L, "payload_integrity")
        requireHost(info.st_size in 0L..maximum, "output_limit")
        requireHost(info.st_size == expectedSize, "payload_integrity")
    }

    internal fun readExactArtifact(input: InputStream, expectedSize: Long, maximum: Long, session: Session): ByteArray {
        checkLive(session)
        requireHost(expectedSize in 1L..minOf(maximum, Int.MAX_VALUE.toLong()), "output_limit")
        val bytes = ByteArray(expectedSize.toInt())
        var count = 0
        while (count < bytes.size) {
            checkLive(session)
            val length = minOf(65536, bytes.size - count)
            val read = input.read(bytes, count, length)
            checkLive(session)
            requireHost(read in 1..length, "payload_integrity")
            count += read
        }
        return bytes
    }

    private fun writePrivate(file: File, bytes: ByteArray) {
        val fd = Os.open(file.path, OsConstants.O_WRONLY or OsConstants.O_CREAT or OsConstants.O_EXCL or OsConstants.O_NOFOLLOW or OsConstants.O_CLOEXEC, 0x180)
        FileOutputStream(fd).use { it.write(bytes); it.fd.sync() }
    }

    private fun removeOwned(file: File) {
        val info = Os.lstat(file.path)
        requireHost(info.st_uid == android.os.Process.myUid(), "payload_integrity")
        if (OsConstants.S_ISDIR(info.st_mode)) {
            for (child in file.listFiles() ?: fail("internal", "Could not list JSON session.")) removeOwned(child)
        }
        Os.remove(file.path)
    }

    internal fun readBounded(input: InputStream, maximum: Int, session: Session?): ByteArray {
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(65536)
        while (true) {
            session?.let { checkLive(it) }
            val read = input.read(buffer)
            if (read < 0) break
            requireHost(read <= maximum - output.size(), "payload_too_large")
            output.write(buffer, 0, read)
        }
        return output.toByteArray()
    }

    private fun hashStream(input: InputStream, expected: Long, session: Session): String {
        val hash = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(65536)
        var count = 0L
        while (true) {
            checkLive(session)
            val read = input.read(buffer)
            if (read < 0) break
            count += read
            requireHost(count <= expected, "payload_integrity")
            hash.update(buffer, 0, read)
        }
        requireHost(count == expected, "payload_integrity")
        return hex(hash.digest())
    }

    internal class HostFailure(val code: String, message: String) : Exception(message)

    companion object {
        const val CHANNEL = "qfli_json/shared_worker"
        private const val PROTOCOL = "qfli-toolchain/1"
        private const val DRIVER = "libqfli_toolchain.so"
        private const val VM = "libqfli_dartvm.so"
        private const val MAX_INPUT = 2 * 1024 * 1024
        private const val MAX_REPLY = 64 * 1024
        private const val MAX_CAPABILITIES = 16 * 1024
        // Driver reaps at >=2s and withholds its terminal at >=3s if either
        // child pipe remains open. Do not kill it before it can provide proof.
        internal const val DRIVER_GRACE_MS = 5000L
        private const val MAX_MANIFEST = 32 * 1024 * 1024
        private const val MAX_FORMAT = 12 * 1024 * 1024
        private val ID = Regex("^[0-9a-f]{32}$")
        private val HASH = Regex("^[0-9a-f]{64}$")
        private val TOKEN = Regex("^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
        private val OPAQUE_TOKEN = Regex("^[\\x21-\\x7e]{1,64}$")
        private val NATIVE_NAME = Regex("^lib[A-Za-z0-9][A-Za-z0-9+._-]{0,119}\\.so$")
        private val ABIS = setOf("arm64-v8a", "x86_64")
        private val TYPE_TOKEN = Regex("^[a-z][a-z0-9-]{0,47}$")
        private val COMMAND = Regex("^[a-z][a-z0-9+._-]{0,47}$")
        private val SEMANTIC_ERRORS = mapOf(2 to "bad_request", 3 to "payload_too_large", 4 to "output_limit", 70 to "internal")
        private val BOOTSTRAP_ENV = listOf("ANDROID_ROOT", "ANDROID_DATA", "ANDROID_RUNTIME_ROOT", "ANDROID_TZDATA_ROOT", "ANDROID_I18N_ROOT")
        private val ERROR_CODES = setOf("bad_request", "unsupported_action", "unsupported_language", "manifest_invalid", "signature_mismatch", "package_changed", "abi_unsupported", "toolchain_unavailable", "busy", "payload_too_large", "payload_integrity", "insufficient_space", "compile_failed", "run_failed", "output_limit", "protocol_error", "timeout", "cancelled", "internal")
        private fun fail(code: String, message: String = "Invalid shared JSON worker data."): Nothing = throw HostFailure(code, message)
        private fun requireHost(value: Boolean, code: String) { if (!value) fail(code) }
        private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it.toInt() and 255) }
        private fun sha256(bytes: ByteArray) = hex(MessageDigest.getInstance("SHA-256").digest(bytes))
        private fun randomHex(): String = ByteArray(16).also { SecureRandom().nextBytes(it) }.let { hex(it) }

        internal fun validateCapabilities(manifest: Map<String, Any?>, bytes: ByteArray, action: String): Set<String> {
            val profile = try {
                requireHost(bytes.size <= MAX_CAPABILITIES, "manifest_invalid")
                val root = objectValue(parseJson(bytes))
                requireHost(canonicalBytes(root).contentEquals(bytes), "manifest_invalid")
                requireHost(canonicalBytes(manifest["capabilities"]).contentEquals(bytes), "manifest_invalid")
                exactKeys(root, setOf("schema", "protocol", "revision", "language", "languages", "platforms"))
                requireHost(number(root, "schema") == 1L && text(root, "protocol") == PROTOCOL, "manifest_invalid")
                requireHost(number(root, "revision") in 1L..2147483647L && text(root, "language") == "json", "manifest_invalid")
                val languages = strings(root["languages"], 1, 16)
                requireHost(languages == listOf("json") && manifest["languages"] == languages, "manifest_invalid")
                val platforms = objectValue(root["platforms"])
                exactKeys(platforms, setOf("android", "ohos"))
                for (platform in listOf("android", "ohos")) {
                    validateProfile(objectValue(platforms[platform]), platform, languages)
                }
                val android = objectValue(platforms["android"])
                val names = arrayValue(android["actions"]).map { text(objectValue(it), "action") }
                val commands = objectValue(android["commands"]).mapValues { text(objectValue(it.value), "file") }
                requireHost(manifest["actions"] == names && manifest["commands"] == commands, "manifest_invalid")
                // This product implements document execution only. An unrelated
                // valid schema action cannot silently authorize this driver.
                requireHost(names.all { it == "validate" || it == "format" } && commands.isEmpty(), "manifest_invalid")
                for (item in arrayValue(android["actions"])) {
                    val descriptor = objectValue(item)
                    requireHost(descriptor["mode"] == "document" && strings(descriptor["languages"], 1, 16) == listOf("json"), "manifest_invalid")
                    requireHost(descriptor["stdinPolicy"] == "none", "manifest_invalid")
                    requireHost("source" in strings(descriptor["inputs"], 1, 16), "manifest_invalid")
                    requireHost("diagnostics" in strings(descriptor["outputs"], 0, 16), "manifest_invalid")
                    if (descriptor["action"] == "format") {
                        requireHost("formatted-document" in strings(descriptor["outputs"], 0, 16), "manifest_invalid")
                    }
                }
                android
            } catch (_: HostFailure) { fail("manifest_invalid", "Invalid shared JSON worker capabilities.") }
            requireHost(profile["delivery"] == "jsonl" && arrayValue(profile["actions"]).any {
                text(objectValue(it), "action") == action
            }, "toolchain_unavailable")
            val selected = arrayValue(profile["actions"]).map { objectValue(it) }.single { text(it, "action") == action }
            return strings(selected["outputs"], 0, 16).toSet()
        }

        private fun validateProfile(profile: Map<String, Any?>, platform: String, languages: List<String>) {
            exactKeys(profile, setOf("actions", "commands", "delivery", "presentation", "nestedPath"))
            requireHost(profile["nestedPath"] is Boolean, "manifest_invalid")
            requireHost(profile["presentation"] in setOf("caller", "receiver"), "manifest_invalid")
            requireHost(profile["delivery"] in setOf(if (platform == "android") "jsonl" else "final", "none"), "manifest_invalid")
            val descriptors = arrayValue(profile["actions"])
            requireHost(descriptors.size <= 7, "manifest_invalid")
            val names = mutableSetOf<String>()
            val required = setOf("action", "languages", "engine", "mode", "inputs", "outputs")
            val optional = setOf("analysisLevel", "queryModes", "stdinPolicy", "acceptedExtensions", "commands")
            val commands = objectValue(profile["commands"])
            requireHost(commands.size <= 128, "manifest_invalid")
            for ((name, value) in commands) {
                requireHost(COMMAND.matches(name), "manifest_invalid")
                val command = objectValue(value)
                exactKeys(command, setOf("file", "kind"))
                requireHost(command["kind"] == "pie" && NATIVE_NAME.matches(text(command, "file")), "manifest_invalid")
            }
            val modes = mapOf(
                "compile" to setOf("artifact"),
                "run" to setOf("source-interpreter", "vm", "native-shared-object"),
                "analyze" to setOf("diagnostics"),
                "validate" to setOf("document"),
                "format" to setOf("document"),
                "query" to setOf("project-engine"),
                "preview" to setOf("document-preview"),
            )
            for (item in descriptors) {
                val descriptor = objectValue(item)
                requireHost(descriptor.keys.containsAll(required) && (descriptor.keys - required).all { it in optional }, "manifest_invalid")
                val action = text(descriptor, "action")
                requireHost(action in modes && names.add(action), "manifest_invalid")
                requireHost(text(descriptor, "mode") in modes.getValue(action), "manifest_invalid")
                requireHost(OPAQUE_TOKEN.matches(text(descriptor, "engine")), "manifest_invalid")
                requireHost(strings(descriptor["languages"], 1, 16).all { it in languages }, "manifest_invalid")
                requireHost((strings(descriptor["inputs"], 1, 16) + strings(descriptor["outputs"], 0, 16)).all { TYPE_TOKEN.matches(it) }, "manifest_invalid")
                if (action == "format") requireHost("formatted-document" in arrayValue(descriptor["outputs"]), "manifest_invalid")
                if (action == "compile") requireHost(arrayValue(descriptor["outputs"]).isNotEmpty(), "manifest_invalid")
                if (action == "analyze" || "analysisLevel" in descriptor) {
                    requireHost(descriptor["analysisLevel"] in setOf("syntax", "semantic"), "manifest_invalid")
                }
                if (action == "query") {
                    requireHost(strings(descriptor["queryModes"], 1, 2).all { it == "statement" || it == "script" }, "manifest_invalid")
                } else requireHost("queryModes" !in descriptor, "manifest_invalid")
                if ("stdinPolicy" in descriptor) requireHost(descriptor["stdinPolicy"] in setOf(
                    "request-only", "request-preferred-project-input-file-fallback", "project-input-file", "none",
                ), "manifest_invalid")
                if ("acceptedExtensions" in descriptor) requireHost(strings(descriptor["acceptedExtensions"], 0, MAX_CAPABILITIES).all {
                    Regex("^\\.[a-z0-9][a-z0-9+_-]*$").matches(it)
                }, "manifest_invalid")
                if ("commands" in descriptor) requireHost(strings(descriptor["commands"], 0, 128).all {
                    COMMAND.matches(it) && it in commands
                }, "manifest_invalid")
            }
            if (profile["delivery"] == "none") {
                requireHost(descriptors.isEmpty() && commands.isEmpty() && profile["nestedPath"] == false, "manifest_invalid")
            } else requireHost(descriptors.isNotEmpty() || commands.isNotEmpty(), "manifest_invalid")
        }

        private fun strings(value: Any?, minimum: Int, maximum: Int): List<String> {
            val array = arrayValue(value)
            requireHost(array.size in minimum..maximum && array.all { it is String && it.isNotEmpty() }, "manifest_invalid")
            val result = array.map { validString(it as String) }
            requireHost(result.toSet().size == result.size, "manifest_invalid")
            return result
        }

        internal fun canonicalBytes(value: Any?): ByteArray {
            val output = StringBuilder()
            fun string(value: String) {
                validString(value)
                output.append('"')
                for (ch in value) when (ch) {
                    '"' -> output.append("\\\"")
                    '\\' -> output.append("\\\\")
                    '\b' -> output.append("\\b")
                    '\t' -> output.append("\\t")
                    '\n' -> output.append("\\n")
                    '\u000c' -> output.append("\\f")
                    '\r' -> output.append("\\r")
                    in '\u0001'..'\u001f' -> output.append("\\u").append(ch.code.toString(16).padStart(4, '0'))
                    else -> output.append(ch)
                }
                output.append('"')
            }
            fun write(node: Any?) {
                when (node) {
                    null -> output.append("null")
                    is Boolean, is Long -> output.append(node.toString())
                    is String -> string(node)
                    is List<*> -> {
                        output.append('[')
                        node.forEachIndexed { index, item -> if (index != 0) output.append(','); write(item) }
                        output.append(']')
                    }
                    is Map<*, *> -> {
                        val map = objectValue(node)
                        output.append('{')
                        val keys = map.keys.sortedWith { left, right -> compareScalars(left, right) }
                        keys.forEachIndexed { index, key ->
                            if (index != 0) output.append(',')
                            string(key); output.append(':'); write(map[key])
                        }
                        output.append('}')
                    }
                    else -> fail("manifest_invalid")
                }
            }
            write(value)
            return output.toString().toByteArray(Charsets.UTF_8)
        }

        private fun compareScalars(left: String, right: String): Int {
            var a = 0
            var b = 0
            while (a < left.length && b < right.length) {
                val x = Character.codePointAt(left, a)
                val y = Character.codePointAt(right, b)
                if (x != y) return x.compareTo(y)
                a += Character.charCount(x)
                b += Character.charCount(y)
            }
            return (left.length - a).compareTo(right.length - b)
        }

        private fun channelMap(value: Any?, keys: Set<String>): Map<*, *> {
            val result = value as? Map<*, *> ?: fail("bad_request")
            requireHost(result.keys == keys, "bad_request")
            return result
        }
        private fun channelInteger(value: Any?): Long = when (value) {
            is Int -> value.toLong()
            is Long -> value
            else -> fail("bad_request")
        }
        private fun objectValue(value: Any?): Map<String, Any?> {
            requireHost(value is Map<*, *> && value.keys.all { it is String }, "protocol_error")
            @Suppress("UNCHECKED_CAST")
            return value as Map<String, Any?>
        }
        private fun arrayValue(value: Any?): List<*> = value as? List<*> ?: fail("protocol_error")
        private fun text(value: Map<String, Any?>, key: String): String = value[key] as? String ?: fail("protocol_error")
        private fun number(value: Map<String, Any?>, key: String): Long = value[key] as? Long ?: fail("protocol_error")
        private fun digest(value: Map<String, Any?>, key: String): String = text(value, key).also { requireHost(HASH.matches(it), "protocol_error") }
        private fun exactKeys(value: Map<String, Any?>, keys: Set<String>) { requireHost(value.keys == keys, "protocol_error") }
        private fun relativePath(value: String): String {
            requireHost(value.toByteArray(Charsets.UTF_8).size in 1..240 && value.none { it <= '\u001f' || it == '\u007f' || it == '\\' || it == ':' }, "manifest_invalid")
            requireHost(value.split('/').all { it.isNotEmpty() && it != "." && it != ".." }, "manifest_invalid")
            return value
        }
        private fun decodeUtf8(bytes: ByteArray): String = try {
            Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString()
        } catch (_: Exception) { fail("protocol_error", "Worker data is not valid UTF-8.") }

        internal fun parseJson(bytes: ByteArray, allowDiagnosticNul: Boolean = false): Any? {
            val source = decodeUtf8(bytes)
            requireHost(!source.startsWith('\ufeff'), "protocol_error")
            try {
                JsonReader(StringReader(source)).use { reader ->
                    reader.isLenient = false
                    val result = readJson(reader, 0, allowDiagnosticNul)
                    requireHost(reader.peek() == JsonToken.END_DOCUMENT, "protocol_error")
                    return result
                }
            } catch (error: HostFailure) { throw error }
            catch (_: Exception) { fail("protocol_error", "Malformed shared JSON worker data.") }
        }
        private fun validString(value: String, allowNul: Boolean = false): String {
            var index = 0
            while (index < value.length) {
                val ch = value[index++]
                requireHost((allowNul || ch != '\u0000') && !Character.isLowSurrogate(ch), "protocol_error")
                if (Character.isHighSurrogate(ch)) {
                    requireHost(index < value.length && Character.isLowSurrogate(value[index++]), "protocol_error")
                }
            }
            return value
        }
        private fun readJson(reader: JsonReader, depth: Int, allowDiagnosticNul: Boolean): Any? {
            requireHost(depth <= 32, "protocol_error")
            return when (reader.peek()) {
                JsonToken.BEGIN_OBJECT -> {
                    reader.beginObject()
                    val map = linkedMapOf<String, Any?>()
                    while (reader.hasNext()) {
                        val key = validString(reader.nextName())
                        requireHost(!map.containsKey(key), "protocol_error")
                        map[key] = readJson(reader, depth + 1, allowDiagnosticNul)
                    }
                    reader.endObject()
                    map
                }
                JsonToken.BEGIN_ARRAY -> {
                    reader.beginArray()
                    val list = mutableListOf<Any?>()
                    while (reader.hasNext()) { requireHost(list.size < 100000, "protocol_error"); list.add(readJson(reader, depth + 1, allowDiagnosticNul)) }
                    reader.endArray()
                    list
                }
                JsonToken.STRING -> validString(reader.nextString(), allowDiagnosticNul)
                JsonToken.BOOLEAN -> reader.nextBoolean()
                JsonToken.NULL -> { reader.nextNull(); null }
                JsonToken.NUMBER -> {
                    val token = reader.nextString()
                    requireHost(Regex("^(0|-?[1-9][0-9]*)$").matches(token), "protocol_error")
                    token.toLongOrNull() ?: fail("protocol_error")
                }
                else -> fail("protocol_error")
            }
        }
        private fun <T> awaitReader(future: Future<T>): T = try {
            future.get(2, TimeUnit.SECONDS)
        } catch (_: Exception) { fail("protocol_error", "JSON worker streams did not complete.") }
    }
}
