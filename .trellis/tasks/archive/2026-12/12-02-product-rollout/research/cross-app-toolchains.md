# Queued research: JSON cross-app toolchain

**Status: READY / FROZEN AS RESEARCH ONLY. No cross-app contract is frozen. Do not implement before w6D:p1 records the contract freeze in the next task's `design.md`.**

This note covers the approved cross-app toolchains PRD sections 1–5 for the JSON repository. It records current source behavior, candidate integration points, risks and questions for next/core/release owners. It does not change the parser, packaging, workflow, manifest, protocol or product behavior.

## Snapshot and scope

Source trees read for this note:

- JSON: `qflistudio-json` HEAD `06a6d57babdca8daa37d804a6a8de2b998144f9a`.
- Core: `qflistudio-core` HEAD `b3e5c3f35d985647e281d65bc3474e9ea4e084f7`.
- Next: `qflistudio-next` HEAD `acd233d91ccd0238a31875f78cf0733b54c39278`.
- Java precedent: `qflistudio-java` HEAD `4fb91f82dbb19eeed2f72506837014383513c2f5`.

The extension identity follows rollout PRD section 2.4: JSON app bundle `com.azurekiln.qfli.json`. The required toolchain package identity is `com.azurekiln.qfli.json.toolchain`. The current Android release manifest identifies the JSON app as `com.azurekiln.qfli.json` (`.github/release-artifacts.json`). Source-tree HEADs above are inspection coordinates, not replacement dependency pins; the package workflow's approved core ref remains `8e031313ffc8d531c5a6b4d131f721f35da04c86`.

### Approved PRD section 4 ownership

| Owner | Approved responsibility and gate |
| --- | --- |
| Next / w6D:p1 | Write and commit design/implementation artifacts, mark the contract frozen, notify owners, then implement the main-app side |
| Core / w6A | Shared OHOS receiver, capability model and Dart-side invocation API |
| JSON / w6Q | After freeze: pure Android extension module/CI artifact, OHOS receiver adapter and matching capability declaration |
| Release / w82 | After next's notice: register extension intake in apps.json and central signing |

Section 4 also requires an `androidToolchain` entry shaped like `android` in each language repository's release manifest. Before freeze, this assignment permits research only. This note is neither a frozen design nor approval to implement.

## 1. Current JSON parser and runner contract

### Parser

`lib/json/json_workbench.dart` owns the product parser and transformations. `JsonWorkbench.inspect` uses a custom strict JSON parser; it rejects duplicate object keys, malformed JSON number syntax, non-finite decimal results and integers outside signed 64-bit range. It records node spans, JSON Pointers and diagnostics. Line/column positions derive from Dart UTF-16 offsets.

The current limits in `lib/json/json_workbench.dart:34-39,52-61,123-144,540-575,619-630` are:

| Limit | Current value and meaning |
| --- | --- |
| Parser source length | 2 Mi UTF-16 code units in `inspect` |
| Runner file size | 2 MiB on-disk bytes before read (`json_runner.dart:27-36`) |
| Maximum depth | 128; root value is depth zero |
| Value nodes | 50,000, including container values |
| Pretty/transform output | 4 Mi UTF-16 characters, guarded before encoding and again after tool execution |
| CSV cells | 200,000 row/column combinations |
| Cumulative patch work | 250,000 visited nodes |
| Cumulative parser JSON Pointer text | 4 Mi UTF-16 characters |

The disk-byte check is stricter than the parser character limit for multibyte UTF-8. A native implementation must preserve this distinction or get an explicit contract decision. The source decoder uses strict UTF-8. The parser requires JSON syntax, rejects duplicate keys, preserves integers through signed 64-bit and requires finite doubles. `JsonWorkbench.pretty` uses two-space indentation.

`JsonOperationTask` in `lib/json/json_tools.dart:129-201` runs operations in a dedicated isolate. The default operation deadline is five seconds, and timeout/cancel kills the isolate. `JsonRunner.run` does not use that task deadline; it reads a file and calls Flutter `compute` (`lib/json/json_runner.dart:15-45`). Do not describe the five-second tool deadline as a current runner deadline.

### Product runner and terminal

`lib/main.dart:26-43` installs `JsonRunner`, `JsonCodeAnalyzer` and `jsonTerminalCommand` in `jsonProfile`.

