# Private UTF-16 product-text carrier proposal

Status: **PROPOSAL ONLY — pending Next/Core owner advice and lead adoption.** Source-only design; no implementation, protocol change, schema change, or new acceptance claim. Date: 2026-12-04.

## 1. Scope and decision requested

Resolve one bounded Android gap for JSON product text actions: the current product accepts up to 2 Mi UTF-16 code units at text surfaces, but the shared worker accepts at most 2 MiB of UTF-8 bytes. The latter rejects text that the former accepts. Preserve strict UTF-8 behavior for file-backed actions, preserve the 4 Mi UTF-16 Workbench formatted-output bound, and keep Next's external `qfli-toolchain/1` request and 2 MiB file admission unchanged.

This proposal recommends owner review of a **private product-only UTF-16LE code-unit carrier** for exactly three already-routed Android text operations, and only when the frozen selector chooses the shared-product path:

1. Product document manual validate.
2. Product document format.
3. Product Tools format.

The existing legacy-product route remains local and unchanged. The carrier would deliver the exact Dart `String` code units to the same Workbench implementation in the trusted worker. It would not transport Workbench output or diagnostics through a new encoding. The worker would keep the existing complete UTF-8 formatted artifact and semantic response.

Do not apply this proposal to incremental editor diagnostics, file Run/preview, terminal `json check|format`, the inherited Core editor Format, or the inherited Core common JSON card. Their contracts are distinct. Do not implement until Next/Core owner advice is published and the lead adopts an exact design.

## 2. Frozen inputs and current source

- JSON source review HEAD: `4cf9f1db8ca9c4e56386940407030128b1c754aa`. The product/runtime files cited below are byte-identical to the `7c7834ae51800f6f0777a3c595e5a7ddd50c5dc7` tree.
- Preserved-Core surface review: `research/core-product-hooks-integration.md`, committed by `7c7834a`.
- Current authority: Next A6 commit `b3c53351fd01cc3dd6996aa910e9bbbaa302098d`; design blob `8d87159148ffc43ff8a2d9e93023e868bcd394f1`, A6 receipt blob `eb6dbb709275c87c5fcb6392c9c5f7c52b7e25aa`.
- A6 keeps product text admission at 2 Mi UTF-16 units and file admission at 2 MiB bytes only on their existing surfaces. It keeps formatted Workbench output at 4 Mi UTF-16 units, rejects rather than truncates, and states that the current 2 MiB UTF-8 adapter is narrower than the product text domain (`qflistudio-next/.trellis/tasks/12-02-cross-app-toolchains/design.md:549–573,972–982`; receipt `research/amendment6-review-receipt.md:58–73`).
- A6 keeps inherited Core editor Format and common-card behavior separate until each surface has its own owner design and reviewed evidence (`design.md:557–573,984–991`).

The following product/native source was clean at review HEAD. Paths are relative to this repository.

