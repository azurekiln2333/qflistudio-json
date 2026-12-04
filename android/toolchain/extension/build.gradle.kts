import com.android.build.api.artifact.SingleArtifact
import com.android.build.api.variant.BuiltArtifactsLoader
import java.io.File
import java.util.zip.ZipFile
import org.gradle.api.DefaultTask
import org.gradle.api.file.DirectoryProperty
import org.gradle.api.file.RegularFileProperty
import org.gradle.api.provider.Property
import org.gradle.api.tasks.InputDirectory
import org.gradle.api.tasks.Internal
import org.gradle.api.tasks.OutputFile
import org.gradle.api.tasks.PathSensitive
import org.gradle.api.tasks.PathSensitivity
import org.gradle.api.tasks.TaskAction
import org.gradle.work.DisableCachingByDefault

// Standalone extension module. No Flutter, no plugin, no shell-out, no network.
//
// Required inputs (all fail closed, no inference from a sibling product build):
//   -PruntimeRoot=<absolute directory>  staged runtime root, see README.md
//   -PjsonToolchainVersion=<token>      exact owner-declared release version
//   -PjsonToolchainVersionCode=<int>    exact decimal longVersionCode
plugins {
    id("com.android.application")
}

val runtimeRootProperty = providers.gradleProperty("runtimeRoot").orNull
    ?: error("the JSON toolchain build requires -PruntimeRoot=<absolute directory>")
require(runtimeRootProperty.isNotEmpty()) { "runtimeRoot must not be empty" }
val runtimeRoot = File(runtimeRootProperty)
require(runtimeRoot.isAbsolute) { "runtimeRoot must be an absolute path" }
require(runtimeRoot.isDirectory) { "runtimeRoot must be an existing directory" }
val runtimeRootCanonical = runtimeRoot.canonicalFile
val sourceRoot = rootDir.canonicalFile
require(!runtimeRootCanonical.startsWith(sourceRoot)) {
    "runtimeRoot must stay outside ${rootDir.name}/; stage generated payload elsewhere"
}

// Frozen grammars from §13.1 and §4. Declared before first use: script-level
// properties initialize top to bottom.
val VERSION_TOKEN = Regex("[0-9][A-Za-z0-9._-]{0,63}")
val ASSET_VERSION_TOKEN = Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

val toolchainVersion = providers.gradleProperty("jsonToolchainVersion").orNull
    ?: error("the JSON toolchain build requires -PjsonToolchainVersion=<version>")
requireRegex(toolchainVersion, VERSION_TOKEN, "jsonToolchainVersion")
val toolchainVersionCode = providers.gradleProperty("jsonToolchainVersionCode").orNull
    ?: error("the JSON toolchain build requires -PjsonToolchainVersionCode=<decimal>")
// Android's android:versionCode is a signed 32-bit integer. This module never
// emits a versionCodeMajor, so the declared longVersionCode is this same value
// in decimal form and must stay inside the installer-accepted range.
require(toolchainVersionCode.matches(Regex("[1-9][0-9]{0,9}"))) {
    "jsonToolchainVersionCode must be a positive decimal version code"
}
val versionCodeValue = toolchainVersionCode.toInt()
require(versionCodeValue in 1..2_100_000_000) {
    "jsonToolchainVersionCode must be within 1..2100000000"
}

// Derived container identity: frozen by §13.1 for suffix "json".
val applicationId = "com.azurekiln.qfli.json.toolchain"
val expectedArtifact =
    "packages/qfli-toolchain-json-$toolchainVersion-android-arm64-x64.apk"
val abis = listOf("arm64-v8a", "x86_64")

// Build-time projection of the staged manifest and capability document.
val manifestFile = runtimeRootCanonical.resolve("assets/qfli-toolchain/manifest.json")
val capabilitiesFile = runtimeRootCanonical.resolve("assets/qfli-toolchain/capabilities.json")
val manifest = if (manifestFile.isFile) readStagedJson(manifestFile) else emptyMap()
val capabilities = if (capabilitiesFile.isFile) readStagedJson(capabilitiesFile) else emptyMap()

