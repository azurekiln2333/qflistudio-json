# Unsigned package handoff

## 1. Scope and trigger

Apply this contract when changing the OHOS producer, package verifier, artifact
staging, all-six gate or central release manifest. Production signing belongs to
the private release repository. JSON has no approved OHOS AGC profile yet.

## 2. Signatures

- `build_ohos.py --app-dir . --output-dir <RUNNER_TEMP child> --api-level 26
  --flutter-commit <reviewed pin>` runs the producer described in §3 and exports
  the validated staged package paths and build facts.
- `finish_platform.py --platform ohos --target ohos-arm64 --signing unsigned
  --package <HAP> --package <APP> --build-facts <JSON>` verifies before staging.
- `ohos_packages.inspect_pair(paths)` requires exactly one `.hap` and one `.app`.
- `all_six_gate.py --root <downloaded artifact root>` requires both packages and
  the existing six installer plus six native input artifact sets.

## 3. Contracts

The producer exports `HAP_PATH`, `APP_PATH`, `OHOS_BUILD_FACTS` and
`OHOS_PACKAGE_DIR`. Keep product `signingConfigs` empty. Keep bundleName and
Android applicationId equal to `com.azurekiln.qfli.json`.

Run one `flutter build app --release --target-platform ohos-arm64 --no-pub
--no-codesign` command from the app root with pinned OHOS Flutter
`adaf911c35c9136a7d18fc424d714c9ec7724e60`. Its Flutter driver invokes Hvigor
`assembleApp` and generates Dart defines even when the project supplies no user
defines. Pinned source evidence is `packages/flutter_tools/lib/src/commands/build_app.dart`
(blob `f271dfe1745faa4b46a6dd2985ab2397f0be375a`),
`packages/flutter_tools/lib/src/runner/flutter_command.dart`
(blob `060fbddd3ff27060041e7b1ea450327251f9628b`), and
`packages/flutter_tools/lib/src/ohos/hvigor.dart`
(blob `210400fc1256af7c048b25f5c5c7ebb5573502d7`).

The APP is the only package-build source and must contain one unique entry HAP.
Extract its exact bytes and stage them as the standalone HAP beside the original
APP. Do not run a separate HAP build, synthesize packages, use a previous-build
hash or accept packages from another run. Verify both unsigned containers,
metadata, bundle/version identity, native fingerprint, CA and arm64 ABI. Reject
ambiguous, unsafe, duplicate or unexpected nested members. An APP extension
alone proves no native fact.

Bind producer facts, native verification, BUILD_INFO and SHA256SUMS to the same
commit, run ID, run attempt and package pair. Retain profile, native archive and
Pub lock checks before and after the APP build. Print both package SHA-256 values
in cloud logs and the step summary so evidence needs no local artifact download.

The fixed schema 1 manifest uses branch `main`, workflow `app-installers.yml`,
Android artifact `installer-android-multiabi` with `files: ["*.apk"]`, and OHOS
artifact `installer-ohos-arm64` with `hap: ["*.hap"]`, `app: ["*.app"]`.
Keep Android release-mode APKs debug-signed or unsigned in this repository.

## 4. Validation and error matrix

| Condition | Required outcome |
| --- | --- |
| Missing or ambiguous current-run unsigned APP or unique entry HAP | Fail the producer |
| Synthetic package containers or a package from another build | Fail package acceptance |
| Signed container or configured signing profile | Fail unsigned validation |
| Extracted HAP bytes differ from the APP's unique entry HAP | Fail pair validation |
| Nested HAP has a different bundle or version identity | Fail pair validation |
| Native fingerprint, CA, page alignment or ABI differs | Fail native verification |
| Producer facts identify another commit/run/attempt | Fail staging or all-six |
| Package bytes differ from SHA256SUMS | Fail artifact verification |
| APP absent from the installer artifact | Fail all-six |

## 5. Good, base and bad cases

- Good: the pinned Flutter driver builds one genuine unsigned APP from the
  current run. The producer extracts its unique entry HAP byte-for-byte, then
  native verification, staging and all-six validate the exact-run pair and
  checksums.
- Base: Android publishes release APKs with debug signing and matching manifest
  identity; central signing selects only APKs, excluding the AAB.
- Bad: compile a second HAP and require its hash to match the APP's embedded
  HAP, synthesize package containers, reuse a previous-run package, or skip
  native verification.

## 6. Tests required

Run `python -m unittest discover -s tool/ci -p 'test_*.py' -v` in the GitHub
verify job. Cover missing/ambiguous/signed packages, bundle/version and byte
mismatches, native ELF/CA/ABI changes, provenance, checksums and manifest drift.
Synthetic fixtures may test parser and gate behavior only; they do not replace
the genuine current-run APP or its extracted HAP. Acceptance also requires a
real six-platform PR workflow to stage the pair and pass native verification
and all-six before merge.

When mutating an outer APP ZIP header in a fixture, locate its EOCD first and
read the central-directory offset from EOCD + 16. Assert the central-header
signature before changing the flag at header + 8. A first-signature search
can select a header inside the stored HAP and corrupt its CRC. Keep the precise
`encrypted-ohos-member` assertion so an unrelated ZIP error cannot pass.

## 7. Wrong versus correct

Wrong: checking only an artifact filename, or interpreting an unsigned package
as a production installation result.

Correct: build one genuine unsigned APP with the pinned Flutter driver, extract
its unique entry HAP bytes exactly, and preserve metadata, native and exact-run
evidence through producer, finalizer, staging and all-six. Keep signing and
device acceptance separate.
