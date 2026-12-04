# JSON Android runtime preparation: implementation record

Scope owned by p2: `toolchain/android-runtime/runtime.lock.json`, its README,
`tool/ci/prepare_json_runtime.py`, `record_runtime_staging.py`,
`test_json_runtime.py`, and the two runtime research notes. Driver
`driver.cc`/`CMakeLists.txt` belong to p5. P3 owns generator/module/package
inspection. P4 owns the worker. The lead owns workflow/product integration.
Nothing here changes another owner's files.

## Lead review corrections: materialized bounds and receipt freshness

Status: READY for the lead's source review and GitHub validation. This pass
changes only producer/receipt behavior, regression source and owned notes. No
schema, lock input, worker, driver, generator or workflow boundary changes.

All three review findings were independently confirmed against the current
text before editing:

1. `extract_sdk` bounded only regular archive bytes. `stage_abi` then copied
   every alias target with no materialized aggregate check. Preparation now
   reads both ABI inputs into scratch, snapshots common worker/driver/notice
   inputs, and preflights both selected trees before creating the output root.
   Each tree counts SDK data/native bytes, all alias copies, its driver and
   common worker/notices against the existing 2 GiB and 100,000-file ceilings.
   The 512 MiB member cap remains. Common bytes count once per selected tree,
   not once per package, and the two ABIs do not consume each other's budgets.
   Staging also checks extracted file lengths against the preflight snapshot.
   Scratch and output paths cannot overlap, so scratch extraction cannot write
   into the output tree before the preflight.
2. `Elf.dynamic` recognized only `DT_TEXTREL`. It now also treats `DT_FLAGS`
   with `DF_TEXTREL` as a text relocation. Either encoding blocks the SDK,
   driver and receipt ELF inspection; a later zero flags entry cannot clear
   the detected condition.
3. Receipt construction hashed a fresh file list but copied native/evidence,
   data, manifest asset and worker rows without validating their current bytes.
   It now verifies every declared staged path, exact size and SHA-256, matches
   the native file/evidence sets, reparses native kind/ELF facts, and checks
   worker/data rows against the manifest asset rows. Common notice source paths
   and bytes are checked too. Missing, linked or changed files block receipt
   creation. Final checksum regeneration repeats the inventory checks against
   both the current inventory and the receipt, then validates the receipt file
   set and byte facts before writing sums. The receipt excludes itself and the
   sums; final sums still include the receipt without self-reference.

Regression source covers a reduced-budget five-alias expansion on the second
ABI with no output tree created, native/driver/common totals, exact-limit
acceptance, per-selected-ABI accounting and common/alias file counts. ELF
fixtures cover both textrel encodings, a later zero flags entry and non-textrel
flags. Mutation fixtures cover same-size byte changes and missing VM, driver,
worker, ABI data and both common notices, stale row hashes/sizes/ELF facts,
stale receipt rows and generated-document changes after receipt construction.
The rejection fixtures also preserve the prior receipt and sums unchanged.

Local work was text inspection and source edits only. No Git, local test, AST,
lint, analysis, build, install, download or nested agent ran. READY file hashes
are computed from the final source bytes for handoff, not validation results.
The lead owns the commit and hosted run.

## Prior source freeze: runtime producer blocker pass

Status: source changes complete for handoff. No local validation or hosted run
was performed for this pass. Earlier sections below are historical records;
this section supersedes their alias, native-name and workflow-order claims.

### Closed source findings