val androidProfile = (capabilities["platforms"] as? Map<*, *>)?.get("android") as? Map<*, *>
val profileActions = (androidProfile?.get("actions") as? List<*>)
    ?.mapNotNull { (it as? Map<*, *>)?.get("action") as? String }
    ?: emptyList()
val profileCommands = (androidProfile?.get("commands") as? Map<*, *>)?.keys
    ?.mapNotNull { it as? String }
    ?: emptyList()

// The two representations must agree. A disagreement is a producer error and
// must never be shipped, so surface it during configuration rather than at
// runtime on a device. Omission while unstaged stays a preBuild failure.
if (manifest.isNotEmpty() && capabilities.isNotEmpty()) {
    require(manifest["packageName"] == applicationId) {
        "staged manifest packageName must be $applicationId"
    }
    require(manifest["platform"] == "android") { "staged manifest platform must be android" }
    require(manifest["toolchainVersion"] == toolchainVersion) {
        "staged manifest toolchainVersion must equal jsonToolchainVersion"
    }
    require(manifest["languages"] == listOf("json")) { "staged manifest languages must be [json]" }
    require(manifest["capabilities"] == capabilities) {
        "staged manifest must embed the complete capability document"
    }
    require((manifest["actions"] as? List<*>) == profileActions) {
        "staged manifest actions must equal the Android profile actions, in order"
    }
    // The commands mapping is unordered: compare key sets, never list order.
    require((manifest["commands"] as? Map<*, *>)?.keys?.mapNotNull { it as? String }?.toSet() ==
        profileCommands.toSet()
    ) {
        "staged manifest commands must equal the Android profile commands"
    }
}

// Compact XML-safe metadata values derived from staged inputs.
//
// ``actions`` is the canonical JSON array of action names. ``commands`` is the
// canonical JSON object publicName -> lib*.so basename, taken from the staged
// manifest mapping. Deriving it from the profile command *names* would emit
// name -> name, which the installed gate rejects and which no consumer can
// resolve to a native file.
val actionsLiteral = profileActions.distinct().let { values ->
    "[" + values.joinToString(",") { "\"" + escapeJson(it) + "\"" } + "]"
}
val commandMap: Map<String, String> = (manifest["commands"] as? Map<*, *>)
    ?.entries
    ?.mapNotNull { entry ->
        val name = entry.key as? String ?: return@mapNotNull null
        val target = entry.value as? String ?: return@mapNotNull null
        name to target
    }
    ?.toMap()
    ?: emptyMap()
val commandsLiteral = "{" + commandMap.entries
    .sortedBy { it.key }
    .joinToString(",") { "\"" + escapeJson(it.key) + "\":\"" + escapeJson(it.value) + "\"" } + "}"
val assetsVersion = (manifest["assets"] as? Map<*, *>)?.get("version") as? String ?: ""

fun manifestPlaceholderValue(value: String): String = escapeXml(value)

