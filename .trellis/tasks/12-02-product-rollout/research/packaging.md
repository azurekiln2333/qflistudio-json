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
- `tool/ci/build_ohos.py`: run `flutter build hap` and `flutter build app` from
  the app root with identical `--release --target-platform ohos-arm64 --no-pub
  --no-codesign` options. The pinned Flutter driver invokes Hvigor
  `assembleApp` for APP. Capture the HAP path and hash before APP assembly;
  reject stale, signed or byte-divergent aliases; inspect and export the
  unsigned pair, commands and hashes as producer evidence.
- `tool/ci/native_dependencies.py`: inspect the APP's single nested HAP with
  the existing native fingerprint/CA/ABI checks. Bind its exact HAP bytes and
  bundle/version identity to the separately verified current HAP.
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
bundle/version, HAP byte mismatch, absent APP, fingerprint/CA/arm64 enforcement,
staging/provenance/checksum binding and the fixed release manifest contract.
Synthetic fixtures do not claim a real package build or device validation.

PR build jobs must produce actual unsigned HAP and APP through Flutter/Hvigor.
All-six must require both plus the existing twelve package/native sets and
exact run/commit identity. Keep artifacts on GitHub; inspect only gh metadata
and logs. The lead records immutable source SHAs, run IDs, job conclusions and
package hashes after cloud validation and serializes commits/pushes.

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
  the separately verified HAP, excluding only their different source paths.
- All-six reuses the native evidence gate and requires equality between the
  installer artifact's `native-verify.json` and the native artifact's
  `verify.json`. Both files remain covered by their artifact checksums.
- Producer facts require the reviewed Flutter HAP and APP command sequences,
  both unchanged profile hashes, the product profile anchor, successful integer
  exit codes, the current pair and the exact source/run identity.
- The 17 cloud-only unittest methods construct actual ZIP/signing-footer/ELF
  bytes. They execute the real pair, native parser, stager, checksum and OHOS
  all-six helper paths. Environment/argv are patched; package/native parsers
  are not mocked. Negative cases cover stale native headers, nested native
  record drift, incomplete package rows and installer/native evidence drift.
  These generated fixtures are synthetic, not production packages or device
  acceptance evidence.

The source diff preserves the approved core, Flutter/OHOS Flutter, SDK, Node,
Android and native input pins. The fixed manifest retains the actual Android
application ID and OHOS bundle name. No signing profile or product file changed.
The source follow-up stays within the existing unsigned handoff spec; no new
contract outside this task is introduced. p5 reports no unresolved confirmed
packaging source defect in the final reviewed snapshot.

### Remaining integration and acceptance gates

1. The lead must integrate `docs/README.zh-CN.md` and `docs/README.zh-TW.md`
   before pushing the workflow change that lints those paths. README ownership
   remains with p4/lead; the packaging worker does not edit those documents.
2. The lead must record success for cloud unittest at the exact new source SHA.
   Command: `python -m unittest discover -s tool/ci -p 'test_*.py' -v`.
3. The same reviewed source must produce the real unsigned APP through Hvigor
   `assembleApp`, preserve the Flutter HAP bytes and pass pair/native verification,
   staging checksums and the all-six gate in the PR workflow. Record both package
   hashes from cloud logs/summary, the immutable source SHA, run ID, attempt and
   job conclusions. No cloud pass is claimed by this source handoff.
4. Per lead/p5's supplied review, run `46735396033` at `3789e95` used the old
   HAP-only workflow and failed after iOS cancellation and the all-six prerequisite
   failure. It does not validate APP and must not be cited as APP success.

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

### CI producer-input follow-up: pinned Flutter driver; cloud validation pending

Historical failure: run `46794790759`, job `143171445085`, at source
`06a6d57babdca8daa37d804a6a8de2b998144f9a`, shows `PackageHap` and
`CompileArkTS` under bare `assembleApp`. That task completed before the
producer failed with `unexpected-hap-output-name`. The log does not record
the unexpected alias names or contents. It does not validate the revised
Flutter-driven invocation or establish an accepted HAP/APP pair.

The pinned OHOS Flutter revision is `adaf911c35c9136a7d18fc424d714c9ec7724e60`.
Run both package commands from the app root, using identical release inputs:

```text
flutter build hap --release --target-platform ohos-arm64 --no-pub --no-codesign
flutter build app --release --target-platform ohos-arm64 --no-pub --no-codesign
```

The pinned Flutter source explains why both stages use the driver rather than
calling `hvigorw` directly:

- `packages/flutter_tools/lib/src/commands/build_app.dart`, blob
  `f271dfe1745faa4b46a6dd2985ab2397f0be375a`, defines the APP build entry and
  forwards the common build inputs.
- `packages/flutter_tools/lib/src/runner/flutter_command.dart`, blob
  `060fbddd3ff27060041e7b1ea450327251f9628b`, generates Dart defines even when
  the project supplies no user defines.
- `packages/flutter_tools/lib/src/ohos/hvigor.dart`, blob
  `210400fc1256af7c048b25f5c5c7ebb5573502d7`, invokes Hvigor `assembleApp` and
  forwards Flutter target/platform and BuildInfo values.

A fixed five-property list does not describe the full APP invocation. The
Flutter driver supplies generated inputs as well as explicit build options.
The earlier direct-Hvigor proposal cited `qflistudio-web`
`84fb4a1aa9b59b5e9900875f47d4bcf2afeb2e05` and `qflistudio-python`
`f606246585f01d517307ea00516c482eba785e1a`. Those sibling snapshots do not
replace the pinned Flutter source evidence above.

Use the two Flutter command argument lists and pinned source references as
command evidence. Do not add `--verbose` or parse verbose Hvigor traces to
reconstruct BuildInfo or generated Dart define values.

Keep the product signing configuration empty. The expected result is one real,
unsigned standalone HAP and one unsigned APP whose nested HAP has the same
bytes and bundle/version identity. No cloud run for this revised invocation is
recorded here, so the package pair and build acceptance remain pending.

Anchor selection to the standalone HAP produced by the first command. Record
its path, size and SHA-256 before running APP assembly. Require that original
anchor to remain present and unchanged afterward. Accept additional HAP paths
only when their bytes match the anchor exactly. Reject symlinks, signed outputs,
distinct hashes, excess candidates or a missing anchor. Select the APP only
when its candidates agree byte-for-byte, then inspect the HAP/APP pair.

Producer evidence must retain both Flutter command argument lists, the pinned
Flutter revision, source commit, run ID and attempt, anchor path/hash, package
paths and both package hashes. The build log and step summary report the HAP
and APP SHA-256 values. Native verification, staging checksums and the all-six
gate must accept this same pair before the cloud acceptance gate passes.
Preserve the fresh-window guard, before/after profile and native-archive hashes,
enforced Pub lock, native verification and source/run identity checks.

The lead must run the packaging regressions and real package build in GitHub
Actions at the next immutable source SHA. Record the actual test results, run
ID, attempt, job conclusions and both package hashes after that run. No new
test count, package hash or cloud result is claimed in this research follow-up.
Only this research file changed in this follow-up. No local validation,
Git write, nested agent or download ran. READY for lead review and commit;
frozen pending the lead's next cloud run.