| Bound or route | Current enforcing source |
| --- | --- |
| Workbench text: `String.length <= 2,097,152` UTF-16 units; output guard `<= 4,194,304` UTF-16 units; depth 128; 50,000 nodes | `lib/json/json_workbench.dart:32–54,123–140,567–575` |
| Product Tools source/secondary text: each `<= 2,097,152` UTF-16 units | `lib/json/json_tools.dart:66–70` |
| Product Tools shared format: text-unit precheck before UTF-8 conversion; complete formatted output checked against 4 Mi UTF-16 units | `lib/json/json_tools.dart:206–239,242–268` |
| Document manual validate: captures text, UTF-8 encodes it, sends shared `validate`; this caller has no Workbench text-length check before encoding | `lib/json/json_document_page.dart:136–184` |
| Document Format: `JsonOperationTask`; on shared route, 2 Mi UTF-16 source guard precedes UTF-8 encoding; output remains guarded at 4 Mi UTF-16 | `lib/json/json_tools.dart:185–239,242–268` |
| File Run/preview: file length/read checks at 2 MiB bytes before shared `format` or local UTF-8 decode | `lib/json/json_runner.dart:34–99` |
| Terminal `json check|format`: 2 MiB file-byte checks before shared `validate|format` or local execution | `lib/json/json_runner.dart:342–455` |
| Shared Dart task: 2 MiB `sourceBytes` before MethodChannel `execute` | `lib/json/json_shared_execution.dart:127–154` |
| Android host: exact `execute` map, `ByteArray` input, 2 MiB `MAX_INPUT`; writes the received bytes to a private source file before driver launch | `android/app/src/main/kotlin/com/example/qflistudio/c/JsonWorkerHost.kt:101–118,181–208,845–858` |
| Driver: `kSourceBytes = 2,097,152`; bounded source file read; diagnostic positions are UTF-16 but validated against that numeric ceiling | `toolchain/android-runtime/driver.cc:34–38,322–343,561–578,760–784` |
| Private worker: streaming stdin byte cap at `JsonToolchainAdapter.maximumInputBytes`, then byte adapter | `toolchain/json_worker.dart:42–75,176–211` |
| Byte adapter: 2 MiB byte cap, strict UTF-8 decode, then Workbench inspect/format | `lib/json/json_toolchain_adapter.dart:64–134` |
| Formatted output: Workbench 4 Mi UTF-16 guard; worker emits complete artifact; host accepts 12 MiB; driver aggregates delivered artifacts under 32 MiB | `lib/json/json_workbench.dart:37–54`; `toolchain/json_worker.dart:10–12,82–105`; host `:845–858`; driver `:34–38,648–708` |

Existing source tests record the gap. A JSON string with 700,000 literal `界` characters has 700,002 UTF-16 units and 2,100,002 UTF-8 bytes. Workbench accepts it; byte adapter and current worker refuse it (`test/json_toolchain_adapter_test.dart:294–310`; `test/json_worker_test.dart:523–530`; `test/json_tool_task_test.dart:296–307`). These are existing test-source assertions, not tests run for this proposal.

### Current surface boundary summary

| Surface | Current input contract | Current route and implication |
| --- | --- | --- |
| Manual document validate | Text: product Workbench domain is 2 Mi UTF-16. | On an A6 shared-product Android route, shared validation currently UTF-8 encodes then hits shared 2 MiB byte guards. The `700,000 × 界` case is refused. A6 legacy-product routes remain local. |
| Document format | Text: 2 Mi UTF-16; Workbench output at most 4 Mi UTF-16. | On a shared-product Android route, the adapter narrows input at 2 MiB UTF-8. Complete output is separate, at most 12 MiB UTF-8 artifact bytes for scalar output. A6 legacy-product routes remain local. |
| Product Tools format | Text: 2 Mi UTF-16; Workbench output at most 4 Mi UTF-16. | Same byte narrowing on shared-product Android routes. Other product Tools operations keep their current local semantics. A6 legacy-product routes remain local. |
| Live document and incremental editor diagnostics | Text: Workbench 2 Mi UTF-16, with Workbench parser/resource limits. | Remain app-local. They do not become shared operations through this proposal. |
| Run/preview and terminal check/format | File: 2 MiB bytes, strict UTF-8 semantics. | Keep existing byte admission and file route. Do not reinterpret these bytes as UTF-16. |
| Core ordinary editor Format and common JSON card | Accepted Core behavior has no explicit product 2/4 Mi Workbench caps. | Keep separate and unchanged. A 2 Mi carrier cannot establish their accepted domain. See `research/core-product-hooks-integration.md`. |

## 3. Recommended candidate: exact UTF-16LE code-unit carrier

This section specifies a candidate contract for owner review. It does not add a public field, CLI flag, capability, file type, or frozen wire rule.

### Carrier representation

- The product starts with the exact captured Dart `String` used by the selected text gesture.
- Check `source.length <= 2,097,152` before allocating or copying the carrier. This is the existing UTF-16 code-unit limit, not a byte count.
- Encode each `source.codeUnitAt(i)` as two bytes, low byte first. This creates at most 4,194,304 bytes.
- Require even byte length and at most 2,097,152 decoded code units at every receiver. Use fixed little-endian order. Add no BOM, terminator, normalization, JSON escaping, or newline.
- Reconstruct the Dart source by reading 16-bit units directly. Do not decode the carrier with UTF-8 or a Unicode-scalar UTF-16 decoder. Preserve isolated high/low surrogate code units exactly so the pinned Workbench sees the same `String` as the local product route. Let Workbench decide validity and diagnostics. Never silently replace, drop, combine, or rewrite a code unit.
- The original JSON file route remains raw bytes and strict UTF-8. Invalid UTF-8 on a file action remains an explicit `invalidUtf8` result. The text carrier does not weaken or bypass that rule.

