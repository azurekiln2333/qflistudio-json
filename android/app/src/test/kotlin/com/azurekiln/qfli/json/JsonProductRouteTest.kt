package com.azurekiln.qfli.json

import java.io.EOFException
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/**
 * A47 selector fixtures: Next b3c53351fd01cc3dd6996aa910e9bbbaa302098d,
 * .trellis/tasks/12-02-cross-app-toolchains/implement.md section 11.
 * Synthetic ELF/ZIP bytes are never executed and do not prove installed-runtime support.
 */
class JsonProductRouteTest {
    @get:Rule val temporary = TemporaryFolder()

    private data class Abi(val name: String, val elfClass: Int, val machine: Int, val is64Bit: Boolean)
    private val armv7 = Abi("armeabi-v7a", 1, 40, false)
    private val arm64 = Abi("arm64-v8a", 2, 183, true)
    private val x64 = Abi("x86_64", 2, 62, true)
    private val supported = listOf(armv7, arm64, x64)
    private val supportedApis = listOf(24, 28, 29, 30, 35)
    private val unsupported = listOf("", "unknown", "x86", "riscv64", "arm64", "ARM64-V8A", "arm64-v8a ")

    private enum class Storage { EXTRACTED, BASE_APK, SPLIT_APK }
    private val apkStorage = listOf(Storage.BASE_APK, Storage.SPLIT_APK)

    private data class InstalledFlutter(
        val file: File,
        val nativeDir: File,
        val installedApks: List<String>,
        val member: String? = null,
    ) {
        val location: String get() = member?.let { "${file.path}!/$it" } ?: file.path

        fun readAbi(): String = JsonProductRoute.installedFlutterAbi(location, nativeDir, installedApks)
    }

    private fun expectUnsupported(label: String, block: () -> Unit) {
        val error = assertThrows(label, JsonWorkerHost.HostFailure::class.java) { block() }
        assertEquals(label, "abi_unsupported", error.code)
    }

    private fun assertSelection(api: Int, abi: Abi, route: JsonProductRoute, dartAbi: String?) {
        val label = "API $api, ${abi.name}, Dart=$dartAbi"
        val selected = JsonProductRoute.select(api, abi.is64Bit, abi.name, abi.name, dartAbi)
        assertEquals(label, route, selected.route)
        assertEquals(label, abi.name, selected.abi)
    }

    @Test fun api24And28KeepEveryCompatibleProductAbiOnTheLegacyRoute() {
        for (api in listOf(24, 28)) {
            for (abi in supported) {
                for (dartAbi in listOf(null, abi.name)) {
                    assertSelection(api, abi, JsonProductRoute.LEGACY, dartAbi)
                }
            }
        }
        assertEquals("legacy-product", JsonProductRoute.LEGACY.channelValue)
    }

    @Test fun api29AndLaterKeepActualArmv7LegacyAndSelectSharedFor64BitProcesses() {
        for (api in listOf(29, 30, 35)) {
            for (dartAbi in listOf(null, armv7.name)) {
                // Actual process identity wins even on an ARM64-capable device.
                assertSelection(api, armv7, JsonProductRoute.LEGACY, dartAbi)
            }
            for (abi in listOf(arm64, x64)) {
                for (dartAbi in listOf(null, abi.name)) {
                    assertSelection(api, abi, JsonProductRoute.SHARED, dartAbi)
                }
            }
        }
        assertEquals("shared-product", JsonProductRoute.SHARED.channelValue)
    }

    @Test fun apiBelow24IsUnsupportedForEveryOtherwiseCompatibleAbi() {
        for (api in listOf(0, 21, 23)) {
            for (abi in supported) {
                for (dartAbi in listOf(null, abi.name)) {
                    expectUnsupported("API $api, ${abi.name}, Dart=$dartAbi") {
                        JsonProductRoute.select(api, abi.is64Bit, abi.name, abi.name, dartAbi)
                    }
                }
            }
        }
    }

    @Test fun processAndInstalledAbiMustMatchEvenOnLegacySupportedApis() {
        for (api in supportedApis) {
            for (process in supported) {
                for (installed in supported.filter { it != process }) {
                    for (dartAbi in listOf(null, process.name)) {
                        expectUnsupported("API $api, process=${process.name}, installed=${installed.name}, Dart=$dartAbi") {
                            JsonProductRoute.select(api, process.is64Bit, process.name, installed.name, dartAbi)
                        }
                    }
                }
            }
        }
    }

