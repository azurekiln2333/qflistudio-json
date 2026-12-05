# JSON product admission and retained surfaces — source review

Status: **source findings and candidate options only; implementation acceptance HOLD**.
Date: 2026-12-04. Task: `12-02-cross-app-toolchains`.

This record preserves the existing input, output and parser distinctions before
any product-applicability implementation. It selects no design, API, encoding,
worker envelope or schema change. The product-support proposal is not adopted.
A5 remains authoritative. No failed shared operation may retry through a local
parser. Formatter, OHOS, runtime-source and workflow owners retain their work.

## 1. Authority and immutable review coordinates

All Next paths in this section are relative to
`.trellis/tasks/12-02-cross-app-toolchains/` in `qflistudio-next`.

| Record | Exact identity | Meaning |
| --- | --- | --- |
| Frozen Next A5 | Commit `67b384e0be946af43796852ceb920f15ee0b5c42` | Current contract authority |
| A5 `design.md` | Blob `40c81bc0e2da3c9339ecaab8c0069627d92c637a` | Same-worker/runtime requirement and independent transport budgets |
| A5 `implement.md` | Blob `cc147c9026accc8ce5632305d81b9c73c28178cc` | Frozen implementation/acceptance contract |
| A5 `research/amendment5-review-receipt.md` | Blob `2a0be7a9317f6caf8ad8f40047a21e12ffec86a0` | Amendment-5 receipt; not runtime acceptance |
| Product-support proposal | Commit `a5d582cb9934c854889e1ece2864e917d238c017` | Draft, not a freeze |
| `research/json-product-support-amendment-proposal.md` | Blob `aab7a9bd7db406686f4e5562be9a090ced1ac81f` | Exact proposal reviewed |
| `research/json-product-support-independent-review.md` | Blob `5e3c4ba22ec0896712be1103076ab5db35e7e76d` | Independent draft PASS, not adoption or implementation acceptance |
| `research/json-product-support-audit.md` | Blob `d076fa7a7b5139eeb25900445ba882b7c3c008b6` | Historical product source audit |
| Accepted shared Core implementation | Commit `97cad7ed134f6f9f3f1dae00a1a4a51586b4a524` | Core source used for inherited surface facts below |

The proposal and independent receipt were read as exact Git objects in the
preceding read-only review. The objects are available in sibling
`qflistudio-next`; the old contract worktree path has moved. No fetch is needed.
The document-writing pass ran no Git command.

A5 design lines 112–123 require the same trusted standalone worker and same-ABI
runtime for advertised JSON validate/format. Only incremental editing is exempt.
A5 design lines 505–508 distinguish the product's 2 MiB file admission, 2 Mi
UTF-16 input and 4 Mi UTF-16 output from cross-app limits. Lines 640–648 bound
Android snapshots separately. Lines 864–871 bound typed artifacts. Lines
907–913 require complete formatted artifacts and parser parity.

Proposal lines 40–58 require route selection before execution and prohibit
fallback. Lines 86–103 and 118–119 preserve surface-specific admission and full
output, explicitly identify the UTF-8 mismatch and defer its implementation.
Lines 133–141 require owner ACK and a later freeze; this proposal authorizes no
new envelope, public limit, schema, capability or runtime-provenance rule.

## 2. Historical facts versus current source

The proposal and independent receipt audit JSON commit
`fe11307ddd16e5d4fac983165a2922b74b992988`. The earlier limits review inspected
JSON `8b10b15abad4b20812942b12174bfb0367a94134`; the relevant product source
blobs below were identical to the historical audited versions.

| JSON path | Blob shared by those two reviewed revisions |
| --- | --- |
| `lib/json/json_workbench.dart` | `f20eb5787b00942066929b40c455605f961800a6` |
| `lib/json/json_document_page.dart` | `5577c93197d6b32ae2c80629cdfad3b51a6b8b33` |
| `lib/json/json_runner.dart` | `aff6d1c0130fac580c1666b94e2d7751a6ff2fe7` |
| `lib/json/json_tools.dart` | `acd1f0dd154a4a07292b40f45975d30c64ee8f94` |
| `lib/json/json_shared_execution.dart` | `ffc4b0b7cda5d6ad740ce4b0d852672a69eed667` |
| `lib/json/json_toolchain_adapter.dart` | `d921cf4caf6b832a6c6c1653eda7e0fb6b6a0abe` |
| `toolchain/json_worker.dart` | `e4f91e49d0c4736dd383179cf37acaa8ffa80e70` |
| `toolchain/android-runtime/driver.cc` | `c7169aa169428c3ec87502f5ab3985bb3b2a3143` |

