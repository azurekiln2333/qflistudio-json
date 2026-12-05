# Sysroot relink evidence — run 47556669375

Scope: this file records hosted observations for one run and compares them with
the authenticated original archive. It changes no code, no lock and no gate.
`tool/ci/build_json_android_sdk.py` is untouched. The integer exit-5 plus fresh
empty-result entry remains in force.

## Exact source binding

| Field | Value |
| --- | --- |
| Repository | `azurekiln2333/qflistudio-json`, PR 2 |
| Workflow | `.github/workflows/json-toolchain-runtime.yml` |
| Run | `47556669375`, attempt `1` |
| Event | `pull_request` |
| Head SHA | `6a5446251809334e078bb2275f4dd711d8423c92` |
| x86_64 SDK job | `145788473625`, failure |
| arm64-v8a SDK job | `145788473707`, failure |
| Stage job | `145789955403`, skipped |
| Product/extension package job | `145789955786`, skipped |

The same run's `145788386010` Android host job passed after the
`6a54462` Maven budget change. Producer `145788385966`, driver
`145788385984` and manifest `145788385650` passed. Only the two SDK jobs failed.

Sibling workflows at this head also succeeded: installers `47556669377` and
archive-only evidence `47556669526`. Neither shares a workspace with the SDK
jobs, so neither contributes a coherent installed snapshot for this run.

## Observed diagnostics

Both ABIs write byte-identical checker output. The x86_64 job emitted it at
`2026-12-05T19:00:39.1534716Z`; the arm64-v8a job at
`2026-12-05T19:01:19.2017618Z`.

| Record | x86_64 | arm64-v8a |
| --- | --- | --- |
| Checker exit | `0` | `0` |
| `check.json` bytes | `565` | `565` |
| `check.json` SHA-256 | `64b44c64f5f92e9cfc4b9258a757bfc944781f430cbb818547217ff0bac120a4` | identical |
| Repair actions | `1` | `1` |
| `to_relink` count | `4` | `4` |
| Deployed manifest bytes | `610699` | `610699` |
| Deployed manifest SHA-256 | `8a27d545b8f37d23e2e8a692b59822465a0ce6788d07fbccf361d53e7eca1849` | identical |
| Manifest `formatVersion` | `1.1` | `1.1` |
| Archive diagnostic | `no confirmed retained original ZIP location` | identical |

The private ensure scratch was `/work/json-cipd-integrity-zo0zfm3m` in the
x86_64 job. The checker command was `puppet-check-updates` with
`-disable-network`, so no package body was re-fetched.

Every one of the four probed paths is a symlink of mode `41471`, size `14`,
`links` `1`, with `readlink` `libGL.so.1.2.0` and a truncation flag of `false`.
Each target probe returned `[Errno 2] No such file or directory:
'libGL.so.1.2.0'`.

| Path | x86_64 inode | x86_64 `mtimeNs` | arm64-v8a inode | arm64-v8a `mtimeNs` |
| --- | --- | --- | --- | --- |
| `usr/lib/aarch64-linux-gnu/libGL.so` | `10524401` | `1796497193657325580` | `10528792` | `1796497233207051824` |
| `usr/lib/arm-linux-gnueabihf/libGL.so` | `10524379` | `1796497193656454652` | `10528771` | `1796497233204925149` |
| `usr/lib/i386-linux-gnu/libGL.so` | `10524427` | `1796497193658266325` | `10528816` | `1796497233208337557` |
| `usr/lib/x86_64-linux-gnu/libGL.so` | `10524461` | `1796497193660003679` | `10528853` | `1796497233211399687` |

Identity differs per extraction, as expected. The `device` value was `66305`
in both 2026-12-06 jobs and `64512` in the earlier `1b37fa2` observation. Mode,
size, link count and target text are identical across every observation so far.

## Link comparison against the original archive

