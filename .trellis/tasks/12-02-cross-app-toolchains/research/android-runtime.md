# Android JSON runtime: bounded source finding

Status: READY as research only; runtime implementation and p3's module remain
on hold for Next's same-artifact decision. No runtime, build API or output
layout is approved by this note. The task is `in_progress`, but that does not
resolve the runtime choice. Core's green implementation SHA remains pending.

## 1. Immutable contract and product runtime

Authority: Next design at `8be1e97651bd7a3ebd64e1ef2018bd5328b8ee5c`,
`.trellis/tasks/12-02-cross-app-toolchains/design.md`. The exact committed text
was read through the requested `git show`, not inferred from a newer worktree.

- Lines 28-38 require a real native child under Next's UID, prohibit loading
  extension runtimes into Next, and prohibit hidden-linker/writable-exec bypasses.
- Lines 65-70 require a Flutter-free Android extension without app components.
- Lines 89-98 require actual PIE classification, 16 KiB-compatible ELF loads,
  and the same pinned runtime inputs and same-ABI runtime artifacts in the
  driver and language app.
- Lines 674-680 require complete format artifacts, unchanged source and JSON
  parity before the Android action or command is advertised.

The JSON workflow pins official Flutter 3.50.0 at
`ab2912035e160d9cad6306df307576da6128ebdb` and provisions Android NDK
`28.2.13676358` (`.github/workflows/app-installers.yml:24-32`). The product
Gradle file applies Flutter and selects `flutter.ndkVersion`
(`android/app/build.gradle.kts:1-11`). Provisioning an NDK does not independently
prove a different Gradle-selected version.

Pinned upstream text, read through GitHub source API only:

| Source | Exact finding |
| --- | --- |
| Flutter `ab2912035e160d9cad6306df307576da6128ebdb`, `bin/internal/engine.version:1` | Engine `371f77202a73e8dff57a8b3bff75bca55c090aee` |
| Same Flutter revision, `DEPS:58,319,394-399` | Dart `fa8c1270c374c1346931583a17c3b7f278d3822d`; host SDK follows that source revision |
| Same engine revision, `DEPS:58,319,394-399` | Same Dart revision |
| Dart `fa8c1270c374c1346931583a17c3b7f278d3822d`, `tools/VERSION:26-31` | Stable Dart 3.14.0 |
| Engine `371f77202a73e8dff57a8b3bff75bca55c090aee`, `engine/src/flutter/shell/platform/android/BUILD.gn:71-76,177-181` | Android builds shared `libflutter.so`, links its Dart runtime and Android JNI shell |
| Same engine, `engine/src/flutter/shell/platform/android/android_exports.lst:5-16` | Exports JNI initialization, ICU data and internal GPU symbols; other symbols are local, not a public standalone Dart embedding API |

Source URLs use `https://github.com/flutter/flutter/blob/<revision>/<path>`
and `https://github.com/dart-lang/sdk/blob/<revision>/tools/VERSION`.
These are source identities, not verification of installed APK bytes.
`pubspec.yaml`'s `^3.11.5` and the upstream lock's `>=3.13.0-0` are constraints,
not the bundled runtime version.

The current parser runs inside Flutter (`lib/json/json_runner.dart:1-10,36`;
`lib/json/json_analyzer.dart:1-22`). `libapp.so` is not a standalone runtime or
PIE entrypoint. The inspected stock Android engine does not expose a small
supported C-embedding link target that supplies the requested independent PIE.
No custom Flutter-engine build is proposed.

## 2. Existing immutable standalone Android Dart candidate

Candidate source snapshot, verified by GitHub source reads:
`azurekiln2333/qflistudio-dart` at
`6f67910f95239c99ba02271abca0a11aa04fa38d`. This is a research coordinate,
not an accepted JSON dependency or a claim about that snapshot's CI result.

`native/dart-sdk/android/packages.lock.json:3-25` pins:

- Standalone SDK version: 3.13.5.
- Termux recipe: `d0f94da1e578a0c9550a84d408bc8ed0003882ec`.
- Upstream source archive SHA-256:
  `2da077bf89f3a14ae5a741728549371d87013265df49b8cace6475bd9ffc59e3`.
- Historical package producer: Termux run `36575536133`, source
  `1b6180296c5b6c302f8c9bc9e1ed0b1e6f865c80`.

