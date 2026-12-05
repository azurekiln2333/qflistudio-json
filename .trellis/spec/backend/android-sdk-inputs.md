# Android SDK input checks

## 1. Scope and trigger

Apply this contract to `tool/ci/build_json_android_sdk.py` and its runtime
regressions. All execution belongs to GitHub Actions. Local work reads source
and hashes only. The locked SDK, depot, client, image and 21 package instances
remain distinct inputs.

## 2. Signatures

`verify_cipd_integrity(client, workspace, expected)` checks the installed
destination/package/instance map before `gclient runhooks`. The pinned client
command is `puppet-check-updates -root ROOT -ensure-file FILE -json-output JSON
-disable-network`. Its private ensure file specifies `$ParanoidMode
CheckIntegrity`, `$OverrideInstallMode copy` and exact immutable instances.

## 3. Contracts

Accept only integer exit code `5` and fresh bounded JSON whose only permitted
field is `result`, omitted, null or an empty object. Exit `0` can represent
actions or a fatal error. Even exit `5` does not prove output writing succeeded.
Keep scratch outside the source and SDK checkout and remove it on either result.

Preserve raw resolved dependency keys. Only one optional terminal slash is
removed from a validated destination when comparing installed tuples. Preserve
exact map equality, duplicate rejection and the original package instances.

LUCI `3a05b9437e30d94dc2a107c1a3448cd8b50bc537` implements presence and symlink
reachability checks in `deployer/deployer.go`, with a content-integrity TODO at
line 1352. A healthy deployment plan is not independent installed-body hashing.
Neither installed inventory nor the rewritten deployed manifest proves the
original ZIP digest. Preserve that limitation in evidence and qualification.

Failure diagnostics are observations only. Capture safe checker JSON before
scratch cleanup. Fixed sysroot probes and bounded deployed metadata reads must
use anchored no-follow directory descriptors. Never convert action strings into
paths. Escape log content, bound output and preserve the original failure even
if diagnostic capture or logging raises. Do not run repair or hooks to obtain
diagnostic evidence.

## 4. Validation and error matrix

| Condition | Required result |
| --- | --- |
| Non-integer or non-5 checker exit | Fail before hooks |
| Missing, stale, linked, changing, oversized or invalid checker JSON | Fail |
| Unknown fields or nonempty action map | Fail |
| Diagnostic metadata is missing or unsafe | Report unavailable; retain failure |
| Diagnostic helper or log sink raises | Retain the original gate exception |
| Installed tuples differ, including destination | Fail before integrity command |
| Only declaration/manifest/presence evidence exists | No content-hash claim |

## 5. Good, base and bad cases

- Good: installed tuples match; the pinned copy-mode dry run returns `5` with
  safe empty-result JSON; the helper proceeds to hooks.
- Base: the sysroot produces relink actions; bounded diagnostics record actual
  link metadata and the helper still fails before hooks.
- Bad: ignore relink actions, change pins without review, repair the deployment,
  or call a matching declared instance a verified file-content receipt.

## 6. Tests required

Run `test_json_runtime.py` in the hosted producer and verification jobs. Exercise
the real integrity function with a fake subprocess. Cover healthy results,
non-5 exits, action maps, unsafe output files, mutation, malicious log text,
parent symlinks, bounded link chains, manifest bounds, diagnostic exceptions
and the actual caller's exclusion of hooks after failure.

## 7. Wrong and correct

Wrong: throw away the check JSON before observing the failure, repeatedly rerun
the same inputs, or bypass the check because four dangling links look familiar.

Correct: retain bounded observations in hosted logs, bind them to the exact
revision/run/attempt, keep the failure and use new evidence for any separately
reviewed verifier or input decision. A diagnostic-only patch is not acceptance.
