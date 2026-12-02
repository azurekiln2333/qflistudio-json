# Packaging implementation boundary

## Authorization and source findings

The lead activated this task on 2026-12-02. The user approved execution of the
source rollout PRD sections 0, 1 and 2 through next commit
`b0cd70cc0a6a08c437032249c9b1980d25a6b089`.

The smallest gap is the missing unsigned APP beside the existing unsigned HAP.
The behavior belongs in the producer, native consumer, finalizer, artifact
stager and all-six gate, not in the upload step alone.

Initial source evidence:

- `tool/ci/build_ohos.py:198` builds only HAP. Lines 274-282 copy/checksum/export
  only HAP. Existing fresh-window, profile, SDK/core/native archive and lock
  checks must remain.
- `tool/ci/native_dependencies.py:381` accepts HAP but not APP. Lines 446-456
  require root `libs/<abi>/libqfli_git.so` and pinned native fingerprints.
- `tool/ci/finish_platform.py:26` verifies/stages explicit package paths but
  does not stage producer build facts.
- `tool/ci/stage_artifact.py:45` records generic exact-run provenance and
  checksums. It does not bind a pair of OHOS containers.
- `tool/ci/all_six_gate.py:17` requires only the HAP for OHOS.
- `android/app/build.gradle.kts:20` sets applicationId to
  `com.azurekiln.qfli.json`. The release build uses the debug signing config.
- `ohos/AppScope/app.json5:3` retains bundleName `com.azurekiln.qfli.json`.
  `ohos/build-profile.json5:5` already has empty signingConfigs.
- `app-installers.yml` already has a main-targeted pull_request trigger.
  Its installer names are `installer-android-multiabi` and
  `installer-ohos-arm64`, with package files at each artifact root.

## Exact files and contracts

- `.github/workflows/app-installers.yml`: run Python packaging regressions in
  the PR verification job; build and finalize both OHOS containers; retain
  bounded logs and every existing package/native/product check. Chinese docs
  lint will use `docs/README.zh-CN.md` and `docs/README.zh-TW.md` with the
  coordinated README relocation.
- `.github/release-artifacts.json` (new): fixed schema 1/main contract from the
  approved source plan. Both workflow values are `app-installers.yml`; artifact
  values and application identifiers use the actual source identities above.
- `tool/ci/ohos_packages.py` (new): bounded read-only unsigned ZIP, package
  selection, compiled identity and HAP/APP pair checks shared by gates.
- `tool/ci/build_ohos.py`: from the app root, run one pinned Flutter
  `flutter build app --release --target-platform ohos-arm64 --no-pub
  --no-codesign`. Hvigor `assembleApp` emits the unsigned APP. Extract its
  unique genuine entry HAP unchanged and stage those exact bytes beside the
  original APP. Do not run a second HAP build or use synthetic containers as
  output.
- `tool/ci/native_dependencies.py`: inspect the APP's single nested HAP with
  the existing native fingerprint/CA/ABI checks. Bind its exact bytes and
  bundle/version identity to the standalone HAP extracted from that APP.
- `tool/ci/finish_platform.py`: require both OHOS package types, stage producer
  facts only after pair/native/lock verification.
- `tool/ci/stage_artifact.py`: record the unsigned pair, package hashes and
  nested relationship in BUILD_INFO; retain complete SHA256SUMS coverage.
- `tool/ci/all_six_gate.py`: require exactly one HAP and APP, recheck checksums,
  exact-run producer/native evidence, identities and nested byte equality.
- `tool/ci/publish_release.py`: describe both unsigned OHOS containers without
  changing release policy or immutable-publication behavior.
- `tool/ci/test_packaging.py` (new): cloud-only standard-library regressions.

No shared-core edits, SDK/native pin changes, product behavior changes, signing
keys, icon edits, dependency updates, unrelated helper refactors or OHOS profile
changes belong in this boundary. There is no behavior-preserving refactor.

