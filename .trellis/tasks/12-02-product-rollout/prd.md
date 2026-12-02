# JSON product rollout

## Goal and authorization

Apply the user-approved product rollout sections 0, 1 and 2 to this repository.
The source plan is the sibling next repository's `12-02-product-rollout` task,
including PR gating and recycler amendments through commit `b0cd70c`.
The user has approved task creation, implementation, commits, pushes, PRs and cleanup of branch references.

## Requirements

1. Follow the global rules, repository rules and Trellis workflow in that order.
   Confirm the lead uses gpt-6-astra ultra/xhigh and all four Pi panes use
   newapi/gpt-6.1-sol with thinking max. Submit slash commands through PowerShell
   or disable Git Bash path conversion.
2. Append the exact approved collaboration section to AGENTS.md, including PR
   gating, pull_request triggers, branch retirement and recycler preservation.
3. Restore Trellis 0.6.17 scripts, indexes, skills and Codex integration using
   the sibling next checkout as reference. Preserve JSON-specific contracts,
   pre-existing changes and user icon sources. Track durable metadata and keep
   runtime state, secrets, caches and generated products ignored.
4. Review product UI and localization for defensive copy. State actual coverage
   or state directly in all affected languages. Preserve technical tutorial facts.
5. Produce exactly one unsigned OHOS HAP and one unsigned APP in the OHOS
   package artifact. Build APP through Hvigor assembleApp. Keep signingConfigs
   empty and retain bundleName `com.azurekiln.qfli.json`.
6. Keep release Android APK artifacts unsigned or debug-signed. Add the fixed
   schema `.github/release-artifacts.json` with actual workflow, artifact and
   application identifiers for the central signing repository.
7. Validate code and workflow changes on PRs before merging main. Ensure build
   and test workflows have pull_request triggers. Run all validation in GitHub
   Actions and inspect status/logs through gh.
8. Inspect every local/remote branch, worktree and open PR. Merge needed work
   through green PRs. Archive obsolete unmerged tips as archive/<branch> tags
   before deleting branch references. After validation and merge, detach and
   move task worktrees under Temp into ARecyclerBin. Preserve all files and
   report worktrees outside Temp without moving them.
9. Apply the user-approved section 5 README addition. Publish English README.md,
   Simplified Chinese docs/README.zh-CN.md and Traditional Chinese
   docs/README.zh-TW.md with matching 40–100-line user-facing content and the
   actual displayed application name. Follow the ste-zh skill in 中文-顺 mode.
   Move developer content without information loss into docs/development.md.
   Commit each document separately. Move old Chinese README paths and update
   cloud lint to target both Chinese documents. Record the README rule in AGENTS.

## Acceptance

- Collaboration rules match the approved source section.
- Fresh checkout contains usable Trellis scripts, relevant spec indexes,
  .codex and .agents integration, with version 0.6.17 provenance recorded.
- UI review records exact changes or evidence that no eligible copy exists.
- Cloud OHOS artifact includes one HAP and one APP with unsigned provenance.
- Android release APK and OHOS artifacts match the release manifest.
- PR checks pass before merge; all workflow runs for final main SHA succeed.
- Local and remote branches contain only main; open PR list is empty.
- Trellis records commits, run IDs, job conclusions and retirement evidence.
- Three README language paths and individual commits are recorded, with
  matching user-facing facts, correct links and passing cloud documentation checks.

## Boundaries

Central signing implementation belongs to qflistudio-release. JSON has no AGC
profile yet. Unsigned outputs are evidence, not installable releases. Keep
approved core pin unchanged. Local work is limited to source/text/Git operations.

## Initial evidence

- HEAD: `c749d1d5d2a2664e8ef6acd3fc127e10bfecafde`.
- Baseline GitHub run `46058818923`: success.
- Only main and origin/main exist; no open PRs; one primary worktree.
- Existing changes: `.gitignore`, untracked `.codex/`, `.trellis/.version`.
- Missing `.trellis/scripts/` and spec indexes; two existing JSON/cloud specs.
- Lead pane w6Q:p1: gpt-6-astra ultra. Pi p2/p3/p4/p5 footers:
  newapi / gpt-6.1-sol / max.
