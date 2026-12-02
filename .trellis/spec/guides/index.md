# JSON Project Thinking Guides

These guides are project-specific entry points. Read the applicable contract
before changing product behavior, package verification, or evidence flow.

## Guides

| Guide | Use when |
| --- | --- |
| [`cloud-workflow.md`](cloud-workflow.md) | Changing GitHub validation, artifacts, package publication, or release evidence |
| [`../cloud-only.md`](../cloud-only.md) | Every build, test, analysis, signing, or acceptance decision |
| [`../frontend/json-workspace.md`](../frontend/json-workspace.md) | Changing JSON Home, named workspaces, multi-root tabs, or restored sessions |
| [`../json-offline.md`](../json-offline.md) | Changing JSON parsing, tools, schemas, editor integration, content, or offline behavior |
| [`../backend/unsigned-packages.md`](../backend/unsigned-packages.md) | Changing the unsigned OHOS pair, Android artifacts, native gate, or release manifest |

## Cross-Layer Review

For changes that cross product, core, workflow, and package boundaries:

1. Trace the user-visible route through the actual JSON profile and shared-core
   API.
2. Keep product rules in this repository and shared editor/workspace rules in
   `qflistudio-core`.
3. Bind package and validation evidence to the same source revision and hosted
   run. Keep build success separate from device acceptance and signing.
4. Update the focused product or packaging test and let the PR workflow run it
   on GitHub Actions.

The local/cloud boundary is defined in [`../cloud-only.md`](../cloud-only.md).
Do not treat local source inspection as a passing test or package result.
