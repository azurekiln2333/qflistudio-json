# Trellis 0.6.17 restoration

## Script restoration ready for activation

- Restored all 28 tracked text files under `.trellis/scripts/` from sibling
  `qflistudio-next` revision `b0cd70cc0a6a08c437032249c9b1980d25a6b089`.
- The source `.trellis/.version` is `0.6.17`. The source script tree is
  `ce00489eb19a53edb0b53996418802f34f2669fb`.
- Each restored file has the same Git blob ID as its immutable source file.
  The copy used `git archive` restricted to `.trellis/scripts/`, followed by
  extraction of text source. No runtime directories, bytecode or caches were copied.
- The source archive remains in the approved Temp restoration directory.
  Its SHA-256 is
  `6386784d3f6e31fff720b6fe9e852a4921b1af6509fa6830ce840f6dc7a5d9c8`.
  Preserve it for the lead's post-merge recycler step.
- No local build, test, analyze, lint, dependency installation or package command
  ran. Git blob/hash inspection is source inspection, not runtime validation.
- Lead owns task activation and commits. This worker did not edit `task.json`
  or `.trellis/workflow.md`, switch branches, commit or push.

## Remaining integration review

Review the pre-existing `.agents/`, `.codex/`, `.trellis/.version` and template
hashes before adopting them. Restore project configuration and runtime agent
text from the same reference. Retain the JSON/offline and cloud-only contracts.
Add layer indexes from JSON source rather than copying next's product specs.
Track durable integration text and ignore machine/session state, secrets and
build outputs. Preserve user icon sources and all other workers' changes.