android {
    namespace = "com.azurekiln.qfli.json.toolchain"
    compileSdk = 36
    buildToolsVersion = "36.0.0"
    // This native/data container has no Kotlin runtime or generated Java code.
    enableKotlin = false
    buildFeatures.buildConfig = false

    // No Java, Kotlin, resources, JNI or CMake. The PIE driver is built by the
    // hosted workflow from toolchain/android-runtime and staged under jniLibs.
    defaultConfig {
        applicationId = "com.azurekiln.qfli.json.toolchain"
        minSdk = 29
        // Owner-declared target; the extension declares no permissions and no
        // components, so the platform target only bounds linker and policy.
        targetSdk = 36
        versionCode = versionCodeValue
        versionName = toolchainVersion

        // The two platform values the gate inspects. Placeholder values are
        // textual, so escape them for XML and for the JSON payload inside.
        manifestPlaceholders["jsonToolchainProtocol"] = "qfli-toolchain/1"
        manifestPlaceholders["jsonToolchainLanguage"] = "json"
        manifestPlaceholders["jsonToolchainVersion"] = manifestPlaceholderValue(toolchainVersion)
        manifestPlaceholders["jsonToolchainActions"] = manifestPlaceholderValue(actionsLiteral)
        manifestPlaceholders["jsonToolchainCommands"] = manifestPlaceholderValue(commandsLiteral)
        // An unstaged or version-less root must fail here, not ship an empty
        // meta-data value the installed gate would reject on device.
        if (manifest.isNotEmpty()) {
            require(assetsVersion.isNotEmpty()) { "staged manifest assets.version must be present" }
            requireRegex(assetsVersion, ASSET_VERSION_TOKEN, "assetsVersion")
            manifestPlaceholders["jsonToolchainAssetsVersion"] =
                manifestPlaceholderValue(assetsVersion)
        } else {
            manifestPlaceholders["jsonToolchainAssetsVersion"] = ""
        }
        manifestPlaceholders["jsonToolchainManifestPath"] = "qfli-toolchain/manifest.json"
    }

    // Authorization for the stock extraction into nativeLibraryDir. Echoed by
    // the merged manifest so the gate can assert packaging and manifest agree.
    packaging {
        jniLibs {
            useLegacyPackaging = true
            // Keep staged bytes byte-identical to the APK members the manifest
            // hashes describe. The producer never substitutes a fresh strip.
            keepDebugSymbols.add("**/*.so")
        }
        resources {
            excludes += listOf(
                "META-INF/*.version",
                "META-INF/MANIFEST.MF",
                "META-INF/maven/**",
                "META-INF/*.kotlin_module",
            )
        }
    }

    // Deterministic container: no dependency metadata block, no privacy report.
    dependenciesInfo {
        includeInApk = false
        includeInBundle = false
    }

    // No analyzable sources. The authoritative checks are the hosted package
    // gate and the standalone inspector, not a vacuous module lint run.
    lint {
        checkReleaseBuilds = false
        abortOnError = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            // Explicit debug signing: this repository never holds signing keys.
            // Central signing happens later in the private release repository.
            signingConfig = signingConfigs.getByName("debug")
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }

    sourceSets.getByName("main") {
        jniLibs.srcDir(runtimeRootCanonical.resolve("jniLibs"))
        assets.srcDir(runtimeRootCanonical.resolve("assets"))
    }
}

// Consume AGP's declared APK artifact and metadata. Its provider carries the
// packaging dependency; no filename guess or assemble-task finalizer is needed.
androidComponents {
    onVariants(selector().withBuildType("release")) { variant ->
        tasks.register<ExportToolchainApk>("exportToolchainRelease") {
            group = "distribution"
            description = "Export the complete native/data APK under its frozen name."
            apkDirectory.set(variant.artifacts.get(SingleArtifact.APK))
            builtArtifactsLoader.set(variant.artifacts.getBuiltArtifactsLoader())
            outputFile.set(layout.buildDirectory.file(
                "outputs/qfli-toolchain/release/" +
                    "qfli-toolchain-json-$toolchainVersion-android-arm64-x64.apk",
            ))
        }
    }
}

@DisableCachingByDefault(because = "Exports the current AGP APK without changing its bytes")
abstract class ExportToolchainApk : DefaultTask() {
    @get:InputDirectory
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val apkDirectory: DirectoryProperty

    @get:Internal
    abstract val builtArtifactsLoader: Property<BuiltArtifactsLoader>

    @get:OutputFile
    abstract val outputFile: RegularFileProperty

