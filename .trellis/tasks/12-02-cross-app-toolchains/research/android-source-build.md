# Android Dart source build: bounded research

Date: 2026-12-04. Task: `12-02-cross-app-toolchains`.
Status: research-only handoff. No runtime implementation, build-input selection,
executable recipe, release qualification or Android JSON availability is approved.

## 1. Conclusion and scope

A fresh, same-attempt Android build of the already locked Dart 3.13.5 source is
a feasible candidate for investigation. Its SDK trees must be exported before
the generic Termux ELF cleaner. The pinned SDK source supplies Android PIE
linking and 64 KiB maximum-page-size flags. Only a hosted build and inspection
of its actual outputs can establish their ELF facts.

The acquired `.deb` route has a real rejection, not merely a provenance gap.
Keep the strict classifier. Do not restore flags in acquired binaries, relabel
an interpreter-bearing ELF as a shared object, exempt SDK executables, or claim
that a freshly built driver makes an acquired VM a same-attempt source build.

The SDK source and recipe coordinates below are existing locked inputs. This
note selects no depot_tools, bootstrap, CIPD, compiler, image or script pins.
Those inputs require a reviewed freeze before an executable recipe is written.

Inspected JSON source snapshot:
`3cbd91603f20a4077e35dc2f10305a93fa1729bb`.
The existing producer at that snapshot still accepts locked `.deb` inputs only.
Source-build ingress and a build-qualified receipt are not present there.

Context: [android-runtime.md](android-runtime.md),
[android-runtime-provenance.md](android-runtime-provenance.md), and
[runtime-preparation-log.md](runtime-preparation-log.md). Their older statements
that no real package had been inspected are superseded by the failure below.
Their acquisition-versus-build distinction remains valid.

Session restart followed reported upstream error
`202612041120523578193408268d9d6xaTYfmyR`, retry 1. The inspected environment
reports `PI_PROVIDER=newapi`, `PI_MODEL=gpt-6.1-sol` and
`PI_REASONING_LEVEL=max`.

## 2. Hosted evidence: acquired SDK and historical cleaner

### JSON rejection, independently read in this session