`resolve-lock.yml` stays workflow_dispatch-only. It regenerates dependency locks
for manual review; it is not a build/test workflow. PR validation continues to
use the enforced committed locks in `app-installers.yml`, without automatic
lock regeneration. The lead approved this scope.

## Validation strategy

Local work is source/text/Git inspection only. No local tests, lint, compileall,
builds, package commands, dependency resolution or SDK operations run.

GitHub verify executes Python regressions for unsigned APP candidate ambiguity,
signed outer/nested containers, unsafe/duplicate/encrypted members, wrong nested
bundle/version, extracted HAP byte mismatch, absent APP, fingerprint/CA/arm64
enforcement, staging/provenance/checksum binding and the fixed release manifest
contract. Synthetic fixtures test helper behavior only; they do not claim a real
package build or device validation.

The package producer runs one pinned Flutter `build app` command. The emitted
unsigned APP is the only package-build source. Extract its unique genuine entry
HAP unchanged and stage those bytes with the original APP. Do not run a separate
HAP compilation, synthesize package containers or compare against an earlier
build. The full PR job must build one genuine current-run APP, extract its unique
genuine entry HAP unchanged, stage both packages, verify their metadata and native
evidence, and pass staging checksums and the full all-six gate for the exact
run/commit.

## Source handoff: READY, frozen (2026-12-02)

The assigned producer, nested native consumer, finalizer, stager, all-six,
release description, manifest and regression source have been reviewed. The
worker resumed only the assigned uncommitted packaging files. No local build,
test, lint, analysis, dependency installation, SDK execution or package download
was run. No Git mutation or nested agent was used. The lead owns all commits,
pushes and cloud validation.

The final source follow-up closes the lead's early-staging finding:

- Shared `validate_native_evidence` requires repository, target, phase, status,
  commit, run ID and run attempt before the stager creates its output directory.
  It binds the two package rows and compares the nested HAP native record with
  the standalone HAP extracted byte-for-byte from that APP, excluding only their
  different source paths.
- All-six reuses the native evidence gate and requires equality between the
  installer artifact's `native-verify.json` and the native artifact's
  `verify.json`. Both files remain covered by their artifact checksums.
- Producer facts require the reviewed single Flutter APP command, unchanged
  profile hashes, product profile anchor, successful exit code, extracted HAP
  and original APP, and exact source/run identity.
- The prior frozen source snapshot had 17 cloud-only unittest methods that
  constructed ZIP/signing-footer/ELF fixtures and exercised package, native,
  staging, checksum and all-six helper paths. Those synthetic fixtures tested
  helper behavior only; they were not production packages or device acceptance.
  The later run recorded below reports 30 packaging tests.

The source diff preserves the approved core, Flutter/OHOS Flutter, SDK, Node,
Android and native input pins. The fixed manifest retains the actual Android
application ID and OHOS bundle name. No signing profile or product file changed.
The source follow-up stays within the existing unsigned handoff spec; no new
contract outside this task is introduced. p5 reports no unresolved confirmed
packaging source defect in the final reviewed snapshot.

### Remaining integration and acceptance gates

1. The lead must record cloud acceptance for the single APP-build policy at
   one immutable source SHA. Run the packaging regressions and the real pinned
   Flutter `build app` command. Extract the genuine nested HAP, stage the exact
   bytes beside the APP, verify both package metadata and native fingerprints,
   then pass checksums and all-six for the same run/commit. Record test results,
   source SHA, run ID/attempt, job conclusions and package hashes. Run
   `46818428345` passed its tests but failed the prior separate-HAP hash policy.
   It does not pass this revised acceptance gate.
2. The historical run `46735396033` at `3789e95` used the old HAP-only workflow
   and failed after iOS cancellation and the all-six prerequisite failure. It
   does not validate APP and is not APP success evidence.

### CI fixture follow-up: READY, frozen

