# JSON shared Android runtime

The JSON `validate` and `format` Android operations run in one standalone Dart
VM and one trusted worker. The product APK and the `com.azurekiln.qfli.json
.toolchain` extension must package and execute the same runtime and worker bytes
for those operations. Amendment 1 (`a22773e8`) approves this shared-backend
architecture.

`runtime.lock.json` is the single pinned input. `tool/ci/prepare_json_runtime.py`
materializes it in GitHub Actions only, and `tool/ci/record_runtime_staging.py`
writes the run-bound staging receipt beside the staged tree. The frozen contract
is Next revision 1, amendment 4,
`bd9a9e5fd29ed2fbdaef3309efb719ea43fcbfcd`.

## Acquisition truth

The runtime is the **existing upstream Termux build** of Dart `3.13.5`. This
repository does not compile the VM.

| Item | Value |
| --- | --- |
| Dart source | `dart-lang/sdk` commit `04bcd1036cdc799ac6564988f159ee454d42c822` (tag `3.13.5`, tag object `309cd0cc…`) |
| Source archive SHA-256 | `2da077bf89f3a14ae5a741728549371d87013265df49b8cace6475bd9ffc59e3` |
| Termux recipe | `termux/termux-packages` `d0f94da1e578a0c9550a84d408bc8ed0003882ec`, `packages/dart/build.sh`, blob SHA-256 `5aeec239…` |
| Preserved binary producer | `termux/termux-packages` workflow run `36575536133`, commit `1b618029…`. That run built the packages before this repository's run and does not satisfy `producer: null`. The `azurekiln2333/qflistudio-dart` release mirrors the preserved package bytes. |
| Recipe command | `./tools/build.py --no-rbe --arch {arm64,x64} --mode release --os android create_sdk` |
| arm64 package | `dart_3.13.5_aarch64.deb`, 96044396 bytes, `430f2daa…` |
| x86_64 package | `dart_3.13.5_x86_64.deb`, 137226804 bytes, `5efd7776…` |

`--mode release` sets `dart_runtime_mode=develop` (`tools/gn.py:239-250`), so
`PRODUCT` is not defined and `exclude_kernel_service` keeps its `false` default
(`runtime/runtime_args.gni`). `dartvm` therefore links `:dart_kernel_platform_cc`
(`runtime/bin/BUILD.gn:940-967`), which embeds the kernel service dill,
`vm_platform.dill`, the core snapshot and ICU (`:745-807`, `dfe.cc:18-55`).

## Installed layout

```text
lib/<abi>/libqfli_toolchain.so              # P5 driver, real PIE
lib/<abi>/libqfli_dartvm.so                 # staged bin/dartvm, real PIE
lib/<abi>/libqfli_dart_3.13.5_<sdk-path>.so # unneeded sibling ELFs, PIE or shared
lib/<abi>/lib<dependency>.so               # needed shared siblings, original basename
assets/qfli-toolchain/manifest.json
assets/qfli-toolchain/capabilities.json
assets/qfli-toolchain/data/<abi>/dart-sdk/… # materialized SDK root
assets/qfli-toolchain/worker/toolchain/json_worker.dart
assets/qfli-toolchain/worker/lib/json/json_toolchain_adapter.dart
assets/qfli-toolchain/worker/lib/json/json_workbench.dart
assets/qfli-toolchain/notices/PicoSHA2-LICENSE
assets/qfli-toolchain/notices/nlohmann-json-LICENSE.MIT
```

`manifest.json` and `capabilities.json` are written by the manifest generator
after staging. `prepare_json_runtime.py` never writes them.

No host-created layout links are needed and `links` stays `[]`. The worker stages
as plain Dart source with only relative imports, so no `package:` resolution and
no `.dart_tool/package_config.json` exist at runtime.

## Inventory rows

`runtime-inventory.json` `manifestAssets.files` is the §4.1 `assets.files` list,
ready for the installed manifest. One row per materializable destination:

| Row kind | `path` | `source.assetPath` |
| --- | --- | --- |
| SDK data | `dart-sdk/<destination>` | `qfli-toolchain/data/<abi>/dart-sdk/<destination>` |
| Worker source | `worker/<relative>` | `qfli-toolchain/worker/<relative>` |
| Driver notice (`abi=common`) | `notices/<name>` | `qfli-toolchain/notices/<name>` |

