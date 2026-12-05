# JSON toolchain extension module

Standalone Gradle root for the pure Android JSON toolchain package.

```
lib/<abi>/libqfli_toolchain.so       PIE action driver (built by the hosted workflow)
lib/<abi>/libqfli_dartvm.so         PIE Dart VM, same bytes as the product payload
assets/qfli-toolchain/manifest.json installed manifest (single input)
assets/qfli-toolchain/capabilities.json  canonical dual-profile capability document
assets/qfli-toolchain/worker/...    the trusted JSON worker source
assets/qfli-toolchain/data/<abi>/dart-sdk/...  non-ELF SDK data
```

Application ID `com.azurekiln.qfli.json.toolchain`. One universal APK with both
ABIs. No permission, activity, launcher, service, receiver, provider, Flutter,
Java, Kotlin or Dex content.

## Why this is a separate Gradle root

`../../settings.gradle.kts` reads `local.properties`, requires `flutter.sdk`,
includes `$flutterSdkPath/packages/flutter_tools/gradle` as a composite build and
applies `dev.flutter.flutter-plugin-loader`. Including `:extension` there would
make the extension build depend on a Flutter SDK. This root therefore declares
its own plugin management, includes only `:extension`, and
`build.gradle.kts:verifyToolchainRoot` asserts the Flutter plugin is absent from
the classpath.

## Required inputs

Every input is required. None is inferred from the product build.

| Input | Meaning |
| --- | --- |
| `-PruntimeRoot=<absolute dir>` | Staged runtime root outside this directory. Must contain `jniLibs/<abi>/` and `assets/qfli-toolchain/`. Produced by `tool/ci/prepare_json_runtime.py`. |
| `-PjsonToolchainVersion=<token>` | Owner-declared version matching `[0-9][A-Za-z0-9._-]{0,63}`. Appears in the APK filename. |
| `-PjsonToolchainVersionCode=<decimal>` | `android:versionCode`, and the exact decimal `longVersionCode`. |

`runtimeRoot` is read-only for this build. It is rejected when it is relative,
missing or inside `android/toolchain/`, so a committed payload can never be
mistaken for a staged one.

## Staged root layout

```
jniLibs/arm64-v8a/libqfli_toolchain.so
jniLibs/arm64-v8a/libqfli_dartvm.so
jniLibs/arm64-v8a/...                every ELF the SDK ships, renamed by the producer
jniLibs/x86_64/...
assets/qfli-toolchain/manifest.json
assets/qfli-toolchain/capabilities.json
assets/qfli-toolchain/worker/toolchain/json_worker.dart
assets/qfli-toolchain/worker/lib/json/json_toolchain_adapter.dart
assets/qfli-toolchain/worker/lib/json/json_workbench.dart
assets/qfli-toolchain/data/<abi>/dart-sdk/...   non-ELF SDK data
```

`jniLibs/<abi>/` must contain exactly the staged manifest's `nativeFiles` for
that ABI. Extra or missing members fail `verifyToolchainInputs`; a silently
extended native inventory is not accepted.

## Checks performed here

Configuration time, when the staged documents exist:

- `manifest.capabilities` equals the complete `capabilities.json` object.
- `manifest.actions` equals the Android profile's actions, in order.
- `manifest.commands` keys equal the Android profile's commands.
- `packageName`, `platform`, `toolchainVersion`, `languages` match the frozen
  container identity and the declared version.

`verifyToolchainInputs`, which `preBuild` depends on:

- capability `schema`, `protocol`, `language` and presence of the Android
  profile;
- `driver` is exactly `{file:libqfli_toolchain.so, kind:pie}`;
- `nativeFiles` covers exactly `arm64-v8a` and `x86_64`, matches the staged
  `jniLibs` trees, and declares the driver and `libqfli_dartvm.so` as `pie`;
- every `commands` target is a declared `pie` entry;
- no file under `assets/qfli-toolchain/` starts with an ELF header;
- the three worker sources are present.

These are build-time projections. They do not replace the hosted package gate,
which parses the built APK, the merged manifest and every ELF, nor the standalone
`tool/ci/package_json_toolchain.py` inspector, which treats the staged manifest as
the sole authority.

## Output

`extension/build/outputs/qfli-toolchain/release/qfli-toolchain-json-<version>-android-arm64-x64.apk`

The producer stages it as
`packages/qfli-toolchain-json-<version>-android-arm64-x64.apk`. The exact
Actions candidate name, gate and promotion jobs belong to the lead's workflow; this
module does not upload anything and makes no release claim.

## Commands

Configure and build only on GitHub-hosted runners. Locally the repository policy
forbids Gradle, so this file records the reviewed command rather than a runnable
local recipe:

```bash
gradle --project-dir android/toolchain \
  -PruntimeRoot="$RUNNER_TEMP/qfli-json-runtime" \
  -PjsonToolchainVersion="$QFLI_TOOLCHAIN_VERSION" \
  -PjsonToolchainVersionCode="$QFLI_TOOLCHAIN_VERSION_CODE" \
  :extension:exportToolchainRelease
```

No `local.properties` is required and none is read. `gradle.properties` disables
on-demand SDK download, so a missing platform, build-tools or NDK component fails
the build instead of fetching one.

## Signing

`android:hasCode="false"` with no dependency means the module needs no code
signature to load; the release build type still applies the Gradle debug key so
`apk` output is installable in hosted emulator probes. The provenance receipt
must record `signing.state` as `unsigned` or `debug`, never as release signing.
Central signing happens in the private release repository.