The current writing pass follows the lead-reported `1d65cce` source state.
It reread the current files and records their SHA-256 values in section 10.
Current line references below use that captured text. Core references identify
accepted `97cad7ed`, not an unreviewed dependency upgrade. Historical failures,
source assertions and test-source expectations are not new passing test results.

## 3. Current product parser and formatter semantics

`lib/json/json_workbench.dart:34–42,48–107,123–142,567–651` establishes:

- Input length is `String.length`: at most **2,097,152 UTF-16 code units**.
  The error text says MiB, but the implementation does not count bytes.
- Depth is at most 128; value-node count is at most 50,000. Retained JSON Pointer
  lengths are cumulatively bounded to 4 Mi UTF-16 units before retaining nodes.
- Decoded duplicate keys reject, including equivalent escaped spellings.
- Integer tokens use `int.tryParse`; unsupported integer range rejects rather
  than silently converting to a lossy double. Decimal/exponent tokens use finite
  doubles. This is not the capability document's no-floats grammar.
- JSON string-token decoding delegates to Dart `jsonDecode`. Source offsets,
  half-open ranges and line/column calculations use UTF-16; CRLF is recognized.
- Formatting uses `JsonEncoder.withIndent('  ')` after a value/node/depth/output
  guard. It does **not append LF**. It does not sort object keys; sort is an
  explicit separate operation (`json_workbench.dart:191–197`).
- The formatter's pre-encoding character estimate, including indentation and
  escaping, is bounded to **4,194,304 UTF-16 units**. Preserve the existing guard
  algorithm and refusal, not merely a new byte counter.

`lib/json/json_toolchain_adapter.dart:94–132` reuses that parser. Validate
returns no formatted bytes. A format expansion refusal retains `valid=true`,
reports `outputTooLarge` and returns no partial formatted document. Successful
format returns UTF-8 bytes of the complete Workbench output.

These product semantics differ from the two inherited Core implementations in
section 5. They must not be described as one already-unified parser contract.

## 4. Current product-owned entrypoints and their existing limits

`lib/main.dart:25–43` installs `JsonRunner`, `JsonCodeAnalyzer`, `jsonToolsTab`,
`buildJsonDocument` and `jsonTerminalCommand` in the actual JSON profile.

| Surface | Current input and parser/format path | Output and application behavior |
| --- | --- | --- |
| Incremental shared editor diagnostics | `json_analyzer.dart:12–46` passes exact unsaved document strings to `JsonWorkbench.inspect`; 2 Mi UTF-16 input plus Workbench resource guards | UTF-16 diagnostics only; no format/apply. This is A5's explicit editing exception. |
| Product document live validation | `json_document_page.dart:92–123` runs `compute(JsonWorkbench.inspect, source)` | Generation fences prevent stale updates. Structure and node counts come from this inspection, not native execution. |
| Product document manual validate | Button `json_document_page.dart:397`; `_validateManually` at `:128–170` captures text, UTF-8 encodes it and selects shared validation on Android | Former text admission is 2 Mi UTF-16. The current shared byte gates reduce that domain. Successful shared validation may calculate the local node count afterward; that is metadata, not a fallback authority. |
| Product document format | Button `json_document_page.dart:400–405`; `_transform` at `:241–285` uses `JsonOperationTask(format, source)` | 2 Mi UTF-16 text admission and Workbench 4 Mi UTF-16 format guard. Apply updates only the captured document if generation/text still match (`:254–264`). Disk write remains the explicit Save callback (`:292–312`). Read-only and cleanup fences remain mandatory. |
| Product document key sort | `json_document_page.dart:406–411`; `JsonOperation.sort` at `json_tools.dart:79` | Existing separate transformation. It must not disappear or be reclassified as extension validate/format. |
| Product Tools format/validate card | `json_tools.dart:66–100,182–207,335–359,401–425`; `JsonOperation.format` combines parse and pretty-format | Source and secondary inputs each have a 2 Mi UTF-16 guard. Both local and shared task results have a 4 Mi UTF-16 output check (`:243–246,321–327`). Result remains available to copy; no source-file overwrite. |
| Run / preview | `json_runner.dart:31–82` | File size and post-read bytes each cap at 2 MiB (`:43–48`). Android selects shared format (`:50–59`); local path decodes UTF-8 then inspects/formats. Complete output is adapted to line streams; source stays unchanged. |
| Terminal `json check` / `json format` | `json_runner.dart:211–290` | File admission is 2 MiB bytes (`:258–265`). Check reports validity/node count; format returns complete formatted text through line streams. Neither overwrites source. |
| Terminal `minify/sort/stats/get` | `json_runner.dart:238–249,296–317` | Retain existing operations and file-size admission. They use Workbench; sort/get pretty output uses its guard. They are not new public extension commands. |
| Other product Tools | `json_tools.dart:17–100,335–359` | Retain minify, sort, pointer, diff, merge, patch, flatten/unflatten, JSON Lines, quote/unquote, CSV, schema and stats. Task input/output and operation-specific guards remain; this review changes none of them. |