`assetPath` is the APK member minus its `assets/` prefix. `dart-sdk` appears
exactly once: the staged ABI root is
`assets/qfli-toolchain/data/<abi>/`, a row's `path` already carries the
`dart-sdk/` layer, and the producer joins the row path under the ABI root once.
Before that fix the producer wrote `…/data/<abi>/dart-sdk/dart-sdk/…` while the
inventory declared one layer, so no declared row matched the bytes on disk. Native files are not
rows: they are `nativeFiles` records with a bare `file` name, and the VM keeps
the `jniLibs/<abi>/libqfli_dartvm.so` label as staged-name metadata. A row whose
`path` started with `jniLibs/` would be an unmaterializable stand-in, and
`load_lock`/the producer reject it.

## Archive aliases

Termux ships some SDK members as symlinks inside its own prefix. The producer
resolves each one to a regular file at extract time and stages the alias and the
target as two separate rows at their own paths, both carrying the same verified
bytes. No alias is folded into the target path and no alias is skipped.

`abis[].native` lists actual staged native files with their exact kind, size and
SHA-256. `nativeEvidence` carries the matching facts plus `sdkPath` for an SDK
member or `sourcePath` relative to the explicit driver install root. Each record
retains the parsed ELF evidence. Raw payload bytes stay private to staging and
never enter the JSON inventory or receipt.

Each original SDK path owns one destination and one row. Alias metadata records
`path` and resolved `target` with their `dart-sdk/` prefix, but the alias itself
is a regular copied file. Dangling links, link cycles, aliases outside the SDK
root and repeated archive file paths block the run. SDK aliases naming ELF
objects also block: no native code is copied into data assets.

## Materialized budgets

Before writing any output file, preparation extracts both SDK inputs into its
scratch directory and preflights each selected ABI independently. The total
includes all selected SDK data and native bytes, every alias copy, the selected
driver, and common worker/notice bytes. Each original path consumes one file
slot even when its bytes came from the same alias target. The frozen ceilings
are 2 GiB and 100,000 files per selected tree, with a 512 MiB per-file bound.
The two ABI trees are not added together for this selected-ABI check. Archive
decode bounds remain separate. Scratch and output paths must not overlap. A
failed preflight writes no output files.

## Staged native names and `DT_NEEDED`

The dynamic loader resolves `DT_NEEDED` by file name. `staged_native_name`
keeps a safe `lib*.so` basename whenever a runtime ELF or the explicitly supplied
driver needs that basename. Other SDK ELFs take the versioned SDK-path name.
The VM always stages as `libqfli_dartvm.so`, because the driver opens that name
inside its native directory.

Dependency closure uses the **actual staged file names**, not original SDK
basenames or a hypothetical rename. Each dependency must be an allowlisted
Android system library or an inventoried staged shared object. Unsafe names,
needed names incompatible with the fixed VM/driver names, duplicate staged
names, system-name shadowing and dependencies on PIE siblings block the run.
No device or loader result is claimed by this source behavior.

Environment, allowlisted by the caller:

| Key | Value |
| --- | --- |
| `DART_SDK` | `<assetsRoot>/dart-sdk` |
| `QFLI_DART_SDK` | `<assetsRoot>/dart-sdk` |
| `TMPDIR` | session-owned writable tmp |
| `LD_LIBRARY_PATH` | the executable's parent directory (`nativeLibraryDir`) |
| `LANG`, `LC_ALL` | `C.UTF-8`, fixed by the driver |
| `HOME`, `PATH`, `TMPDIR` | caller-provided session values, propagated only when present |
| `ANDROID_ROOT`, `ANDROID_DATA`, `ANDROID_ART_ROOT`, `ANDROID_I18N_ROOT`, `ANDROID_TZDATA_ROOT` | system values propagated when present |

The driver builds this list at `toolchain/android-runtime/driver.cc:435-444` and
passes only these entries to `execve` at `:472`. A caller cannot add, drop or
replace an entry. `DART_SDK` and `QFLI_DART_SDK` are the two SDK-derived values.
Every other entry is either a fixed value or a system/caller value copied from
the driver's own environment and only when it is present.

Argument vector, fixed:

```text
--disable-dart-dev <assetsRoot>/worker/toolchain/json_worker.dart \
  --action <validate|format> --output-dir <fresh empty caller-owned directory>
```