This choice preserves the whole bounded Dart code-unit domain, including its representation of supplementary pairs and isolated surrogates. A scalar-only UTF-8 carrier cannot represent isolated surrogate units losslessly. Whether Workbench accepts any particular raw-surrogate JSON spelling remains a behavior-parity question for hosted checks, not an assumption in this proposal.

### Private product API candidate

Use a separate internal method on the JSON product's existing native channel rather than adding a discriminator to the existing `execute` request:

```text
executeProductText {
  id: <fresh 32-character lowercase hex session ID>,
  action: "validate" | "format",
  sourceUtf16Le: <Uint8List, <= 4,194,304 bytes, even length>,
  timeoutMs: <existing bounded timeout>
}
```

The method name and argument labels are proposal identifiers for owner review, not adopted wire names. The existing `execute` method and its exact `{id, action, source, timeoutMs}` byte request remain unchanged for file-backed and extension use.

The host must enforce exact map keys, source type, even length, byte bound, decoded code-unit bound, action allowlist, timeout range, one active session, ownership, cancellation, and cleanup before any worker launch. It must create an exclusive private source-carrier file with no-follow semantics and owner-only permissions, or pass the already-bounded carrier through an equivalently private owned channel. It must not log or return source contents. It must clear in-memory copies at completion. The native host remains authoritative for installed ABI, package snapshot, signer, worker/runtime inventory, deadlines, artifact verification, cancellation, and cleanup.

The method receives no caller-supplied package name, ABI, path, runtime location, `argv`, `options`, capability, or input-limit override. The host derives route and paths from the installed process and trusted package state. A caller cannot request text mode by choosing a filename, lease value, size, error code, or manifest field.

### Private driver/worker entry candidate

Keep the driver and worker bytes identical in the product and extension APKs. Add a private invocation mode to the same driver binary; do not add a public request field or change its ordinary entrypoint.

- Ordinary invocation stays exactly `<driver> --qfli-request <request.json>`. It reads the existing `entry` file as strict UTF-8 bytes and enforces the 2 MiB file cap.
- The JSON product host creates the private carrier file in its owner-only session directory as `project/source.utf16le`. It writes the existing local driver request shape with the same keys, lease, protocol and `stdinPresent=false`; only `entry` names this carrier file. This is a host-generated local request, not a new field or capability in Next's external request.
- Product text invocation is exactly `<driver> --qfli-product-text --qfli-request <request.json>`. The flag is an internal choice made only by the JSON app's trusted `JsonWorkerHost` after route selection. The JSON product's MainActivity/MethodChannel owns this dispatcher; Next's extension host keeps its existing public `execute` path and never forwards an extension request into the product-only method. No caller-supplied `argv`, `options`, package name, ABI, path, runtime location, capability, or limit override can set this mode.
- The driver requires the fixed private entry name `source.utf16le` only in product mode. It opens the file under the existing project-root directory handle with the same no-follow/regular-file ownership checks, reads at most 4,194,304 bytes, rejects odd length, and derives the code-unit count before launch. Normal mode does not infer carrier mode from filename or file size; it reads only through its existing strict file-byte path.
- Only in product mode does the driver start the same installed runtime and same worker with the fixed argv suffix `--source-code-units utf16le`. Normal worker argv remains `<runtime> --disable-dart-dev <worker> --action <action> --output-dir <output>`. The product host constructs the private mode; neither the UI nor external request supplies it.

In private mode:

