# Android JSON toolchain package acceptance

**Status: bounded source design; frozen pending the approved runtime/driver build interface.** This note records package acceptance only. It does not select runtime pins, invent payloads, add module/helper scaffolding, or authorize workflow edits. The frozen authority is Next design revision 1 at `8be1e97651bd7a3ebd64e1ef2018bd5328b8ee5c`, especially §§2, 4 and 13.

## Boundary and build command status

The extension is a separate pure Android application with ID `com.azurekiln.qfli.json.toolchain`. It must package one universal APK with exactly `arm64-v8a` and `x86_64`, a real `libqfli_toolchain.so` PIE for each ABI, the approved runtime inputs, and the required metadata/assets. Do not load extension code in the product process.

**No Gradle invocation is approved yet.** In particular, `:toolchain:assembleRelease` was only a conditional example and is not an integration command. The current Android root applies Flutter configuration through `android/settings.gradle.kts` and `android/app/build.gradle.kts`. The eventual extension build must not require Flutter SDK configuration or evaluate/apply the Flutter Gradle plugin for the extension module. P2 must first resolve the real runtime/driver source, immutable inputs, staging layout and module interface. The lead then approves the exact hosted workflow command and its inputs. Until then, do not create an empty module, payload directories, or workflow wiring.

## Acceptance inputs

The hosted package gate must receive explicit, run-bound inputs:

- Exactly one candidate universal APK produced by the current workflow run.
- Expected application ID `com.azurekiln.qfli.json.toolchain`, owner-declared version matching `[0-9][A-Za-z0-9._-]{0,63}`, and decimal-string `longVersionCode`.
- Source SHA, branch, workflow identity, numeric run ID and attempt.
- Canonical capability-document bytes and digest, with separate Android/OHOS profiles.
- P2-approved runtime source/build revision and per-ABI runtime/worker input digests.
- The declared signing state (`unsigned` or `debug`). No production signing material belongs in this repository.

Missing or unresolved runtime identity is a fail-closed condition, not a value to infer from the product Flutter version or a sibling package.

## APK inspection and rejection cases

Inspect the built APK rather than trusting Gradle configuration or filenames.

1. Require the exact application ID, version and `longVersionCode`.
2. Inspect the merged manifest. Reject every permission, activity, launcher component, service, receiver and provider. Confirm the extension contains no Flutter application code.
3. Require exactly the ABI set `arm64-v8a` and `x86_64`. Each ABI must include `libqfli_toolchain.so` and only the native/runtime inventory declared for that ABI.
4. Parse ELF content to establish actual machine, executable-versus-shared kind, PIE entry/interpreter/properties, dependencies and absence of text relocations. Require every loadable segment to support 16 KiB pages. Do not classify `ET_DYN` alone as a PIE.
5. Check the APK's legacy JNI extraction configuration and run `zipalign -c -P 16 4` against the final APK before upload.
6. Compare installed payload bytes to the manifest's `NativeFile` records, runtime identity/digests, and ABI-specific inventory. Validate the manifest's required driver record, metadata strings, capability profile, canonical capability digest and agreement across all representations.
7. Validate assets and declared archives with bounded ZIP parsing. Reject unsafe paths, duplicate entries/destinations, links, unexpected ELF/data placement, missing/extra inventory members, size/hash mismatch and quota excess. Enforce the frozen §4 ceilings; a package may choose lower limits but may not raise host ceilings.
8. Treat packaging as separate from execution acceptance. A successful APK inspection does not prove foreign native-directory execution or action behavior.

The full §2 manifest and §4 asset/layout rules remain authoritative. The package gate must not weaken them to accommodate an unresolved runtime or module shape.

## Output and same-run receipt

After every package and advertised-action gate passes, stage exactly:

- `packages/qfli-toolchain-json-<version>-android-arm64-x64.apk`
- `toolchain-provenance.json`
- `SHA256SUMS`

The producer publishes one Actions artifact named `qfli-toolchain-json-android`. It contains exactly one APK and the receipt/checksum evidence. Do not upload intermediate runtimes as substitutes for this APK, combine artifacts across runs, or upload the final artifact before gates pass.

The schema-1 provenance receipt follows Next §13.2 and records repository, workflow path, source SHA, branch, run ID/attempt, version, application ID, decimal-string `longVersionCode`, ABI list, APK relative path/size/SHA-256, manifest SHA-256, canonical capability SHA-256, approved runtime revision/digests, and signing state. `SHA256SUMS` covers the APK and provenance file. Acceptance binds every value to the same hosted workflow run and attempt.

## Required hosted package cases

- Good: one APK, exact identity/version, exactly two ABI payload sets, correct PIEs and runtime provenance, canonical capabilities/manifest, every asset hash valid, 16 KiB-compatible ELF loads and successful ZIP alignment.
- Missing/duplicate APK; absent ABI/driver; unexpected third ABI; wrong machine; shared library substituted for PIE; invalid entry/interpreter; text relocation; unsupported dependency; insufficient load alignment; or APK alignment failure.
- Permission/component introduced by a merged dependency; unexpected Flutter or dex payload; wrong package/version/manifest identity.
- Missing/extra native or asset file; altered digest/size; duplicate/unsafe path; ZIP link/encryption; nested ELF in data; quota overflow; malformed/noncanonical capability document; metadata/profile disagreement.
- Missing runtime pin, mismatched per-ABI runtime digest, stale run/attempt/source SHA, incorrect provenance or checksum coverage.
- A separately hosted two-APK test must launch the installed extension PIE from Next's process and assert Next UID, extension native directory, loaded dependencies, I/O and cancellation. It must cover API 29+ and a real 16 KiB-page x86_64 emulator. Shell-only execution, `canExecute`, or packaging success does not satisfy this gate.

## Workflow integration handoff

The exact command, output path, Gradle project boundary, runtime staging inputs, and acceptance-helper CLI remain **unresolved** until P2 publishes the approved runtime/driver interface and the lead approves integration. The known environment is GitHub-hosted Android CI with Java 17, Android platform 36/build-tools 36.0.0, NDK `28.2.13676358`, and CMake `3.22.1` from `.github/workflows/app-installers.yml`; these provisioned values do not themselves select the extension's runtime or Gradle invocation.

No Android module/helper scaffolding or workflow edits are authorized by this note. Package availability stays false until the immutable runtime interface, hosted package gates and Next-UID execution gate pass.