`JsonOperationTask` owns its timeout, isolate/native task and cancellation
(`json_tools.dart:140–327`). Product document changes/disposal cancel tasks and
retain busy ownership if cleanup is unconfirmed (`json_document_page.dart:70–89,
174–239,337–350`). A new admission mechanism must not bypass those fences.

The local branch in existing source is not approval for a new runtime fallback.
`json_shared_execution.dart:16` currently selects Android generally. The draft's
API/process applicability selector has not been adopted by this record.

## 5. Current inherited Core surfaces: separate preservation conflict

The JSON profile supplies **no `codeFormatter`** (`lib/main.dart:25–43`) and
`jsonToolsTab` supplies **no `commonToolOverrides`** (`json_tools.dart:335–359`).
Therefore the following accepted-Core paths remain reachable.

### 5.1 Ordinary editor Format

Core `lib/editor/editor_page.dart:2595–2618,2676–2689` reaches
`CodeFormatter.format` when no product formatter is configured. Core
`lib/services/code_formatter.dart:25–45` uses `jsonDecode`, two-space
`JsonEncoder`, and **appends a final LF** on successful JSON formatting.
Invalid JSON returns the original text with `changed=false`. The command changes
an eligible open editor buffer; it does not itself save the file.

That formatter has no explicit product input-length, output-length, node, depth
or duplicate-key guard. It is not `JsonWorkbench.inspect/pretty`. No explicit
cap does not mean infinite capacity or guaranteed acceptance of arbitrary input;
it means that a 2 Mi/4 Mi product cap is not already enforced at this seam.
Duplicate handling, numeric conversion, surrogate handling and error behavior
come from Dart `jsonDecode`/`JsonEncoder`, not Workbench's additional checks.

### 5.2 Common JSON card

Core `lib/pages/tools_grid.dart:45–81,115–132,174–208` retains the persisted
`CommonToolIds.json` identity `builtin:JSON 格式化` and opens `JsonToolPage`.
The JSON product has its own format card **and** this inherited common card.
Core `lib/pages/content_tools_pages.dart:23–51,62–98` analyzes on typing or
manual validate, formats into that page's controller, copies the current text,
and exposes apply only when an `onApply` callback was supplied. The ordinary
common card supplies none.

Core `lib/services/structured_content_service.dart:20–33` uses `jsonDecode`
and two-space `JsonEncoder`; it **does not append LF**. Analyze computes the
formatted value even when invoked only for validation. Its parser/formatter
also has no explicit product 2 Mi/4 Mi, depth/node or duplicate-key guards.

For JSON's editor document tool, the configured product builder takes precedence
over Core's generic content-page fallback
(Core `lib/editor/editor_page.dart:3143–3201`; JSON `lib/main.dart:39,46–47`).
That does not remove the ordinary editor Format command or common Tools card.

### 5.3 Consequence for acceptance

Replacing either inherited path with Workbench's 2 Mi/4 Mi/depth/node/duplicate
behavior can reduce an existing accepted domain or change format bytes. It
cannot be reported as retaining an already-enforced uniform product limit.
The final-LF editor convention is a separate exact-output decision.

The proposal's lines 86–103 preserve limits but summarize editor/Tools as
2 Mi UTF-16. That summary accurately describes Workbench-backed text paths,
not these uncapped Core seams. Next root has received this source conflict.
A finite private Workbench envelope does not resolve it. Before claiming full
surface preservation, owners must record the intended semantics/admission of
these two paths and obtain an explicit reviewed resolution. This record neither
selects that resolution nor duplicates the formatter/common-card owner's plan.