    @TaskAction
    fun export() {
        val artifacts = builtArtifactsLoader.get().load(apkDirectory.get())
            ?: error("AGP APK metadata is missing")
        val artifact = artifacts.elements.single()
        require(artifact.filters.isEmpty()) { "the toolchain APK must be universal" }
        val input = File(artifact.outputFile)
        require(input.isFile) { "the APK declared by AGP does not exist" }
        // Fail on an unexpected managed payload instead of rewriting a signed
        // archive. The hosted package inspector also reads the final APK.
        ZipFile(input).use { archive ->
            val entries = archive.entries()
            while (entries.hasMoreElements()) {
                val name = entries.nextElement().name
                require(!Regex("classes[0-9]*\\.dex").matches(name)) {
                    "the toolchain APK must not contain Dex code"
                }
                require(!name.startsWith("kotlin/") &&
                    !name.endsWith(".kotlin_builtins") &&
                    !name.endsWith(".kotlin_module") &&
                    !name.endsWith(".class")
                ) { "the toolchain APK must not contain Java/Kotlin payloads" }
            }
        }
        val output = outputFile.get().asFile
        require(output.parentFile.isDirectory || output.parentFile.mkdirs()) {
            "the toolchain export directory cannot be created"
        }
        input.copyTo(output, overwrite = true)
    }
}

// ---------------------------------------------------------------------------
// Fail-closed verification of the staged root.
// ---------------------------------------------------------------------------
val verifyToolchainInputs by tasks.registering {
    group = "verification"
    description = "Reject an incomplete or inconsistent staged JSON toolchain root."
    outputs.upToDateWhen { false }
    doLast {
        require(manifestFile.isFile) { "runtimeRoot lacks assets/qfli-toolchain/manifest.json" }
        require(capabilitiesFile.isFile) { "runtimeRoot lacks assets/qfli-toolchain/capabilities.json" }
        require(manifest.isNotEmpty() && capabilities.isNotEmpty()) { "staged JSON documents must parse" }
        require(jsonInt(capabilities, "schema") == 1L) { "capability document schema must be 1" }
        require(capabilities["protocol"] == "qfli-toolchain/1") { "capability document protocol differs" }
        require(capabilities["language"] == "json") { "capability document language must be json" }
        require(androidProfile != null) { "capability document must carry an android profile" }
        require(assetsVersion.isNotEmpty()) { "staged manifest assets.version must be present" }
        requireRegex(assetsVersion, ASSET_VERSION_TOKEN, "assetsVersion")
        require(manifest["driver"] == mapOf("file" to "libqfli_toolchain.so", "kind" to "pie")) {
            "staged manifest driver must be {file:libqfli_toolchain.so,kind:pie}"
        }

        val native = (manifest["nativeFiles"] as? List<*>).orEmpty().mapNotNull { it as? Map<*, *> }
        require(native.isNotEmpty()) { "staged manifest nativeFiles must not be empty" }
        require(native.map { it["abi"] }.toSet() == abis.toSet()) {
            "staged manifest nativeFiles must cover exactly $abis"
        }
        val declared = native.groupBy({ it["abi"] as? String ?: "" }, { it["file"] as? String ?: "" })
        for (abi in abis) {
            val directory = runtimeRootCanonical.resolve("jniLibs/$abi")
            require(directory.isDirectory) { "runtimeRoot lacks jniLibs/$abi" }
            val actual = directory.listFiles().orEmpty()
                .filter { it.isFile }
                .map { it.name }
                .sorted()
            val expected = (declared[abi] ?: emptyList()).sorted()
            require(actual == expected) {
                "jniLibs/$abi must contain exactly the manifest's nativeFiles for that ABI"
            }
            require(expected.contains("libqfli_toolchain.so")) { "jniLibs/$abi lacks the driver" }
            require(expected.contains("libqfli_dartvm.so")) { "jniLibs/$abi lacks libqfli_dartvm.so" }
        }
        require(native.count { it["file"] == "libqfli_toolchain.so" && it["kind"] == "pie" } == 2) {
            "the driver must be declared as a pie for both ABIs"
        }
        (manifest["commands"] as? Map<*, *>)?.forEach { (_, value) ->
            require(native.any { it["file"] == value && it["kind"] == "pie" }) {
                "every command target must be a declared PIE"
            }
        }

        val assetsRoot = runtimeRootCanonical.resolve("assets/qfli-toolchain")
        assetTree(assetsRoot).forEach { relative ->
            val bytes = assetsRoot.resolve(relative).readBytes()
            require(!bytes.startsWith(byteArrayOf(0x7f, 0x45, 0x4c, 0x46))) {
                "assets/qfli-toolchain/$relative is an ELF object; native code belongs in jniLibs"
            }
        }
        for (required in listOf(
            "worker/toolchain/json_worker.dart",
            "worker/lib/json/json_toolchain_adapter.dart",
            "worker/lib/json/json_workbench.dart",
        )) {
            require(assetsRoot.resolve(required).isFile) { "staged assets lack $required" }
        }
    }
}