The driver builds exactly seven elements at `driver.cc:451-452`: the executable
`libqfli_dartvm.so`, then six argument tokens. `--disable-dart-dev` is the first
argument. No `--packages`, no runtime path option and no caller-supplied argument
appears. The element count is seven for every call.

`dartvm` is invoked directly. There is no `run`, `compile` or `dart` subcommand.
A leading `--disable-dart-dev` is consumed by the VM parser
(`runtime/bin/main_options.cc:139-158`), the next non-`--` operand becomes the
script, and every remaining argument reaches the worker unchanged
(`:214-217`). Raw VM source execution compiles through the embedded frontend
(`dfe.cc:82-89,130-195` and `main_impl.cc:1324-1338`).

The VM never reads `DART_SDK`. The variable is set because the contract requires
it and because the product CLI adapter uses it. The staged SDK root is what the
worker's relative imports already resolve against on disk. The driver applies
its own checks before launch: it opens `libqfli_dartvm.so` with `O_NOFOLLOW` in
the `nativeLibraryDir`, requires a single-link, non-group/world-writable
regular executable owned by the directory owner, and treats any other state as
`toolchain_unavailable`.

Expected dependencies are the strip-safe Android set (`libc.so`, `libm.so`,
`libdl.so`, `liblog.so`, `libandroid.so`, `libz.so`, `libstdc++.so`,
`libatomic.so`) plus inventoried staged siblings. `prepare_json_runtime.py`
fails closed on any other `DT_NEEDED`, on either `DT_TEXTREL` or
`DT_FLAGS` carrying `DF_TEXTREL`, on a non-16-KiB `PT_LOAD`, on an ELF machine
mismatch, and on any ELF that appears under a data path.

A sibling not named by `DT_NEEDED` uses the locked SDK version and sanitized
SDK-relative path: `libqfli_dart_3.13.5_<sanitized sdk path>.so`. Needed shared
siblings keep their safe loader-visible basename instead. Both paths reject
staged-name collisions. The frozen `requiredFiles` list remains unchanged.

## ELF kind classification

Kind classification is strict on purpose. A driver or VM counts as `pie` only
when it is `ET_DYN` with a `PT_INTERP` and `DF_1_PIE` set. A staged SDK ELF is
accepted only when its kind is `pie` or `shared`, so a fixed-address `ET_EXEC`,
which classifies as `data`, is a blocker rather than a data row. A `DT_NEEDED` name
must be a system library or the actual staged name of an inventoried shared
object. An unprovided library such as `libc++_shared.so` is rejected rather than
silently inferred. If a real locked ELF does not carry `DF_1_PIE`, the run
reports `runtime-blocked` with the exact message and no package is produced.
That is the intended failure mode. Relax it only after inspecting the real bytes.

## Provenance status

`producer: null` is **not** satisfied by these bytes. The lock records
`classification: acquired-preserved-binary`, `releaseQualified: false` and
`emitsProducerNull: false`; the receipt records
`producerNullSatisfied: false` and `availability: not-advertised`.

Downloading, hash-verifying and staging the locked `.deb` files inside one run
and attempt is acquisition of preserved binaries. It is not a build, and it does
not satisfy `producer: null`. The lock carries no `producer` field and emits no
release record; it is internal research metadata. `notAComplianceClaim` also
records that amendment 4 leaves preserved-binary acquisition unadopted, so this
staging grants no capability, packaging right or availability.

The `provenance` block is a **closed** set of exactly seven internal keys:
`classification`, `releaseQualified`, `emitsProducerNull`, `emitsReleaseRecord`,
`statement`, `notAComplianceClaim`, `forbiddenClaims`. `load_lock` requires that
exact set, requires the three flags to be the JSON boolean `false`, and requires
`statement` to be text with both list keys as non-empty lists of text. Any extra
key is a blocker, so a public `producer` or release flag has no place to appear.
No key name or sentence is pattern-matched, and the required prose keys are never
inspected as data.

Android JSON availability stays false until a same-attempt runtime build or a
signed separate runtime build receipt exists and its hosted gates pass. See
`.trellis/tasks/12-02-cross-app-toolchains/research/android-runtime-provenance.md`
for the two routes that can satisfy the release gate.

## Artifact identity

The worker's only output artifact remains `formatted-document.json`. Its §7
identity is `formatted-document`, recorded in `runtime.layout.artifactId` and
repeated in `runtime-inventory.json` `runtime.artifactId`.