Accepted Core source blobs from the preceding exact-object inspection:

| Core path at `97cad7ed` | Blob |
| --- | --- |
| `lib/services/code_formatter.dart` | `bdc5785a7144f99932a0e8042685abc13cd526e5` |
| `lib/pages/content_tools_pages.dart` | `3897305142b592b0251640d6eab24e37d80834b8` |
| `lib/editor/editor_output_panel.dart` | `f4f74ce237161ce84d5f5e8f3e4d082b325b6b6e` |

## 6. Current narrower shared input admission

| Layer | Exact source | Admission |
| --- | --- | --- |
| Dart product task | `lib/json/json_shared_execution.dart:84–87` | 2 MiB bytes, before MethodChannel execution |
| Kotlin product host | `android/app/src/main/kotlin/com/example/qflistudio/c/JsonWorkerHost.kt:87,829` | 2 MiB `ByteArray` |
| Native driver | `toolchain/android-runtime/driver.cc:35,773–784` | 2 MiB source-file bytes, before launching VM |
| Private worker intake | `toolchain/json_worker.dart:46–69` | 2 MiB retained stdin bytes; overflow wins before decode and drains to EOF |
| Pure byte adapter | `lib/json/json_toolchain_adapter.dart:68–90` | 2 MiB bytes, then strict UTF-8 decode |

The shared path contains five enforcing locations, not only the adapter. Raising
a Dart UI limit alone cannot preserve product text admission through this path.
Driver diagnostic-coordinate checks also reuse `kSourceBytes`
(`driver.cc:574–577`), while product reply ranges are UTF-16
(`JsonWorkerHost.kt:419–420`; `json_shared_execution.dart:273–281`). Byte ceilings
must not accidentally redefine coordinate units.

Concrete source fixture: a JSON string containing 700,000 literal `界` characters
has **700,002 UTF-16 units** and **2,100,002 UTF-8 bytes**. It is within Workbench
input admission but above the shared byte ceiling. Existing test source expects
that refusal at `test/json_toolchain_adapter_test.dart:294–309`,
`test/json_worker_test.dart:523–531` and `test/json_tool_task_test.dart:248–260`.
These establish a recorded boundary mismatch, not retained text-surface parity.
Keep extension/file-byte refusal coverage separate from future text-admission
success coverage. No test was executed for this review.

## 7. Complete formatted output and other transport ceilings

For Unicode-scalar formatted text, 4 Mi UTF-16 units need at most **12 MiB
UTF-8** (12,582,912 bytes). This is a conservative encoding bound derived from
at most three bytes per UTF-16 unit. It is not an enlarged product format cap
and not a bound for the inherited uncapped Core paths.

The existing product host already admits 12 MiB formatted artifacts
(`JsonWorkerHost.kt:461,473–482,836`); the Dart result decoder agrees
(`json_shared_execution.dart:299–305`). The worker writes complete formatted
bytes to an exclusive private artifact before replying
(`toolchain/json_worker.dart:90–104,117–153`). The driver separately publishes
exact diagnostics and formatted artifact descriptors under a **32 MiB aggregate**
budget (`driver.cc:38,653,697–707`). The current worst-case Workbench formatted
carrier plus a 64 KiB semantic artifact fits that aggregate. Every actual import
must still honor the smaller effective declared budgets.

Do not put the formatted document into the **64 KiB** private semantic response
(`json_worker.dart:10,90–96`; `driver.cc:34,536`) or public JSONL frames. A5's
64 KiB frame, 128 KiB retained text and 32 MiB artifact ceilings are independent
(A5 design `:492–508,864–871,907–913`). OHOS still has its independent
256 KiB/64-file input, 4 KiB stdin and output-grant rules; product text admission
must not silently enlarge those transports (A5 design `:505–508,640–648`, §12).

Run and terminal adapt complete text to line streams
(`json_runner.dart:180–203,277–290`). Core's `ProgramRunResult` is explicitly
line-oriented (`lib/services/studio_profile.dart:496–515`). Existing editor
output retention is 128 Ki UTF-16 units
(Core `lib/editor/editor_output_panel.dart:7–35,57–65`). Bounded presentation
history is not a formatter output ceiling and is not evidence that an imported
formatted artifact is partial. Compare full artifacts/results, not scrollback.