1. The worker reads the supervised stdin stream with a 4 MiB byte ceiling, requires even length, decodes pairs as little-endian 16-bit code units, and constructs the Dart source string without scalar decoding. It enforces at most 2,097,152 code units.
2. The worker calls an internal text entry in `JsonToolchainAdapter` that applies the Workbench's existing parser and formatter. Factor only byte decoding/admission from shared semantic logic; do not fork the parser.
3. The driver validates diagnostic offsets/ranges against a separate `maximumTextUnits = 2,097,152` bound. Keep `kSourceBytes = 2,097,152` for ordinary file-byte and extension semantics. Do not use equal numeric constants as interchangeable units.
4. `validate` emits no formatted artifact. `format` publishes only a complete strict-UTF-8 artifact. Preserve the existing bounded semantic response, 12 MiB formatted artifact ceiling, 32 MiB aggregate artifact ceiling, JSONL frame, and retained-output limits.
5. The host verifies/imports results through its existing artifact path, retains cancellation/deadline/cleanup ownership, and clears carrier copies. Any route, request, bounds, worker, parse, timeout, cancellation, output, or cleanup failure remains a shared operation failure. It never retries through a local parser.

The JSON app's private MethodChannel operation and trusted Kotlin host form the proposed dispatch boundary. It operates only after A6 selects shared-product; legacy-product actions remain local. The driver flag is not secret or authentication by itself. Next owns a separate extension caller that can launch the identical driver bytes, so Next must explicitly confirm that its frozen extension adapter cannot pass this private argv mode or point it at a product-text sidecar. No claim is made that the native flag resists arbitrary modified code running under Next's UID. If the owner requires isolation from such callers, do not adopt this proposal without a separately reviewed authorization mechanism compatible with identical driver bytes and the frozen external schema.

This mode is not a Next extension action, capability, manifest entry, public command, or caller-selected option. The extension host keeps its existing `execute` request and 2 MiB UTF-8 file input. If Next or Core cannot verify that the private mode stays unavailable through the extension entrypoint, do not adopt this design; return to owners for another approach that preserves byte-identical package inputs without enlarging the extension's public input domain.

The product and extension must contain byte-identical same-ABI driver PIE, runtime/dependencies, worker, adapter, and Workbench payloads. The code-unit mode is a product-host dispatch path, not a different parser/runtime or ABI-specific binary. Compare every selected-ABI member's bytes, size, and SHA-256 in both APK inventories.

### Admission and output rules

| Boundary | Candidate rule |
| --- | --- |
| Product text carrier | 0..2,097,152 UTF-16 code units; encoded carrier 0..4,194,304 bytes; reject odd byte count; exact boundary accepted. |
| File/extension input | Keep 0..2,097,152 UTF-8 bytes; strict decode; exact existing behavior. No extension increase. |
| Parser | Reconstruct the original code units, then invoke the same pinned Workbench. Keep duplicate-key behavior, numeric rules, UTF-16 diagnostics, depth 128, 50,000 nodes, and pointer budget. |
| Format output | Keep the Workbench limit of 4,194,304 UTF-16 code units. Do not append or strip LF as part of this carrier; inherited Core editor Format remains separate. |
| Artifact bytes | Keep strict UTF-8 output and the existing 12 MiB host ceiling and 32 MiB aggregate ceiling. A scalar string of 4 Mi UTF-16 units requires at most 12 MiB UTF-8. |
| Output refusal | If parsing succeeds but formatting exceeds the Workbench output bound, return `valid=true` with the existing typed `outputTooLarge` outcome and no formatted artifact. Never truncate or publish a partial file. |
| Failure routing | Select product route before the action using the frozen API/process/installed-ABI rules. Once shared text mode starts, startup, input, parse, timeout, cancellation, output, and cleanup failures remain failures. Never retry locally or select a route by input size/error. |

## 4. Route alternatives considered

