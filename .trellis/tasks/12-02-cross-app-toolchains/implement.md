# Execution and verification

1. Implement the shared JSON validate/format operation. Reuse the existing workbench parser and match current behavior for duplicate keys, Unicode, malformed UTF-8, number precision, depth, node limits, file limits and exact formatted output.
2. Implement the real Android driver and the independent extension packaging module. Compare product and extension runtime inputs and ABI payloads. Build and inspect both architectures and run behavioral tests on GitHub.
3. Integrate the manifest, canonical capabilities, packaging workflow and same-run receipt. Preserve the existing product packages. Bind the upload to package and advertised-action gates.
4. Pin the delivered green Core revision, then wire the OHOS receiver and both resource generators. Exercise authenticated callers, wrong identities, bounded transfer, output grants, cancellation, lifetime and parity on hosted checks.
5. Supply Next and release with immutable candidate evidence. Record each cross-repository acceptance gate separately. Merge code using a fully green PR, then verify main and retire the branch. A failed integration leaves that platform unavailable and the existing product usable.
