# JSON Named Workspace Contract

## Scope and Evidence

This contract covers local JSON projects opened from Home, named workspace
save/reopen, multi-root editor sessions, and JSON project-history isolation.
The product profile is `jsonProfile` in `lib/main.dart`. The real integration
fixture is `test/json_named_workspace_test.dart`; related editor contracts live
in `test/json_multi_root_editor_test.dart` and
`test/json_editor_test.dart`. The parent offline product contract is
[`../json-offline.md`](../json-offline.md).

## Product Boundary

- Keep the actual JSON profile active in Home and editor integration tests.
  `jsonProfile` selects the JSON product key, JSON project templates, local
  runner and analyzer, JSON document tools, bundled content, and offline mode.
- Keep workspace members local JSON projects. Do not add cloud project scope,
  account login, or a network-backed workspace resolver to the JSON product.
- Let the shared core own workspace persistence, Home cards, editor lifecycle,
  and workspace session serialization. Keep JSON product identity and
  integration evidence in this repository.

## Session Contract

- A saved workspace is a separate named document. Saving or restoring it must
  not overwrite the project's standalone `history.json` session.
- Preserve each open document's owning project, tab order, active tab, cursor,
  and each member root's expanded directories across a full app reconstruction.
- Resolve each restored document against its owning local project. The
  secondary project's `data.json` must not be attributed to the primary root.
- Workspace metadata and session restoration must not alter project source
  bytes. The real integration test checks both member sources and nested files.
- Use the actual JSON profile when exercising Home visibility, the save dialog,
  named workspace storage, and workspace reopen. Assert that the JSON Home has
  no cloud project tab and does expose the saved workspace.

## Verification Evidence

`test/json_named_workspace_test.dart` exercises a real `QfliApp` and `EditorPage`:
it saves a two-root workspace, opens a secondary-root document, records tab and
tree state, destroys and recreates the app stores, then reopens the Home card.
The test checks owner identity, source bytes, cursor positions, expanded roots,
and unchanged standalone history. Keep this test bound to `jsonProfile`.

Run this integration test only in the GitHub Actions verify job, as part of the
full product test suite. Local Flutter, Dart, analyzer, and test commands are
prohibited by [`../cloud-only.md`](../cloud-only.md).

## Timer-driven channel fixtures

Mock MethodChannel handlers can run while `WidgetTester.pump` holds an async
guard. Use Flutter's `expectSync` for synchronous matcher checks in those
handlers, or assert the recorded calls after the awaited pump. The ordinary
Flutter `expect` calls `TestAsyncUtils.guardSync`; using it inside a timer-driven
channel callback can throw before the fixture records the request.

For deadline regressions, preserve the exact before/at-deadline boundary and
keep execution and cancellation replies independently pending. Assert the
actual cancellation ID, retained busy state, failed-cleanup HOLD and rejection
of late success. Do not extend deadlines, invoke timer callbacks manually or
replace cancellation with a synthetic counter increment.

If a callback appears absent, capture whether its timer fired and whether the
task settled with an error before changing clock ownership. A zone-parent
assertion does not prove the callback or channel handler completed. Hosted run
`47320472718` demonstrated a real timer firing at 5,000,000 microseconds followed
by a fixture guard error; the production cancellation path was not the cause.