    @Test fun suppliedDartAbiMustMatchTheVerifiedProcessAndInstalledAbiExactly() {
        for (api in supportedApis) {
            for (abi in supported) {
                for (dartAbi in (supported.map { it.name } + unsupported).filter { it != abi.name }) {
                    expectUnsupported("API $api, ${abi.name}, Dart='$dartAbi'") {
                        JsonProductRoute.select(api, abi.is64Bit, abi.name, abi.name, dartAbi)
                    }
                }
            }
        }
    }

    @Test fun unknownAndUnsupportedIdentitiesCannotChooseEitherProductRoute() {
        for (api in supportedApis) {
            for (unknown in unsupported) {
                for (is64Bit in listOf(false, true)) {
                    expectUnsupported("API $api, unknown='$unknown', is64Bit=$is64Bit") {
                        JsonProductRoute.select(api, is64Bit, unknown, unknown, null)
                    }
                }
                for (abi in supported) {
                    expectUnsupported("API $api, process='$unknown', installed=${abi.name}") {
                        JsonProductRoute.select(api, abi.is64Bit, unknown, abi.name, null)
                    }
                    expectUnsupported("API $api, process=${abi.name}, installed='$unknown'") {
                        JsonProductRoute.select(api, abi.is64Bit, abi.name, unknown, null)
                    }
                }
            }
        }
    }

    @Test fun reportedProcessBitnessMustAgreeWithTheVerifiedAbi() {
        for (api in supportedApis) {
            for (abi in supported) {
                for (dartAbi in listOf(null, abi.name)) {
                    expectUnsupported("API $api, ${abi.name}, wrong bitness, Dart=$dartAbi") {
                        JsonProductRoute.select(api, !abi.is64Bit, abi.name, abi.name, dartAbi)
                    }
                }
            }
        }
    }

    @Test fun extractedBaseAndSplitElfIdentitiesFeedTheSameApplicabilityDecision() {
        for (storage in Storage.values()) {
            for (abi in supported) {
                val fixture = flutter(abi, storage)
                val installedAbi = fixture.readAbi()
                assertEquals("$storage, ${abi.name}", abi.name, installedAbi)
                for (api in supportedApis) {
                    val expected = when (api) {
                        24, 28 -> JsonProductRoute.LEGACY
                        else -> if (abi == armv7) JsonProductRoute.LEGACY else JsonProductRoute.SHARED
                    }
                    for (dartAbi in listOf(null, abi.name)) {
                        val label = "$storage, API $api, ${abi.name}, Dart=$dartAbi"
                        val selected = JsonProductRoute.select(api, abi.is64Bit, abi.name, installedAbi, dartAbi)
                        assertEquals(label, expected, selected.route)
                        assertEquals(label, abi.name, selected.abi)
                    }
                }
            }
        }
    }

    @Test fun identityReadingRequiresOnlyTheFixedTwentyByteElfPrefix() {
        for (storage in Storage.values()) {
            for (abi in supported) {
                assertEquals("$storage, ${abi.name}", abi.name, flutter(abi, storage, elf(abi).copyOf(20)).readAbi())
            }
        }
    }

    @Test fun extractedIdentityComesFromElfBytesNotTheNativeDirectoryName() {
        val nativeDir = temporary.newFolder("arm64-v8a")
        val selected = File(nativeDir, "libflutter.so").apply { writeBytes(elf(armv7)) }
        val installedAbi = InstalledFlutter(selected, nativeDir, emptyList()).readAbi()
        assertEquals(armv7.name, installedAbi)
        val route = JsonProductRoute.select(29, false, armv7.name, installedAbi, armv7.name)
        assertEquals(JsonProductRoute.LEGACY, route.route)
        assertEquals(armv7.name, route.abi)
    }

    @Test fun extractedFlutterMustBeTheSelectedLibraryInTheInstalledNativeDirectory() {
        val fixture = flutter(arm64, Storage.EXTRACTED)
        val outside = File(temporary.newFolder(), "libflutter.so").apply { writeBytes(elf(arm64)) }
        val wrongName = File(fixture.nativeDir, "libother.so").apply { writeBytes(elf(arm64)) }
        val nestedDir = File(fixture.nativeDir, arm64.name).apply { assertTrue(mkdir()) }
        val nested = File(nestedDir, "libflutter.so").apply { writeBytes(elf(arm64)) }
        for (selected in listOf(outside, wrongName, nested)) {
            expectUnsupported("Uninstalled extracted path: $selected") { fixture.copy(file = selected).readAbi() }
        }
    }

    @Test fun canonicalAliasesOfInstalledPathsRemainTheSameIdentity() {
        for (storage in Storage.values()) {
            val fixture = flutter(x64, storage)
            val aliased = fixture.copy(
                file = File(fixture.file.parentFile, "./${fixture.file.name}"),
                nativeDir = File(fixture.nativeDir, "."),
                installedApks = fixture.installedApks.map {
                    val apk = File(it)
                    File(apk.parentFile, "./${apk.name}").path
                },
            )
            assertEquals(storage.name, x64.name, aliased.readAbi())
        }
    }

