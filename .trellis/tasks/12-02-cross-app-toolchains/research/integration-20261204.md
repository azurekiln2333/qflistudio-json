# JSON integration evidence — 2026-12-04

The task remains in progress on `feat/cross-app-toolchains`, PR 2.
Next revision 1 amendment 6 is the current authority:
`b3c53351fd01cc3dd6996aa910e9bbbaa302098d`.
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

The pin update does not wire the new APIs by itself. Commit `8b10b15`
wires the canonical capability producer. The captured-content product
formatter, common JSON tool override and authenticated OHOS receiver remain
pending. Core producer output and its 64-byte lowercase hexadecimal digest
have no terminal LF.

Core later archived the receipt in docs-only commit
`d45a0415cc66f6a1a6b455c81235efbbeb464103`, path
`.trellis/tasks/archive/2026-12/12-03-cross-app-toolchains/research/accepted-merge-receipt.md`,
blob `5da314cd7c215c78ec9eb5e05e557833b28ea54f`. The lead resolved and read
this exact object. The accepted implementation remains `97cad7ed`; the archive
commit and its documentation CI do not replace implementation acceptance.

## Exact JSON cloud observations

| Source | Runs and observed outcome |
| --- | --- |
| `7236efec4eadb4b69ac1f0e694f6723f14053de6` | Runtime `47290653715` and installers `47290653684` failed. Manifest fixture compared sorted actual native filenames with unsorted expected names. Python 3.13 also adopted a ZIP Unicode extra-field alternate name before the comparator fixture could read it. |
| `17be0260e3bac11e1453692e457ccffcdaa4a0ce` | Runtime `47296710073` and installers `47296710076` failed. The native filename assertion remained pending. |
| `1895bea2ddae6f5039196043a17f44fd496e82a3` | Runtime `47300554798`: native driver `144930731986`, manifest/canonical/comparator `144930732375` and runtime producer `144930732474` succeeded. Stage job `144931378370` built both Android driver ABIs and acquired locked inputs, then failed during runtime staging. Package evidence did not run. |
| `1895bea2ddae6f5039196043a17f44fd496e82a3` | Installers `47300554592`: Python checks passed. Flutter analyzer reported 24 nonfatal infos. Flutter tests reported 275 passes and three document-page failures. Platform packaging remained blocked. |

At `43d266be44e049074d2fa8cf8fcf748c7e803131`, installers run `47308025123`
reported 277 passes and one document deadline cleanup/HOLD failure. The
structure-navigation and read-only fixtures passed after `0baa579`.
The timer-zone fixture change `fb233de0a4429e36cdd8a90f761ce6ef175396b8`
did not resolve the remaining deadline failure: run `47313980407`, verify
job `144977613816`, still timed out waiting for the cancellation channel
request. Its zone-parent assertions passed. The previous zone explanation is
therefore insufficient; callback execution and the cancellation chain need
separate evidence. No local validation was used.

At `8b10b15abad4b20812942b12174bfb0367a94134`, runtime run `47315519145`
passed driver job `144981422513`, runtime producer job `144981423108`, and
manifest/canonical/comparator job `144981422935`. The latter invokes the real
accepted Core producer and check mode. Stage job `144981907110` failed, and
package evidence remained skipped. Installers run `47315519197` also failed;
no complete exact-head or platform-package acceptance is claimed.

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

Commit `43d266b` closes the ZIP32 descriptor gap with complete CRC/size and
overlap checks, including signed and unsigned descriptors and a CRC equal to
the optional signature. Its focused AXML and descriptor regressions passed
in the later manifest job above.

Commit `8b10b15` requires the original Core canonical capability file and its
exact 64-byte lowercase digest. The generator checks the original bytes,
independent canonicalization and source agreement before copying them. Missing
or invalid Core files never select a Python production fallback. The workflow
transfers the pair under a run/attempt-specific artifact name, keeps it outside
APK assets, covers it in the final staging receipt and checksums, and performs
Core check-only verification before package builds. The three-file source
handoff passed an independent review by P2 before the lead committed it.

Commit `e35f262a6e58f4b87ca6eca1871fc6317bef92d7` adds bounded relative ELF
diagnostics without changing acceptance. Runtime run `47313400285` identifies
the rejected member as `arm64-v8a` SDK `bin/dart`, with `eType=3`, interpreter
`/system/bin/linker64`, and `df1Pie=false`. Run `47315519145` repeats that
observation. Upstream Termux producer run `36575536133`, job `109430068747`,
logs the cleaner replacing flags `134217729` with `1` for `bin/dart` and
`bin/dartvm`, removing `DF_1_PIE`. This explains the input mismatch but does
not authorize weakening the classifier, modifying acquired bytes or claiming
an accepted runtime build. A source-build route is under review.

## Android host and ordinary package results

At `3fcd777c9ce012505b92758a066f7be684f7d41a`, installers run `47336667225`
passed verification (`145053685811`), all six platform jobs and the final
package/native gate (`145065323144`). Android packaging job `145055233486`
and OHOS packaging job `145055233295` both succeeded. The PR did not publish
a release. This run covers the ordinary products.

Runtime run `47336667814` at the same source passed the Android host job
`145053687040`. Gradle logged `:app:testDebugUnitTest` and `BUILD SUCCESSFUL`.
The Gradle `File` import in `1de9de3` fixed configuration. The public Android
`Os.remove` call in `3fcd777` cleared the Kotlin compiler errors from
`47328655055` while retaining the existing ownership check and recursion.
Driver `145053687188`, manifest `145053686990` and producer `145053686624`
also passed. Stage `145057090431` rejected `arm64-v8a` SDK `bin/dart` with
`df1Pie=false`. The product/extension package job was skipped. See the
[source-build investigation](android-source-build.md) for the recipe and
pre-cleaner export boundaries.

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

The lead read and acknowledged Next proposal
`a5d582cb9934c854889e1ece2864e917d238c017`,
`research/json-product-support-amendment-proposal.md`, blob
`aab7a9bd7db406686f4e5562be9a090ced1ac81f`, and its independent review blob
`5e3c4ba22ec0896712be1103076ab5db35e7e76d`. The proposal bounds legacy
product execution to API 24-28 or an actual 32-bit ARMv7 process. Supported
API-29+ ARM64/x86_64 processes remain on the shared path, without retries
through the local parser. It retains ordinary split/AAB evidence and each
surface's existing input/output limits. In particular, 2 Mi UTF-16 text is
not interchangeable with the current adapter's 2 MiB UTF-8 admission. The
proposal does not resolve that implementation gap or change cross-app limits.
Next subsequently adopted the product applicability rule in amendment 6,
commit `b3c53351fd01cc3dd6996aa910e9bbbaa302098d`. The exact design,
implementation plan and freeze receipt blobs are respectively
`8d87159148ffc43ff8a2d9e93023e868bcd394f1`,
`88575bbfaa3d04c2020fc71dec1141a6c0ca446d` and
`eb6dbb709275c87c5fcb6392c9c5f7c52b7e25aa`. The supplementary owner receipt
is `b91bb35453c80ff8230e06beace015b331564306`, blob
`8b1c0303077b861d245f04c0b4e5f0b79eefcc40`. The lead checked these Git
objects and acknowledged them to Next. A47 requires actual process and
installed ABI evidence, equality for the ordinary split/AAB deliveries and
preservation of each surface's accepted inputs and results. The separate
owner designs for inherited Core Format and the common JSON card remain open.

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
