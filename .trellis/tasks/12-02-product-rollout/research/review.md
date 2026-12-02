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

## Source follow-up, 2026-12-02

### Conclusion and remaining gates

The current packaging diff has no confirmed unresolved source defect after the
native-evidence strengthening below. This is source-review completion, not an
APP build, regression-test pass or permission to merge. The lead must obtain a
successful exact-revision PR run for the new implementation and then successful
final-main runs. README review remains partial until all four document commits
are available.

Two actionable integration gates were sent to `w6Q:p1` and `w6Q:p3`:

1. `.github/workflows/app-installers.yml:60` now lints
   `docs/README.zh-CN.md` and `docs/README.zh-TW.md`. Both paths were absent in
   the shared checkout during review. Import the owner's relocated documents
   before pushing this workflow change. Do not restore the old lint paths.
2. Run `46735396033` is a failed HAP-only baseline run, not APP evidence. Its iOS
   cancellation leaves all-six blocked. Run the completed implementation through
   cloud Python regressions, actual Hvigor APP construction, both package/native
   checks and all-six. Record both package hashes from its logs or step summary.

The owner retains all code changes. The reviewer changed only this report and
performed no local build, test, analysis, lint, installation or packaging.
No Git mutation, downloads, core changes or icon changes were made.

### Resolved bytecode finding

Commit `90dfaf8` accidentally tracked 13 generated Python bytecode files during
Trellis restoration. Commit `0828b433d357ab9096c8a0fb75c28ceab2421833`
removed the exact paths from the index while preserving their local copies.
Current `git ls-files '*.pyc' '*__pycache__*'` returns no paths. Current
`.gitignore:5-6` contains `*.py[cod]` and `__pycache__/`; `git check-ignore`
recognizes a script-cache path. The historical mistake is resolved, not omitted
from the restoration record. No further file removal is requested.

### Packaging and regression source assessment

- `tool/ci/build_ohos.py:46-51,200-210,265-320` preserves empty signingConfigs,
  the fresh HAP/APP window and the pinned default release product. It runs
  Flutter HAP followed by logged Hvigor `assembleApp --no-daemon`. It checks the
  current HAP hash, both profile hashes, native archive and enforced Pub lock
  across the combined build window, then exports both packages and build facts.
- `tool/ci/ohos_packages.py:36-209` checks candidate ambiguity, unsigned ZIP
  containers, bounded metadata, unsafe/duplicate/encrypted/link members, single
  nested HAP, bundle/version identity and exact standalone/nested HAP bytes.
  `validate_build_facts` also requires the exact Hvigor argument list, both
  profile paths, valid unchanged hashes and successful integer exit codes.
- `tool/ci/native_dependencies.py:418-505,547-552` applies the original native
  fingerprint, CA and architecture checks to the APP's nested HAP. It binds
  APP and HAP together rather than staging an opaque unverified APP. The new
  OHOS Flutter-library check rejects an extra architecture.
- `tool/ci/finish_platform.py:39-60` requires unsigned OHOS arm64, both packages
  and exact producer facts before invoking native verification and lock guard.
  The native evidence copied for the installer remains `native-verify.json`.
- The lead found that the initial stager checked pair/status without validating
  the native evidence's exact-run header. The owner added
  `ohos_packages.py:221-246` to require repository, OHOS target, verify phase,
  verified status, commit, run ID, attempt, both package hashes and full nested
  native-result equality. Both `stage_artifact.py:43-47` and
  `all_six_gate.py:28-34` now call that validator. All-six additionally requires
  installer `native-verify.json` to equal the native artifact's `verify.json`.
  This finding is resolved at source level; cloud execution remains required.
- The stronger validators initially outpaced their synthetic fixtures. The
  reviewer sent the exact missing profile fields, native header and obsolete
  expected exception to p3. Current `test_packaging.py:117-126,279-374` supplies
  both profile hashes and native headers, and covers stale commit/run/attempt,
  repository/target/phase/status, missing native rows, changed nested native
  evidence and differing installer/native records. The stale fixture finding
  is resolved in the inspected source.
- The suite has 17 test methods, using synthetic ZIP/ELF bytes without native
  compilation or mocked native parsers. It covers unsigned/pair/native failure
  cases, staging checksums and producer-manifest drift. The PR verify step at
  `.github/workflows/app-installers.yml:59` explicitly runs unittest discovery.
  No test result is inferred from reading those methods.
