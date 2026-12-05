package com.azurekiln.qfli.json

import android.os.Looper
import android.os.SystemClock
import android.system.Os
import android.system.OsConstants
import android.system.StructStat
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileDescriptor
import java.io.InputStream
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.Implementation
import org.robolectric.annotation.Implements
import org.robolectric.annotation.LooperMode

/** Executes the product host's parser, supervision and response commitment. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [29], manifest = Config.NONE)
@LooperMode(LooperMode.Mode.PAUSED)
class JsonWorkerHostTest {
    private val hosts = mutableListOf<JsonWorkerHost>()
    private fun host() = JsonWorkerHost(RuntimeEnvironment.getApplication()).also { hosts.add(it) }

    private class Reply : MethodChannel.Result {
        var calls = 0
        var value: Any? = null
        var error: String? = null
        override fun success(result: Any?) { calls++; value = result }
        override fun error(errorCode: String, errorMessage: String?, errorDetails: Any?) {
            calls++; error = errorCode
        }
        override fun notImplemented() { throw AssertionError("Unexpected channel method") }
    }

    private fun reserveSession(host: JsonWorkerHost, reply: Reply = Reply()) = JsonWorkerHost.Session(
        host, "0123456789abcdef0123456789abcdef", "format", byteArrayOf(123, 125),
        SystemClock.elapsedRealtime() + 60000L, reply,
    ).also {
        it.declaredOutputs = setOf("diagnostics", "formatted-document")
        host.reserve(it)
    }

    private fun cancel(host: JsonWorkerHost, session: JsonWorkerHost.Session): Reply = Reply().also {
        host.onMethodCall(MethodCall("cancel", mapOf("id" to session.id)), it)
    }

    private fun expectFailure(code: String, block: () -> Unit): JsonWorkerHost.HostFailure {
        val error = assertThrows(JsonWorkerHost.HostFailure::class.java) { block() }
        assertEquals(code, error.code)
        return error
    }

    // A fake descriptor deliberately cannot be read. Admission tests must
    // reject it and close it before constructing/reading a FileInputStream.
    @Implements(Os::class)
    class ArtifactAdmissionOs {
        companion object {
            private var descriptor = FileDescriptor()
            private var fileInfo: StructStat? = null
            private var directoryInfo: StructStat? = null
            var openFlags = 0
            var opens = 0
            var stats = 0
            var closes = 0
            var onOpen: (() -> Unit)? = null

            fun reset(file: StructStat, directory: StructStat) {
                descriptor = FileDescriptor()
                fileInfo = file
                directoryInfo = directory
                openFlags = 0
                opens = 0
                stats = 0
                closes = 0
                onOpen = null
            }

            @JvmStatic @Implementation
            fun open(path: String, flags: Int, mode: Int): FileDescriptor {
                opens++
                openFlags = flags
                if ((flags and OsConstants.O_NONBLOCK) == 0) {
                    throw AssertionError("Artifact open could block on a FIFO before fstat")
                }
                onOpen?.invoke()
                return descriptor
            }

            @JvmStatic @Implementation
            fun fstat(fd: FileDescriptor): StructStat {
                assertSame(descriptor, fd)
                stats++
                return fileInfo ?: throw AssertionError("Missing descriptor stat")
            }

            @JvmStatic @Implementation
            fun lstat(path: String): StructStat = directoryInfo ?: throw AssertionError("Missing directory stat")

            @JvmStatic @Implementation
            fun close(fd: FileDescriptor) {
                assertSame(descriptor, fd)
                closes++
            }
        }
    }

    private fun admissionStat(size: Long, mode: Int = OsConstants.S_IFREG or 0x180) = StructStat(
        1L, 1L, mode, 1L, android.os.Process.myUid(), 0, 0L, size, 0L, 0L, 0L, 4096L, 1L,
    )

    private fun prepareAdmission(size: Long, mode: Int = OsConstants.S_IFREG or 0x180) {
        ArtifactAdmissionOs.reset(admissionStat(size, mode), admissionStat(0L, OsConstants.S_IFDIR or 0x1c0))
    }

    private fun assertRejectedDescriptorWasClosed() {
        assertEquals(1, ArtifactAdmissionOs.opens)
        assertEquals(1, ArtifactAdmissionOs.stats)
        assertEquals(1, ArtifactAdmissionOs.closes)
        for (flag in listOf(OsConstants.O_NONBLOCK, OsConstants.O_NOFOLLOW, OsConstants.O_CLOEXEC)) {
            assertEquals(flag, ArtifactAdmissionOs.openFlags and flag)
        }
        assertEquals(OsConstants.O_RDONLY, ArtifactAdmissionOs.openFlags and OsConstants.O_ACCMODE)
    }

    @After fun releaseTestOwners() {
        hosts.forEach { it.close() }
        // Tests create no native children. Clear only their synthetic session
        // after observing each production HOLD/commit assertion.
        synchronized(JsonWorkerHost.Ownership.lock) { JsonWorkerHost.Ownership.active = null }
    }

    @Test fun cancelWinsAfterFormattedResponseWasQueued() {
        val host = host()
        val reply = Reply()
        val session = reserveSession(host, reply)
        host.complete(session, mapOf("formattedBytes" to byteArrayOf(123, 125)), null)
        val cancelled = cancel(host, session)
        assertEquals(0, reply.calls)
        assertEquals(0, cancelled.calls)
        shadowOf(Looper.getMainLooper()).idle()
        assertEquals("cancelled", reply.error)
        assertNull(reply.value)
        assertEquals(mapOf("confirmedStop" to true, "reason" to "cancelled"), cancelled.value)
        assertNull(JsonWorkerHost.Ownership.active)
    }

    @Test fun deadlineWinsAtMainThreadCommitAfterArtifactImport() {
        val host = host()
        val reply = Reply()
        val session = reserveSession(host, reply)
        host.complete(session, mapOf("formattedBytes" to byteArrayOf(123, 125)), null)
        session.deadline = SystemClock.elapsedRealtime()
        val cancelled = cancel(host, session)
        shadowOf(Looper.getMainLooper()).idle()
        assertEquals("timeout", reply.error)
        assertEquals(mapOf("confirmedStop" to true, "reason" to "cancelled"), cancelled.value)
    }

    @Test fun cancelOnTheFinalArtifactReadStopsTheExactReader() {
        val host = host()
        val session = reserveSession(host)
        val input = object : InputStream() {
            override fun read(): Int = throw AssertionError("Use the exact bulk reader")
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
                cancel(host, session)
                buffer[offset] = 123
                return 1
            }
        }
        expectFailure("cancelled") { host.readExactArtifact(input, 1, 1, session) }
    }

    @Test fun deadlineOnTheFinalArtifactReadStopsTheExactReader() {
        val host = host()
        val session = reserveSession(host)
        val input = object : InputStream() {
            override fun read(): Int = throw AssertionError("Use the exact bulk reader")
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
                session.deadline = SystemClock.elapsedRealtime()
                buffer[offset] = 123
                return 1
            }
        }
        expectFailure("timeout") { host.readExactArtifact(input, 1, 1, session) }
    }

    @Test fun confirmedCompletionAllowsTheNextEngineOnlyAfterReply() {
        val old = host()
        val session = reserveSession(old)
        old.close()
        val replacement = host()
        expectFailure("busy") { reserveSession(replacement) }
        old.complete(session, null, null)
        expectFailure("busy") { reserveSession(replacement) }
        shadowOf(Looper.getMainLooper()).idle()
        assertNotNull(reserveSession(replacement))
    }

    @Test fun unconfirmedStopHoldsAcrossHostAndEngineReplacement() {
        val old = host()
        val reply = Reply()
        val session = reserveSession(old, reply)
        session.confirmedStop = false
        old.close()
        val replacement = host()
        expectFailure("busy") { reserveSession(replacement) }
        old.complete(session, null, null)
        shadowOf(Looper.getMainLooper()).idle()
        assertEquals("stop_unconfirmed", reply.error)
        assertSame(session, JsonWorkerHost.Ownership.active)
        expectFailure("busy") { reserveSession(replacement) }
        val cancelled = cancel(replacement, session)
        assertEquals(mapOf("confirmedStop" to false, "reason" to "stop_unconfirmed"), cancelled.value)
    }

    @Test fun cancellationAfterCommittedSuccessDoesNotRewriteTheResult() {
        val host = host()
        val reply = Reply()
        val session = reserveSession(host, reply)
        val result = mapOf("formattedBytes" to byteArrayOf(123, 125))
        host.complete(session, result, null)
        shadowOf(Looper.getMainLooper()).idle()
        assertSame(result, reply.value)
        assertEquals(1, reply.calls)
        assertEquals(mapOf("confirmedStop" to false, "reason" to "session_not_active"), cancel(host, session).value)
    }

    private val lease = mapOf<String, Any>(
        "packageName" to "com.azurekiln.qfli.json.toolchain", "longVersionCode" to "1",
        "abi" to "x86_64", "manifestSha256" to "a".repeat(64),
    )
    private val limits = JsonWorkerHost.RuntimeLimits(0, 0, 60000, 65536, 131072, 12648448, 2)

    private fun events(session: JsonWorkerHost.Session, terminal: Boolean): ByteArray {
        fun event(seq: Long, name: String, fields: Map<String, Any>) = JSONObject(mapOf(
            "protocol" to "qfli-toolchain/1", "sessionId" to session.id, "seq" to seq, "event" to name,
        ) + fields).toString() + "\n"
        return (event(1, "accepted", mapOf("lease" to lease)) + if (terminal) event(2, "error", mapOf(
            "code" to "cancelled", "text" to "Cancelled", "exitCode" to 130, "outputTruncated" to false,
        )) else "").toByteArray()
    }

    private class StoppingProcess(bytes: ByteArray) : Process() {
        private val stdout = ByteArrayInputStream(bytes)
        private val stderr = ByteArrayInputStream(byteArrayOf())
        private val stdin = ByteArrayOutputStream()
        private var elapsed = 0L
        var forced = false
        var signalled = false
        override fun getOutputStream() = stdin
        override fun getInputStream() = stdout
        override fun getErrorStream() = stderr
        override fun isAlive() = elapsed < 3200L && !forced
        override fun waitFor(timeout: Long, unit: TimeUnit): Boolean {
            val tick = minOf(unit.toMillis(timeout), 25L)
            SystemClock.sleep(tick)
            elapsed += tick
            return !isAlive()
        }
        override fun waitFor(): Int { while (isAlive()) waitFor(25, TimeUnit.MILLISECONDS); return exitValue() }
        override fun exitValue(): Int { if (isAlive()) throw IllegalThreadStateException(); return if (forced) 137 else 130 }
        override fun destroy() { signalled = true }
        override fun destroyForcibly(): Process { forced = true; return this }
    }

    @Test fun driverGetsMoreThanThreeSecondsToReapAndProveCancellation() {
        val host = host()
        val session = reserveSession(host)
        session.confirmedStop = false
        cancel(host, session)
        val process = StoppingProcess(events(session, true))
        expectFailure("cancelled") { host.supervise(process, session, lease, File("unused"), limits) }
        assertTrue(process.signalled)
        assertFalse(process.forced)
        assertTrue(session.confirmedStop)
    }

    @Test fun missingDriverTerminalNeverConfirmsCleanup() {
        val host = host()
        val session = reserveSession(host)
        session.confirmedStop = false
        cancel(host, session)
        val process = StoppingProcess(events(session, false))
        assertThrows(JsonWorkerHost.HostFailure::class.java) {
            host.supervise(process, session, lease, File("unused"), limits)
        }
        assertFalse(session.confirmedStop)
        host.complete(session, null, null)
        shadowOf(Looper.getMainLooper()).idle()
        assertSame(session, JsonWorkerHost.Ownership.active)
    }

    @Test fun privateDiagnosticNulSurvivesWhileCapabilityNulIsRejected() {
        val host = host()
        val bytes = """{"valid":false,"failure":"invalidJson","message":"bad\u0000token","problems":[{"message":"bad\u0000token","startOffset":0,"endOffset":1,"line":1,"column":1}]}""".toByteArray()
        val result = host.semanticReply(bytes, 1)
        assertEquals("bad\u0000token", result["message"])
        assertEquals("bad\u0000token", ((result["problems"] as List<*>)[0] as Map<*, *>)["message"])
        expectFailure("protocol_error") { JsonWorkerHost.parseJson("""{"s":"\u0000"}""".toByteArray()) }
        expectFailure("protocol_error") { JsonWorkerHost.parseJson("""{"\u0000":"x"}""".toByteArray(), true) }
    }

    private fun hash(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
        .joinToString("") { "%02x".format(it.toInt() and 255) }

    private val successfulDiagnostics = """{"valid":true,"failure":null,"message":null,"problems":[]}""".toByteArray()

    private fun artifact(type: String, bytes: ByteArray): Map<String, Any?> = mapOf(
        "id" to if (type == "diagnostics") "json-diagnostics" else "formatted-document",
        "path" to "owned/${if (type == "diagnostics") "json-diagnostics" else "formatted-document"}.json",
        "type" to type, "size" to bytes.size.toLong(), "sha256" to hash(bytes), "abi" to "none", "runMode" to "none",
    )

    private fun readReply(
        host: JsonWorkerHost,
        session: JsonWorkerHost.Session,
        artifacts: List<Map<String, Any?>>,
        code: Int = 0,
        error: String? = null,
        stdout: String? = null,
        budget: JsonWorkerHost.RuntimeLimits = limits,
    ): JsonWorkerHost.DriverReply {
        var seq = 0L
        val lines = StringBuilder()
        fun event(kind: String, fields: Map<String, Any?>) {
            lines.append(JSONObject(mapOf("protocol" to "qfli-toolchain/1", "sessionId" to session.id,
                "seq" to ++seq, "event" to kind) + fields).toString()).append('\n')
        }
        event("accepted", mapOf("lease" to lease))
        if (stdout != null) event("stdout", mapOf("text" to stdout))
        artifacts.forEach { event("artifact", mapOf("artifact" to it)) }
        val terminal = mutableMapOf<String, Any?>("exitCode" to code, "outputTruncated" to false)
        if (error != null) { terminal["code"] = error; terminal["text"] = "Worker stopped" }
        event(if (error == null) "done" else "error", terminal)
        return host.readEvents(ByteArrayInputStream(lines.toString().toByteArray()), session, lease, budget)
    }

    @Test fun formatImportsVerifiedDiagnosticsAndCompleteFormattedBytes() {
        val host = host()
        val session = reserveSession(host)
        val formatted = "{\n  \"value\": true\n}\n".toByteArray()
        val diagnostics = artifact("diagnostics", successfulDiagnostics)
        val document = artifact("formatted-document", formatted)
        val reply = readReply(host, session, listOf(diagnostics, document))
        val result = host.semanticArtifacts(reply, mapOf(
            "diagnostics" to host.verifyArtifactBytes(diagnostics, successfulDiagnostics),
            "formatted-document" to host.verifyArtifactBytes(document, formatted),
        ), "format")
        assertEquals(true, result["valid"])
        assertArrayEquals(formatted, result["formattedBytes"] as ByteArray)
    }

    @Test fun semanticErrorsUseTheDiagnosticsArtifactAndKeepNulMessages() {
        val host = host()
        val session = reserveSession(host)
        val malformed = """{"valid":false,"failure":"invalidJson","message":"bad\u0000value","problems":[{"message":"bad\u0000value","startOffset":0,"endOffset":1,"line":1,"column":1}]}""".toByteArray()
        val descriptor = artifact("diagnostics", malformed)
        val reply = readReply(host, session, listOf(descriptor), code = 1)
        val result = host.semanticArtifacts(reply, mapOf("diagnostics" to host.verifyArtifactBytes(descriptor, malformed)), "format")
        assertEquals(false, result["valid"])
        assertEquals("bad\u0000value", result["message"])
        assertNull(result["formattedBytes"])
        for ((code, error, failure) in listOf(
            Triple(2, "bad_request", "invalidUtf8"), Triple(3, "payload_too_large", "inputTooLarge"),
            Triple(4, "output_limit", "outputTooLarge"),
        )) {
            val value = if (code == 4) "true" else "null"
            val bytes = """{"valid":$value,"failure":"$failure","message":"Failed","problems":[]}""".toByteArray()
            val row = artifact("diagnostics", bytes)
            val resultReply = readReply(host, session, listOf(row), code, error)
            assertEquals(failure, host.semanticArtifacts(resultReply,
                mapOf("diagnostics" to host.verifyArtifactBytes(row, bytes)), "validate")["failure"])
        }
    }

    @Test fun exit70ValidatesTypedDiagnosticsThenCompletesWithChannelInternal() {
        val host = host()
        val result = Reply()
        val session = reserveSession(host, result)
        val bytes = """{"valid":null,"failure":"internal","message":"Failed\u0000worker","problems":[]}""".toByteArray()
        val row = artifact("diagnostics", bytes)
        val reply = readReply(host, session, listOf(row), 70, "internal")
        host.requireSemanticArtifacts(reply, "format")
        assertEquals("json-diagnostics", reply.artifacts.getValue("diagnostics")["id"])
        assertEquals("diagnostics", reply.artifacts.getValue("diagnostics")["type"])
        assertEquals("internal", reply.errorCode)
        assertEquals(70, reply.exitCode)
        val failure = expectFailure("internal") {
            host.semanticArtifacts(reply, mapOf("diagnostics" to host.verifyArtifactBytes(row, bytes)), "format")
        }
        expectFailure("internal") { host.semanticReply(bytes, 70) }
        assertEquals("Shared JSON worker failed.", failure.message)
        host.complete(session, null, failure)
        shadowOf(Looper.getMainLooper()).idle()
        assertEquals(1, result.calls)
        assertEquals("internal", result.error)
        assertNull(result.value)
        assertNull(JsonWorkerHost.Ownership.active)
    }

    @Test fun exit70DoesNotHideMalformedOrCorruptDiagnostics() {
        val host = host()
        val session = reserveSession(host)
        val malformed = listOf(
            """{"valid":null,"failure":"invalidUtf8","message":"Failed","problems":[]}""",
            """{"valid":true,"failure":"internal","message":"Failed","problems":[]}""",
            """{"valid":null,"failure":"internal","message":null,"problems":[]}""",
            """{"valid":null,"failure":"internal","message":"Failed","problems":[null]}""",
            """{"valid":null,"failure":"internal","message":"Failed","problems":[],"extra":true}""",
        )
        for (text in malformed) {
            val bytes = text.toByteArray()
            val row = artifact("diagnostics", bytes)
            val reply = readReply(host, session, listOf(row), 70, "internal")
            expectFailure("protocol_error") {
                host.semanticArtifacts(reply, mapOf("diagnostics" to host.verifyArtifactBytes(row, bytes)), "validate")
            }
        }
        val bytes = """{"valid":null,"failure":"internal","message":"Failed","problems":[]}""".toByteArray()
        val corrupt = artifact("diagnostics", bytes) + ("sha256" to "0".repeat(64))
        val reply = readReply(host, session, listOf(corrupt), 70, "internal")
        expectFailure("payload_integrity") {
            host.semanticArtifacts(reply, mapOf("diagnostics" to host.verifyArtifactBytes(corrupt, bytes)), "validate")
        }
        val missingErrorTerminal = readReply(host, session, listOf(artifact("diagnostics", bytes)), 70)
        expectFailure("protocol_error") { host.requireSemanticArtifacts(missingErrorTerminal, "validate") }
    }

    @Test fun lateStopStillWinsOverValidatedExit70AtCommit() {
        val host = host()
        for (reason in listOf("cancelled", "timeout")) {
            val result = Reply()
            val session = reserveSession(host, result)
            val bytes = """{"valid":null,"failure":"internal","message":"Failed","problems":[]}""".toByteArray()
            val row = artifact("diagnostics", bytes)
            val reply = readReply(host, session, listOf(row), 70, "internal")
            val failure = expectFailure("internal") {
                host.semanticArtifacts(reply, mapOf("diagnostics" to host.verifyArtifactBytes(row, bytes)), "format")
            }
            host.complete(session, null, failure)
            val cancellation = if (reason == "cancelled") cancel(host, session) else null
            if (reason == "timeout") session.deadline = SystemClock.elapsedRealtime()
            shadowOf(Looper.getMainLooper()).idle()
            assertEquals(reason, result.error)
            assertEquals(1, result.calls)
            assertNull(result.value)
            if (cancellation != null) {
                assertEquals(mapOf("confirmedStop" to true, "reason" to "cancelled"), cancellation.value)
            }
            assertNull(JsonWorkerHost.Ownership.active)
        }
    }

    @Test fun stdoutCannotSubstituteForRequiredDiagnostics() {
        val host = host()
        val session = reserveSession(host)
        val reply = readReply(host, session, emptyList(), stdout = successfulDiagnostics.toString(Charsets.UTF_8))
        expectFailure("protocol_error") { host.requireSemanticArtifacts(reply, "validate") }
        val descriptor = artifact("diagnostics", successfulDiagnostics)
        val diagnosticsOnly = readReply(host, session, listOf(descriptor))
        expectFailure("protocol_error") { host.requireSemanticArtifacts(diagnosticsOnly, "format") }
        host.requireSemanticArtifacts(diagnosticsOnly, "validate")
    }

    @Test fun lateCancellationDiscardsDescriptorsWithoutParsingOrImporting() {
        val host = host()
        val session = reserveSession(host)
        val diagnostics = artifact("diagnostics", successfulDiagnostics)
        val document = artifact("formatted-document", byteArrayOf(123, 125))
        for ((code, reason) in listOf(130 to "cancelled", 124 to "timeout")) {
            val reply = readReply(host, session, listOf(diagnostics, document), code, reason)
            expectFailure(reason) { host.requireSemanticArtifacts(reply, "format") }
        }
        val early = readReply(host, session, emptyList(), 70, "internal")
        expectFailure("internal") { host.requireSemanticArtifacts(early, "format") }
    }

    @Test fun artifactDescriptorsRejectDuplicatesExtrasAndUndeclaredTypes() {
        val host = host()
        val session = reserveSession(host)
        val row = artifact("diagnostics", successfulDiagnostics)
        expectFailure("protocol_error") { readReply(host, session, listOf(row, row)) }
        expectFailure("protocol_error") { readReply(host, session, listOf(row + ("id" to "another"))) }
        expectFailure("protocol_error") { readReply(host, session, listOf(row + ("type" to "source"))) }
        expectFailure("protocol_error") { readReply(host, session, listOf(row + ("extra" to true))) }
        expectFailure("protocol_error") { readReply(host, session, listOf(row + ("abi" to "x86_64"))) }
        expectFailure("protocol_error") { readReply(host, session, listOf(row + ("path" to "owned/wrong.json"))) }
        expectFailure("manifest_invalid") { readReply(host, session, listOf(row + ("path" to "../json-diagnostics.json"))) }
        session.declaredOutputs = setOf("formatted-document")
        expectFailure("protocol_error") { readReply(host, session, listOf(row)) }
    }

    @Test fun artifactSizeCountAndAggregateQuotaApplyBeforeImport() {
        val host = host()
        val session = reserveSession(host)
        val row = artifact("diagnostics", successfulDiagnostics)
        val formatted = artifact("formatted-document", byteArrayOf(123, 125))
        expectFailure("output_limit") { readReply(host, session, listOf(row + ("size" to 65537L))) }
        expectFailure("output_limit") { readReply(host, session, listOf(row, formatted), budget = limits.copy(artifactFiles = 1)) }
        expectFailure("output_limit") { readReply(host, session, listOf(row, formatted),
            budget = limits.copy(artifactBytes = successfulDiagnostics.size.toLong() + 1L)) }
        val checksum = row + ("sha256" to "0".repeat(64))
        expectFailure("payload_integrity") { host.verifyArtifactBytes(checksum, successfulDiagnostics) }
        expectFailure("payload_integrity") { host.verifyArtifactBytes(row, successfulDiagnostics + byteArrayOf(32)) }
        val invalidUtf8 = byteArrayOf(0xc0.toByte(), 0xaf.toByte())
        expectFailure("protocol_error") { host.verifyArtifactBytes(artifact("diagnostics", invalidUtf8), invalidUtf8) }
    }

    @Test
    @Config(shadows = [ArtifactAdmissionOs::class])
    fun artifactAdmissionRejectsFifoWithoutWaitingForAWriter() {
        val host = host()
        val session = reserveSession(host)
        prepareAdmission(1L, OsConstants.S_IFIFO or 0x180)
        expectFailure("payload_integrity") { host.readOwnedArtifact(File("fifo"), 1L, 1L, session) }
        assertRejectedDescriptorWasClosed()
    }

    @Test
    @Config(shadows = [ArtifactAdmissionOs::class])
    fun artifactAdmissionKeepsCancellationAndDeadlineResponsive() {
        val host = host()
        for (reason in listOf("cancelled", "timeout")) {
            val session = reserveSession(host)
            prepareAdmission(1L, OsConstants.S_IFIFO or 0x180)
            ArtifactAdmissionOs.onOpen = {
                if (reason == "cancelled") cancel(host, session)
                else session.deadline = SystemClock.elapsedRealtime()
            }
            expectFailure(reason) { host.readOwnedArtifact(File("fifo"), 1L, 1L, session) }
            assertEquals(1, ArtifactAdmissionOs.opens)
            assertEquals(0, ArtifactAdmissionOs.stats)
            assertEquals(1, ArtifactAdmissionOs.closes)
            // A stopped session must not even attempt the next open.
            expectFailure(reason) { host.readOwnedArtifact(File("fifo"), 1L, 1L, session) }
            assertEquals(1, ArtifactAdmissionOs.opens)
            host.complete(session, null, null)
            shadowOf(Looper.getMainLooper()).idle()
            assertNull(JsonWorkerHost.Ownership.active)
        }
    }

    @Test
    @Config(shadows = [ArtifactAdmissionOs::class])
    fun artifactDescriptorSizeMustMatchBeforeReading() {
        val host = host()
        val session = reserveSession(host)
        for (actual in listOf(0L, 7L, 9L)) {
            prepareAdmission(actual)
            expectFailure("payload_integrity") { host.readOwnedArtifact(File("changed"), 8L, 16L, session) }
            assertRejectedDescriptorWasClosed()
        }
    }

    @Test
    @Config(shadows = [ArtifactAdmissionOs::class])
    fun artifactFstatEnforcesEffectiveTypeAndRemainingAggregateQuota() {
        val host = host()
        val session = reserveSession(host)
        fun rejected(type: String, actual: Long, budget: JsonWorkerHost.RuntimeLimits, remaining: Long) {
            val row = artifact(type, byteArrayOf(123))
            prepareAdmission(actual)
            expectFailure("output_limit") { host.readArtifact(File("output"), row, budget, remaining, session) }
            assertRejectedDescriptorWasClosed()
        }
        rejected("diagnostics", 65537L, limits, limits.artifactBytes)
        rejected("formatted-document", 12L * 1024L * 1024L + 1L, limits, limits.artifactBytes)
        rejected("formatted-document", 3L, limits.copy(artifactBytes = 2L), limits.artifactBytes)
        rejected("formatted-document", 2L, limits, 1L)
    }

    @Test
    @Config(shadows = [ArtifactAdmissionOs::class])
    fun declaredArtifactQuotaIsCheckedBeforeOpening() {
        val host = host()
        val session = reserveSession(host)
        val row = artifact("formatted-document", byteArrayOf(123, 125))
        prepareAdmission(2L)
        expectFailure("output_limit") { host.readArtifact(File("output"), row, limits, 1L, session) }
        expectFailure("output_limit") { host.readArtifact(File("output"), row, limits.copy(artifactBytes = 1L), 2L, session) }
        expectFailure("output_limit") { host.readArtifact(File("output"), row, limits.copy(artifactFiles = 0L), 2L, session) }
        assertEquals(0, ArtifactAdmissionOs.opens)
        assertEquals(0, ArtifactAdmissionOs.stats)
        assertEquals(0, ArtifactAdmissionOs.closes)
    }

    @Test fun exactArtifactReaderStaysWithinTheDeclaredSizeAndQuota() {
        val host = host()
        val session = reserveSession(host)
        val bytes = ByteArray(65537) { (it and 255).toByte() }
        val requests = mutableListOf<Int>()
        var consumed = 0
        val input = object : ByteArrayInputStream(bytes + byteArrayOf(99)) {
            override fun read(): Int = throw AssertionError("Do not probe beyond the declared artifact")
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
                assertTrue(length <= bytes.size - consumed)
                requests.add(length)
                return super.read(buffer, offset, length).also { consumed += it }
            }
        }
        assertArrayEquals(bytes, host.readExactArtifact(input, bytes.size.toLong(), bytes.size.toLong(), session))
        assertEquals(listOf(65536, 1), requests)
        assertEquals(bytes.size, consumed)
        assertEquals(1, input.available())
    }

    @Test fun exactArtifactReaderRejectsEarlyEofNoProgressAndInsufficientQuota() {
        val host = host()
        val session = reserveSession(host)
        expectFailure("payload_integrity") {
            host.readExactArtifact(ByteArrayInputStream(byteArrayOf(123)), 2L, 2L, session)
        }
        val stalled = object : InputStream() {
            override fun read(): Int = throw AssertionError("Use the exact bulk reader")
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int = 0
        }
        expectFailure("payload_integrity") { host.readExactArtifact(stalled, 1L, 1L, session) }
        val forbidden = object : InputStream() {
            override fun read(): Int = throw AssertionError("Quota failure must precede reading")
            override fun read(buffer: ByteArray, offset: Int, length: Int): Int = throw AssertionError("Quota failure must precede reading")
        }
        expectFailure("output_limit") { host.readExactArtifact(forbidden, 2L, 1L, session) }
    }

    private fun capability(): MutableMap<String, Any?> {
        @Suppress("UNCHECKED_CAST")
        return JsonWorkerHost.parseJson("""{
          "schema":1,"protocol":"qfli-toolchain/1","revision":1,"language":"json","languages":["json"],
          "platforms":{
            "android":{"actions":[
              {"action":"validate","languages":["json"],"engine":"dart-json","mode":"document","inputs":["source"],"outputs":["diagnostics"],"stdinPolicy":"none"},
              {"action":"format","languages":["json"],"engine":"dart-json","mode":"document","inputs":["source"],"outputs":["diagnostics","formatted-document"],"stdinPolicy":"none"}
            ],"commands":{},"delivery":"jsonl","presentation":"caller","nestedPath":false},
            "ohos":{"actions":[],"commands":{},"delivery":"none","presentation":"receiver","nestedPath":false}
          }
        }""".toByteArray()) as MutableMap<String, Any?>
    }

    @Suppress("UNCHECKED_CAST")
    private fun profile(document: Map<String, Any?>, platform: String = "android") =
        (document["platforms"] as Map<String, Any?>)[platform] as MutableMap<String, Any?>

    @Suppress("UNCHECKED_CAST")
    private fun descriptor(document: Map<String, Any?>, index: Int = 0) =
        (profile(document)["actions"] as List<*>)[index] as MutableMap<String, Any?>

    private fun manifest(document: Map<String, Any?>): MutableMap<String, Any?> = mutableMapOf(
        "capabilities" to document, "languages" to listOf("json"),
        "actions" to (profile(document)["actions"] as List<*>).map { (it as Map<*, *>)["action"] },
        "commands" to emptyMap<String, Any>(),
    )

    private fun check(document: Map<String, Any?>) = JsonWorkerHost.validateCapabilities(
        manifest(document), JsonWorkerHost.canonicalBytes(document), "format",
    )

    @Test fun versionedCapabilitySourceIsAcceptedByTheProductHost() {
        val root = System.getProperty("jsonRepositoryRoot") ?: throw AssertionError("Missing repository fixture root")
        val bytes = File(root, "toolchain/capabilities.json").readBytes()
        @Suppress("UNCHECKED_CAST")
        val document = JsonWorkerHost.parseJson(bytes) as Map<String, Any?>
        for (action in listOf("validate", "format")) {
            JsonWorkerHost.validateCapabilities(manifest(document), bytes, action)
        }
    }

    @Test fun validatesWholeCanonicalDocumentAndExactManifestBindings() {
        val document = capability()
        check(document)
        val bytes = JsonWorkerHost.canonicalBytes(document)
        val manifest = manifest(document)
        manifest["actions"] = listOf("format", "validate")
        expectFailure("manifest_invalid") { JsonWorkerHost.validateCapabilities(manifest, bytes, "format") }
        manifest["actions"] = listOf("validate", "format")
        manifest["commands"] = mapOf("json" to "libjson.so")
        expectFailure("manifest_invalid") { JsonWorkerHost.validateCapabilities(manifest, bytes, "format") }
        manifest["commands"] = emptyMap<String, Any>()
        val changed = capability().also { it["revision"] = 2L }
        expectFailure("manifest_invalid") { JsonWorkerHost.validateCapabilities(manifest, JsonWorkerHost.canonicalBytes(changed), "format") }
        expectFailure("manifest_invalid") { JsonWorkerHost.validateCapabilities(manifest, bytes + byteArrayOf(10), "format") }
    }

    @Test fun unimplementedAndroidProfileNeverAuthorizesExecution() {
        val document = capability()
        profile(document)["actions"] = emptyList<Any>()
        profile(document)["delivery"] = "none"
        expectFailure("toolchain_unavailable") { check(document) }
        profile(document)["delivery"] = "jsonl"
        expectFailure("manifest_invalid") { check(document) }
        val unavailable = capability()
        profile(unavailable)["delivery"] = "none"
        expectFailure("manifest_invalid") { check(unavailable) }
    }

    @Test fun rejectsMalformedOtherProfileAndActionGrammar() {
        val mutations: List<(MutableMap<String, Any?>) -> Unit> = listOf(
            { profile(it, "ohos")["extra"] = true },
            { profile(it, "ohos")["nestedPath"] = true },
            { profile(it, "ohos")["delivery"] = "jsonl" },
            { descriptor(it)["queryModes"] = listOf("statement") },
            { descriptor(it)["engine"] = "bad engine" },
            { descriptor(it)["acceptedExtensions"] = listOf(".JSON") },
            { descriptor(it)["stdinPolicy"] = "interactive" },
            { descriptor(it)["mode"] = "artifact" },
            { descriptor(it)["inputs"] = listOf("source", "source") },
            { descriptor(it)["outputs"] = emptyList<Any>() },
            { descriptor(it)["unexpected"] = 1L },
            { profile(it)["actions"] = listOf(descriptor(it), descriptor(it)) },
        )
        for (mutate in mutations) {
            val document = capability()
            mutate(document)
            expectFailure("manifest_invalid") { check(document) }
        }
    }

    @Test fun acceptsCoreCanonicalExtensionSuffixesAndListSizes() {
        val accepted = listOf(
            emptyList<String>(),
            listOf(".a+b"),
            listOf(".abcdefghijklmnopq"),
            (0..16).map { ".json$it" },
        )
        for (extensions in accepted) {
            val document = capability()
            descriptor(document, 1)["acceptedExtensions"] = extensions
            assertEquals(setOf("diagnostics", "formatted-document"), check(document))
        }
    }

    @Test fun rejectsNoncanonicalOrOversizedExtensionDeclarations() {
        val rejected = listOf(
            listOf(".a.b"),
            listOf(".a+b", ".a+b"),
            listOf(""),
            listOf(".a" + "b".repeat(16 * 1024)),
        )
        for (extensions in rejected) {
            val document = capability()
            descriptor(document, 1)["acceptedExtensions"] = extensions
            expectFailure("manifest_invalid") { check(document) }
        }
    }

    @Test fun opaqueEnginesFollowDecodedVisibleAsciiGrammar() {
        for (token in listOf("!", "~", "/", "\\", ":", "\"", "../x", "\"".repeat(64))) {
            check(capability().also { descriptor(it)["engine"] = token })
        }
        for (token in listOf("", " ", "x ", " x", "a b", "\u007f", "é", "x".repeat(65))) {
            expectFailure("manifest_invalid") { check(capability().also { descriptor(it)["engine"] = token }) }
        }
    }

    @Test fun canonicalizerMatchesFrozenUnicodeAndRecursiveVectors() {
        val vectors = listOf(
            """{"\ud800\udc00":"supplementary","\ue000":"bmp","a":"ascii"}""" to
                "144a1806534e5d25e81ad0b41219da80b94a75a737eb6b43658f489a26861d24",
            """{"z":[{"b":2,"a":1},"e\u0301","\u00e9"],"a":true}""" to
                "37a073eae0b076a8b80773178f658e64709ce6d9bdf5c18bfef2d85889386ad8",
            """{"s":"\u00e9\u4e2d\u0065\u0301\u2028\u2029\ud83d\ude00\u007f"}""" to
                "ee5ca9709ee6f94566ac103a2c469f1223458cb9463d027e4a5ea39ba78ec106",
            """{"s":"\"\\\/\b\t\n\f\r\u0001\u001f"}""" to
                "56b4b7ebd1f5728c1b15db55fc5817aea601450711bb434a11a57c60af0f17d6",
        )
        for ((json, digest) in vectors) {
            val bytes = JsonWorkerHost.canonicalBytes(JsonWorkerHost.parseJson(json.toByteArray()))
            val actual = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 255) }
            assertEquals(digest, actual)
        }
        for (json in listOf("""{"a":1,"\u0061":2}""", """{"s":"\ud800"}""", """{"s":"\udc00"}""", """{"n":1e0}""", """{"n":1.0}""")) {
            expectFailure("protocol_error") { JsonWorkerHost.parseJson(json.toByteArray()) }
        }
    }
}
