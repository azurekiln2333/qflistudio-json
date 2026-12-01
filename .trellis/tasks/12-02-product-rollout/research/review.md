# Independent source review

## Conclusion

The baseline already has PR-triggered six-platform verification and debug-signed
release-mode Android APKs. The rollout must extend the complete OHOS verification
and staging chain to APP. This is an initial source review, not approval of the
pending implementation or a new cloud-validation result.

Reviewer: Herdr `w6Q:p5`, `newapi/gpt-6.1-sol`, thinking `max`.
Review boundary: read source/Git/GitHub metadata, edit this file only, no Git
mutation, no local validation, no downloads, no sibling-core edits.

## Reviewed inputs and source identities

- Read the global Codex and workspace rules, repository `AGENTS.md`,
  `.trellis/workflow.md`, this task's PRD/design/execution plan and both context
  manifests. Loaded both referenced specs: `cloud-only.md` and `json-offline.md`.
- Approved upstream plan: `qflistudio-next` commit
  `b0cd70cc0a6a08c437032249c9b1980d25a6b089`, rollout sections 0/1/2.
  Later edits to the sibling's working PRD are not the pinned approval snapshot.
- Review baseline: `545c5ae4c7ae5cebeed63ab6d99e4339916a73fa`.
- Existing green package source: `c749d1d5d2a2664e8ef6acd3fc127e10bfecafde`.
- Preserve core pin `8e031313ffc8d531c5a6b4d131f721f35da04c86`
  (`.github/workflows/app-installers.yml:23`).
- Preserve OHOS Flutter `adaf911c35c9136a7d18fc424d714c9ec7724e60`,
  API 26, SDK tools `26.0.0.821`, Node `24.14.1`
  (`.github/workflows/app-installers.yml:26-30`).

## Pre-implementation risks and required review checks

These are integration checks for the assigned implementer, not findings against
an implementation that has not yet been submitted.

### R1: APP must receive the existing package/native gates

- `tool/ci/build_ohos.py:197-203` checks a fresh HAP window and runs Flutter's
  unsigned release HAP build. Extend freshness and candidate identity checks to
  APP. Run a real, logged Hvigor `assembleApp` for the default release product.
- `tool/ci/native_dependencies.py:381-404` accepts HAP/ZIP/APK/AAB/IPA and tar,
  but not APP. Merely forwarding APP as a runtime package currently fails.
  Staging APP without verification instead bypasses the existing native gate.
- `tool/ci/native_dependencies.py:416-488` binds the CA, qfli_git native
  fingerprints and native ABI coverage. Preserve these checks for the HAP nested
  in APP, or bind its exact bytes to the separately verified HAP. Do not treat an
  opaque APP file as independently native-verified.
- `tool/ci/finish_platform.py:26-65` carries explicit packages through native
  verification and staging. Both packages must reach the installer directory.
- `tool/ci/all_six_gate.py:17` requires only HAP at baseline. Require exactly one
  HAP and one APP in the staged OHOS artifact, with exact-run checksums and native
  evidence covering both. Preserve all twelve installer/native input sets.
- Check nested module count, duplicate/unsafe members, bundle/version metadata,
  unsigned provenance, and correspondence between APP's entry HAP and the
  separately staged HAP. Reject missing, stale or ambiguous APP candidates.
- Preserve empty `signingConfigs` (`ohos/build-profile.json5:5`), the default
  SDK target (`:11`) and arm64-only native filter
  (`ohos/entry/build-profile.json5:5-8`). Keep before/after profile, enforced Pub
  lock and native-input archive checks around both build commands.

### R2: The central manifest must describe actual producer identities

Expected fixed-schema values from the existing producer:

| Field | Expected value | Baseline evidence |
| --- | --- | --- |
| schema / branch | `1` / `main` | approved upstream PRD section 2.3 |
| android.workflow | `app-installers.yml` | workflow file |
| android.artifact | `installer-android-multiabi` | workflow `:112-115`, `:235-242` |
| android.files | `["*.apk"]` | APK packaging in `package_platform.py:255-264` |
| android.applicationId | `com.azurekiln.qfli.json` | `android/app/build.gradle.kts:22` |
| ohos.workflow | `app-installers.yml` | workflow file |
| ohos.artifact | `installer-ohos-arm64` | workflow `:323-330` |
| ohos.bundleName | `com.azurekiln.qfli.json` | `ohos/AppScope/app.json5:3` |
| ohos.hap / ohos.app | `["*.hap"]` / `["*.app"]` | approved upstream PRD section 2.3 |