| ABI / release asset | Bytes | Pinned SHA-256 |
| --- | ---: | --- |
| arm64-v8a / `dart_3.13.5_aarch64.deb` | 96044396 | `430f2daab52d5b6b8c08f80a2f12a370f959f671a0943399d15c9f8c01709163` |
| x86_64 / `dart_3.13.5_x86_64.deb` | 137226804 | `5efd7777afcc7697d093f0d4c9cc4a87c8722cebf6c30e6a44a2be5c64be1872` |

The lock selects the `qflistudio-dart` release tag
`native-sdk-inputs-3.13.5`. No asset was downloaded or revalidated here.

The existing hosted pipeline provides a reproducible candidate packaging path:

1. `prepare_sdk.sh:20-30` checks package size/hash, extracts the SDK, repairs
   its platform-library alias and exports SDK data. It packages an existing
   Android SDK; it does not compile the Dart VM from source.
2. `stage.ps1:21-53` identifies every ELF, checks ABI and 16 KiB LOAD
   compatibility, copies it to installed-native payload and records mappings.
   `bin/dartvm` becomes `libqfli_dartvm.so`; other ELF names derive from their
   SDK-relative paths. The full dependency/file list must come from this
   generated inventory, not a guessed one-library list.
3. `stage.ps1:57-80` emits `assets/dart-sdk-<abi>.json` and a non-ELF data ZIP
   beside `jniLibs/<abi>/` under `native/build/android`.
4. `.github/workflows/native-android-sdk.yml:23,39-45,68-106,112` stages both
   ABIs and records package provenance and file checksums. Its receipt states
   `deviceRuntimeVerified: false` at line 91. Artifact retention is 30 days;
   never select a latest or expired artifact as an immutable runtime input.

The app-side precedent passes a fixed entry to the raw VM with
`--disable-dart-dev`, not `dartvm run`: `lib/native_dart_toolchain.dart:62-99`.
The existing full SDK packaging gives useful byte/mapping provenance, but does
not prove PIE-vs-shared classification, complete foreign-package dependencies,
Next-UID execution or JSON parity. Those remain hosted acceptance gates.

## 3. Candidate shared-worker route, not approved

Use one independently pinned standalone Android runtime and one trusted JSON
worker bundle in BOTH JSON product and extension for the Android
validate/format route. The sibling 3.13.5 packages above are a concrete input
candidate, not the Flutter product's current 3.14.0 engine artifacts.

- Build a real NDK PIE action driver that launches only the installed,
  inventoried VM and fixed trusted worker. The request's JSON entry is data,
  never the Dart script or an arbitrary executable path.
- Use the actual `JsonWorkbench` and p4's pure
  `JsonToolchainAdapter.execute(action:, sourceBytes:)` implementation. Their
  dependencies are SDK-only. Start with a fixed source bundle or a Kernel
  compiled by the selected matching SDK; never assume host Flutter 3.14
  Kernel will execute on the 3.13.5 candidate.
- Stage runtime code into the installed native directory. Only declared
  non-ELF worker/data goes through private assets. Use an allowlisted child
  environment and the existing supervisor group, without daemonizing.
- Feed the same generated per-ABI runtime/worker inventory into both APKs and
  route product toolchain validate/format through that worker. Preserve the
  editor's current in-process parser and compare both paths with the pinned
  parity corpus. No new public CLI command is required.
- Adapt p4's `valid`, problems, full formatted bytes and failure classification
  into the frozen action protocol. Preserve `valid=true` on successful parse
  even if formatting exceeds the output bound. Formatted data is an artifact.

This is smaller than creating a custom Flutter embedding or replacing the
parser. It still requires an actual driver, trusted worker protocol, product
route, safe packaging, dependency validation and two-APK device evidence.

## 4. Exact decision and hold

The existing Flutter product and a standalone 3.13.5 runtime are NOT the same
ABI artifacts. The shared-worker proposal would establish artifact equality
only for the new Android validate/format worker routes; the editor would retain
Flutter's 3.14.0 parser runtime. Next must decide whether that scope satisfies
frozen section 2, or publish a reviewed amendment. JSON must not silently treat
same source or parity as same runtime artifacts.

Until that decision and lead approval of immutable runtime inputs, p2 has no
approved runtime build command/output API and p3 holds its module. P4's pure
adapter has no runtime assumption and can proceed independently. Core's green
SHA supplies codecs/receiver integration, not this runtime decision.

## Inspection boundary

Only repository text, immutable source API responses and the requested Git
object read were inspected. No hook, build, test, lint, analysis, install,
package producer or product code ran. No artifact, dependency or SDK was
downloaded. No runtime implementation, dummy driver, unused scaffolding,
temporary file, deletion, Git write or nested agent was created. This research
file is the sole assigned edit. Source evidence is not acceptance evidence.