    @Test fun theSelectedSplitIsReadInsteadOfAnotherInstalledApksDifferentAbi() {
        for (abi in supported) {
            val fixture = flutter(abi, Storage.SPLIT_APK)
            val baseAbi = if (abi == arm64) x64 else arm64
            val base = File(fixture.installedApks.first())
            writeZip(base, flutterMember(baseAbi) to elf(baseAbi))
            assertEquals("Selected split ${abi.name}", abi.name, fixture.readAbi())
            assertEquals(
                "Selected base ${baseAbi.name}", baseAbi.name,
                fixture.copy(file = base, member = flutterMember(baseAbi)).readAbi(),
            )
        }
    }

    @Test fun baseAndSplitZipLocationsMustBelongToTheInstalledApkSet() {
        for (storage in apkStorage) {
            val fixture = flutter(arm64, storage)
            expectUnsupported("$storage, no installed APK identity") {
                fixture.copy(installedApks = emptyList()).readAbi()
            }
            expectUnsupported("$storage, only the other APK is installed") {
                fixture.copy(installedApks = fixture.installedApks.filter { it != fixture.file.path }).readAbi()
            }
            val copied = File(temporary.newFolder(), fixture.file.name).apply { writeBytes(fixture.file.readBytes()) }
            expectUnsupported("$storage, byte-identical but uninstalled APK path") {
                fixture.copy(file = copied).readAbi()
            }
        }
    }

    @Test fun selectedZipMemberMustMatchTheElfAbiAndFlutterNameExactly() {
        for (storage in apkStorage) {
            for (abi in supported) {
                val otherAbi = if (abi == arm64) x64 else arm64
                val wrongMembers = listOf(
                    flutterMember(otherAbi),
                    "lib/x86/libflutter.so",
                    "lib/${abi.name}/libother.so",
                    "assets/lib/${abi.name}/libflutter.so",
                    "lib/${abi.name}/nested/libflutter.so",
                    "lib/${abi.name}/./libflutter.so",
                    "../lib/${abi.name}/libflutter.so",
                    "/lib/${abi.name}/libflutter.so",
                    "lib\\${abi.name}\\libflutter.so",
                )
                for (member in wrongMembers) {
                    val fixture = flutter(abi, storage, member = member)
                    expectUnsupported("$storage, ${abi.name}, member='$member'") { fixture.readAbi() }
                }
            }
        }
    }

    @Test fun aMissingSelectedZipMemberCannotUseAnotherAbisFlutterMember() {
        for (storage in apkStorage) {
            val fixture = flutter(x64, storage)
            expectUnsupported("$storage, selected ARM64 member is absent but x86_64 is present") {
                fixture.copy(member = flutterMember(arm64)).readAbi()
            }
            expectUnsupported("$storage, empty selected member") { fixture.copy(member = "").readAbi() }
            val empty = writeZip(File(temporary.newFolder(), "empty.apk"))
            expectUnsupported("$storage, installed APK has no members") {
                fixture.copy(file = empty, installedApks = listOf(empty.path)).readAbi()
            }
        }
    }

    @Test fun aZipDirectoryCannotServeAsTheSelectedFlutterLibrary() {
        for (storage in apkStorage) {
            val fixture = flutter(arm64, storage, byteArrayOf(), flutterMember(arm64) + "/")
            assertThrows(storage.name, EOFException::class.java) { fixture.readAbi() }
        }
    }

    @Test fun invalidElfMagicClassEndiannessVersionAndMachineAreRejectedInEveryStorage() {
        for (storage in Storage.values()) {
            for (abi in supported) {
                for ((reason, bytes) in invalidElfHeaders(abi)) {
                    val fixture = flutter(abi, storage, bytes)
                    expectUnsupported("$storage, ${abi.name}, $reason") { fixture.readAbi() }
                }
            }
        }
    }

    @Test fun everyElfPrefixShorterThanTwentyBytesFailsWithoutAnAbi() {
        for (storage in Storage.values()) {
            for (abi in supported) {
                for (size in 0 until 20) {
                    val fixture = flutter(abi, storage, elf(abi).copyOf(size))
                    assertThrows("$storage, ${abi.name}, $size bytes", EOFException::class.java) { fixture.readAbi() }
                }
            }
        }
    }

