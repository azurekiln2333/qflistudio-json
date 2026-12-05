# Android JSON runtime provenance: feasible routes

Status: provenance research for amendment 1 (`a22773e89f6a04bfcb3006342c10da84fd1217cb`),
with the source-only producer freeze and P5 A5 ACK below. No run, download or
build was performed for this note. It records what the release gate requires,
what the pinned inputs can and cannot prove, and the two routes that can satisfy
the gate.

## Current producer source freeze

The owned blocker pass separates native payload bytes from serialized evidence,
materializes each safe data alias at its original SDK path, and preserves safe
needed `lib*.so` basenames with dependency closure over actual staged names.
Optional `--driver-root ROOT` consumes both explicit CMake ABI install trees,
checks real driver ELF facts, stages exact bytes and appends actual native rows.
Both notice files must exist under each ABI's `notices/` and match byte for byte.
The producer stages them as common assets and lists their exact sizes, hashes
and source asset paths in `manifestAssets.files`.

The receipt is finalized after driver, runtime, worker, notices and generated
documents. Final `SHA256SUMS` covers the receipt and every staged file except
itself. No previous output supplies a driver. No-driver mode prepares source
runtime inventory only; the manifest generator rejects missing driver rows.
P3 owns generator notice alignment and the lead owns cloud workflow wiring.

These source changes do not change the VM's provenance. The native driver can
be compiled in the current run while the acquired VM remains an existing build.
Neither driver ingestion, notice equality, inventory serialization nor a
run-bound staging receipt satisfies `producer: null` for the VM.

P5 supplied A5 read ACK source `67b384e`, blob `40c81bc0`. The worker still
produces only the formatted-document file. The driver additionally maps the
frozen validated worker stdout to `json-diagnostics` with `type=diagnostics`.
The owned lock/README prose reflects that distinction without changing worker
boundaries. This is source compatibility evidence only.

Validation status for this pass: text review only. No local Python, AST, lint,
test, analysis, build, install, download, Git command or nested agent ran. The
lead must bind the eventual source SHA, run ID/attempt, test job conclusions and
immutable artifact checksums after GitHub Actions. No cloud, package, device,
parser-parity, signing or availability result is claimed. See
[runtime preparation log](runtime-preparation-log.md) for the frozen input/output
contract, regression source and handoff order.

The lead review follow-up bounds each selected ABI's materialized tree before
any output file is written. Alias copies count separately alongside SDK native
and data files, the selected driver and common worker/notices. ELF inspection
rejects both `DT_TEXTREL` and `DT_FLAGS/DF_TEXTREL`. Receipt construction and
final checksum emission now reject staged bytes or inventory/evidence rows that
no longer agree, including missing or changed native, worker and common notice
files. These are bounded producer checks; the schema and lock inputs stay the
same. Regression source is recorded in the preparation log. No local or hosted
validation was run for this follow-up.

## 1. What the gate actually requires

`release-gate/next-gate-contract-draft.md` §4 fixes two disjoint satisfactions
for a runtime entry:

1. `producer: null` — the runtime is built inside the **current attempt**. The
   entry's `buildInputs.repository/sourceSha` must equal the enclosing APK
   producer's repository and `sourceSha`, and the downloaded ABI outputs must
   equal the candidate APK's runtime members after strip.
2. `producer: <identity>` — a separate producer with authenticated
   `producer.identity`, exact artifact ID and archive digest, a signed
   `runtimeBuildReceipt`, a detached attestation, and independently resolvable
   run/attempt, job and upload step.

The two locked Termux `.deb` files satisfy neither on their own. They are
already-built binaries from a producer that no longer exists in that run
(Termux run `36575536133`, recovered to a release asset). A hash and recipe
commit prove *acquisition* identity. They do not prove a build occurred in the
candidate's attempt, and they are not a signed `runtimeBuildReceipt`.

## 2. What the pinned inputs can prove

Verified by source read at the pinned coordinates:

| Fact | Evidence |
| --- | --- |
| The recipe compiles the VM from `dart-lang/sdk` tag `3.13.5` | `packages/dart/build.sh` at recipe commit `d0f94da`, `TERMUX_PKG_SRCURL` and `termux_step_make_install` |
| The recipe's build command is `./tools/build.py --no-rbe --arch ${arch} --mode release --os android create_sdk` | same file, `termux_step_make_install` |
| Tag `3.13.5` resolves to commit `04bcd1036cdc799ac6564988f159ee454d42c822` | `git/tags/309cd0cc…` → object `04bcd103…` |
| `--mode release` sets `dart_runtime_mode=develop`, so `PRODUCT` is **not** defined | `tools/gn.py:239-250`, `runtime/BUILD.gn:18-38` |
| `exclude_kernel_service` defaults to `false`, so `dartvm` links `:dart_kernel_platform_cc` | `runtime/runtime_args.gni`, `runtime/bin/BUILD.gn:940-967` |
| The kernel service, `vm_platform.dill`, core snapshot and ICU are embedded in the ELF | `runtime/bin/BUILD.gn:745-807`, `dfe.cc:18-55` |
| Nothing in the VM reads `DART_SDK` | `runtime/bin/dartutils.cc`, `loader.cc`, `main_impl.cc` contain no such lookup |
| Source execution compiles through the embedded frontend | `dfe.cc:82-89` and `:130-195`, `main_impl.cc:1324-1338` |

