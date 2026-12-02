# Rollout cloud validation

## Verification after the fixture correction

GitHub PR run `46794790759`, attempt 1, source
`06a6d57babdca8daa37d804a6a8de2b998144f9a`, completed verify job
`143167788942` with `success`. Job logs read through `gh api` show:

- All 17 packaging regression methods passed.
- The encrypted-member test passed after correction `66e6c7d`.
- Python syntax checks include restored Trellis scripts and Codex hooks.
- Chinese README checks and dependency checks passed.
- All 124 Flutter product tests passed.

The initial implementation run `46792501759` at
`f0c0555901ce7ee3e515e0bf44b01c2e1f4d070c` failed one synthetic fixture.
The fixture had modified a nested ZIP central header, causing a CRC error.
Correction `66e6c7d86071a781cca3477441bca3922c564090` locates the outer
APP directory through its EOCD before setting the encrypted flag.

Six-platform packaging and all-six acceptance remain pending. The verify job
alone does not establish a real Hvigor APP result. No artifact was downloaded
locally, and no local build, test, analyzer, lint or dependency install ran.

## Imported README revisions

| File | Final integrated content commit |
| --- | --- |
| `README.md` | `ccd90cb0f00e248c9ea7b6b803e74a9f75a2cde5` |
| `docs/README.zh-CN.md` | `a0b286487883fd66566957ac5e603aa8d02e4b69` |
| `docs/README.zh-TW.md` | `06a6d57babdca8daa37d804a6a8de2b998144f9a` |
| `docs/development.md` | `608a77afe3224cc62904a504dfcd4f9df8e359db` |

Each document was committed separately. Developer content was preserved in
`302f853d5426d9fdc8d345f5fbe993d73c8b7d43`; bounded contract deduplication
then linked the canonical spec and implementations. The final development blob
is `2044ee6ba8cc904265693c13ba64dd7eae49f5e0`, identical to the owner's
source commit `a58e1b22641961a0cde524b68627c9059a5156f4`.

## Accepted PR and branch retirement

PR #1 at `bba056838921a74714d70c6a1013f99597102bfb` passed
[run 46830756130](https://github.com/azurekiln2333/qflistudio-json/actions/runs/46830756130),
attempt 1. Verify job `143289166833` passed 24 packaging regressions and 124
Flutter tests. Windows, Linux, macOS, iOS, Android, OHOS and the all-six gate
succeeded. The publication job was skipped on the PR.

OHOS job `143290325239` ran Hvigor `assembleApp` through the pinned Flutter
driver. It exported the embedded entry HAP, checked native contents and staged
the pair. The all-six job accepted both unsigned files.

| File | SHA-256 |
| --- | --- |
| `qflistudio-json-ohos-arm64-unsigned.hap` | `72e22050d91e4870cb14e855d7c2f44c2ce33cbf9bd9e8d3f04e678e07a9c730` |
| `qflistudio-json-ohos-arm64-unsigned.app` | `6bcaae4f057353888bab62ca70bfd3bb6abe89d1a5f84b64abdd2c936ab90164` |

GitHub merged the PR as `d104b913d632d7fedf102ec09d6b44f349000be5`.
The merge also contains the requested Claude Code rule in
`2261a494c271cb20df4c118c8b492cd8d73d06a5`, which passed main run
`46819881813`. The primary worktree fast-forwarded to the merge. The remote
and local rollout branches were retired. GitHub listed only main and zero open
PRs. Both detached worktrees (README and Claude rules) and both temporary
directories (Trellis restoration and PR review) were preserved in ARecyclerBin.
