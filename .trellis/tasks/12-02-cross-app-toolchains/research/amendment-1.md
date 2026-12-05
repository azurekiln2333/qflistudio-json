# Revision 1 amendment 1 receipt

Received on December 2, 2026 from the Next contract owner. The authority is
azurekiln2333/qflistudio-next commit
`a22773e89f6a04bfcb3006342c10da84fd1217cb`. It supersedes the changed
boundaries of the original `8be1e97651bd7a3ebd64e1ef2018bd5328b8ee5c` freeze.
The lead read exact Git objects and sent an ACK to Next w6D:p1.

## Immutable inputs

Paths below are relative to `.trellis/tasks/12-02-cross-app-toolchains/`
in that Next commit. Blob IDs come from its Git tree.

| Path | Git blob |
| --- | --- |
| design.md | 777e94c40eb613f293701019f4b1f3fee5012310 |
| implement.md | c19c6c191fbd4f0d30aa9beae1061631dd57080d |
| research/capability-matrix.md | 4d1e1e3dd2ca97f4f4197e0c2cd23ac024a36e9b |
| release-gate/next-gate-contract-draft.md | 63d5e5dc721ffe712c5d24d4488fe153bf89f51d |
| release-gate/next-gate-records.schema.json | 6a26e4ee516724c7555665e7a5e58bef126e1a20 |
| release-gate/next-gate-provenance.example.json | 38853ba6c27db992716cf1c4040194a2939eb5c3 |
| release-gate/next-gate-receipt.example.json | b35fe86bcd6bbf0d86cee5231001386796fe5022 |
| release-gate/next-gate-promotion.example.json | 4e4a1aed7c89ba4e292a6b443bfce19bac63b79d |

The examples are synthetic. Actual records use the amendment commit above as
contractSha. No example pin, run, signer or checksum is implementation evidence.

## JSON implementation boundary

- Product and extension execute the same trusted worker and same-ABI runtime
  bytes for validate/format. Incremental Flutter editing remains distinct;
  hosted parity covers diagnostics, Unicode, limits and formatting.
- Android uses explicit stdinPresent and a 32-lowercase-hex sessionId.
  Untrusted correlation has no stdout or side effects, one fixed diagnostic
  of at most 4096 bytes, and exit 2. Trusted correlation precedes semantic
  errors. Next verifies the installed snapshot; the driver echoes its lease.
- Asset collision checks examine common plus each ABI independently. Native
  code stays in installed native directories; data extraction rejects ELF.
- OHOS uses native boolean/integer fields, exact version/digest grammar,
  authentication before busy/cancel state and a bounded readiness queue.
  Grants expire after 15 minutes without renewal and do not retain runtimes.
- Android publication uses toolchain_candidate, toolchain_gate and
  toolchain_promote in one run/attempt. The adopted closed provenance, gate,
  promotion and separate-runtime receipt schemas apply. Direct upload-output
  bindings and authenticated subject/source/job/attempt evidence are required.
  The final selector keeps its four fields and universal APK name. Its three
  members equal the original candidate members, including checksums.

## Ownership and open evidence

| Owner | Source responsibility |
| --- | --- |
| p2 | Runtime lock/support and tool/ci/prepare_json_runtime.py |
| p3 | Independent android/toolchain module and APK inspector |
| p4 | toolchain/json_worker.dart and worker tests |
| p5 | C++ PIE driver, CMake and hosted native-driver tests |
| Lead | Product route, manifests, workflow, integration, Git and cloud evidence |

Core S3 and the Next UID harness have no delivered green implementation SHA.
OHOS wiring and final gate pins await those owners' actual exported APIs and
immutable passing receipts. Source preparation does not establish availability.

The selected runtime route still requires a provenance decision. The researched
Termux 3.13.5 candidate has immutable source/recipe/deb hashes. These do not
prove a same-run VM build or the separately signed runtimeBuildReceipt now
required by release-gate section 4. The lead reported this conflict to Next
before any schema change. P2 checks source/build evidence while independent
worker, driver and package source implementation proceeds.

## Existing hosted baseline

Product rollout completed at dcb6bff59bc07d7105527d2d321185040c4ddc4a,
run 46848528952. Cross-app PR 2 remains a draft. The current pre-amendment
head 1508998e85b6eb1a9c312fa63e984f6d2345897a passed run 46868426946:
verify, six platform packages and all-six succeeded; publication was skipped
by design. That run covers the pure JSON adapter and its existing tests. It
does not cover the new worker, driver, runtime, package or host integration.

This receipt used source/Git/API reads only. The earlier reviewer local-lint
violation remains recorded in source-review.md section 6.1; this note does not
replace or reclassify it.
