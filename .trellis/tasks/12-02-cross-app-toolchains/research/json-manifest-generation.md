# JSON manifest and capability generation: implementation record

Scope owned by p3: `android/toolchain/**`, `tool/ci/package_json_toolchain.py`,
`tool/ci/generate_json_toolchain_manifest.py`,
`tool/ci/test_json_toolchain_manifest.py` and the packaged
`research/capability-canonical-vectors.json` copy. Workflows, `.github/`, `lib/`,
`ohos/` and the release catalog belong to the lead.

## Contract source

Read from `bd9a9e5fd29ed2fbdaef3309efb719ea43fcbfcd` with `git show` in
`E:/MyNewProjects/Temp/qflistudio-next-toolchain-contract-20261202`:
`design.md`, `implement.md`, `research/amendment4-review-receipt.md`,
`research/ascii-token-clarification-draft.md` and
`research/capability-canonical-vectors.json`.

| File | Blob at `bd9a9e5` |
| --- | --- |
| `design.md` | `9ea3fe76c25afe3e007d338c06b15d4dd84892fc` |
| `implement.md` | `5c3356c780153bfdceb9601bffd610b63ce3fe75` |
| `research/capability-canonical-vectors.json` | `e08296014837f5095f462db3e62af126d8a6bb85` |

The local `design.md` and `implement.md` are older (blobs `d0de10d7…` and
`a940768e…`). They are root-owned and are not rewritten by this unit. The two
amendments that bind this work are amendment 4 (opaque ASCII token) and the
section-3 capability document shape.

## Canonical vector: exact bytes

The committed copy was written with `git cat-file blob <blob>` as raw bytes.
`git hash-object --no-filters` on the working copy returns
`e08296014837f5095f462db3e62af126d8a6bb85`.

Two accept vectors carry expected strings that a JSON-text round trip changes:

- `literal-unicode` expects `é中e` + U+0301 + U+2028 + U+2029 + U+1F600 + U+007F.
  Its `utf8Hex` is
  `7b2273223a22c3a9e4b8ad65cc81e280a8e280a9f09f98807f227d` and its `sha256`
  is `ee5ca9709ee6f94566ac103a2c469f1223458cb9463d027e4a5ea39ba78ec106`.
- `code-point-key-order` expects a key that is U+E000, not an escaped
  `\ue000`.

A writer that decodes and re-encodes the file produced an 8-byte-shorter file
with `éé` in the first vector. The repository pins the **blob**, and
`tool/ci/package_json_toolchain.py` embeds the same values as literals, so an
edit to either the file or the constant fails the hosted check.

`--self-test` reads the committed fixture, compares it with the embedded copy,
rejects any expected string that holds a UTF-16 surrogate, then executes all
four accept and seven reject vectors plus the amendment-4 token table. The
`manifest-tests` job runs it before `stage-runtime`.

## Capability claim versus availability

`tool/ci/generate_json_toolchain_manifest.py` is the single writer for
`assets/qfli-toolchain/capabilities.json` and
`assets/qfli-toolchain/manifest.json`. It reads only the staged
`runtime-inventory.json` and the staged bytes.

| Claim field | Value written | Source |
| --- | --- | --- |
| `sourceClaim` | `true` | the Android descriptors map to `toolchain/android-runtime/driver.cc` and `toolchain/json_worker.dart` |
| `runtimeAvailability` | `false` | never written by this program |
| `packageCandidate` | `false` without a receipt | `--staging-receipt` absent |
| `releaseQualified` | `false` | always; only the release verifier may assert it |
| `vmCompiledThisRun` | copied | `runtime.vmCompiledThisRun` |

Android declares `validate` and `format` with `engine: dart-3.13.5`,
`mode: document` and `stdinPolicy: none`. That matches the driver's fixed argv
and its rejection of program stdin (`driver.cc:550-556`). `format` declares the
`formatted-document` output the driver emits (`driver.cc:665-668`). OHOS is
explicitly empty (`actions: []`, `commands: {}`, `delivery: none`,
`presentation: receiver`, `nestedPath: false`) because this repository has no
receiver. The generator test rejects mirrored OHOS actions.

A receipt is accepted only when `qualification.availability == "qualified"` and
`qualification.producerNullSatisfied is true`. The current
`record_runtime_staging.py` writes `not-advertised` and `false`, so the hosted
job produces a source claim and no candidate. That is the fail-closed state the
contract requires.

## Native and asset inventory

`nativeFiles` is built from the actual `jniLibs/<abi>/` trees and cross-checked
against the inventory's recorded size and SHA-256. Both ABIs must carry
`libqfli_toolchain.so` and `libqfli_dartvm.so` as `pie`. A file the inventory
omits cannot slip in, and an undeclared file in `jniLibs/<abi>/` fails the run.

`assets.files` is built from `manifestAssets.files` and re-hashed from disk. The
worker rows keep `path: worker/...` and `abi: common`. Data rows keep
`path: dart-sdk/...`, `abi: <abi>` and
`source.assetPath: qfli-toolchain/data/<abi>/dart-sdk/...`, which is what
`prepare_json_runtime.py` writes. Layout `links` must stay empty.

## Inspector changes

`tool/ci/package_json_toolchain.py` now:

- uses the amendment-4 opaque token `[\x21-\x7e]{1,64}` for `Archive.id`;
- requires `manifest.languages` to equal the capability `languages`;
- checks `common` plus each ABI layout independently (§4.1);
- scans declared `links` against inventoried natives;
- decodes `AndroidManifest.xml` as binary XML and asserts the pure surface:
  no permission/component/service/receiver/provider, `hasCode=false`, exactly
  the seven metadata keys, 16 KiB per value, 32 KiB total;
- classifies each native member from real ELF program headers (`PT_INTERP` plus
  `DF_1_PIE` is `pie`), rejects text relocations, requires 16 KiB `PT_LOAD`
  alignment and known `DT_NEEDED`;
- requires the packaged manifest and capability bytes to equal the staged bytes;
- adds `--self-test`, with exit code 1 for a failed vector.

Packaging evidence still never proves execution, parity or signing.

## Local boundary

No Python, compile, AST, lint, test, build, download or install ran locally. The
fixture copy used `git cat-file` plus byte copying. Every assertion above lives
in `tool/ci/test_json_toolchain_manifest.py` and none was executed here.
