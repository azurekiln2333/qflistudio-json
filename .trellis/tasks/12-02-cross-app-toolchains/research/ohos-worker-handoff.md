# OHOS archive-worker handoff regressions

## Scope and source

Phase 2.1, execution-plan item 4: add hosted worker cancellation, lifetime and
parser-parity coverage without enabling the OHOS profile. The test implementation
is commit `d7d635a5f4cecb2521fc00fa5e4bb5347597c533` on
`feat/cross-app-toolchains`, PR 2.

Only `test/json_ohos_toolchain_bridge_test.dart` changed in that commit. It adds
three regressions using Core's actual `writePayloadZip` and the real
`JsonOhosToolchainTask` isolates:

1. Decode a two-file Core archive, mutate the caller's archive after worker
   construction, select its nested JSON entry, and pass the retained bytes to
   both validate and format. Compare the complete diagnostics bytes, formatted
   bytes, text, exit code and exact reply keys with `JsonToolchainAdapter`.
2. Carry syntax, duplicate-key, unsupported-integer and malformed-UTF-8 inputs
   through archive inspection and both operations. Compare the full private
   diagnostics object, including UTF-16 offsets, and require no formatted member
   on failure.
3. Cancel archive inspection immediately, require the same cancellation future
   for repeated calls, await cancellation and its terminal result, then complete
   a fresh archive-to-format handoff at the product's 50,000-node boundary.

Core input remains `97cad7ed134f6f9f3f1dae00a1a4a51586b4a524` in the workflow.
No runtime code, transport fields, dependencies, capabilities or workflow changed.

## Review and validation

The main session read the task artifacts and the frontend, backend, cloud-only,
JSON offline and cloud workflow guidelines. It reviewed the source diff directly;
no sub-agent, local build, test, analyzer, lint or dependency operation ran.
The existing PR-triggered `.github/workflows/app-installers.yml` verification job
runs this test through `flutter test --no-pub --reporter expanded` on GitHub.

The new commit has no hosted result recorded yet. Run ID, attempt, checked-out
source and job conclusion must be read after the coordinator pushes the shared
branch. Earlier run `47556669377` succeeded for head
`6a5446251809334e078bb2275f4dd711d8423c92`; it predates these regressions and is
not evidence for them.

Spec review required no change: this test-only increment exercises the existing
immutable-source, exact-diagnostic and worker-exit contracts in
`.trellis/spec/json-offline.md`. It introduces no new API or behavior decision.

## Ownership and acceptance boundary

Existing Pi `w9W:p3` owns the test and this receipt. Coordinator `w9W:p1` approved
the two scoped commits and owns the shared-branch push and PR follow-up. Other
agents' native bridge, Dart bridge and Android route changes are not part of this
increment.

Hosted Dart tests do not establish native caller authentication, URI grants,
15-minute output retention, installed OHOS behavior, Android SDK integrity,
signing, or release acceptance. OHOS capabilities remain empty and the grant
adapter remains unavailable. No package or artifact was downloaded locally.