Keep AAB outside the APK selection. No signing credentials or JSON OHOS profile
belong in this repository. JSON has no approved AGC profile; central signing must
skip JSON OHOS until the separate release owner supplies one.

### R3: PR and regression coverage must remain executable in the cloud

- Main package workflow already has `pull_request` targeting main
  (`.github/workflows/app-installers.yml:3-8`). Its verify job precedes the
  five-platform matrix and OHOS; all-six depends on all of them
  (`:91`, `:282`, `:370-387`). Keep this full PR path.
- Baseline verify runs Python syntax compilation, Flutter analysis/tests and
  content reproducibility (`:51-69`). It does not run Python packaging regression
  tests. New helper tests must be explicitly wired into this cloud verify job.
- Required regression cases: valid APP/HAP pair, missing APP, conflicting APP
  candidates, nested HAP identity mismatch, unsafe/duplicate package members,
  signing/profile rejection and release-manifest producer drift.
- `resolve-lock.yml:3-11` is a manual dependency-resolution utility, not the
  build/test gate. It currently relies on dispatch inputs. Adding a PR trigger
  without resolving the absent `inputs.flutter-mode` creates an invalid SDK mode.
  Keep resolution separate from enforced-lock builds; if it receives PR coverage,
  define safe event-specific inputs and avoid weakening dependency enforcement.
- If the lead's appended README task moves Chinese files, update the CI doc-lint
  paths and any other executable old-path references in the same PR.

## Initial branches, worktrees and PR inventory

Inspected with `git branch --all --verbose --no-abbrev`, `git worktree list
--porcelain`, `git for-each-ref`, `git reflog show --all`, `git ls-remote --heads
origin`, the GitHub branches API, and `gh pr list` for both open and all states.
No fetch/prune, switch, tag, commit, push or branch mutation was performed.

- Fetch and push origin are both
  `https://github.com/azurekiln2333/qflistudio-json.git`.
- Local branches: `main` and active `chore/product-rollout`, both initially at
  `545c5ae4c7ae5cebeed63ab6d99e4339916a73fa`.
- Remote heads: only `main`, same SHA. `origin/HEAD` points to `origin/main`.
- One registered primary worktree: `qflistudio-json` in the product workspace,
  outside Temp. Report and preserve it; do not move it to the recycler.
- Open PRs: `[]`. Complete GitHub PR list: `[]` at initial inspection.
- Historical preserved tag: `cloud-1e144e2423d6-45912230227-1`, at
  `1e144e2423d6bd8b4d68a0b04983f6b97de8f996`.
- The visible ref history is linear through main. No obsolete unmerged branch
  tip exists in the initial ref/remote inventory, so no archive tag is needed
  for pre-existing branches. Retire only the active rollout branch after the
  lead's successful PR merge; repeat the inventory at handoff.
- Existing dirty `.gitignore`, untracked `.codex/` and `.trellis/.version` belong
  to the restoration owner. No icon path was touched by the reviewer.

## Existing cloud evidence read through GitHub

Run `46058818923`, source `c749d1d5d2a2664e8ef6acd3fc127e10bfecafde`:

- Workflow conclusion: `success`.
- Verify, Windows, Linux, macOS, iOS, Android, OHOS and all-six jobs: `success`.
- Publication job: `skipped` because this was a push, not a publish dispatch.
- Android installer artifact ID `15228505221`, bytes `172759991`, digest
  `sha256:5056216dcb1e22b0b2c64e3b09dc0abea10c9c4e6de3415f3e03f75e0441094a`.
- OHOS installer artifact ID `15227867600`, bytes `45947869`, digest
  `sha256:45fdcf029ad140fd2950e158cff81ee6a28ffeb3aaae2b5650be165f609de37c`.
- Digests above identify GitHub transport artifacts, not individual package
  files. No artifact contents were downloaded.
- Run: <https://github.com/azurekiln2333/qflistudio-json/actions/runs/46058818923>.

Run `46725000995`, source `545c5ae4c7ae5cebeed63ab6d99e4339916a73fa`:
verify succeeded; platform work was still running/queued at inspection. This
pre-rollout run does not validate APP support.

## Handoff and final review status

Initial integration risks were sent to the packaging owner `w6Q:p3` through
Herdr. Branch/PR inventory and the task-activation boundary were sent to lead
`w6Q:p1`. Full diff review, new cloud test coverage and final PR/main conclusions
remain pending the other owners' completed changes.
