// Root of the standalone extension build.
//
// All module rules live in extension/build.gradle.kts. This file only asserts
// that the build really is the Flutter-free root: a shared configuration that
// applied the Flutter plugin would make the extension's payload depend on the
// product toolchain, which the container contract forbids.
tasks.register("verifyToolchainRoot") {
    group = "verification"
    description = "Prove the extension root does not expose the Flutter Gradle plugin."
    doLast {
        val flutterPlugin = runCatching {
            Class.forName("dev.flutter.fluttergradle.FlutterPlugin")
        }
        require(flutterPlugin.isFailure) {
            "the extension root must not have the Flutter Gradle plugin on its classpath"
        }
        require(gradle.includedBuilds.isEmpty()) {
            "the extension root must not include a composite Flutter build"
        }
    }
}