`JsonRunner` (`lib/json/json_runner.dart:15-55`) claims only `.json`, resolves the project and file symlinks, rejects a resolved file outside the project, caps disk size at 2 MiB, decodes strict UTF-8 and parses through `JsonWorkbench`. Valid input returns formatted JSON to stdout with exit code 0. Invalid input returns diagnostics to stderr with exit code 1. An inaccessible/missing file or project escape returns the shared not-run code 127. The runner never writes the source file. `test/json_runner_test.dart` pins formatted output, diagnostics, missing-file status, output-limit behavior, invalid UTF-8 and non-mutation.

The sandbox terminal currently accepts `json check`, `format`, `minify`, `sort`, `stats` and `get` (`lib/json/json_runner.dart:68-149`). It parses command tokens, confines paths through `SandboxShellBackend.resolveSandboxPath`, checks resolved symlinks remain under the sandbox, caps the file at 2 MiB and sends streams/status through `backend.runStreams`. `format` prints pretty output; it does not modify the file. `check` prints validity and node count. The PRD requests JSON capabilities “validate” and “format”; those names do not currently exist in the shared interop action enum.

`JsonCodeAnalyzer` checks unsaved `.json` snapshots through the same parser (`lib/json/json_analyzer.dart:9-45`). It emits file paths, UTF-16 spans and syntax diagnostics; it does not run a native tool. `test/json_analyzer_test.dart` pins unsaved state, CRLF/UTF-16 offsets, multiple documents and source-file non-mutation.

### Consequence for a native JSON command

The native command must be a validator/formatter, not a general JSON runtime. Preserve the test corpus for duplicate keys, exact CRLF offsets, escaped Unicode, 64-bit integer boundaries, finite decimals, depth/node/output limits, UTF-8 rejection, JSON Pointer escaping and no source mutation. The current parser tests are in `test/json_workbench_test.dart`; runner and isolate tests are in `test/json_runner_test.dart` and `test/json_tool_task_test.dart`.

No native JSON CLI source or pinned native JSON parser exists in the JSON repository. A small native CLI with an explicit parity corpus is the practical candidate for a Flutter-free extension. The implementation language/library remains undecided. A platform `org.json` parser or an unverified C/C++ parser is not evidence of parity: duplicate-key handling, integer precision, error offsets, number grammar and formatting may differ. Reusing the Flutter app's Dart snapshot would couple the no-Flutter extension to Flutter runtime artifacts and has no existing build/package contract here. Do not select a parser dependency until the owners approve licensing, pinning and parity tests.

## 2. Android extension approach and source integration points

### Approved PRD requirements

Next PRD section 1.1 requires one Flutter-free Android APK for each language. The extension has no `MAIN`/`LAUNCHER` activity and declares no permission. The merged manifest must remove dependency permissions. The toolchain command binaries use `lib<command>.so` names under `jniLibs`, with `jniLibs.useLegacyPackaging = true`; data files use assets. The supported ABIs are `arm64-v8a` and `x86_64`, with 16 KiB native LOAD alignment. Metadata declares protocol, language, version, actions, command map and asset version. The Android language app and extension must use the same toolchain. The language app retains its launcher, lessons and editor.

Next PRD section 1.2 requires the main app to query the extension package, check signing identity, install/version-stage assets into host-private storage, execute using the host UID and project working directory, bridge stdio/cancellation, expose commands on terminal PATH and show an install hint if absent. Release signatures must match. Debug behavior remains a design input for w6D:p1.

### Existing Android sources

JSON Android is a Flutter app. `android/settings.gradle.kts:15-26` loads the Flutter plugin loader and includes only `:app`. `android/build.gradle.kts:19` evaluates `:app`. `android/app/build.gradle.kts:1-5,20` applies the Flutter Gradle plugin and sets application ID `com.azurekiln.qfli.json`. The app manifest declares its launcher activity and a PROCESS_TEXT query (`android/app/src/main/AndroidManifest.xml:1-42`). These files do not provide a pure Android toolchain module.

Java is a concrete packaging precedent. `qflistudio-java/android/app/build.gradle.kts:32-42` filters Android ABIs, includes native-library and asset source sets, and sets legacy JNI packaging. `JdkRuntime.kt:13-74` obtains `applicationInfo.nativeLibraryDir`, checks the ELF machine, opens ABI-specific assets and checks launcher executability. `MainActivity.kt:13-23` exposes native preparation through a MethodChannel. Java's native runtime is a large JDK, not a reusable JSON implementation. Its 16 KiB alignment and API 28 notes are in `native/openjdk/android/README.md:6-7,42,71-83`.