| Finding | Current source behavior |
| --- | --- |
| Raw native payload leaked into `nativeEvidence` and JSON serialization | Payload bytes stay in a private staging map. Evidence records carry exact `size`, `sha256`, kind, source SDK path and parsed ELF facts. The inventory and receipt contain no payload bytes. |
| Data alias destination collapsed onto its resolved target, creating duplicate rows | Resolve bytes only. Stage each original SDK-relative alias at `dart-sdk/<original>`, as a regular file. Emit one row per original path and metadata targeting the resolved `dart-sdk/<target>`. |
| Native basename preservation only rejected renames | Preserve a needed safe `lib*.so` basename. Use the versioned SDK-path name otherwise. Validate dependencies against actual staged shared-object names or allowlisted system libraries. |
| No explicit driver ingress | Optional `--driver-root ROOT` and `prepare(..., driver_root=...)` consume both CMake ABI installs, require real ABI/PIE/16 KiB/dependency checks, copy exact bytes and append real native/evidence rows. |
| Driver notices absent from assets | Require both notices in each ABI install and byte-equality across ABIs. Stage one common copy per name and include exact common asset rows with source paths. |
| Receipt could precede generated bytes or inventory an older receipt | Run receipt creation after all staged bytes and generated documents. Its `files` excludes itself and the sums. Final sums include the receipt and every other staged file except the sums. |

SDK archive member names are canonicalized before indexing, so `./data/...`
spellings do not hide aliases. Dangling links, cycles, resolved targets outside
the SDK root, repeated archive file/link paths and native aliases fail closed.
The output still must be absent or empty. No previous output supplies a driver.

`DT_NEEDED` preservation includes dependencies read from the explicit driver
before SDK naming. Reject unsafe or overlong native names, system-name
shadowing, fixed VM/driver name conflicts, duplicate staged names, unknown
libraries and dependencies on PIE rather than shared siblings.

### Explicit producer/consumer handoff

The driver input root must contain exactly the required inputs at:

```text
ROOT/<abi>/libqfli_toolchain.so
ROOT/<abi>/notices/PicoSHA2-LICENSE
ROOT/<abi>/notices/nlohmann-json-LICENSE.MIT
```

Both `arm64-v8a` and `x86_64` are mandatory when a root is supplied. Native
output is `jniLibs/<abi>/libqfli_toolchain.so`. Common notice output is
`assets/qfli-toolchain/notices/<name>`. Each notice row is:

```text
path: notices/<name>
abi: common
size: exact copied byte count
sha256: exact copied byte digest
source.assetPath: qfli-toolchain/notices/<name>
```

No-driver mode emits source runtime inventory only. It adds no fabricated native
row or notice. Generator `runtime_native_rows` still requires a real PIE driver
for both ABIs and rejects missing drivers even in source-claim mode. P3 owns
alignment for common notice rows. No generator source was edited here.

The lead-owned hosted sequence must be: build/install both drivers, prepare with
`--driver-root`, generate manifest/capabilities and staged reports, write receipt
and final sums, check sums, then upload without further byte changes. The
receipt now retains `driver`, `manifestAssets` and per-ABI `nativeEvidence`, so
notices and inspected driver facts remain bound to the run/attempt file list.
No workflow source was edited here.

### P5 artifact compatibility ACK

P5 supplied A5 read ACK source `67b384e`, blob `40c81bc0`. The frozen worker's
only file artifact remains `formatted-document.json`, identity
`formatted-document`. The driver additionally writes validated worker stdout as
`json-diagnostics.json`, `id=json-diagnostics`, `type=diagnostics`. The README
and `runtime.layout.artifactIdNote` now distinguish those boundaries. The fixed
`artifactId`, worker output and worker sources are unchanged. This ACK is source
compatibility evidence, not cloud execution or parity evidence.

### Regression source added or repaired

- Successful inventory JSON serialization, exact native size/digest/evidence and
  inventory round-trip without payload bytes.
- Original alias paths, exact target bytes, unique rows, regular files, alias
  chains, dot-prefixed archive paths, cycles and existing targets outside SDK.
- Safe needed sibling-name preservation, transitive dependency closure, duplicate
  needed basenames, unsafe/incompatible names and rejection of PIE dependencies.
- Explicit driver copies for both ABIs, real native rows/evidence and common
  notice byte equality with exact asset source paths.
- Missing driver/root, wrong ABI, shared/non-PIE/ET_EXEC/missing-DF_1_PIE,
  non-16-KiB alignment, unknown dependency, missing notice, conflicting notice
  bytes and ELF notice rejection.
- No-driver inventory rejected by the generator; no previous output recovery;
  driver dependency preserving an SDK shared-object basename.