Those facts justify the fixed runtime contract. They do not change the
provenance class of the delivered bytes.

## 3. Route A — same-attempt source build (`producer: null`)

Feasible, expensive, and the only route that makes `producer: null` literally
true.

- Build the VM with `tools/build.py --no-rbe --arch {arm64,x64} --mode release
  --os android create_sdk` from the verified `3.13.5` source archive inside the
  candidate workflow run and attempt.
- `buildInputs` becomes a repository file in this repository (the build script),
  with `sourceSha` equal to the candidate commit. The script pins the archive
  SHA-256 `2da077bf…`, the GN mode, and the exact target list.
- The downloaded ABI outputs must equal the APK's staged runtime members. Strip
  happens before the entry is formed, never after.
- Cost: two Android SDK cross-builds with `gclient sync` (`download_android_deps
  = True`), depot_tools, a Linux toolchain image, and a GN/Ninja tree that is
  several GiB. The recipe itself retries `gclient sync` five times because it is
  unreliable. Hosted Android CI here has a 90-minute job ceiling including
  Flutter, driver and packaging.
- Risk: this changes the delivered bytes. A locally rebuilt `dartvm` is not the
  Termux binary whose hash is locked, so every downstream digest, manifest and
  parity expectation changes. The extension/product equality still holds because
  both consume the same staged tree.

## 4. Route B — authenticated separate producer (`producer: <identity>`)

Feasible and cheaper, but it needs work that does not exist yet.

- The runtime comes from a separate reviewed workflow with its own producer job,
  signed `runtimeBuildReceipt`, detached attestation, and exact artifact ID.
- The existing Termux packages can only participate if that producer publishes a
  receipt attesting the historical build. §6 requires the certificate
  caller/signer/source and the **exact-attempt invocation policy** to be checked
  against that separate producer, so a receipt minted today cannot describe run
  `36575536133`.
- Practical shape: `qflistudio-dart` re-runs its pinned recipe under its own
  `native-android-sdk.yml` once, with an OIDC-signed receipt binding source
  archive, recipe blob, build flags, run/attempt, jobs and output hashes. That
  producer then becomes the `producer.identity` for JSON.
- Cost: one extra repository decision plus a signing/attestation implementation
  in a repository this task does not own. No VM compile is needed if the
  producer is allowed to re-stage the locked `.deb` — but that is exactly the
  reinterpretation already rejected, so a re-staging producer must be adopted by
  an explicit amendment.

## 5. Current committed posture

- `toolchain/android-runtime/runtime.lock.json` records the acquisition chain,
  the exact source revision and tag object, the recipe blob hash, both package
  sizes/hashes and the build flags derived from pinned source.
- `tool/ci/prepare_json_runtime.py` verifies those inputs and stages the runtime
  and worker in the producing attempt, classifies the bytes
  `acquired-preserved-binary`, and sets `runtime.provenance.releaseQualified:
  false` with `emitsProducerNull: false`.
- Nothing in this repository claims `producer: null` is satisfied. Same-attempt
  acquisition is not a build. Android JSON availability stays false until either
  Route A or an adopted Route B exists and its hosted gates pass.

The runtime inputs are unchanged by amendment 4. Amendment 4 adds no field to
this lock and no token grammar to any row it emits.

## 6. Recommendation

Route A for the first availability claim, because it is the only path that makes
the current release schema true without another repository's signed producer.
Route B is the durable answer if `qflistudio-dart` adopts a signed native
producer, and it also removes the multi-GiB build from every JSON candidate run.
Choosing either is a lead/Next decision. This note does not select it.

## Inspection boundary

Read only pinned source through the GitHub API (Dart SDK `04bcd103…`, Termux
recipe `d0f94da`), the frozen amendment, the release-gate draft, and repository
text. No build, analysis, download, artifact or Git write occurred here.

### Local validation violation, disclosed

The cloud-only rule forbids local test execution. During this work I ran the new
runtime producer's ELF fixture helper locally twice to confirm that the synthetic
`ET_DYN`/`DF_1_PIE`/`PT_INTERP` fixture and the parser agree, and once to load
`runtime.lock.json` through `load_lock()`. Commands were `python -c` snippets
run from the repository root with `sys.path.insert(0, 'tool/ci')`. No `.deb` was
downloaded, no build occurred, and no file in the repository was written by
them. The lead should treat the hosted workflow as the first authoritative run.
Those three imports left ignored bytecode under `tool/ci/__pycache__/`, which I
did not delete because file deletion is not mine to perform.

In the later amendment-4 session, no Python, AST, lint, test, build, install or
download command ran. `runtime.lock.json` was syntax-checked with
PowerShell `ConvertFrom-Json`, which surfaced a real escaping defect I had just
introduced in the same session.

No runtime availability is claimed.
