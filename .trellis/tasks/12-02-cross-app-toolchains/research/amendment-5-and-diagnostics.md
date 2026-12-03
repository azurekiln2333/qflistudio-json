# Amendment 5 and JSON diagnostics mapping — 2026-12-04

The lead read Next commit `67b384e0be946af43796852ceb920f15ee0b5c42`
through exact Git objects in the contract checkout. Under its
`.trellis/tasks/12-02-cross-app-toolchains/`, the sources are:

- `design.md`: blob `40c81bc0e2da3c9339ecaab8c0069627d92c637a`.
- `implement.md`: blob `cc147c9026accc8ce5632305d81b9c73c28178cc`.
- `research/amendment5-review-receipt.md`: blob
  `2a0be7a9317f6caf8ad8f40047a21e12ffec86a0`.

Amendment 5 closes the decoded Android request and echoed lease package name
to fullmatch `[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+`, with
3..223 UTF-8 bytes. Decode escapes first, preserve case and exact identity,
and apply no normalization or per-segment limit. Invalid lease syntax rejects
before acceptance. A syntactically valid different identity remains a valid
portable envelope and is echoed exactly; Next owns catalog and installed
identity checks. A mismatched accepted lease is a host correlation failure.
P5 owns the native validator and hosted A46 regressions. No wire field,
version, OHOS rule or release-record limit changes.

## Existing diagnostics artifact mapping

The contract owner confirmed source compatibility with sections 3.1, 6.3 and 7.
This acknowledgement introduces no shared payload schema or protocol extension.
The frozen private worker remains `toolchain/json_worker.dart`, first committed
at `981c45b3766ab1bb8195da7e88d54c109452f0b9`. Its child stdout carries one
complete UTF-8 object without LF, at most 65536 bytes:

`{valid, failure, message, problems}`

Each problem has exactly `message`, `startOffset`, `endOffset`, `line`,
`column`. Positions retain zero-based half-open UTF-16 offsets and one-based
line/column. Diagnostic strings permit decoded NUL. Path and token restrictions
remain separate. The worker writes complete formatted output before its reply.

The native driver validates complete bytes and schema, then writes those exact
bytes to an exclusive owned mode-0600 `json-diagnostics.json` in its private
output directory. The typed descriptor uses ID `json-diagnostics`, type
`diagnostics`, ABI `none` and runMode `none`. It binds the canonical relative
path, actual size and SHA-256. The action declares `diagnostics` output;
successful format also requires its original `formatted-document` artifact.
Check aggregate effective file/byte quotas before emitting descriptors. Never
write into the input snapshot or forward semantic frames as program stdout.

The product host reopens and verifies the artifacts before parsing the private
payload. Public terminal failure mappings stay unchanged. Late cancellation or
timeout preserves its terminal result and discards output. Generic Next typed
artifact import is compatible; structured Next diagnostics interpretation
has not been delivered or accepted.

## Hosted evidence and open gates

JSON source `2c84379bada3415c0c2bc82e82e37c977ef34cdb` completed run
`47199967928`: verification job `144588572226`, all six platform jobs and the
all-six gate succeeded. Publication was skipped by policy. This run covers the
committed adapter, private worker, shared Dart service and timeout correction.
It does not cover the later uncommitted driver, native host, runtime staging or
product-route changes.

Core reports no accepted merged-green S3. Its formatter and ToolsGrid hooks are
source-complete in PR 5, with API guide at
`81059c4d9e4c668109eecd6262c65c1b55ad85c1`; this is not a replacement dependency
pin. Keep Core `8e031313ffc8d531c5a6b4d131f721f35da04c86` until its accepted
receipt arrives. Runtime provenance, Next UID execution and accepted harness,
uploader and verifier pins remain separate open gates. Availability and release
qualification remain false.