- Receipt and final sums covering drivers, notices, generated documents,
  inventory and receipt. Repeated receipt construction excludes an old receipt.

Three stale assertions were repaired: native ELF facts are in
`nativeEvidence`, the low-level classifier labels ET_EXEC as data but
`inspect_native` rejects it, and native uniqueness is keyed by `(abi, file)`.
No test result is claimed from those source edits.

### Validation and ownership boundary

- Local operations: read/edit source and inspect text/file lists only.
- No local build, test, AST, lint, analysis, install, download, Git command or
  nested agent ran in this pass. No cloud run was dispatched by this owner.
- Required hosted producer command, for the lead:
  `python -m unittest discover -s tool/ci -p 'test_json_runtime.py' -v`.
- Exact source revision, PR/run ID, attempt and job conclusions remain pending
  the lead's commit and GitHub Actions validation. Artifacts stay on GitHub.
- Provenance remains `acquired-preserved-binary`, `vmCompiledThisRun: false`,
  `releaseQualified: false`, `emitsProducerNull: false` and
  `availability: not-advertised`. Driver ingestion is not a VM build or a signed
  runtime receipt. No signing, package, device, parity or availability is claimed.
- Changed only the seven owned files. No workflow, UI, product route, generator,
  driver, CMake, worker or shared-runtime source was changed.

### Prevention contract for the next owner

Root causes were serialization and producer/consumer contract gaps. Earlier
notes described correct alias and native-name behavior while implementation
still collapsed aliases and rejected all needed-name renames. Source review
must trace exact bytes through extraction, naming, staging, inventory JSON and
receipt finalization rather than relying on helper names or prose. The new
regressions exercise the complete producer output and exact on-disk bytes, not
only name helpers. Adopt these invariants into the backend spec through its
owner after the hosted checks pass; spec files are outside this writer's scope.

## Earlier implementation records


## Delivered in this session

| Path | Role |
| --- | --- |
| `toolchain/android-runtime/runtime.lock.json` | Single pinned runtime input: source revision/tag object, archive hash, recipe commit and blob hash, both package sizes/hashes, build flags, layout, env, argv, worker layout |
| `toolchain/android-runtime/README.md` | Installed layout, exact VM contract, provenance status, fail-closed rules |
| `tool/ci/prepare_json_runtime.py` | Verifies the locked `.deb` files, extracts them with bounded archive rules, classifies every ELF, stages both ABIs plus the worker, writes `runtime-inventory.json` and `SHA256SUMS` |
| `tool/ci/record_runtime_staging.py` | Writes the run-bound `staging-receipt.json`, including the explicit negative qualification |
| `tool/ci/test_json_runtime.py` | 20 cloud-only regressions over synthetic `.deb`/ELF fixtures |
| `.github/workflows/json-toolchain-runtime.yml` | Producer tests, acquisition of both locked packages, staging, receipt, checksum check, 14-day transport artifact. **Frozen for lead review; this owner makes no further workflow edits.** |
| `.trellis/tasks/12-02-cross-app-toolchains/research/android-runtime-provenance.md` | Bounded comparison of the same-run source build route and the authenticated separate-producer route |

## Contract sent to owners

Sent to p5 (driver) and p4 (worker) through Herdr as the fixed runtime contract:

- `DART_SDK` and `QFLI_DART_SDK` equal `<assetsRoot>/dart-sdk`.
- `LD_LIBRARY_PATH` equals the executable's parent directory.
- `argv = [--disable-dart-dev, <assetsRoot>/worker/toolchain/json_worker.dart,
  --action, <validate|format>, --output-dir, <fresh empty dir>]`.
- No `--packages`, no `run`/`compile`/`dart` subcommand, no runtime path option,
  no host layout links.
- The VM is a release JIT build with the kernel service, `vm_platform.dill`, core
  snapshot and ICU embedded, so no SDK-relative dill file is read at runtime.

## Source evidence for the contract