There is also a **diagnostic**, not formatted-output, mismatch: duplicate-key
messages include the key (`json_workbench.dart:589`). The private worker rejects
an over-64-KiB complete semantic object as internal rather than truncating it
(`json_worker.dart:90–96`). Existing source tests deliberately exercise this at
`test/json_worker_test.dart:578–650`. A 12,000-character `界` duplicate key can
exceed that byte budget even when semantic text is below 64 Ki UTF-16 units.
Retained exact-diagnostic parity must resolve this separately; this record
authorizes neither diagnostic truncation nor a public frame/schema increase.

## 8. Raw UTF-16 surrogate question: unresolved representation boundary

A Dart source `String` can contain an isolated UTF-16 surrogate code unit. That
is not the same test input as the six ASCII characters in a JSON `\uD800` escape.
Current Workbench counts/indexes source code units and delegates a string token
to `jsonDecode` (`json_workbench.dart:126,641–651`). The adapter test at
`test/json_toolchain_adapter_test.dart:168–187` covers **escaped** lone/pair
surrogates against Workbench, not raw source-code-unit transport.

Product manual validation and format currently call `utf8.encode(source)`
**before** worker inspection (`json_document_page.dart:135`;
`json_tools.dart:193`). Standard strict UTF-8 has no representation for an
isolated surrogate. The existing test comment at
`test/json_shared_execution_test.dart:14–16` records StandardMethodCodec's
UTF-8 replacement of isolated surrogates in String replies; its direct-channel
fixtures test reply rejection, not lossless input transfer. Current input is a
`Uint8List`, so changing the channel argument to String would not by itself
establish preservation.

The pinned SDK's exact behavior for raw high/low surrogates through Workbench,
`utf8.encode`, JSON encoding, worker reconstruction and output encoding remains
unmeasured in this record. Resolve it with hosted source/behavior checks over
raw `String.fromCharCodes` cases, paired code units, escaped spellings, malformed
positions and exact error offsets. Do not assume replacement is harmless, reject
previously accepted text without a reviewed decision, or rewrite JSON string
contents into escapes and then claim original source offsets. Such rewriting
changes the source spelling and coordinate map.

## 9. Candidate private text-admission options — none selected

All options below require separate owner review before implementation. A5 and
the unadopted proposal do not already approve a new worker envelope or entrypoint.
No option may infer product authority from a caller-controlled lease/package
string or accept a public `options` limit override. Current driver JSON actions
require empty argv/options and no program stdin
(`driver.cc:749–754`; private worker options at `json_worker.dart:173–211`).

1. **Scalar-text UTF-8 carrier with separate admission policies.** Retain the
   original 2 Mi UTF-16 text check before transport and after worker decode.
   A 6 MiB UTF-8 carrier (6,291,456 bytes) covers that scalar-text domain.
   Retain 2 MiB file/extension admission at their entry boundaries. A shared
   parser implementation can serve both policies, but the product needs a
   trusted private way to select its policy before launch. Reusing the unchanged
   public driver cannot work because it rejects at 2 MiB first. This option
   does not solve raw isolated surrogates or inherited uncapped Core surfaces.
2. **Lossless code-unit carrier in a reviewed product-private path.** A bounded
   UTF-16 code-unit representation can preserve raw source without normalization;
   two bytes per unit give a 4 MiB body for the Workbench input domain. An
   escaped outer transport is another candidate, but its encoding expansion
   needs its own byte bound. Restore the exact original String before parsing.
   Do not change public source-file UTF-8 semantics, impersonate a file request,
   or select endian/BOM/framing rules here. Output and diagnostics also need
   exact surrogate behavior and ownership/cancellation review.
3. **Policy split around one semantic engine.** Owners can investigate separating
   byte decoding/admission from text inspection/formatting inside the trusted
   worker. Product and extension still package the same complete worker and
   same-ABI runtime bytes. Entry adapters apply reviewed surface admission;
   they do not choose another parser on overflow. This is an implementation
   decomposition candidate, not approval for a new CLI, MethodChannel method,
   wire field, runtime binary or capability. It can accompany either carrier.

No finite 2 Mi/4 Mi policy can be asserted to preserve an inherited path that
has no such explicit cap. Owners must first resolve section 5 with Next root.
Leaving a hidden alternate parser for large documents, retrying after refusal,
truncating to fit or globally enlarging extension admission are not solutions.

### Required acceptance before any parity/support claim

- Record one admission/parser/output row for every actual gesture: ordinary
  editor Format, common JSON card validate/format, product document live/manual
  validate and format, product Tools format, Run/preview and terminal commands.
  Keep common-card identity/order, all other tools and existing actions.
