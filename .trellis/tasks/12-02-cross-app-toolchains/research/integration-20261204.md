# JSON integration evidence — 2026-12-04

The task remains in progress on `feat/cross-app-toolchains`, PR 2.
Next revision 1 amendment 5 remains the authority:
`67b384e0be946af43796852ceb920f15ee0b5c42`.
This record supersedes earlier pending-status statements only where an exact
receipt below supplies newer evidence. Historical failures keep their status.

## Accepted Core source and JSON consumer pin

The accepted Core implementation is merge
`97cad7ed134f6f9f3f1dae00a1a4a51586b4a524`, not its receipt commit.
The lead read the exact receipt at
`0fff0893c8faee2d2a6f72d5c703d5d9acdbe74a`, path
`.trellis/tasks/12-03-cross-app-toolchains/research/accepted-merge-receipt.md`,
blob `2adbaa469ba2178c3a903ff133572d4a7ddf1ad5`.
The API guide was read from the accepted implementation object.

The receipt reports Core run `47254204593`, attempt 1, success in all nine
jobs, including genuine ArkTS job `144777261962`. Consumer run `47254204633`,
attempt 1, succeeded in both official-Flutter and OHOS jobs. Receiver sync
digest is `075d71ab737c731414a804c094583484210efeb0ddd045df2e9f045a68c497de`.
Compiler staging digest is
`fb1537c447835a96bb7095f599299727ad903556eb969726662a2c0e35405909`.
These accept shared source, synchronization, compiler and consumer checks.
They do not establish JSON device execution, signing or release promotion.

JSON commit `13136e0` updates all eleven active Core pins and guards together.
Core pubspec, lock, vendor trees, native Git dependency and compatibility
preparation source are unchanged between the previous and accepted pins.
JSON retains its existing locks and SDK identities for hosted enforcement.
The dormant legacy patcher remains dormant. Do not chain it with Core's
`prepare_flutter_core.py`.

The pin update does not wire the new APIs by itself. Remaining consumers are
the canonical capability producer, captured-content product formatter,
common JSON tool override and authenticated OHOS receiver. Core producer
output and its 64-byte lowercase hexadecimal digest have no terminal LF.

## Exact JSON cloud observations

| Source | Runs and observed outcome |
| --- | --- |
| `7236efec4eadb4b69ac1f0e694f6723f14053de6` | Runtime `47290653715` and installers `47290653684` failed. Manifest fixture compared sorted actual native filenames with unsorted expected names. Python 3.13 also adopted a ZIP Unicode extra-field alternate name before the comparator fixture could read it. |
| `17be0260e3bac11e1453692e457ccffcdaa4a0ce` | Runtime `47296710073` and installers `47296710076` failed. The native filename assertion remained pending. |
| `1895bea2ddae6f5039196043a17f44fd496e82a3` | Runtime `47300554798`: native driver `144930731986`, manifest/canonical/comparator `144930732375` and runtime producer `144930732474` succeeded. Stage job `144931378370` built both Android driver ABIs and acquired locked inputs, then failed during runtime staging. Package evidence did not run. |
| `1895bea2ddae6f5039196043a17f44fd496e82a3` | Installers `47300554592`: Python checks passed. Flutter analyzer reported 24 nonfatal infos. Flutter tests reported 275 passes and three document-page failures. Platform packaging remained blocked. |

The three widget failures are deadline cleanup/HOLD, independent structure
navigation/key sort, and read-only validation. Their source owner is correcting
the exact hosted failures. No local test, analyzer, lint, build or artifact
download was used for these integration changes.

## Committed repairs and pending review

- `980b48c`: align manifest inventories and coherent synthetic native fixtures.
- `72f42da`: preserve only the product's declared Git native-library exceptions
  while retaining the extension's closed inventory.
- `7236efe`: align checkout paths, pinned Gradle setup and same-stage product
  comparison in the runtime workflow.
- `4ecd06e`: keep Unicode ZIP fixture names stable across Python versions.
- `17be026`: export the universal APK through AGP's `SingleArtifact.APK` and
  `BuiltArtifactsLoader`. Disable Kotlin and BuildConfig for the native/data
  container. Copy the complete original APK without changing signing bytes.
- `1895bea`: fix ZIP32 offsets and compiled AXML typed values, retain the
  application label, require explicit `hasCode=false`, and exercise the actual
  package inspector with synthetic binary manifests and aligned ZIPs.
- `13136e0`: pin accepted Core source consistently.

The supported extension task is `:extension:exportToolchainRelease`. Its
output is under `extension/build/outputs/qfli-toolchain/release/` with the
frozen universal filename. Hosted AGP compilation and actual package inspection
are still pending because runtime staging has not succeeded.

Source review identified a follow-up ZIP32 descriptor gap: bit-3 local-header
placeholders alone do not validate trailing descriptor CRC, sizes or overlap.
That bounded follow-up remains separately owned, together with focused AXML
typed-value tests. It is not covered by the green predecessor job.

## Product support-range conflict

The normal Android product still emits three split APKs and an AAB, including
armv7, with minimum API 24. Its Gradle shared-runtime switch defaults to false.
Current Dart dispatch selects the shared route on every Android process, while
the native host requires API 29 and a 64-bit process. The runtime evidence job
enables staging for an additional arm64+x64 universal product APK only.

The lead reported this concrete conflict to Next root before changing routes.
An explicit legacy-product scope decision or reviewed runtime coverage for
the existing support range is required. Do not remove existing ABIs or actions,
silently use the editor parser for a failed shared operation, or infer coverage
of distributed split APKs/AAB from a separate universal comparison.

## Still-open external gates

The latest owner receipt identifies Next main
`5fd42d5127c22d735603470436127cfd6da31e37`, independently read at
`2026-12-04T06:34:40Z`. It reports no accepted Next-UID harness, uploader,
verifier, attestation implementation or actual API-29/16-KiB two-APK run.
Gate contract blob `63d5e5dc721ffe712c5d24d4488fe153bf89f51d` remains
implementation-pending.

Preserved-runtime proposal `4cf1bf89cffdf225991caa85f727578e7d1ab2ba`, blob
`14c8251811b6a9632dd803ebe7154cf644d5d4b2`, has not become an amendment.
A5 source-build-only provenance remains in force. Acquisition, matching
hashes and byte-identical packaging do not establish an accepted same-attempt
VM build or authenticated runtime-build receipt. Release qualification and
platform availability remain unaccepted.