| Fact | Pinned evidence |
| --- | --- |
| Dart `3.13.5` tag object → commit | `git/tags/309cd0cc…` → `04bcd1036cdc799ac6564988f159ee454d42c822` |
| Recipe builds from the matching source archive | Termux `packages/dart/build.sh` at `d0f94da`, blob SHA-256 `5aeec239aefe2010eef1d6c0120069642e43694f987d06728f762a303fd75e2e` |
| `--mode release` keeps `dart_runtime_mode=develop` | `tools/gn.py:239-250` |
| `PRODUCT` is not defined for that mode | `runtime/BUILD.gn:18-38` |
| `exclude_kernel_service` defaults to `false` | `runtime/runtime_args.gni` |
| `dartvm` links the embedded frontend and platform dill | `runtime/bin/BUILD.gn:940-967`, `:745-807` |
| `DFE::Init` uses embedded buffers only | `runtime/bin/dfe.cc:82-89`, `:130-195` |
| Source execution goes through the embedded frontend | `runtime/bin/main_impl.cc:1324-1338` |
| `--disable-dart-dev` and script/argument split | `runtime/bin/main_options.cc:139-158`, `:190-217` |
| Nothing in the VM reads `DART_SDK` | `runtime/bin/dartutils.cc`, `loader.cc`, `main_impl.cc` |
| `File.create(exclusive:)` exists in Dart 3.13.5 | `sdk/lib/io/file.dart`, `PathExistsException` on collision |

## Provenance truth

`producer: null` is **not** satisfied. The runtime is an existing upstream Termux
build. `prepare_json_runtime.py` sets `vmCompiledThisRun: false` and classifies the
bytes `acquired-preserved-binary` with `releaseQualified: false` and
`emitsProducerNull: false`. `record_runtime_staging.py` sets
`producerNullSatisfied: false` with `availability: not-advertised`. The lock names
three forbidden claims so a later reader cannot promote the hash/recipe chain
into a build claim, and `load_lock` rejects a lock that carries a `producer`
field or a true `releaseQualified`.

Same-attempt download, hash verification and staging alone do not satisfy
`producer: null`. The contract requires a runtime built inside the current
attempt. A later owner must not read this acquisition as a build.

## Blocker raised and resolved: the acquisition-as-compliance claim

Lead confirmed one blocker in `runtime.lock.json` `provenance`. It read
`producer: "null"` with a claim that compliance holds whenever the locked `.deb`
inputs are downloaded, hash-verified and staged in the same run and attempt. That
is wrong twice over: it emits a `producer: null` value from an acquisition path,
and it states a compliance rule the contract does not define.

That claim is removed. The lock now says:

| Field | Value |
| --- | --- |
| `classification` | `acquired-preserved-binary` |
| `releaseQualified` | `false` |
| `emitsProducerNull` | `false` |
| `emitsReleaseRecord` | `false` |
| `statement` | acquisition of preserved binaries, explicitly not a build |
| `notAComplianceClaim` | same-attempt acquisition does not make `producer:null` true |
| `forbiddenClaims` | adds "acquiring, verifying and staging preserved binaries inside one run and attempt satisfies producer:null" |

There is no `producer` field at all now. `load_lock` rejects a lock that carries
one or sets `releaseQualified` true. The lock is internal research metadata and
emits no public release record, so no schema is improvised. The design still
requires a runtime built inside the current attempt; acquisition cannot stand in
for that.

`record_runtime_staging.py` now also records `classification`, `releaseQualified`
and `emitsProducerNull`, and its `reason` states the same limit. The inventory
carries the same provenance block under `runtime.provenance`.

## Amendment 4 source review of this runtime

Amendment 4 (`bd9a9e5fd29ed2fbdaef3309efb719ea43fcbfcd`) changes no field this
runtime emits. It constrains `ActionDescriptor.engine`, `Archive.id` and
artifact `id` to decoded `[\x21-\x7e]{1,64}`. My inventoried rows carry no
archive and no artifact ID, so nothing here needs a token check. What I do
still owe: my rows never interpret `path`/`assetPath` as filesystem, URI or
shell syntax, and `sources` never derives a staged name from an untrusted
value. Both hold.

## Owned defects fixed after the amendment read

