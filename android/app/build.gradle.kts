import java.io.File

plugins {
    id("com.android.application")
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// The producer supplies one verified tree to both product and extension builds.
// Opt-in remains explicit until the shared runtime passes its hosted gates.
val jsonSharedWorkerProperty = providers.gradleProperty("jsonSharedWorker").orNull
require(jsonSharedWorkerProperty == null || jsonSharedWorkerProperty in listOf("true", "false")) {
    "jsonSharedWorker must be true or false"
}
val jsonSharedWorker = jsonSharedWorkerProperty == "true"
val jsonRuntimeRoot = if (jsonSharedWorker) {
    val supplied = providers.gradleProperty("runtimeRoot").orNull
        ?: error("jsonSharedWorker requires -PruntimeRoot=<verified absolute path>")
    require(File(supplied).isAbsolute) { "runtimeRoot must be absolute" }
    val root = file(supplied)
    require(root.isAbsolute && root.isDirectory) { "runtimeRoot must be an existing absolute directory" }
    root
} else null

android {
    namespace = "com.azurekiln.qfli.json"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions {
        unitTests.isIncludeAndroidResources = true
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
        applicationId = "com.azurekiln.qfli.json"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    buildTypes {
        release {
            // TODO: Add your own signing config for the release build.
            // Signing with the debug keys for now, so `flutter run --release` works.
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    if (jsonRuntimeRoot != null) {
        sourceSets.getByName("main") {
            jniLibs.srcDir(jsonRuntimeRoot.resolve("jniLibs"))
            assets.srcDir(jsonRuntimeRoot.resolve("assets"))
        }
        packaging {
            jniLibs {
                useLegacyPackaging = true
                // Compare the actual identical bytes in product and extension.
                keepDebugSymbols.add("**/*.so")
            }
        }
    }
}

if (jsonRuntimeRoot != null) {
    val requireJsonRuntime by tasks.registering {
        doLast {
            for (abi in listOf("arm64-v8a", "x86_64")) {
                for (name in listOf("libqfli_toolchain.so", "libqfli_dartvm.so")) {
                    require(jsonRuntimeRoot.resolve("jniLibs/$abi/$name").isFile) {
                        "The shared JSON runtime is missing $abi/$name"
                    }
                }
            }
            for (path in listOf(
                "manifest.json",
                "capabilities.json",
                "worker/toolchain/json_worker.dart",
                "worker/lib/json/json_toolchain_adapter.dart",
                "worker/lib/json/json_workbench.dart",
            )) {
                require(jsonRuntimeRoot.resolve("assets/qfli-toolchain/$path").isFile) {
                    "The shared JSON runtime is missing $path"
                }
            }
        }
    }
    tasks.named("preBuild").configure { dependsOn(requireJsonRuntime) }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}

dependencies {
    // Upstream tags: JUnit r4.13.2 -> 05fe2a64f59127c02135be22f416e91260d6ede6;
    // Robolectric 4.16.1 -> 524ea8e634ad51b39356a41fbb4a3474034dd250.
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.16.1")
}

tasks.withType<org.gradle.api.tasks.testing.Test>().configureEach {
    systemProperty("jsonRepositoryRoot", rootProject.projectDir.parentFile.absolutePath)
}