Run `46792501759`, job `143158302425`, tested source `f0c0555901ce7ee3e515e0bf44b01c2e1f4d070c`.
Sixteen of 17 packaging unittest methods passed. The remaining encrypted-member
fixture raised `BadZipFile: Bad CRC-32 for file 'entry-default.hap'` before it
reached the expected rejection. This was a fixture bug, not a production-check
failure: the outer APP's first `PK\\x01\\x02` search matched a central-directory
signature embedded inside the stored nested HAP, then changed those HAP bytes.

The fixture now locates the outer APP EOCD with `rfind(PK\\x05\\x06)`, reads the
outer central-directory offset from that EOCD, asserts the signature at that
offset, and flips the encryption flag in that entry's actual header. It retains
the exact `encrypted-ohos-member` assertion. Production validation is unchanged.
No local test, lint, build, install, package or download ran. No Git mutation ran.

### CI producer-input follow-up: historical two-build result and current policy

At source `90ec251606e2f313f94dbbade3191b1ed6966a5f`, GitHub Actions run
`46818428345` split test and build evidence across jobs. Verify job
`143245787128` recorded 30 packaging tests and 124 Flutter tests passing. Build
job `143247453266` recorded a 15.3-second `assembleApp` execution, then failed
the old policy that required a separate HAP build to match the APP's entry HAP.

The separately built HAP had SHA-256
`e842647d536c2b2d847ae6e6739991d0d8c3d716a139b5615ffdc3ed0bdb13cb`. The build
log printed SHA-256
`bd941aa533cd82511a287f14d83f1e7de6ddea4c6a51fd3ee5961165b4118cb4` for a HAP
candidate at `ohos/entry/build/default/outputs/default/app/entry-default.hap`
and for the canonical module output. Both candidates measured 45,930,162 bytes.
The candidate hash was logged before policy selection failed. The producer did
not inspect the APP ZIP, so that hash is not a verified hash of the HAP stored
inside the APP. The old comparison policy failed; these values are historical
output evidence, not current inputs or acceptance hashes.

### Current producer policy: one APP build and its authentic nested HAP

Build one APP with the pinned Flutter OHOS driver from the app root:

```text
flutter build app --release --target-platform ohos-arm64 --no-pub --no-codesign
```

The pinned Flutter revision is `adaf911c35c9136a7d18fc424d714c9ec7724e60`.
Source evidence: `build_app.dart` blob
`f271dfe1745faa4b46a6dd2985ab2397f0be375a` defines the APP build command;
`flutter_command.dart` blob `060fbddd3ff27060041e7b1ea450327251f9628b`
generates Dart defines even without project-defined values; and `hvigor.dart`
blob `210400fc1256af7c048b25f5c5c7ebb5573502d7` invokes Hvigor
`assembleApp` and forwards Flutter build inputs.

Treat the APP emitted by that command as the only package-build source. Select
its unique authentic unsigned entry HAP, extract the exact stored bytes without
modifying or rebuilding the container, and stage those bytes as the standalone
HAP beside the original APP. Do not build HAP separately. Do not synthesize a
HAP or APP, reuse a package from another run, or require equality with a
previous-build HAP hash.

Inspect the extracted HAP and original APP. Verify unsigned status, nested
package uniqueness, metadata, bundle/version identity, native fingerprint, CA
and arm64 ABI. Bind both files, producer evidence, native verification, staged
checksums, commit, run ID and attempt. The all-six gate must validate the same
pair and exact-run evidence. Keep signingConfigs empty. A real current-run APP,
its extracted HAP and every native/all-six gate are required for acceptance.

The recorded 30 packaging and 124 Flutter test passes belong to verify job
`143245787128`. Build job `143247453266` produced the HAP candidate logs and
15.3-second `assembleApp` duration, then failed the old separate-HAP hash
policy. Its `bd941aa533cd82511a287f14d83f1e7de6ddea4c6a51fd3ee5961165b4118cb4`
hash is a logged output-candidate hash, not an inspected APP member hash. The
run does not establish acceptance of the revised single-build policy or its
native and all-six gates. Record those only from a later successful cloud run.