| Candidate | Advantages | Reasons not to select it here |
| --- | --- | --- |
| **UTF-16LE code-unit carrier** (recommended for review) | Exact round trip for the full 2 Mi UTF-16 code-unit domain; fixed 4 MiB maximum body; no JSON escaping; preserves original parser offsets. | Requires an internal JSON-host method and private driver/worker input mode. Owners must verify the JSON app host is the sole selector and the frozen Next extension host cannot invoke the mode. |
| Strict UTF-8 text carrier capped at 6 MiB | Reuses a UTF-8 worker path and bounds all valid Unicode-scalar text at three bytes per UTF-16 unit. Simpler worker decoding. | Cannot represent isolated surrogate code units. Rejecting them can change current Workbench behavior; replacement corrupts input and offsets. The pinned SDK's conversion behavior must not be assumed. It preserves only a scalar-text subset, not the complete Dart `String` code-unit domain. |
| JSON-escaped or base64 envelope | Escaping can represent arbitrary code units in a textual envelope. | Adds expansion and an independent framing bound; risks double encoding, 64 KiB request confusion, excessive copies, and offset-map mistakes. Rewriting JSON source changes source spelling. It is not the smallest exact carrier. |
| Raise the current 2 MiB cap globally | Requires few conceptual route distinctions. | Breaks the frozen 2 MiB file/extension contract and admits a larger source through public paths. Rejected. |
| Retry locally after a byte refusal or choose local route for large text | Minimal transport work. | Violates A6's no size-based route and no shared-failure fallback rules; can produce two results or hide shared failure. Rejected. |

## 5. Preservation boundary: inherited Core surfaces remain separate

This proposal does not wire the carrier into ordinary editor Format or the common JSON card. Accepted Core `97cad7ed` leaves these surfaces without explicit product 2/4 Mi Workbench caps. Editor Format appends a final LF; the common card does not. Their parser, admission, full-output, apply/copy, cancellation, and lifecycle contracts require separate owner designs and evidence. A finite carrier sized for 2 Mi UTF-16 cannot claim to preserve an input domain that Core did not explicitly cap. Keep both surfaces unchanged until their owners publish their separate decisions. See `research/core-product-hooks-integration.md` and A6 `design.md:557–573`.

## 6. Required owner review and hosted acceptance

### Contract/security review before code

- Next confirms the existing extension request, JSONL frames, 2 MiB file ceiling, capabilities, installed-snapshot validation, lease rules, and public entry remain byte-for-byte compatible.
- Next confirms its frozen extension adapter cannot select the JSON app's private native mode from any public request, manifest, lease/package string, `argv`, or `options` value. Confirm the JSON host is the only caller of the private product method and the native argv is fixed by that host.
- Core confirms the product host/API boundary, session ownership, cancellation, and cleanup model can support one additional private product operation without adding a shared/public protocol field.
- JSON confirms exact gesture-to-admission mapping: only manual document validate, document format, and product Tools format use the new text carrier. Live editor diagnostics remain local. Run/preview and terminal remain file-backed.
- Owners decide how the exact same driver and worker bytes are packaged and selected per ABI. A design that needs distinct runtime, worker, or driver bytes for product text is outside this proposal.
- Owners review raw-surrogate behavior against the accepted Workbench and Core surfaces. Do not claim Core inherited-surface parity from product-text carrier evidence.

### Hosted test matrix

