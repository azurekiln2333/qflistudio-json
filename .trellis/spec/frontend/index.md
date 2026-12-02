# JSON Frontend Guidelines

## Scope

This layer covers the JSON product profile, user-facing editor and tools,
bundled curriculum, local workspace behavior, and their Flutter tests. Shared
editor, Home, and project services belong to the pinned `qfli_studio_core`
package. Keep JSON-specific behavior in this repository.

## Pre-Development Checklist

1. Read [`../json-offline.md`](../json-offline.md) for product, parser, editor,
   runner, tools, and offline contracts.
2. Read [`json-workspace.md`](json-workspace.md) before changing JSON Home,
   named-workspace, multi-root, or session-restoration behavior.
3. Read [`../cloud-only.md`](../cloud-only.md) before changing validation or
   package evidence. Local Flutter commands are not validation for this repo.
4. Inspect `lib/main.dart` and the target module under `lib/json/` or
   `lib/content/`. Keep shared-core interface changes in the core repository
   and coordinate them with its owner.
5. Read the matching tests before changing behavior:
   `test/json_app_test.dart`, `test/json_workbench_test.dart`,
   `test/json_editor_test.dart`, `test/json_multi_root_editor_test.dart`,
   `test/json_named_workspace_test.dart`, `test/json_content_test.dart`,
   `test/json_offline_host_test.dart`, and the focused service tests.

## Source Map

| Area | Source | Contract evidence |
| --- | --- | --- |
| Product identity and capability injection | `lib/main.dart` (`jsonProfile`) | `test/json_app_test.dart` |
| Parser, pointer, transforms, limits | `lib/json/json_workbench.dart` (`JsonWorkbench`) | `test/json_workbench_test.dart` |
| Schema subset | `lib/json/json_schema.dart` (`LocalJsonSchema`) | `test/json_workbench_test.dart`, `test/json_offline_host_test.dart` |
| Editor diagnostics and document actions | `lib/json/json_analyzer.dart`, `lib/json/json_document_page.dart` | `test/json_editor_test.dart`, `test/json_multi_root_editor_test.dart` |
| Background operations and terminal commands | `lib/json/json_tools.dart`, `lib/json/json_runner.dart` | `test/json_tool_task_test.dart`, `test/json_runner_test.dart` |
| Bundled curriculum | `lib/content/json_content_repository.dart`, `assets/content/` | `test/json_content_test.dart` |
| Installed catalog audit | `lib/json/json_catalog_verification.dart`, `lib/json/json_verification_report.dart` | `test/json_catalog_verification_test.dart`, `test/json_verification_report_test.dart` |

## Quality Check

- Keep parsing, schema validation, transforms, runner output, and curriculum
  local. URL-shaped JSON values remain data and never trigger requests.
- Preserve immutable-source behavior, bounded work, exact unsaved editor
  snapshots, stale-result rejection, and worker cancellation from
  `json-offline.md`.
- Use the actual `jsonProfile` in Home/editor integration tests. Do not replace
  it with a mock profile or another product key.
- The GitHub `app-installers.yml` verify job runs Flutter analysis and product
  tests on pull requests. Use its result for validation; do not run local
  Flutter, Dart, test, analysis, or lint commands.
- Treat desktop tests, an OHOS package build, and installed-device evidence as
  separate claims. Follow the evidence boundaries in `json-offline.md` and
  `cloud-only.md`.
