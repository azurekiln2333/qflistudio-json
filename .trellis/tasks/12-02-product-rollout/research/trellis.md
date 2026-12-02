# Trellis 0.6.17 restoration

## Script restoration ready for activation

- Restored all 28 tracked text files under `.trellis/scripts/` from sibling
  `qflistudio-next` revision `b0cd70cc0a6a08c437032249c9b1980d25a6b089`.
- The source `.trellis/.version` is `0.6.17`. The source script tree is
  `ce00489eb19a53edb0b53996418802f34f2669fb`.
- Every restored source file has the same Git blob ID as its immutable source
  file. The copy used `git archive` restricted to `.trellis/scripts/`, which
  excludes ignored files, and extraction of tracked text source.
- Task activation generated local `__pycache__` bytecode after restoration.
  Commit `90dfaf8` accidentally included 13 bytecode files. Commit `0828b43`
  removed those files from the Git index with exact `git rm --cached` paths and
  preserved their local copies. The `.gitignore` rules below prevent recurrence.
- The source archive remains in the approved Temp restoration directory.
  Its SHA-256 is
  `6386784d3f6e31fff720b6fe9e852a4921b1af6509fa6830ce840f6dc7a5d9c8`.
  Preserve it for the lead's post-merge recycler step.
- No local build, test, analyze, lint, dependency installation or package command
  ran. Git blob/hash inspection is source inspection, not runtime validation.
- Lead owns task activation and commits. This worker did not edit `task.json`
  or `.trellis/workflow.md`, switch branches, commit or push.

## JSON-specific index and guide handoff

- Added `.trellis/spec/frontend/index.md` from `lib/main.dart`, the JSON product
  modules, and their focused integration/unit tests. The index links the
  existing root `json-offline.md` and the new frontend workspace contract.
- Added `.trellis/spec/frontend/json-workspace.md` from `jsonProfile` and the
  real Home/editor reconstruction fixture in `test/json_named_workspace_test.dart`.
  The requested path did not exist in this checkout; coordinator `w6Q:p1`
  confirmed that this source-derived file belongs to this worker and that
  `json-offline.md` is the existing root contract.
- Added `.trellis/spec/backend/index.md` from the producer, native verifier,
  finalizer, staging, all-six and publication helpers. It links the existing
  `cloud-only.md` and `backend/unsigned-packages.md` contracts.
- Added `.trellis/spec/guides/index.md` and
  `.trellis/spec/guides/cloud-workflow.md` from the PR workflow and exact
  artifact gates. All relative links target the existing or newly added spec
  files; the three lead-owned specs remain unchanged.
- Corrected the `.trellis/config.yaml` policy comment to link to the existing
  `spec/cloud-only.md`. The setting remains `session_auto_commit: false`.
- `.gitignore` covers `*.py[cod]`, `__pycache__/`, generated platform/build
  outputs and `.trellis/.runtime/`. Durable `.agents/`, `.codex/`, Trellis
  scripts, specs, tasks, config, version, template hashes and workspace journal
  remain trackable. `.trellis/.gitignore` separately excludes runtime pointers,
  session state and Python bytecode.
- This handoff records source inspection only. No local build, test, analysis,
  lint, dependency installation, restore, package generation, commit or push ran.
  The lead owns exact staging and commits.

## Remaining integration review

The lead's whole-branch review, GitHub Actions validation, commit and push remain
pending. Preserve all concurrent workflow/packaging edits and local caches. The
pre-existing restoration archives stay in
`E:\MyNewProjects\Temp\qflistudio-json-trellis-restore-20261202`; no new
worktree or temporary file was created for this review.

## Channel-card policy customization

- Support commit `5275b1a` restored the channel cards from reference
  `b0cd70cc0a6a08c437032249c9b1980d25a6b089`. Their original blobs are
  `6c1bf137e153b79d548dd00fdece11329d8e4ad1` (check) and
  `3262f790e75eb4e102b307fef6f763efc212de02` (implement).
- The lead approved JSON policy customization after p5's source review. Both
  cards now require repository `AGENTS.md` first, prohibit local validation,
  inspect GitHub Actions through `gh`, and report exact-source SHA/run/job
  evidence or pending. Direct role execution and supervising-lead commit
  ownership remain explicit. The restored Python scripts are unchanged.
- The workflow's `python-syntax` command compiles only `tool/ci` and
  `.github/actions/setup-ohos`. It omits `.trellis/scripts` and `.codex/hooks`.
  Extending those cloud compileall inputs closes a concrete syntax-coverage
  gap; it does not validate hook registration or runtime behavior. The lead
  owns workflow edits and cloud validation.
- Source inspection confirmed that all three Codex hook scripts match the
  pinned reference blobs. Runtime state and Python bytecode remain ignored,
  with no tracked bytecode. No hook, local validation, commit or push ran.