- `.github/release-artifacts.json:1-18` matches the approved fixed schema and
  actual artifact/application identities. Android selects APK only, not AAB.
  `all_six_gate.py:18,50-64` requires both OHOS package suffixes and preserves
  all six installer plus six native artifact gates. Existing pins remain intact.

The source snapshot was uncommitted over HEAD
`3789e9596b4a7bc4b137dcbaebd219294d491fa3`. Hashes below are SHA-256 of the
reviewed working-file bytes, not package hashes or a cloud-validated commit:

| File | SHA-256 |
| --- | --- |
| `tool/ci/build_ohos.py` | `db162614699d2166c3910f27457052745b07a117cf3634c352fdf9b1c348bab9` |
| `tool/ci/ohos_packages.py` | `5cb2f9f1c3e4255924f869ade2e2191252f2acf54d622ea3567bb517e4220a46` |
| `tool/ci/native_dependencies.py` | `558caa9fe86b608c7d27ffc6b5db8f524dbabc4de0f4a3743caf5642d0830e01` |
| `tool/ci/finish_platform.py` | `e522619d5ba73efc0311c4d4bb902b6efe2c59814397198cfc8198a6aa5d4406` |
| `tool/ci/stage_artifact.py` | `74410294fb9c69026d1aebc7d6e0690f67e92b2292b81bc9985393401cc76b8b` |
| `tool/ci/all_six_gate.py` | `d53dee9b8c89924b1d6857a89c123fab810093f2316a867a7d9142249e55bdbe` |
| `tool/ci/test_packaging.py` | `c3ac24c3b417b073551e99f260a38d4697435ca53fda806d1aab396b66a49120` |
| `.github/workflows/app-installers.yml` | `aed1a97011e2790d65e049b2ca4f28b6ff86a2e21e93cf1a07f85bcef2d8f915` |
| `.github/release-artifacts.json` | `3d11b296a4d6c517cf87cf1ae054685593642ea1684a0633e6253d7361eea72c` |

### Refreshed baseline cloud evidence

Read-only `gh run view`, PR checks, run/job/artifact APIs and job logs now work
after the coordinator resolved local socket exhaustion. No model-concurrency
conclusion follows from the earlier ENOBUFS/EADDRINUSE connection errors.

| Run | Source SHA | Conclusion and scope |
| --- | --- | --- |
| `46725000995` | `545c5ae4c7ae5cebeed63ab6d99e4339916a73fa` | `success`; main HAP-only baseline |
| `46728552404` | `fce91f4e64a7fcbc61fe7cc3e8b7d43f6cfe123a` | `success`; PR HAP-only baseline |
| `46735396033` attempt 1 | `3789e9596b4a7bc4b137dcbaebd219294d491fa3` | `failure`; PR HAP-only baseline |

For run `46735396033`, verification and Windows/Linux/macOS/Android/OHOS
packaging succeeded. iOS job `143019556432` concluded `cancelled` with API
`steps=[]`. All-six job `143062500928` failed its prerequisite step: the log
records `VERIFY_RESULT=success`, `MATRIX_RESULT=abandoned`,
`OHOS_RESULT=success`. It never reached the package/checksum helper. Publication
was skipped. The API does not identify the cancellation cause here.

That run's Android transport artifact is ID `15545001219`, size `172759993`,
digest `sha256:0fa31666dcdcb9109095d8cd8c934781e1b17f7b63d4f632ba81de5c75627213`.
Its HAP-only OHOS transport is ID `15544991107`, size `45947869`, digest
`sha256:c9cea14e08aabe682d478ec0b230207feb19fc7b9ab20057cb290f52aaf6e867`.
These API digests identify outer GitHub transports, not individual HAP/APP bytes.
The successful OHOS job still names the old HAP-only steps and provides no APP
acceptance evidence. PR #1 remains open and was `UNSTABLE` at readback.

### English README source review, partial

Reviewed immutable document commit
`3847b5c0398dade48836a63bb6f2ec216832d3fc` in the owner's detached worktree,
without editing it. The 62-line English document uses QFLIJson, the 16-tool and
340-example/340-lesson scope, local Schema subset and valid tracked screenshot
and license paths. The release API confirms that the named published release
is a prerelease with Android APKs, Windows installer/ZIP, Linux deb/tar and macOS
DMG/tar assets. The lead's requested direct prerelease wording and relocation
of iOS/OHOS developer-build detail remain with the README owner.

