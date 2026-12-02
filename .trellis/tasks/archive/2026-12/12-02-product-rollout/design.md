# Design

Keep the existing all-six workflow, pinned SDK/core inputs, native provenance,
and release gates. Extend the OHOS producer and staging contract to carry both
unsigned package types. Expose their existing artifact identities to central
signing through the fixed release manifest schema.

Restore missing Trellis runtime files from the known 0.6.17 reference without
copying next-specific product contracts or local session state. Add JSON-focused
spec indexes and retain the two existing contracts. Confirm template provenance
before adopting pre-existing generated integrations.

Use one integration branch and exclusive file ownership for Pi work. The lead
serializes all commits and pushes as each coherent change is ready, avoiding
shared-index races. Open one PR, require all checks to succeed, then merge and
retire the branch. Documentation-only preparation may go directly to main.

The UI reviewer only changes real user-facing defensive wording. Tutorial
facts and intentional confidence statements retain their meaning.

The approved README extension uses a detached documentation worktree under the
approved Temp directory. Pi p4 commits each file independently; the lead reviews,
cherry-picks and pushes each commit into the integration PR. The same PR updates
Chinese lint paths. All documents use the app display name and user-facing facts;
developer notes move to docs/development.md. Preserve the worktree in the recycler.

Rollback uses new revert commits through a PR. Never discard another agent's
work. Preserve temporary files and worktrees in the approved recycler.