Core currently exposes a generic terminal command hook: `TerminalCommandDelegate` and `SandboxShellBackend.runStreams` in `qflistudio-core/lib/terminal/shell/sandbox_shell_backend.dart:14-15,323-348`; `TerminalManager.commandDelegate` is in `lib/terminal/state/terminal_manager.dart:14-50`; `StudioProfile.terminalCommandDelegate` is in `lib/services/studio_profile.dart:103-112,186-194`. `createSandboxShell` invokes the host delegate before mobile's unsupported-command response (`lib/terminal/shell/local_shell_io.dart:28-50`). This is a good Dart-side integration seam for a host toolchain service. The next app owns its Android package lookup, signing validation and ProcessBuilder bridge unless the core owner chooses a shared native plugin API.

### Candidate shape

1. Keep the Flutter launcher app separate from the extension. Add a separate Android application module or a separately configured Gradle root that has no Flutter Gradle plugin. Build only the toolchain APK task in the cloud job. An included `:toolchain` subproject shares AGP/repositories but must not apply the Flutter plugin. A separate root avoids Flutter project evaluation but duplicates Gradle/AGP setup. w6D:p1 should select one before implementation.
2. A single native PIE CLI with `check`/`format` subcommands is the smallest candidate; `json` to `libjson.so` is an illustrative, unfrozen command mapping. Package only the two required ABIs. Place non-executable data in assets and version it. A self-contained JSON executable can avoid runtime assets, but the metadata/asset-version contract must still define an empty or fixed asset version. Share that native source/build identity with the JSON Android app's check/format path to satisfy the same-toolchain requirement; retaining only unrelated Dart behavior in the app would not satisfy that requirement without an owner decision.
3. In the host app, issue explicit package queries for the exact toolchain IDs from the 2.4 table. Read package metadata and `nativeLibraryDir` through PackageManager. Allow only metadata-listed command names and pass an argv vector; do not evaluate shell text. Use the project directory as cwd and wire stdin/stdout/stderr and exit status through the existing terminal hook.
4. Validate installed extension identity and signer before execution. Central-signing PRD sections 2.3/3 own `androidToolchain` artifact discovery and same-key signing. The Android PackageManager query, signing-certificate rotation semantics and debug trust rule need design-level decisions. Do not accept an arbitrary installed APK in release.
5. Copy versioned extension assets through package resources into a private staging directory; validate asset paths and version/hash before atomic replacement. The source must not be a path the host can modify and later execute. The executable itself remains in the installed extension `nativeLibraryDir` per PRD.
6. Put absence, version mismatch and signature mismatch on distinct error paths. Missing package gets the PRD installation prompt/official Releases link. Signature mismatch must not fall back to running an unverified binary.

### Risks and decisions

- `ProcessBuilder` against another package's `nativeLibraryDir` is a proposed requirement, not verified behavior in this source review. The executable path is in installed code, not a host-writable data directory, but access/execute under SELinux, linker policy and app UID must pass the PRD's x86_64 emulator test. Do not infer that Java's in-package launcher proves cross-package execution.
- Core `ProcessSupervisor` tracks Linux process descendants only when `Platform.isLinux` (`qflistudio-core/lib/services/process_supervisor.dart:40,199`). Android cancellation currently has no equivalent process-tree capture. JSON CLI should remain a single process. The core/next contract must assign cancellation ownership for toolchains that spawn children.
- Android 11 package visibility requires exact `<queries><package>` declarations in the host. The JSON app manifest's existing PROCESS_TEXT query is unrelated. The toolchain manifest needs an independently inspected merged APK manifest; source-only manifest inspection is insufficient for the acceptance gate.
- The current JSON `release-artifacts.json` schema and `test_packaging.py` assert the `android` + `ohos` schema exactly. Cross-app PRD section 4 asks each language repo to add `androidToolchain`. That additive field needs an explicit owner-approved schema change and central signing consumer update; do not alter the frozen package schema ad hoc.
- Android extension no-icon acceptance must inspect the built APK: `aapt2 dump badging` must show neither `launchable-activity` nor any `uses-permission`. Keep extension dependencies minimal and remove every merged permission through manifest merger directives if a dependency introduces one.

## 3. Capability/action mapping