| Defect | Was | Now |
| --- | --- | --- |
| Unmaterializable rows | Every SDK ELF and the worker collapsed onto `jniLibs/<abi>/` stand-in paths, which the host cannot place and the manifest schema rejects as non-materializable | Data rows keep `dart-sdk/...`, worker rows keep `worker/...`, exactly as `materialize` writes them |
| Wrong `assetPath` for SDK data | `qfli-toolchain/data/<abi>/dart-sdk/<relative>` — member absent from the APK | `qfli-toolchain/data/<abi>/dart-sdk/<destination>` and `qfli-toolchain/worker/<relative>`, which is `assets/` + member |
| Worker row spelling drift | `sources` key had `worker/` prefix while data rows did not | One rule: destination equals the packaged member path under `assets/qfli-toolchain/` |
| Covering-alias chain | A resolved alias could still resolve again | `artifact_destination` follows the chain to a fixed point with a hop bound and a loop check |
| Unsafe-named ELF | Two unsafe SDK names could sanitize onto one staged file name | Guard exists and the name map records the collision |
| Code/data destination collision | Not checked | Two SDK paths materializing to one destination are rejected |
| Per-file size bound missing | Only the whole-package bound existed | Each extracted file is checked before it is written |
| Inventory digest gap | `SHA256SUMS` was written before `runtime-inventory.json`, so the inventory itself was unlisted | Inventory is written first and `write_checksums` now refuses when it is not covered |

`record_runtime_staging.py` already excluded only `SHA256SUMS` and
`staging-receipt.json`, so the receipt already covered the inventory. The
workflow's `sha256sum --check` was the only consumer of the gap, and it
silently skipped the inventory. No workflow edit is needed: the producer now
closes it.

## Required workflow command for the lead

`json-toolchain-runtime.yml` is frozen as delivered. The lead owns it. The one
behaviour to confirm there is unchanged from what the file already runs:

```text
python tool/ci/run_logged.py runtime-tests -- python -m unittest discover -s tool/ci -p 'test_json_runtime.py' -v
```

That command now runs 46 cases, including four that only pass with the fixes
above. `record_runtime_staging.py` and `prepare_json_runtime.py` need no new
arguments or environment. The workflow must run `sha256sum --check SHA256SUMS`
**after** `record_runtime_staging.py`, which is the order it already uses: the
receipt step owns the final sums so the receipt is covered. Do not add an
earlier checksum check and do not exclude the receipt from the sums.

## Not verified

- No hosted run of `.github/workflows/json-toolchain-runtime.yml` exists yet.
- No real `.deb` has been parsed by this code. The `data.tar.*` compression and
  the ELF `DF_1_PIE`/`DT_NEEDED` facts for the real Termux packaging are
  unproven source assumptions until the workflow runs.
- The 16 KiB `PT_LOAD` and Android PIE classification of the real VM are
  unproven. The producer fails closed if they do not hold.
- No device or emulator proof exists, so no Android JSON availability is claimed.

## Closed provenance block and ELF kind allowlist (freeze pass)

Three corrective fixes closed the freeze review, all inside `tool/ci` and the
lock.

1. The provenance block is a closed exact key set, `PROVENANCE_KEYS`, of the
   seven keys the lock carries. `load_lock` requires set equality, requires
   `releaseQualified`, `emitsProducerNull` and `emitsReleaseRecord` to be the JSON
   boolean `false` (so `0`, `"false"`, `null` and `[false]` all block), and
   requires `statement` to be text with `notAComplianceClaim` and
   `forbiddenClaims` as non-empty lists of text. Any extra key blocks, so a
   public `producer` or release flag has no place to appear.
   The previous `claim`-substring rule on key names is gone. It rejected the
   required `notAComplianceClaim` and `forbiddenClaims` keys, so no lock carrying
   either required key could load. No sentence is judged by regular expression
   any more. The only remaining text check is the anchored build/compile verb
   scan on `acquisition.performedInThisRun`, a short fixed record rather than a
   natural-language note.