The driver also publishes `id=json-diagnostics`, `type=diagnostics`, from the
frozen worker's validated stdout bytes. It owns `json-diagnostics.json`; the
worker does not create that file or gain a new output boundary. Successful
formatting additionally publishes the complete formatted document. The P5 A5
read ACK identifies source `67b384e`, blob `40c81bc0`.

Both decoded IDs match amendment 4's opaque token rule (`[\x21-\x7e]{1,64}`).
They are exact identities, not path, URI or shell inputs. This is a source-only
compatibility statement, not hosted execution or parity evidence.

## Is the `data` kind reachable for a staged SDK ELF?

Not by this producer. `inspect_native` accepts only `{pie, shared}`, so an
`ET_EXEC` member blocks the run as `runtime-blocked`. That gate is deliberate.
`Elf.kind` still returns `data` for `ET_EXEC` because the same classifier also
labels non-staged inputs for evidence, and a fixed-address executable is
load-image data rather than position-independent code. The two facts do not
conflict. Before the allowlist, the producer's `kind != "other"` gate let a
staged `ET_EXEC` pass into `nativeFiles`, where the contract would have received
a file that is not `pie` or `shared`. The allowlist closes that.

Contract choice, stated so the lead can overrule it: an SDK-member `ET_EXEC`
blocks packaging instead of being staged as a data row. The contract has no kind
for an Android member that is neither `pie` nor `shared`, and §4.1 asset rows
must not carry ELF bytes. Blocking is the only shape that keeps both rules.

## Hosted staging handoff

The producer accepts optional `--driver-root ROOT`. Its Python API accepts
`prepare(..., driver_root=Path(...))`. Supply the current hosted run's CMake
install trees in this exact layout:

```text
ROOT/arm64-v8a/libqfli_toolchain.so
ROOT/arm64-v8a/notices/PicoSHA2-LICENSE
ROOT/arm64-v8a/notices/nlohmann-json-LICENSE.MIT
ROOT/x86_64/libqfli_toolchain.so
ROOT/x86_64/notices/PicoSHA2-LICENSE
ROOT/x86_64/notices/nlohmann-json-LICENSE.MIT
```

When supplied, both ABI drivers and both notices per ABI are required. The
producer reads the installed driver bytes, checks real ELF ABI, PIE kind,
16 KiB alignment and dependencies, then stages those exact bytes and appends
actual `abis[].native` and `nativeEvidence` records. It never searches previous
outputs for a driver. The output must start absent or empty.

Each notice must be byte-identical across the two ABI installs, including
newlines. The producer copies one common notice per name to
`assets/qfli-toolchain/notices/` and lists it in `manifestAssets.files` with
`abi=common`, exact size/SHA-256 and `source.assetPath`. No driver or notice is
synthesized. Without `--driver-root`, preparation can emit a source runtime
inventory without driver rows. The manifest generator still rejects missing
drivers in either ABI, including in source-claim mode. P3 owns generator support
for the two common notice rows.

The lead-owned `.github/workflows/json-toolchain-runtime.yml` must run these
steps in order on GitHub-hosted runners:

1. Run producer regressions and acquire the locked runtime inputs.
2. Build/install both drivers, then prepare the runtime with `--driver-root`.
3. Generate `manifest.json`, `capabilities.json` and any staged reports.
4. Run `record_runtime_staging.py` after **all** staged bytes are final.
5. Check `SHA256SUMS`, then upload the same immutable staged tree.

The producer writes preliminary sums after inventory creation. The receipt
writer inventories the final drivers, notices, worker, runtime and generated
documents. Its `files` excludes the receipt itself and `SHA256SUMS` to avoid
self-reference. It then writes the receipt and regenerates final `SHA256SUMS`
over every staged file except `SHA256SUMS` itself. Before building the receipt
and again before regenerating sums, it verifies every native, native-evidence,
ABI data, worker and common notice row against the current staged path, exact
byte count and SHA-256. It rechecks parsed native kind and ELF facts too. A
missing or changed file blocks rather than acquiring a new receipt digest
beside stale inventory facts. The final checksum step also checks the receipt's
file set and recorded bytes, including generated documents. The final sums
cover the receipt and inventory. No stage may add or mutate covered files
afterward.

The receipt remains `availability: not-advertised`. Driver ingestion and source
manifest generation do not qualify the acquired runtime. A package candidate
still requires the adopted runtime provenance and hosted acceptance gates. No
cloud run, execution, parser parity, signing or availability is claimed here.