tasks.matching { it.name == "preBuild" }.configureEach { dependsOn(verifyToolchainInputs) }

// Human-facing dump only. Never evidence: the gate reads these values from the
// built APK, not from a self-reported file.
val reportToolchainMetadata by tasks.registering {
    group = "verification"
    description = "Print the derived container identity for a human reader."
    doLast {
        logger.lifecycle("applicationId=$applicationId")
        logger.lifecycle("version=$toolchainVersion versionCode=$toolchainVersionCode")
        logger.lifecycle("longVersionCode=$toolchainVersionCode")
        logger.lifecycle("artifact=$expectedArtifact")
        logger.lifecycle("abis=$abis actions=$actionsLiteral commands=$commandsLiteral")
    }
}

// ---------------------------------------------------------------------------
// Small deterministic helpers (no third-party JSON dependency in this module).
// ---------------------------------------------------------------------------
fun readStagedJson(file: File): Map<*, *> {
    val text = file.readText(Charsets.UTF_8)
    require(!text.startsWith('\ufeff')) { "${file.name} must not start with a BOM" }
    val value = MiniJson.parse(text)
    require(value is Map<*, *>) { "${file.name} must contain one JSON object" }
    return value
}

fun assetTree(root: File): List<String> {
    if (!root.isDirectory) return emptyList()
    return root.walkTopDown()
        .filter { it.isFile }
        .map { it.relativeTo(root).invariantSeparatorsPath }
        .sorted()
        .toList()
}

fun escapeJson(value: String): String = buildString {
    for (ch in value) {
        when (ch) {
            '"' -> append("\\\"")
            '\\' -> append("\\\\")
            '\n' -> append("\\n")
            '\r' -> append("\\r")
            '\t' -> append("\\t")
            else -> if (ch < ' ') append("\\u%04x".format(ch.code)) else append(ch)
        }
    }
}

fun escapeXml(value: String): String = buildString {
    for (ch in value) {
        when (ch) {
            '&' -> append("&amp;")
            '<' -> append("&lt;")
            '>' -> append("&gt;")
            '"' -> append("&quot;")
            '\'' -> append("&apos;")
            else -> append(ch)
        }
    }
}

fun requireRegex(value: String, pattern: Regex, name: String) {
    require(pattern.matches(value)) { "$name does not match its frozen grammar" }
}

// JSON numbers carry no type tag once parsed into a map, and a boxed Double or
// Long never equals a boxed Int in Kotlin. Compare integers by value.
fun jsonInt(container: Map<*, *>, key: String): Long? =
    (container[key] as? Number)?.toLong()

// Minimal strict JSON reader: closed objects, no duplicate keys, no floats.
object MiniJson {
    fun parse(text: String): Any? = Reader(text).document()

    private class Reader(private val text: String) {
        private var index = 0