No concrete Git/network contradiction was found in the scoped claim that JSON
processing is local and documents are not sent to a server. This conclusion
uses the actual core pin, not the sibling checkout's moving HEAD:

- JSON `lib/main.dart:30` sets `isOffline=true`.
- Core `8e031313ffc8d531c5a6b4d131f721f35da04c86`,
  `lib/services/studio_profile.dart:127`, defaults `offlineOnly` to `isOffline`.
- At that core revision, `lib/git/cli_git_backend.dart:53,669-701,728` enforces
  the offline guard for fetch, push, pull and clone. Native Git enforces it at
  `lib/git/native_git_backend.dart:399,423,493,628`. Home clone is disabled at
  `lib/pages/home_page.dart:889`. Local Git availability does not imply remote
  network permission.
- JSON OHOS `module.json5` requests only READ_PASTEBOARD; the Android release
  main manifest declares no INTERNET permission. These declarations support the
  scoped product statement, not a claim about every desktop subprocess.

Matching Chinese documents, developer-content preservation and final old-path
references await the owner's remaining immutable commits. Findings and these
pending checks were sent to the lead, p3 and p4. This report is ready for the
lead's serialized commit and is frozen until further review is requested.

## Final immutable README and development source review, 2026-12-02

### Conclusion

The four final document blobs match the owner's immutable source commits and
their primary-checkout imports. The README parity, old-link and bounded
PRD 5.4 duplication findings are resolved. No unresolved material source finding
remains within this document-review scope. This is a source pass, not a cloud
lint/test/build result or approval to merge.

Primary HEAD at the final readback was
`288eef03e3e3b7b4651a0ec7da6bba30f8ad6dbc`. The document imports below were
unchanged in both that commit and the working tree. The lead owns the final
report commit, push, exact-head PR checks and final-main validation.

### Immutable document identity

For each row, `git rev-parse <source>:<path>`, the imported commit's blob,
primary HEAD's blob and `git hash-object --path=<path> <path>` agreed. These
are Git source-blob identities, not package checksums or execution results.

| Document | Owner's final source commit | Primary import commit | Matching Git blob |
| --- | --- | --- | --- |
| `README.md` | `aa0a439a2d040c917a5835efc3fd2536b04eaac1` | `ccd90cb0f00e248c9ea7b6b803e74a9f75a2cde5` | `c046647fa032466ba03f1dc1bff7d897ee013243` |
| `docs/README.zh-CN.md` | `0828bda1f851668d7356c9b202d7447575188606` | `a0b286487883fd66566957ac5e603aa8d02e4b69` | `dc0d00effc95ce4421d0fbc923d2fcaef7467dae` |
| `docs/README.zh-TW.md` | `bf61b6129f87a3a0ecaea09a59ba921bc77cae00` | `06a6d57babdca8daa37d804a6a8de2b998144f9a` | `7bad0bcc6c4c66a57b864f35967b98af9412f402` |
| `docs/development.md` | `a58e1b22641961a0cde524b68627c9059a5156f4` | `608a77afe3224cc62904a504dfcd4f9df8e359db` | `2044ee6ba8cc904265693c13ba64dd7eae49f5e0` |

The original development-preservation commit was
`3dfae17cc04d5f1bb26b8ba9a1c2bbf1ef109694`, imported as
`302f853d5426d9fdc8d345f5fbe993d73c8b7d43`. The final development commit
above changes only that document. It does not change product code, canonical
specs or historical evidence files.

### Three-language user README review

- Read the approved section 5.3 ordinary-user structure and sections 5.1,
  5.4 and 5.5 language, scope and writing requirements. Each active README
  contains 61 actual text lines, eight feature bullets, four released-platform
  rows, five in-app getting-started steps and four unsupported features.
- All three use the displayed product name `QFLIJson`, the same screenshot,
  16 local tools, 340 examples and 340 lessons. Their parser, transformation,
  local Schema subset, workspace and privacy statements agree with the
  previously reviewed JSON source and pinned-core offline guards.
- `README.md:13-17` and both Chinese documents at the same lines now give
  matching first-use explanations for JSON Pointer, JSON Patch, Merge Patch,
  JSON Lines and JSON Schema. The missing Chinese Pointer definition and
  unexplained patch/line terms were resolved by the final three imports.
- The direct prerelease sentence at line 25 and Android/Windows/Linux/macOS
  list at lines 27-30 match across languages. The earlier iOS/OHOS
  developer-build row is absent from these user-facing platform lists.
  No signing, build-command, CI-status or device-acceptance claim was added.