1. **Carrier encoding:** exact UTF-16LE byte vectors for empty text, ASCII, two-/three-byte BMP scalars, supplementary pairs, embedded NUL code unit, and no-BOM input. Reject odd byte lengths and lengths above 4 MiB before parser work. Verify decode/re-encode round trip over all 65,536 possible code-unit values on a hosted test.
2. **Text boundaries:** accept a valid source at exactly 2,097,152 UTF-16 units; reject 2,097,153 before worker launch. Verify unit counts are not computed from UTF-8 bytes.
3. **Concrete mismatch:** send `"${'界' * 700000}"` through each of the three text surfaces. Assert 700,002 source units, 2,100,002 UTF-8 bytes, one shared execution, correct Workbench outcome, and no local retry. Separately assert that the same bytes as file-backed Run/terminal input remain subject to the existing 2 MiB file limit.
4. **Strict UTF-8 file path:** malformed file bytes keep their existing `invalidUtf8` outcome. File bytes at 2 MiB remain admissible; 2 MiB plus one remains refused before execution. Text-carrier mode must not reinterpret file input.
5. **Surrogates:** compare paired raw code units, isolated high and low surrogates, escaped `\\uD800`/`\\uDC00`, escaped valid pairs, parser validity, exact UTF-16 error offset/line/column, full diagnostics, and formatted bytes with the pinned Workbench on GitHub. Assert there is no replacement character, normalization, or re-encoding before parsing. The test records existing parser behavior; it does not preselect acceptance for malformed raw JSON.
6. **Format output and UTF-8:** test complete output at and around 4,194,304 UTF-16 units, including multibyte BMP and supplementary characters. Verify strict UTF-8 artifact decoding, exact bytes/hash, 12 MiB boundary, validity retained on output refusal, and absence of partial artifacts. Verify each formatted result from a text carrier is valid Unicode-scalar text before strict UTF-8 artifact encoding. If a Workbench-accepted input produces ill-formed UTF-16 output, stop for owner review; do not replace code units, label it `outputTooLarge`, or add a result code/schema in this proposal.
7. **All enforcement layers:** test Dart preflight, MethodChannel exact keys/types, Android host byte/unit bounds, private sidecar ownership/mode/symlink refusal, driver mode separation, worker mode decoding, and unchanged file-mode overflow-before-decode behavior.
8. **Security and route:** exercise API/process/installed-ABI selection before each text action; reject unknown/mismatched process identity. Verify extension calls cannot set the private mode. Inject caller-supplied package/lease/path/argv/options/mode attempts and confirm the host ignores or rejects them. Shared startup, semantic, timeout, cancellation, and cleanup failures must not invoke the local parser.
9. **Lifecycle:** retain fresh session IDs, one-active-operation ownership, deadlines, cancel-before-start/while-running, late results, stale-document rejection, read-only fences, source immutability, and cleanup HOLD. Text is passed as data, never command text or program stdin.
10. **Package parity:** for each supported 64-bit ABI, compare complete driver PIE, runtime/dependencies, worker, adapter and Workbench bytes in the product and extension APKs. Record size/hash and the actual installed ABI. Keep the extension's universal two-ABI inventory and ordinary split/AAB checks unchanged.

All builds, tests, analysis, and device runs belong in GitHub Actions. This source-only proposal ran none.

## 7. Non-decisions

This proposal does not adopt a channel method name, worker flag, native launch mode, new result code, public field, manifest change, CLI alias, capability, limit increase, alternate runtime, ABI, Core hook, or external protocol modification. It does not authorize code changes before Next/Core owner advice and lead adoption. The current state remains the 2 MiB UTF-8 refusal on shared text operations; existing product and file routes remain as they are.

## 8. Source citation index

- Product text and output limits: `lib/json/json_workbench.dart:32–54,123–140`; `lib/json/json_tools.dart:66–70,206–268`.
- Manual validate source conversion: `lib/json/json_document_page.dart:136–184`.
- Text formatter shared route: `lib/json/json_tools.dart:185–239,242–268`.
- File Run/preview and terminal: `lib/json/json_runner.dart:34–99,342–455`.
- Shared Dart byte request and result artifact: `lib/json/json_shared_execution.dart:127–154,286–359`.
- Byte adapter strict UTF-8: `lib/json/json_toolchain_adapter.dart:64–134`.
- Worker byte intake, private argv, semantic and artifact: `toolchain/json_worker.dart:10–12,31–105,176–211`.
- Android host request, private input write, driver launch, and bounds: `android/app/src/main/kotlin/com/example/qflistudio/c/JsonWorkerHost.kt:101–118,181–208,427–505,845–858`.
- Native driver byte cap, worker argv/pipe, metadata offsets, file read, and artifact budget: `toolchain/android-runtime/driver.cc:34–38,322–343,455–578,648–708,741–784`.
- Existing mismatch tests: `test/json_toolchain_adapter_test.dart:259–310`; `test/json_worker_test.dart:488–530`; `test/json_tool_task_test.dart:296–307`.
- Existing StandardMethodCodec surrogate note: `test/json_shared_execution_test.dart:13–18`.
- Frozen A6 text/file/output policy: Next `design.md:549–573,972–991`; A6 receipt `research/amendment6-review-receipt.md:58–73`; Next commit `b3c53351fd01cc3dd6996aa910e9bbbaa302098d`.
- Separate Core surface boundary: `research/core-product-hooks-integration.md`, Core `97cad7ed`, preserved in JSON commit `7c7834a`.