- Repository: `azurekiln2333/qflistudio-json`.
- Source SHA: `e35f262a6e58f4b87ca6eca1871fc6317bef92d7`.
- Workflow: `.github/workflows/json-toolchain-runtime.yml`.
- Run: [47313400285](https://github.com/azurekiln2333/qflistudio-json/actions/runs/47313400285),
  attempt **1**, event `pull_request`, conclusion **failure**.
- Job: [144977413417](https://github.com/azurekiln2333/qflistudio-json/actions/runs/47313400285/job/144977413417),
  `Stage locked runtime and worker for both ABIs`, conclusion **failure**.
- Both driver builds and locked package acquisition succeeded. Runtime staging
  failed. Receipt generation, manifest generation and staged-runtime upload were
  skipped in that job.

Exact diagnostic at `2026-12-04T10:18:05.3110211Z`:

```text
runtime-blocked: arm64-v8a: ELF is neither a PIE nor a shared object (eType=3, interp="/system/bin/linker64", df1Pie=false); sdkPath="bin/dart"
```

`eType=3` is `ET_DYN`. It does not establish PIE by itself. The named member is
SDK `bin/dart`, not proof about `bin/dartvm` or the x86_64 SDK. Staging stopped at
this rejection. Do not extrapolate an uninspected member's classification or
claim that the arm64 failure validates the remaining SDK tree.

### Original Termux producer and carried-forward cleaner evidence

The GitHub API independently confirms the following original producer identity:

- Repository: **`termux/termux-packages`**, not the release-mirror repository.
- Run: [36575536133](https://github.com/termux/termux-packages/actions/runs/36575536133),
  attempt **1**, source `1b6180296c5b6c302f8c9bc9e1ed0b1e6f865c80`,
  workflow `.github/workflows/packages.yml`, conclusion **success**.
- Job: [109430068747](https://github.com/termux/termux-packages/actions/runs/36575536133/job/109430068747),
  `build (aarch64)`, conclusion **success**.

The restart handoff supplies the earlier log observation: the cleaner changes
flags **134217729 -> 1**, or **0x08000001 -> 0x00000001**. The removed bit is
`DF_1_PIE = 0x08000000`. This session reverified run/job identity and cleaner
source, not that log excerpt: a full log read timed out, and a bounded range
request was not honored. The observation remains explicitly carried-forward
evidence, not a fresh log measurement.

At that producer SHA, source independently confirms the generic mutation path:

| Path | Git blob SHA-1 | Verified behavior |
| --- | --- | --- |
| `packages/dart/build.sh` | `041d3e06490fecf1b655770ff76478633612a1ca` | Same recipe blob as the locked recipe commit below |
| `scripts/build/termux_step_massage.sh` | `2fe3e69394df691c84504d72640e200b3766d30f` | Lines 56-63 run symbol stripping and then the ELF cleaner for bionic unless disabled |
| `scripts/build/termux_step_elf_cleaner.sh` | `cba8bbdcb1510d75dee7447941de318fd5a94b9d` | Lines 1-9 pass regular files under `bin`, `lib`, `lib32`, `libexec` and `opt` to `TERMUX_ELF_CLEANER --api-level ...` |

The recipe itself does not set `TERMUX_PKG_NO_ELF_CLEANER`. The historical log
observation identifies a lossy postprocessing mechanism. It does not prove that
new source-build outputs will pass the classifier. A replacement producer must
export fresh SDK bytes before this generic packaging step, not repair the
recovered release assets afterwards.

The locked acquisition host is `azurekiln2333/qflistudio-dart`, release
`native-sdk-inputs-3.13.5`. Original run/job resolution belongs under
`termux/termux-packages`; the mirror asset and original build are separate
provenance coordinates. No package or asset was downloaded for this note.

## 3. Verified source identities and build semantics

### Existing locked source, not newly selected inputs

| Input | Exact identity | Verification boundary |
| --- | --- | --- |
| Dart annotated tag object | `309cd0cc059b000c61a6a839c61f8b9cdbf93910` (`3.13.5`) | GitHub tag-object API resolves it to the commit below |
| Dart SDK commit | `04bcd1036cdc799ac6564988f159ee454d42c822` | Pinned source files read through GitHub contents API |
| SDK source archive expected SHA-256 | `2da077bf89f3a14ae5a741728549371d87013265df49b8cace6475bd9ffc59e3` | Present in the JSON lock and pinned Termux recipe; archive bytes were not acquired or hashed here |
| Termux recipe commit | `d0f94da1e578a0c9550a84d408bc8ed0003882ec` | `packages/dart/build.sh` read at this exact commit |
| Recipe Git blob SHA-1 | `041d3e06490fecf1b655770ff76478633612a1ca` | Returned by GitHub contents API |
| Recipe raw-content SHA-256 | `5aeec239aefe2010eef1d6c0120069642e43694f987d06728f762a303fd75e2e` | Recomputed from the API's decoded file bytes in memory; matches the existing lock |

All SDK rows below use commit `04bcd1036cdc799ac6564988f159ee454d42c822`.
Git blob SHA-1 identifies source content; it is not an output/package SHA-256.

| SDK path | Git blob SHA-1 | Verified fact |
| --- | --- | --- |
| `tools/VERSION` | `1f412302003203fc4da7be7b63df15b4147af45c` | Lines 26-31 say stable 3.13.5 |
| `tools/build.py` | `c1a1534da78bd90b70ce155c74614c2002dcb191` | Lines 168-172 invoke bundled Ninja in the selected output directory; lines 347-348 run GN before building |
| `tools/gn.py` | `88b05a4b4ebd2d21003432ff762374200d56a6ba` | Lines 244-252 retain standalone `dart_runtime_mode=develop` outside product mode and forward the kernel-service option |
| `tools/utils.py` | `50a82f6ea80b8b4bb2e315f4356020280eaa4d31` | Lines 337-360 derive the Android release output directory from mode, OS and uppercased architecture |
| `sdk/BUILD.gn` | `04bd1e7d576a037d2686f72109afb4020a9e0bc8` | Lines 28-35 name SDK binary inputs; lines 302-376 copy VM, CLI and AOT runtime; lines 779-831 assemble `create_sdk` |
| `build/config/BUILDCONFIG.gn` | `cfb06870be95aba3455771a7576b1b432b454331` | Lines 376-398 apply the Android executable config to executable defaults |
| `build/config/android/BUILD.gn` | `66f9c4960440dbe76598aafeaad2e072431b9855` | Lines 23-26 set executable `cflags = [ "-fPIE" ]` and `ldflags = [ "-pie" ]` |
| `build/config/compiler/BUILD.gn` | `2932b8533fb3b30999f5b4ddf36b9079f6dfffd5` | Lines 304-311 distinguish PIC/shared from PIE/non-shared; lines 404-406 set Android `-Wl,-z,max-page-size=65536`; lines 413-421 select arm64/x64 Android target triples |
| `build/config/android/config.gni` | `dfeccda917d8753e12310f9c886b84c8552ded7f` | Lines 56-82 locate the checkout's Android NDK and set API 24 except for riscv64 |
| `DEPS` | `e267e00724eb6c233543234a74ba7d17ef2f31df` | Declares dependency selectors, CIPD packages and hooks; these are not a complete approved producer lock |

The recipe's observed build invocation is:

```text
./tools/build.py --no-rbe --arch ${arch} --mode release --os android create_sdk
```

This is a quotation of pinned upstream source, **not an executable recipe
approved by this note**. Recipe lines 55-66 map `aarch64 -> arm64` and
`x86_64 -> x64`, then move the generated SDK tree into the Termux prefix.
The corresponding pre-cleaner candidate export roots are:

| Android ABI | SDK architecture | Fresh generated SDK root |
| --- | --- | --- |
| `arm64-v8a` | `arm64` | `out/ReleaseAndroidARM64/dart-sdk` |
| `x86_64` | `x64` | `out/ReleaseAndroidX64/dart-sdk` |

The recipe's `termux_step_get_source` does **not** consume its declared source
archive: lines 31-40 shallow-clone unpinned depot_tools, clone the SDK by tag,
and configure `download_android_deps=True`; lines 42-52 retry `gclient sync`
up to five times. Therefore an archive digest alone does not freeze what that
recipe actually checks out or executes. A future producer must bind its chosen
checkout/acquisition method to the already verified SDK commit and record the
method explicitly. No checkout method is selected here.

PIE linker flags, API 24 target triples and maximum-page-size flags are source
intent. They are not observed `DT_FLAGS_1`, `PT_INTERP`, `PT_LOAD`, dependency
closure, APK alignment, supported-device-range or execution evidence. API 24
here does not change the product's support floor or the driver's API setting.

## 4. Dependency selectors versus unresolved producer inputs

The pinned `DEPS` already contains the selectors below. Recording them is not
approving their use, resolving their CIPD instances, or choosing replacement
pins. No CIPD service/package or bootstrap executable was downloaded.

| Input in pinned `DEPS` | Observed selector | Still unresolved for the producer freeze |
| --- | --- | --- |
| Checked-in host SDK, `dart/dart-sdk/${platform}` | `version:3.13.0-103.1.beta` (lines 50-58, 188-194) | Exact host platform, immutable instance ID/digest and bootstrap use; this is not the target Android SDK |
| Clang, including `fuchsia/third_party/clang/linux-amd64` | `git_revision:deb6854eec93529b2bd30178d400ad2ee7665cd4` (lines 82-83, 408-417) | Exact selected package instance, compiler/linker bytes and effective toolchain configuration |
| GN, `gn/gn/${platform}` | `git_revision:b8becbd4f7979f63ab3542524b2b4d8db2ce3b52` (lines 85-86, 510-519) | Exact platform and package instance/digest |
| Ninja, `infra/3pp/tools/ninja/${platform}` | `version:3@1.13.2.chromium.4` (lines 95-96, 534-540) | Exact platform and package instance/digest |
| Android tools, `flutter/android/sdk/all/${platform}` | `version:36v3` (lines 542-551) | Exact instance/digest and actual NDK/sysroot contents |
| JDK, `flutter/java/openjdk/${platform}` | `version:21` (lines 552-561) | Exact instance/digest and whether it is used by the selected build |
| Linux focal sysroot, `fuchsia/third_party/sysroot/focal` | `git_revision:fa7a5a9710540f30ff98ae48b62f2cdf72ed2acd` (lines 397-406) | Exact instance/digest and host-side use |
| Reclient | `re_client_version:28341fc74c68f05a5c8be35160ada940c4edb969`, `download_reclient=True` (lines 88-89, 459-497) | Acquisition policy and effective dependency closure; `--no-rbe` is not a complete dependency-download policy |

Remaining freeze blockers, with no values selected:

- **depot_tools and bootstrap:** exact repository revision, self-update policy,
  Python/vpython bootstrap inputs, CIPD client identity and their immutable
  content verification. The recipe's depth-one clone supplies none of these.
- **Dependency closure:** exact gclient configuration, custom variables,
  transitive Git revisions, resolved CIPD package instances and enabled hooks.
  `DEPS:674-697` runs package-config generation, SDK-version generation, large
  test generation and `tools/buildtools/update.py`. The transitive scripts and
  their external inputs have not been fully inspected in this bounded pass.
- **Toolchain:** exact compiler, linker, strip tools, Android NDK/sysroot and
  host toolchain bytes. JSON's driver NDK `28.2.13676358` and CMake `3.22.1`
  do not identify the SDK checkout's GN toolchain. Do not substitute them by
  assumption or select them for the VM in this note.
- **Build environment:** immutable container/image identity, host architecture,
  OS packages, bootstrap interpreter, relevant environment and resource budget.
  `ubuntu-24.04` is a hosted-runner label, not an immutable image digest. No
  source-build duration, disk requirement or success rate was measured here.
- **Scripts and postprocessing:** reviewed repository commit/blob identities for
  source acquisition, dependency resolution, build, SDK export, symbol strip,
  staging, inventory and receipt emission. Effective GN arguments, target list,
  cleaner exclusion and output byte boundaries must be explicit. No new script
  is created or approved by this document.

These blockers precede an executable source-build recipe. The recipe commit and
SDK `DEPS` source identity do not supply a complete frozen build environment.

## 5. Existing staging source and source-build integration gap

The following JSON blobs were inspected at
`3cbd91603f20a4077e35dc2f10305a93fa1729bb`. They describe the existing staging
work to preserve, not a newly implemented source-build mode.

| Path | Git blob SHA-1 | Current source behavior |
| --- | --- | --- |
| `tool/ci/prepare_json_runtime.py` | `6c94e2e7637161ce3932fa2553d88b289cd717ce` | Strict ELF facts, bounded materialization, native/data separation, driver ingress and locked `.deb` preparation |
| `tool/ci/record_runtime_staging.py` | `3a18f2c859d311dc2a2b7d100d9635f692c02e8b` | Revalidates staged bytes/rows and writes an explicitly acquisition-only run-bound receipt |
| `tool/ci/test_json_runtime.py` | `b27cf4bead5058dd9316cc37d82d9c8f9426250a` | Existing producer regression source; no tests executed in this research session |
| `toolchain/android-runtime/runtime.lock.json` | `982a85c2c1c19454a04845ea4b289ce444df7496` | Existing source/recipe/package locks and negative release qualification |
| `toolchain/android-runtime/README.md` | `0d15c427332ea6f95a5efe7950ce9d6fbdfc31c2` | Existing staging/worker contract and strict PIE rule |
| `.github/workflows/json-toolchain-runtime.yml` | `ca0ba48e9324659cab55eabb9d21ab22d643c63b` | Hosted source regressions, driver builds, acquired-package staging and one staged tree for product/extension packaging |

Important existing boundaries:

- `Elf.kind` requires `ET_DYN`, an interpreter and `DF_1_PIE` for `pie`.
  Interpreter-bearing `ET_DYN` without that flag is `other`, not `shared`.
  `ET_EXEC` is rejected by the staging allowlist. ABI, 16 KiB LOAD compatibility
  and both text-relocation encodings remain mandatory checks
  (`prepare_json_runtime.py:532-609`).
- SDK alias copies retain original materialized paths. Aggregate bounds count
  aliases, runtime, driver, worker and common notices before output creation.
  Native dependencies resolve over actual staged names. ELF bytes never become
  writable asset data. These existing safeguards apply equally to a future
  source-build ingress.
- `--driver-root` consumes both ABI driver installs and byte-equal notices.
  That is driver ingress, not VM compilation. `prepare()` at lines 1088 onward
  still requires `arm64_deb` and `x64_deb`. No generated SDK-root ingress exists
  at the inspected snapshot.
- Inventory line 1027 sets `vmCompiledThisRun: false`.
  `record_runtime_staging.py:176-188` rejects build/release markings rather than
  promoting them. Lines 237-259 emit negative qualification and
  `availability: not-advertised`. Changing metadata alone cannot make those
  acquired bytes a source build.
- The workflow exports run/attempt-named transport and packages both APKs from
  one staged runtime. Its final receipt/checksum pass follows generated
  documents. This binds staging bytes, not a currently nonexistent VM build.

A source-build implementation would need a separately reviewed ingress for
both fresh generated SDK trees, a frozen producer-input record and truthful
build provenance through inventory, receipt and workflow consumers. It must
retain the current byte checks and acquisition-only behavior. This note adds
none of those changes and invents no new schema fields or command-line API.

## 6. Same-attempt provenance and acceptance boundary

The candidate route must actually compile the Android VM in the candidate APK
producer's **current run attempt**. Build logs, dependency identities and SDK
outputs must resolve to that same attempt and its exact checked-out JSON source
revision. A workflow rerun cannot inherit a prior attempt's VM output and call
it a current-attempt build.

For the existing release-gate `producer: null` route, the recorded
`buildInputs.repository/sourceSha` must equal the enclosing APK producer's
repository and source SHA. The Dart SDK revision is a separate upstream input;
it must not replace the JSON producer source SHA. A successful build in the
historical Termux run, a same-attempt download, a driver-only build, or a new
staging receipt over old `.deb` bytes satisfies none of this.

The eventual evidence chain must identify source/dependency inputs, effective
GN flags and targets, same-attempt build jobs, pre-cleaner SDK export, declared
strip operations, final per-ABI bytes and their staged/APK members. Required
stripping precedes final hashes. No post-hash binary rewriting or cleaner-based
flag changes may be hidden in packaging. SDK export digests and final staged
digests are distinct when a declared strip operation changes bytes.

Both product and extension must consume the same final per-ABI runtime and
worker bytes from that attempt. Verify equality against the packaged APK
members after every declared byte-changing step. A transport name containing
run/attempt numbers is a locator, not proof of build provenance or equality.
A separately authenticated producer remains a different contract route, not an
implicit fallback for failed same-attempt provenance.

A completed source build alone grants no availability. Remaining hosted gates
include strict classification of **every** staged ELF, ABI and dependency
closure, 16 KiB ELF/package compatibility, immutable input/output evidence,
product/extension payload equality, Next-UID child execution and lifecycle
checks, JSON parity and complete format artifacts, and the lead/Next release
and promotion gates. Repository packages remain unsigned or debug-signed;
formal signing belongs to `qflistudio-release`. No device result, signing
acceptance or availability is claimed here.

## 7. Inspection and handoff boundary

Only this new research document is owned by this session. All other source,
specs, task metadata and concurrent work remain untouched. No runtime code,
workflow, lock, schema, classifier or pin was changed.

Operations were repository text/Git metadata reads, environment inspection,
GitHub source/run/job/log API reads and in-memory hashing of one source file.
The historical log read timeout and unhonored range are disclosed above. No
source archive, SDK, package, build artifact, cache or installer was downloaded.
No local build, test, lint, analyze, dependency installation, emulator or native
compilation ran. No Git mutation, CI dispatch or sub-agent was used. No
validation success is claimed from this research.

Source API pattern:
`https://api.github.com/repos/<owner>/<repo>/contents/<path>?ref=<full-commit>`.
SDK tag resolution used
`https://api.github.com/repos/dart-lang/sdk/git/tags/309cd0cc059b000c61a6a839c61f8b9cdbf93910`.
The blob identities above distinguish verified text from unresolved executable
inputs. The final document SHA-256 is returned separately for the lead's commit;
it is not a build or acceptance checksum.