The authenticated archive facts are in
[Original sysroot archive evidence](cipd-sysroot-archive-evidence.md#authenticated-original-facts):
complete raw archive `186388923` bytes, SHA-256
`74292855c62580620ffe9991eb564c22b48381dad5f3506dc5c3de4d1bb2aa55`.

| Original member row (`size` 0, `symlink` `libGL.so.1.2.0`) | Original archive | This deployment |
| --- | --- | --- |
| `usr/lib/aarch64-linux-gnu/libGL.so` | link present, sibling absent | link present, target absent |
| `usr/lib/arm-linux-gnueabihf/libGL.so` | link present, sibling absent | link present, target absent |
| `usr/lib/i386-linux-gnu/libGL.so` | link present, sibling absent | link present, target absent |
| `usr/lib/x86_64-linux-gnu/libGL.so` | link present, sibling absent | link present, target absent |

Four rows in the deployed manifest carry the same `name`, `size` `0` and
`symlink` fields that the original archive carries. The deployed entry therefore
reproduces the original entry rather than diverging from it. The raw target hex
`6c6962474c2e736f2e312e322e30` decodes to `libGL.so.1.2.0`, which matches the
deployed `readlink` exactly.

## Instance binding checked independently

| Check | Result |
| --- | --- |
| `source-build.lock.json` sysroot instance | `dCkoVcYlgGIP_pmR61ZMIrSDgdrV81BtxcPeTRuyqlUC` |
| `build_json_android_sdk.py:322` `CIPD_SYSROOT_INSTANCE` | same string |
| Base64url decode of the instance | 33 bytes |
| Final decoded byte (algorithm) | `2` |
| Decoded digest, 32 bytes | `74292855c62580620ffe9991eb564c22b48381dad5f3506dc5c3de4d1bb2aa55` |
| Archive receipt recorded SHA-256 | identical |

The instance, the lock, the committed constant and the archive receipt all name
the same immutable object.

## What this evidence establishes

- The replay reproduces earlier runs exactly. `check.json` SHA-256, manifest
  SHA-256, action count, all four paths and all four target texts match the
  `1b37fa2` and `f2de66a` observations.
- The rejection is deterministic across two independent hosted jobs and two
  ABIs. It is not a flake, not ABI-specific and not transport-related.
- The dangling links are archive-authentic. The original package ships these
  four links with no sibling, so the deployment is faithful to its input.

## What this evidence does not establish

- It does not establish installed byte integrity. The checker has a
  presence-only `CheckIntegrity` TODO at `deployer.go:1352` for the pinned
  revision, and no body hash was compared.
- It does not cover the other selected packages. A sibling absent from this one
  package does not prove that no other package or source owner requires it.
- It does not produce one coherent snapshot. The archive proof comes from a
  different run and a different workspace than these installed observations.
- It does not establish compiler usability, device execution, signing or
  release promotion.

## Why retrying cannot clear this gate

`build_json_android_sdk.py` requires `returncode == 5` and a fresh bounded empty
`result` before it proceeds. The pinned checker returns `5` only when it plans no
actions. It returned `0` here with one `to_repair` entry.

The cause is archive-authentic content, so no re-download, retry or larger
transfer budget can produce a different outcome. The four links are what the
locked instance contains. Repeating the same ensure file reproduces the same
four actions.

Two forward paths exist and neither is mine to take:

1. Adopt the reviewed content-verifier contract in
   [CIPD content verifier](../research/cipd-content-verifier-proposal.md). That
   file is proposal-only and requires explicit spec review plus hosted negative
   vectors.
2. Select a different locked sysroot instance whose entries are not dangling.
   That changes pinned inputs and needs the Next and Core owner decisions.

Until one of them is approved, every downstream gate stays blocked: runtime
staging, product-versus-extension package comparison, both-ABI package evidence
and the A47 device vectors.

## Maven transport retry budget in the same run

Commit `6a5446251809334e078bb2275f4dd711d8423c92` raises the bounded Maven
Central 429 budget from 3 attempts over 45 s to 5 attempts over 195 s in
`tool/ci/retry_android_maven.py`. The strict classifier is unchanged, so only
the budget grew.

Installers [run 47556669377](https://github.com/azurekiln2333/qflistudio-json/actions/runs/47556669377)
succeeded with all eight executed jobs green. Job `145788385899` ran
`packaging-tests`; all 18 `AndroidMavenRetryTests` reported `ok`.

The host job `145788386010` now passes after failing on HTTP 429 at the prior
head. It completed `:app:testDebugUnitTest` with `BUILD SUCCESSFUL in 3m 3s` on
its first Gradle attempt and logged no retry line. The run therefore proves the
change is non-breaking. It does not exercise attempts 4 and 5, so the wider
budget stays covered only by the unit regressions.

## Archive side re-verified across runs

The archive half of the comparison comes from a different run than the
installed observations. Both halves were re-checked through the GitHub API and
logs on 2026-12-06.

| Field | Value |
| --- | --- |
| Workflow | `.github/workflows/cipd-sysroot-evidence.yml` |
| Run | `47510607460`, attempt `1`, `pull_request` |
| Head SHA | `1c4d28ec053ebbac7379f7641cc55896be4cab2d` |
| Job | `145644758413`, `Authenticate the pinned sysroot archive and inspect link entries`, success |
| Window | `2026-12-05T10:41:21Z` to `2026-12-05T10:41:32Z` |
| Reported source | `5f63502d3a9e4119f84e62086a8f38ef971075d4` |

The emitted record names `instance_id` `dCkoVcYlgGIP_pmR61ZMIrSDgdrV81BtxcPeTRuyqlUC`
and `expected_sha256`
`74292855c62580620ffe9991eb564c22b48381dad5f3506dc5c3de4d1bb2aa55`, then reports
`archive.bytes` `186388923` and the same digest as `archive.sha256`. The four
`fixed_entries` rows each carry `entry_type` `symlink`, the raw target hex
`6c6962474c2e736f2e312e322e30`, and `sibling_present` `false`.

The record also states its own limits as false: `all_member_bodies_verified`,
`installed_content_verified`, `all_21_packages_verified`,
`compiler_usability_verified` and `cipd_gate_acceptance`. Those flags match the
limits below and are not reinterpreted here.

The `source.sha` value is the PR merge-commit checkout, not the PR head. It is
therefore not comparable with the `6a54462` head above. The archive result
remains bound to run `47510607460` attempt `1` alone, and the cross-run
separation in the previous section stands.

## Execution boundary

All facts above come from `gh` log reads of hosted jobs and from committed
text files in this repository. No local build, test, analysis, dependency or SDK
installation ran. No artifact, archive or cache was downloaded into this
workspace.