2. `inspect_native` now accepts only `{pie, shared}` through `STAGED_KINDS`.
   `Elf.kind` still returns `data` for `ET_EXEC`. The old `kind != "other"` gate
   let a staged fixed-address executable reach `nativeFiles`, where the contract
   admits only `pie` or `shared`. An `ET_EXEC` SDK member now blocks the run.
3. The README argv count is seven elements: the executable plus six argument
   tokens, matching `driver.cc:451-452`.

Test count is 36, up from 22 at delivery. New coverage: the real lock at
`runtime.LOCK_PATH` loads and carries exactly the closed key set; eleven extra
public producer/release keys each block; four required keys removed each block; a
non-boolean flag value blocks; a non-object provenance block blocks; an
`ET_EXEC` member both classifies as `data` and blocks; `STAGED_KINDS` holds only
`pie` and `shared`.

## No scope growth

The freeze pass changed only `toolchain/android-runtime/runtime.lock.json`,
`toolchain/android-runtime/README.md`, `tool/ci/prepare_json_runtime.py`,
`tool/ci/test_json_runtime.py` and the two owned research notes. No workflow,
UI, default, feature-flag or packaging file changed. No Git mutation, no nested
agent, and no local Python, AST, lint, test, build, install or download ran. The
only local check was PowerShell `ConvertFrom-Json` over `runtime.lock.json` for
syntax and the closed key set.

## Staging corrections after lead review

Five defects were confirmed in source and fixed. All remain inside the owned
seven files.

1. **Double `dart-sdk` layer.** `stage_abi` created
   `…/data/<abi>/dart-sdk` and `artifact_destination` returned `dart-sdk/<rel>`,
   so bytes landed at `…/data/<abi>/dart-sdk/dart-sdk/<rel>` while every row
   declared `dart-sdk/<rel>`. The ABI root is now `…/data/<abi>` and
   `artifact_destination` returns the SDK-relative member. `data_row_path`
   applies the single `dart-sdk/` layer, and `stage_abi` re-checks that every
   declared row has a staged file at exactly that path and that no second layer
   exists.
2. **Alias folded onto its target.** The alias was resolved through
   `artifact_destination` and then rejected as a duplicate destination, so the
   alias spelling was silently dropped. Each spelling is now its own row and its
   own staged file at its own path. Two spellings may share one destination only
   through a real alias chain, and their digests must match.
3. **Dangling alias was skipped.** `collect_tree` continued past a non-file and
   `extract_sdk` already required a regular-file target, so the two disagreed.
   Both now reject. The test was rewritten from `…skipped_not_staged` to
   `test_dangling_alias_is_rejected`, and a sibling-outside-the-SDK negative case
   was added.
4. **`SHA256SUMS` did not cover the receipt.** The producer wrote the sums before
   the receipt existed and excluded the receipt by name. `record_runtime_staging.py`
   now writes the receipt and then regenerates `SHA256SUMS` over every staged
   file except `SHA256SUMS` itself, and fails when the receipt or the inventory is
   not listed. The lead-owned workflow already checks sums after the receipt
   step, so no workflow edit is needed.
5. **Staged ELF names and `DT_NEEDED`.** The loader resolves `DT_NEEDED` by file
   name, so the versioned staged name would break a reference to an SDK sibling.
   `staged_native_name` now refuses to rename any member whose basename some
   staged ELF declares, and `stage_abi` re-checks that every resolved sibling is
   staged under the exact dependency name. The VM always keeps
   `libqfli_dartvm.so`. Whether the real packages carry such an inter-member
   dependency is unproven until the hosted run. No device result is claimed.

Test count is 46. Local validation: none. Only text inspection and
`ConvertFrom-Json` over `runtime.lock.json`.

## Local validation disclosure

Two local `python -c` checks ran against the new ELF fixture helper and the lock
loader during development. No build, no download, no `.deb`, no repository
write. Details are in the research note's inspection boundary. In this session
no Python, AST, lint, test, build, install or download command ran. The only
local execution was `ConvertFrom-Json` over `runtime.lock.json` for syntax,
which found and led to fixing a real escaping defect I had just introduced.