Next PRD section 3 lists JSON “校验、格式化” as capabilities. Current core `InteropAction` only has `compile`, `run` and `analyze` (`qflistudio-core/lib/interop/interop_protocol.dart:20-23`). `analyze` is explicitly the capability handshake and carries no project payload (`interop_protocol.dart:434-459`; Java's `InteropReceiver.ets` handles it as a no-compiler response). Mapping JSON validation to `analyze` would therefore misrepresent an execution request. Mapping formatting to `compile` would also misuse the action.

The owners must choose one explicit contract:

- Add `validate` and `format` actions to the shared protocol and every receiver's mirrored validator; or
- Define one JSON tool action plus a versioned operation field (`validate`/`format`) in the common request/capability model.

Do not start JSON receiver implementation until the enum/wire version, capability response and failure codes are frozen. Android metadata actions must advertise the same JSON capabilities as OHOS. The editor Run behavior today validates and returns formatted preview text; terminal `json check` returns a summary while `json format` returns formatted JSON. The action contract must state which of these results the main app displays.

## 4. OHOS shared receiver integration points

### Existing path

The shared Dart protocol and target table live in `qflistudio-core/lib/interop/interop_protocol.dart` and `interop_targets.dart`. The current target table has Java, C/C++ and Python only. Next's `ohos/entry/src/main/ets/interop/StudioInterop.ets:33-59` speaks `qfli-interop/1`, validates Want input and allowlists those receivers. `EntryAbility.ets:194-207` registers interop channels on the main Flutter engine. Java's exported `InteropAbility` handles a Want, prepares the project and returns a result to `InteropBridgeAbility` (`qflistudio-java/ohos/entry/src/main/ets/interop/InteropAbility.ets:22-25,94-114,154-190`). Java's receiver validates the caller, action, language, path and payload before it calls its native JDK (`InteropReceiver.ets:34-49,115-235,449-554`). The JSON app currently has only `EntryAbility` in `ohos/entry/src/main/module.json5`; its `EntryAbility.ets` configures only the app platform channel and picker/share handlers. It has no interop ability or receiver.

The Java request ability needs an exported ability declaration with the exact request action skill; `qflistudio-java/ohos/entry/src/main/module.json5` shows the current declaration pattern. JSON must preserve its existing main ability and `READ_PASTEBOARD` permission; it must not add unrelated permissions for interop.

### Integration boundary

The core checkout has Dart protocol/transport/target modules and tests, but `qflistudio-core/pubspec.yaml:53-57` declares only an Android Flutter plugin. The core tree has no shared OHOS ArkTS receiver module. Therefore, “shared receiver in core” has no current native source-distribution/registration hook in this checkout. Core and next must select one mechanism before app integration: a core OHOS plugin/source module recognized by the OHOS Flutter plugin loader, or a documented app-native receiver adapter that imports/shared-tests a core-owned contract. Do not duplicate the same receiver by copy without a sync/conformance gate.

For JSON, the receiver should call the existing Dart `JsonWorkbench` implementation or a native implementation with the same frozen conformance contract. A second independent ArkTS JSON parser would duplicate product semantics. The current JSON `EntryAbility` has no bridge to invoke `JsonWorkbench`; cold-start, exported ability and Flutter-engine ownership must be specified before picking a call path.

### Transport and limits conflict

Current `qfli-interop/1` caps project payloads at 256 KiB, 64 files, 240-character relative paths and 4 KiB stdin; timeouts are 1–120 seconds. The declared response chunk limit is 4 KiB and retained caller output is 128 KiB (`interop_protocol.dart:69-90`). JSON accepts up to 2 Mi UTF-16 parser input code units, with a separate 2 MiB runner file-byte cap, and can format up to 4 Mi UTF-16 output characters (`json_workbench.dart:34-39`; `json_runner.dart:27`). The existing transport writes a ZIP in the caller cache but also serializes `files` into launch parameters (`interop_transport.dart`); the request validator still enforces 256 KiB. Current Java receiver aggregates a response and caps one event at 64 Ki characters (`qflistudio-java/.../InteropReceiver.ets:49,449-554`), which differs from the shared 4 KiB event-text constant.

Do not simply raise the Want payload limit. Owners must decide whether JSON interop has a smaller advertised cap, whether the protocol can transfer an opaque URI/archive without duplicate base64 file metadata, and how formatted output above the current 4 KiB/64 KiB/128 KiB limits returns to Studio. Include exact UTF-8 bytes, Unicode, event framing, integrity, truncation/error behavior and source-file non-mutation in that contract.

Next's target allowlist and Dart target table must include JSON's approved bundle `com.azurekiln.qfli.json`; the JSON receiver must allow only Studio's approved caller bundle `com.azurekiln.qflistudio`. The Studio bundle name comes from `qflistudio-core/lib/interop/interop_targets.dart:35-43`; Java receiver pins the same caller in `InteropReceiver.ets:37,162-168`.

## 5. Cloud acceptance and migration constraints

The approved next PRD section 5 requires cloud validation. For JSON, the eventual PR must cover:

1. Build the Flutter-free toolchain APK for arm64-v8a and x86_64. Inspect the merged manifest using `aapt2 dump badging`; assert no launcher activity and no permission. Inspect package name, metadata, native ABI, executable ELF type, 16 KiB LOAD alignment and asset inventory.
2. Install the main Studio app and JSON extension on a GitHub-hosted x86_64 Android emulator. Invoke JSON validation/formatting through Studio's terminal and Run/action route, not only by calling the binary through adb. Assert output/exit status, Studio UID, cwd, stdin/stdout/stderr, unchanged source and clean cancellation. Assert the missing-package prompt and reject a mismatched signer. Verify Studio/extension certificate identities using centrally signed outputs. Separately exercise the JSON language app's same-toolchain Android path.
3. Run parser parity cases against the existing JSON tests: valid null/scalars/containers, duplicate keys, malformed number, signed-int64 boundary, finite decimal, CRLF offsets, UTF-8 rejection, exact parser/file caps, depth/node/output limits and no overwrite. Also test paths with spaces, sandbox traversal/symlink escape and format output bound.
4. On OHOS CI, test request/response codec parity, bundle allowlists, JSON actions, safe paths, size limits, integrity, capability handshake and terminal result bounds. Keep real-device checks separate and list them for the user.
5. Trigger these checks on `pull_request`. Existing JSON `.github/workflows/app-installers.yml` already has a PR trigger and release Android split APK production. It currently builds only the Flutter app, not a separate toolchain APK. The production Android signing key stays in `qflistudio-release`.

Migration constraints: keep the current JSON application ID/bundle name, launcher app, offline profile, parser, unsaved editor analysis, tests and unsigned package handoff. Preserve the pinned core ref in the active package workflow. The current JSON release manifest is an exact-tested schema and needs coordinated evolution with next and release. Do not modify packaging files or claim device/runtime acceptance from source inspection.

## Questions for w6D:p1 and core/release owners before freeze

1. **Actions:** Freeze exact protocol version and action/operation fields for JSON validate/format. Define how they differ from `analyze`, which is currently a payload-free capability probe.
2. **JSON result:** Should editor Run reuse “validate + formatted preview,” while terminal `check` and `format` keep their separate current result shapes? Define error exit codes and whether format ever writes files. Current behavior is read-only.
3. **Parser:** Which native language/library will implement the Android CLI? Who owns license and immutable dependency pins? Require a named parity corpus and explicit difference policy for UTF-16 limits/offsets.
4. **OHOS payload/output:** Can the common protocol carry a JSON document above 256 KiB and a format result above current event limits? Freeze payload transport, output chunking/artifact delivery, digest, timeout and truncation behavior.
5. **Core OHOS distribution:** What concrete source/plugin mechanism lets all language apps consume a core-owned ArkTS receiver? How does a cold-start JSON receiver enter the existing Flutter parser without opening the normal UI or creating an unowned engine?
6. **Android Gradle:** Will next standardize an included pure `:toolchain` application module or a standalone Gradle root? Which command builds only the extension, without Flutter plugin application?
7. **Android trust/execution:** Freeze debug signer policy, production certificate-rotation comparison, package version compatibility, asset API/extraction, cross-package `nativeLibraryDir` execution test and cancellation owner.
8. **Release schema:** Authorize the `androidToolchain` field and update the fixed-schema tests/spec/central signing consumer in one coordinated change. Name the artifact and release glob.
9. **Owners:** Confirm next owns host PackageManager/manifest/queries/UI; core owns shared Dart service/protocol and any shared native receiver contract; JSON owns only its language adapter, native JSON CLI and package producer after freeze; release owns certificate and artifact intake.

## Research boundary

No implementation was started. No dependencies or toolchains were installed or downloaded. No local build, test, analysis or lint was run. No Git mutation or nested agent was used. Packaging files remain frozen. Package CI status is separate: the lead reported run `46794790759` verify success while six platform builds were running/queued; that run is not cross-app acceptance.

**READY / frozen as queued-follow-up research. Wait for w6D:p1's explicit contract-freeze notice before implementation.**
