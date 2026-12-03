# Execution and verification

Contract: Next revision 1 amendment 4 at `bd9a9e5fd29ed2fbdaef3309efb719ea43fcbfcd`. Use [the current receipt](research/amendments-2-4.md) for source identities, ownership and the current runtime-provenance question. Contract pins and green implementation pins are separate inputs.

1. Implement the shared JSON validate/format operation. Reuse the existing workbench parser and match current behavior for duplicate keys, Unicode, malformed UTF-8, number precision, depth, node limits, file limits and exact formatted output.
2. Implement the trusted worker, real Android PIE driver, runtime preparation and independent extension packaging module. Integrate the same generated runtime/worker payloads into product execution. Compare both APK inventories per ABI and test editor/worker parity, action routing, output and cancellation on GitHub.
3. Integrate the manifest, canonical capabilities and same-run candidate/gate/promotion workflow. Preserve the existing product packages. Bind upload outputs directly through the reviewed job graph. Generate the adopted canonical provenance only from actual inputs; prebuilt acquisition is not a same-run VM build or a signed separate runtime receipt.
4. Pin the delivered green Core revision, then wire the OHOS receiver and both resource generators. Exercise authenticated callers, wrong identities, bounded transfer, output grants, cancellation, lifetime and parity on hosted checks.
5. Supply Next and release with immutable candidate evidence. Record each cross-repository acceptance gate separately. Merge code using a fully green PR, then verify main and retire the branch. A failed integration leaves that platform unavailable and the existing product usable.