        companion object {
            private val INTEGER_NUMBER = Regex("-?(0|[1-9][0-9]*)")
            private val DECIMAL_NUMBER = Regex("-?(0|[1-9][0-9]*)(\\.[0-9]+)?([eE][+-]?[0-9]+)?")
        }

        fun document(): Any? {
            val value = value(0)
            whitespace()
            require(index == text.length) { "trailing data after the JSON value" }
            return value
        }

        private fun value(depth: Int): Any? {
            require(depth <= 64) { "JSON nesting is too deep" }
            whitespace()
            require(index < text.length) { "unexpected end of JSON" }
            return when (text[index]) {
                '{' -> obj(depth)
                '[' -> array(depth)
                '"' -> string()
                't' -> literal("true", true)
                'f' -> literal("false", false)
                'n' -> literal("null", null)
                else -> number()
            }
        }

        private fun obj(depth: Int): Map<String, Any?> {
            index++
            val result = LinkedHashMap<String, Any?>()
            whitespace()
            if (peek('}')) { index++; return result }
            while (true) {
                whitespace()
                require(peek('"')) { "object key must be a JSON string" }
                val key = string()
                require(!result.containsKey(key)) { "duplicate object key" }
                whitespace()
                require(peek(':')) { "object key needs a colon" }
                index++
                result[key] = value(depth + 1)
                whitespace()
                if (peek(',')) { index++; continue }
                require(peek('}')) { "object is not closed" }
                index++
                return result
            }
        }

        private fun array(depth: Int): List<Any?> {
            index++
            val result = ArrayList<Any?>()
            whitespace()
            if (peek(']')) { index++; return result }
            while (true) {
                result.add(value(depth + 1))
                whitespace()
                if (peek(',')) { index++; continue }
                require(peek(']')) { "array is not closed" }
                index++
                return result
            }
        }

        private fun string(): String {
            index++
            val builder = StringBuilder()
            while (true) {
                require(index < text.length) { "string is not closed" }
                val ch = text[index++]
                when {
                    ch == '"' -> return builder.toString()
                    ch == '\\' -> {
                        require(index < text.length) { "escape is truncated" }
                        when (val escape = text[index++]) {
                            '"' -> builder.append('"')
                            '\\' -> builder.append('\\')
                            '/' -> builder.append('/')
                            'b' -> builder.append('\b')
                            'f' -> builder.append('\u000c')
                            'n' -> builder.append('\n')
                            'r' -> builder.append('\r')
                            't' -> builder.append('\t')
                            'u' -> {
                                require(index + 4 <= text.length) { "unicode escape is truncated" }
                                val hex = text.substring(index, index + 4)
                                require(hex.all { it in "0123456789abcdefABCDEF" }) {
                                    "unicode escape is not hexadecimal"
                                }
                                builder.append(hex.toInt(16).toChar())
                                index += 4
                            }
                            else -> throw IllegalArgumentException("unsupported escape \\$escape")
                        }
                    }
                    ch < ' ' -> throw IllegalArgumentException("control character in a JSON string")
                    else -> builder.append(ch)
                }
            }
        }

        private fun number(): Any {
            val start = index
            while (index < text.length && text[index] !in " \t\r\n,]}") index++
            val token = text.substring(start, index)
            require(INTEGER_NUMBER.matches(token) || DECIMAL_NUMBER.matches(token)) {
                "invalid JSON number"
            }
            // Integers stay integers: a Double schema value would silently
            // compare unequal to the literal 1 in a Kotlin map lookup.
            return token.toLongOrNull() ?: token.toDouble()
        }

        private fun literal(word: String, result: Any?): Any? {
            require(text.startsWith(word, index)) { "invalid JSON literal" }
            index += word.length
            return result
        }

        private fun peek(expected: Char): Boolean = index < text.length && text[index] == expected

        private fun whitespace() {
            while (index < text.length && text[index] in " \t\r\n") index++
        }
    }
}
