# Unsigned package handoff

## 1. Scope and trigger

Apply this contract when changing the OHOS producer, package verifier, artifact
staging, all-six gate or central release manifest. Production signing belongs to
the private release repository. JSON has no approved OHOS AGC profile yet.

## 2. Signatures

- `build_ohos.py --app-dir . --output-dir <RUNNER_TEMP child> --api-level 26
  --flutter-commit <reviewed pin>` builds the HAP and APP with the pinned OHOS
  Flutter SDK. Its `build app` command invokes Hvigor `assembleApp`.
- `finish_platform.py --platform ohos --target ohos-arm64 --signing unsigned
  --package <HAP> --package <APP> --build-facts <JSON>` verifies before staging.
- `ohos_packages.inspect_pair(paths)` requires exactly one `.hap` and one `.app`.
- `all_six_gate.py --root <downloaded artifact root>` requires both packages and
  the existing six installer plus six native input artifact sets.

## 3. Contracts

The producer exports `HAP_PATH`, `APP_PATH`, `OHOS_BUILD_FACTS` and
`OHOS_PACKAGE_DIR`. Keep the product signingConfigs empty. Keep bundleName and
Android applicationId equal to `com.azurekiln.qfli.json`.

The unsigned APP contains one entry HAP. Its bundle/version identity and bytes
must match the separately staged HAP. Reject signed containers, ambiguous
outputs, unsafe member paths, duplicate entries and unexpected nested packages.
Apply the existing qfli_git fingerprint, CA and arm64 ABI checks to the nested
HAP as well as the standalone HAP. An APP extension alone proves no native fact.

Use the same release, arm64, no-Pub and no-codesign options for both Flutter
commands. The pinned Flutter driver generates `DART_DEFINES` even when the
project supplies no user defines. Let the driver forward its complete BuildInfo
to Hvigor. Preserve the hash of the standalone HAP and compare it with the HAP
inside the APP before staging.

Bind producer facts, native verification, BUILD_INFO and SHA256SUMS to the same
commit, run ID, run attempt and package pair. Retain profile, native archive and
Pub lock checks across both build commands. Print both package SHA-256 values
in cloud logs and the step summary so evidence needs no local artifact download.

The fixed schema 1 manifest uses branch `main`, workflow `app-installers.yml`,
Android artifact `installer-android-multiabi` with `files: ["*.apk"]`, and OHOS
artifact `installer-ohos-arm64` with `hap: ["*.hap"]`, `app: ["*.app"]`.
Keep Android release-mode APKs debug-signed or unsigned in this repository.

## 4. Validation and error matrix

| Condition | Required outcome |
| --- | --- |
| Missing or multiple distinct APP outputs | Fail the producer |
| Signed container or configured signing profile | Fail unsigned validation |
| Nested HAP has a different bundle, version or bytes | Fail pair validation |
| Native fingerprint, CA, page alignment or ABI differs | Fail native verification |
| Producer facts identify another commit/run/attempt | Fail staging or all-six |
| Package bytes differ from SHA256SUMS | Fail artifact verification |
| APP absent from the installer artifact | Fail all-six |

## 5. Good, base and bad cases

- Good: Hvigor produces APP from the current unsigned HAP, native verification
  covers both, and all-six validates the exact-run pair and checksums.
- Base: Android publishes release APKs with debug signing and matching manifest
  identity; central signing selects only APKs, excluding the AAB.
- Bad: upload an APP beside a verified HAP without checking its nested payload.

## 6. Tests required

Run `python -m unittest discover -s tool/ci -p 'test_*.py' -v` in the GitHub
verify job. Cover missing/ambiguous/signed packages, bundle/version and byte
mismatches, native ELF/CA/ABI changes, provenance, checksums and manifest drift.
Synthetic fixtures establish helper behavior. A real six-platform PR workflow
must also pass before merge. Keep build/test workflows PR-triggered.

When mutating an outer APP ZIP header in a fixture, locate its EOCD first and
read the central-directory offset from EOCD + 16. Assert the central-header
signature before changing the flag at header + 8. A first-signature search
can select a header inside the stored HAP and corrupt its CRC. Keep the precise
`encrypted-ohos-member` assertion so an unrelated ZIP error cannot pass.

## 7. Wrong versus correct

Wrong: checking only an artifact filename, or interpreting an unsigned package
as a production installation result.

Correct: preserve package bytes and exact-run native evidence through producer,
finalizer, staging and all-six. Keep signing and device acceptance separate.