    @Test fun missingOrUnreadableExtractedLibrariesFailInsteadOfSupplyingAnIdentity() {
        val nativeDir = temporary.newFolder()
        val selected = File(nativeDir, "libflutter.so")
        val fixture = InstalledFlutter(selected, nativeDir, emptyList())
        assertThrows("Missing extracted Flutter", IOException::class.java) { fixture.readAbi() }
        // A directory is deterministically unreadable as a file, without UID-dependent chmod assumptions.
        assertTrue(selected.mkdir())
        assertThrows("Directory in place of extracted Flutter", IOException::class.java) { fixture.readAbi() }
    }

    @Test fun missingUnreadableAndMalformedInstalledApksFailInsteadOfSupplyingAnIdentity() {
        val root = temporary.newFolder()
        val nativeDir = temporary.newFolder()
        val missing = File(root, "missing.apk")
        val directory = File(root, "directory.apk").apply { assertTrue(mkdir()) }
        val invalid = File(root, "not-a-zip.apk").apply { writeText("not an APK ZIP") }
        val truncated = File(root, "truncated.apk").apply { writeBytes(byteArrayOf(0x50, 0x4b, 0x03, 0x04)) }
        for (apk in listOf(missing, directory, invalid, truncated)) {
            val fixture = InstalledFlutter(apk, nativeDir, listOf(apk.path), flutterMember(arm64))
            assertThrows(apk.name, IOException::class.java) { fixture.readAbi() }
        }
    }

    private fun flutterMember(abi: Abi) = "lib/${abi.name}/libflutter.so"

    private fun flutter(
        abi: Abi,
        storage: Storage,
        bytes: ByteArray = elf(abi),
        member: String = flutterMember(abi),
    ): InstalledFlutter {
        val root = temporary.newFolder()
        val nativeDir = File(root, "native").apply { assertTrue(mkdir()) }
        if (storage == Storage.EXTRACTED) {
            val selected = File(nativeDir, "libflutter.so").apply { writeBytes(bytes) }
            return InstalledFlutter(selected, nativeDir, emptyList())
        }
        val base = File(root, "base.apk")
        val split = File(root, "split_config.abi.apk")
        val selected = if (storage == Storage.BASE_APK) base else split
        val other = if (storage == Storage.BASE_APK) split else base
        writeZip(selected, member to bytes)
        writeZip(other, "assets/placeholder.txt" to byteArrayOf())
        return InstalledFlutter(selected, nativeDir, listOf(base.path, split.path), member)
    }

    private fun writeZip(file: File, vararg members: Pair<String, ByteArray>): File {
        ZipOutputStream(file.outputStream()).use { zip ->
            for ((name, bytes) in members) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(bytes)
                zip.closeEntry()
            }
        }
        return file
    }

    private fun elf(abi: Abi): ByteArray {
        // Complete synthetic ELF32/ELF64 headers, not compiled Flutter libraries.
        val size = if (abi.elfClass == 1) 52 else 64
        val header = ByteArray(size)
        val buffer = ByteBuffer.wrap(header).order(ByteOrder.LITTLE_ENDIAN)
        buffer.putInt(0, 0x464c457f)
        buffer.put(4, abi.elfClass.toByte())
        buffer.put(5, 1.toByte())
        buffer.put(6, 1.toByte())
        buffer.putShort(16, 3.toShort()) // ET_DYN
        buffer.putShort(18, abi.machine.toShort())
        buffer.putInt(20, 1)
        buffer.putShort(if (abi.elfClass == 1) 40 else 52, size.toShort())
        return header
    }

    private fun invalidElfHeaders(abi: Abi): List<Pair<String, ByteArray>> {
        fun altered(offset: Int, value: Int) = elf(abi).apply { this[offset] = value.toByte() }
        val headers = mutableListOf<Pair<String, ByteArray>>()
        for (offset in 0..3) headers.add("ELF magic byte $offset" to altered(offset, 0))
        for (elfClass in listOf(0, 3, if (abi.elfClass == 1) 2 else 1)) {
            headers.add("ELF class $elfClass" to altered(4, elfClass))
        }
        for (endianness in listOf(0, 2)) headers.add("ELF endianness $endianness" to altered(5, endianness))
        for (version in listOf(0, 2)) headers.add("ELF identification version $version" to altered(6, version))
        for (machine in listOf(0, 3, 243, 255)) headers.add("Unsupported ELF machine $machine" to altered(18, machine))
        headers.add("Nonzero ELF machine high byte" to altered(19, 1))
        for ((elfClass, machine) in listOf(1 to 183, 1 to 62, 2 to 40)) {
            headers.add("Mismatched ELF class $elfClass and machine $machine" to elf(abi).apply {
                this[4] = elfClass.toByte()
                this[18] = machine.toByte()
            })
        }
        return headers
    }
}