- The Traditional Chinese version uses the expected Taiwan terms, including
  `檔案`, `專案`, `範本`, `巢狀`, `匯出`, `字串`, `中斷點偵錯` and `授權條款`.
  No factual divergence was found in its translated feature or limitation rows.

### Links and old entry points

- Language links at line 2 resolve between the root English README and the two
  documents under `docs/`. Screenshots at line 8 use the correct root-relative
  or `../` path. All three line-59 LICENSE targets resolve to the tracked
  repository LICENSE. Their line-61 developer link resolves to the imported
  `docs/development.md`.
- The obsolete root `README.zh-TW.md` was moved by primary import `7490b82`.
  The obsolete `README.en.md`, whose language switch mislabeled the new root
  English README and referenced the removed Traditional Chinese root path,
  was preserved and moved into `docs/development.md` by `302f853`.
- A targeted Git text search of active README, documentation, workflow and
  script paths found no remaining reference to `README.en.md`. The remaining
  `README.zh-CN.md` and `README.zh-TW.md` language links occur inside `docs/`
  and correctly name their same-directory targets. Curriculum JSON values
  containing `README.md` are example data, not stale repository links.
- Development links to `cloud-ci.md` remain inside `docs/`. Source/spec/test
  and historical-evidence targets use `../`. The `#3-contracts` spec heading
  and OHOS research `#native-and-offline-boundaries` heading exist. The final
  project-layout spec-path label is corrected at `docs/development.md:243`.

### Development preservation and PRD 5.4

The final diff preserves original editor/tool/terminal explanations, project
setup and cloud-only command instructions. It also preserves the dated
historical host/device results, evidence links, recorded counts and original
confidence qualifications in English, Simplified Chinese and Traditional
Chinese. Those historical observations are not relabeled as current package,
physical-device or signing acceptance.

The exact limits and Schema matrices were the actionable duplication finding,
not the preserved UI narrative or date-bound observations. The final document
resolves that finding as follows:

- `docs/development.md:213-220` links parser, numeric, output, CSV, patch,
  worker and file-read limits to the canonical offline contract and the four
  actual implementations: `json_workbench.dart`, `json_schema.dart`,
  `json_runner.dart` and `json_tools.dart`.
- The corresponding retained Chinese sections at `:353-363` and `:461-471`
  use the same spec and implementation targets instead of copying numeric
  tables and Schema keyword lists. The implementation link preserves access
  to the full keyword/error contract, which the spec does not enumerate.
- `:222-226` separates current normative offline/permission rules, linked to
  the spec, from the recorded `HttpOverrides` observation. Its cited
  2026-10-24 acceptance record reports zero HTTP clients; the linked host test
  and original OHOS research explain that observation's scope.

No source, spec or evidence rewrite was needed to preserve the removed table
information. The bounded documentation fix did not alter those authorities.

### Related source follow-ups and validation boundary

The separately reviewed cloud-policy and regression findings are also resolved
at source level:

- `5f4cf5948fae05491d66ea270af485b0461bb847` makes both channel role cards
  read AGENTS first, prohibit local validation and require GitHub Actions
  results for the exact revised SHA. Direct-role and lead-owned commit
  boundaries remain intact.
- `66e6c7d86071a781cca3477441bca3922c564090` fixes only the synthetic encrypted
  APP fixture at `tool/ci/test_packaging.py:232-241`: it reads the outer EOCD's
  central-directory offset, checks the header, flips the outer flag and
  retains the exact `encrypted-ohos-member` assertion. Targeting the outer
  header instead of nested HAP bytes avoids the earlier CRC-error path.
- `ddd5011` adds restored `.trellis/scripts` and `.codex/hooks` to the existing
  GitHub Python syntax step. No local compilation was performed by this review.

Exact-final-head cloud lint, regression tests, real HAP/APP/native/staging
verification and all-six acceptance remain pending the lead's recorded Actions
results. A pass on an earlier SHA, or this source review, does not complete
those gates. Final-main checks and branch/worktree retirement remain lead-owned.

READY for the lead's serialized report commit. Only `research/review.md` was
edited by this final handoff; no Git mutation, local validation, downloads,
nested agents, document edits or other worker-file edits were performed.
The reviewer freezes this file after readback. Append cloud evidence only after
an explicit later request.
