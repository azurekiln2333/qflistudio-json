package com.azurekiln.qfli.json

import android.content.Context
import android.os.Build
import android.os.Process
import dalvik.system.BaseDexClassLoader
import java.io.DataInputStream
import java.io.File
import java.io.InputStream
import java.util.zip.ZipFile

/** Product applicability is independent of whether a shared worker was packaged. */
internal enum class JsonProductRoute(val channelValue: String) {
    LEGACY("legacy-product"),
    SHARED("shared-product");

    companion object {
        private const val FLUTTER_LIBRARY = "libflutter.so"

        data class Selection(val route: JsonProductRoute, val abi: String)

        fun resolve(context: Context, dartAbi: String? = null): Selection {
            val info = context.applicationInfo
            val processAbi = File("/proc/self/exe").inputStream().use { elfAbi(it) }
            val loader = context.classLoader as? BaseDexClassLoader ?: unavailable()
            val selectedLibrary = loader.findLibrary("flutter") ?: unavailable()
            val installedAbi = installedFlutterAbi(
                selectedLibrary, File(info.nativeLibraryDir),
                listOf(info.sourceDir) + info.splitSourceDirs.orEmpty(),
            )
            return select(Build.VERSION.SDK_INT, Process.is64Bit(), processAbi, installedAbi, dartAbi)
        }

        internal fun select(
            api: Int, is64Bit: Boolean, processAbi: String, installedAbi: String, dartAbi: String?,
        ): Selection {
            if (api < 24 || processAbi != installedAbi || (dartAbi != null && dartAbi != processAbi)) unavailable()
            val needs64Bit = when (processAbi) {
                "armeabi-v7a" -> false
                "arm64-v8a", "x86_64" -> true
                else -> unavailable()
            }
            if (is64Bit != needs64Bit) unavailable()
            val route = if (api >= 29 && is64Bit) SHARED else LEGACY
            return Selection(route, processAbi)
        }

        internal fun installedFlutterAbi(location: String, nativeDir: File, installedApks: List<String>): String {
            val separator = location.lastIndexOf("!/")
            if (separator < 0) {
                val selected = File(location).canonicalFile
                if (selected != File(nativeDir.canonicalFile, FLUTTER_LIBRARY)) unavailable()
                return selected.inputStream().use { elfAbi(it) }
            }

            // Direct-from-APK loading returns the selected APK and its native member.
            val apk = File(location.substring(0, separator)).canonicalFile
            if (installedApks.none { File(it).canonicalFile == apk }) unavailable()
            val member = location.substring(separator + 2)
            return ZipFile(apk).use { zip ->
                val entry = zip.getEntry(member) ?: unavailable()
                val abi = zip.getInputStream(entry).use { elfAbi(it) }
                if (member != "lib/$abi/$FLUTTER_LIBRARY") unavailable()
                abi
            }
        }

        // ELF identification, class, little-endian e_machine. Only this fixed
        // prefix is read, also when Flutter is an unextracted split APK member.
        private fun elfAbi(stream: InputStream): String {
            val header = ByteArray(20)
            DataInputStream(stream).readFully(header)
            if (header[0] != 0x7f.toByte() || header[1] != 'E'.code.toByte() ||
                header[2] != 'L'.code.toByte() || header[3] != 'F'.code.toByte() ||
                header[5] != 1.toByte() || header[6] != 1.toByte() || header[19] != 0.toByte()) unavailable()
            return when (header[18].toInt() and 255) {
                40 -> if (header[4] == 1.toByte()) "armeabi-v7a" else unavailable()
                183 -> if (header[4] == 2.toByte()) "arm64-v8a" else unavailable()
                62 -> if (header[4] == 2.toByte()) "x86_64" else unavailable()
                else -> unavailable()
            }
        }

        private fun unavailable(): Nothing =
            throw JsonWorkerHost.HostFailure("abi_unsupported", "Could not verify the running JSON product ABI.")
    }
}
