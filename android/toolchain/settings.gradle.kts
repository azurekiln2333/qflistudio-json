import org.gradle.api.initialization.resolve.RepositoriesMode

// Standalone Gradle root for the JSON toolchain extension.
//
// Never add this root to ../../settings.gradle.kts. The product root reads
// local.properties/flutter.sdk, includes the Flutter Gradle plugin build and
// applies dev.flutter.flutter-plugin-loader; the extension must be buildable
// without any Flutter SDK, and it must not apply Flutter configuration.
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
    plugins {
        // Pinned here, not inherited from the product root.
        id("com.android.application") version "9.1.1"
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "qfli-json-toolchain"
include(":extension")