- Obtain the exact adopted applicability/limit decision before changing routes.
  Test process/API selection before execution, unknown identity refusal, missing
  payload failure and zero local retries for shared startup/semantic/timeout/
  cancel/runtime failures. This record does not implement that selector.
- On GitHub, test exact and over-boundary UTF-16 text and UTF-8 file cases,
  including ASCII, two-/three-byte BMP, supplementary pairs, raw high/low
  surrogates and escaped equivalents. Preserve raw source, UTF-16 offsets,
  line/column and complete diagnostics, not only success booleans.
- Preserve Workbench duplicate handling, int64/double behavior, null/scalars,
  CRLF, depth 128, 50,000 nodes, cumulative pointer budget and output-expansion
  refusals. Separately resolve inherited Core duplicate/error/numeric/LF
  behavior; do not label a parser replacement as unchanged semantics.
- Test exact full formatted output and over-limit refusal, including multibyte
  expansion and an editor-final-LF case. Measure final output including that LF
  if the reviewed route retains it; do not silently strip it or move a cap by
  one unit. Compare complete bytes/length/digest, never terminal retention. A
  format refusal must retain true parse validity where applicable and must
  create no partial successful artifact.
- Exercise the real product-to-host-to-driver-to-worker path and extension
  boundary with the same actual worker/runtime bytes. Unit mocks and a common
  admission-domain corpus alone cannot prove retained surface limits.
- Retain cancellation, deadline, late-result, busy/cleanup-HOLD, read-only,
  owner-project and stale-edit fences. Run/terminal must not mutate source;
  document/editor apply remains the existing user gesture and save ownership.
- Keep extension universal ABI inventory, signer/lease, Next-UID, API29/actual
  16-KiB, runtime provenance and release gates unchanged. Ordinary split/AAB
  package/installed-route evidence remains separate from universal comparison.
- Record immutable source revisions, run ID/attempt, job conclusions, input and
  full artifact hashes, selected admission and remaining device/signing gaps.

## 10. Current text identity and inspection boundary

The following SHA-256 values identify current file bytes reread for this record.
They are content receipts, not test results or a substituted source commit.

| JSON path | SHA-256 |
| --- | --- |
| `lib/main.dart` | `4a8a415e15dbe35bd5126ede2d16ef097ffc1b844d4770bb2e01dbf86419a016` |
| `lib/json/json_workbench.dart` | `efe7024f9876398d6053de5e0eff84a864665187b95ff32b7df38ee6e4520b19` |
| `lib/json/json_analyzer.dart` | `58cf6ff3d11c025f29c944dc2bdc196123e8869823d92f5cb78bea04e4307a9c` |
| `lib/json/json_document_page.dart` | `16a83811a5db1ac0439acdcb7638a94c3d45eb0bb35660f712ffd5555b20f069` |
| `lib/json/json_runner.dart` | `fcaac976326b3199559abc6ebc78596f147b916a4af5271d55264012e2a4ecbe` |
| `lib/json/json_tools.dart` | `b8f101c3600e530bcf1ea0aa8c8c37ed946105e1233f218962a224c4999d29a8` |
| `lib/json/json_shared_execution.dart` | `df3650be4a107bbba467b87a6d9aa49296b7887fa45ad73b836f20a8a1a1ad47` |
| `lib/json/json_toolchain_adapter.dart` | `24d957877818d2758aa32c9b802ad34ef7424a7a1d2aa34a3a0012816f159323` |
| `toolchain/json_worker.dart` | `c61d3ff9b19be18a4d44884f043df4ef8085cf39ef7aeb2a91ff30a5a9ff8a65` |
| `toolchain/android-runtime/driver.cc` | `031bc15f725fa90ad50b1f3003760a02ce747a9b698317d63906ebe484629859` |
| `android/app/src/main/kotlin/com/example/qflistudio/c/JsonWorkerHost.kt` | `d4e0cc69b04ba7a9ad3558c6b098e955b9789445c732ab170a735ee6b29601a8` |

Model metadata: `newapi/gpt-6.1-sol`, reasoning `max`. No provider failure
occurred in this writing pass. The assigned new document path was absent at
both ownership checks. Only this document was written. Source/text/file lists
and hashes were inspected; no local lint, validation, build, test, analyzer,
install, download, Git command or subagent ran. Lead owns the serial document
commit. No new cloud or installed-device acceptance is claimed.
