# QFLIJson development

[English](../README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md)

This document records technical details, validation evidence and cloud-only development procedures.

All builds, tests, analysis, lint, package resolution and SDK installation run on GitHub Actions. Local work is limited to source editing, Git metadata and read-only inspection. Current build and package handoff instructions are in [cloud-ci.md](cloud-ci.md).

## Product and editor behavior

JSON is a data format. The app turns it into a readable result: parse status, error positions, formatted output and a navigable tree. The app never runs JSON as a program.

The app uses one product profile named `json`. That profile registers the JSON runner, the JSON analyzer, the tool cards, the document editor, the terminal commands and the bundled content.

## Editor and diagnostics

Open a `.json` file in the shared editor. The editor highlights keys, strings, numbers, booleans and null.

The app checks the exact text in memory, including unsaved edits. The check uses pure Dart parsing. No server or external program is involved.

| Behavior | Result |
| --- | --- |
| Valid JSON | Status shows `JSON 有效`. |
| Syntax error, duplicate key or unsupported number | The app shows a wavy underline, a line and column, and Problems entries. |
| Click a Problems entry | The editor selects the exact error span. The file stays unchanged on disk. |
| Fix the error | The next check clears the old warning. |

The document editor has three tabs. The Problems tab (`问题 N`, including the count) lists diagnostics. The Structure tab (`结构`) lists every node by JSON Pointer and jumps to the source on tap. The Output tab (`输出`) records local check results.

The editor also has `校验`, `格式化` and `键排序` actions. Saving stays an explicit user action. The app asks before it discards unsaved edits.

## Sixteen tool cards

The tools tab holds 16 independent cards. Each card runs locally and shows a working default input.

| # | Tool | What it does |
| --- | --- | --- |
| 1 | Format and check | Checks syntax, duplicate keys and error position. Indents the result. |
| 2 | Minify | Removes insignificant whitespace and keeps string content. |
| 3 | Recursive key sort | Sorts object keys. Array order stays the same. |
| 4 | JSON Pointer query | Selects a value with an RFC 6901 path. |
| 5 | Structural diff | Compares two documents and emits an applicable JSON Patch. |
| 6 | Merge Patch | Merges objects per RFC 7396. A null member deletes a field. Arrays replace in full. |
| 7 | JSON Patch | Applies `add`, `remove`, `replace`, `move`, `copy` and `test`. |
| 8 | Flatten | Writes a lossless path manifest that keeps container types. |
| 9 | Unflatten | Restores arrays, objects and empty containers from a manifest. |
| 10 | JSON Lines to array | Checks each line and reports the failing original line number. |
| 11 | Array to JSON Lines | Writes one element per line. |
| 12 | String escape | Encodes raw text as a JSON string. |
| 13 | String unescape | Restores quotes, newlines and Unicode escapes. |
| 14 | Object array to CSV | Merges column names and quotes commas, quotes and newlines. |
| 15 | Local Schema validation | Checks fields, types and constraints against a local schema. |
| 16 | Structure statistics | Reports node count, types, depth and UTF-8 byte size. |

Tool work runs in a background worker. The worker has a five-second deadline and a cancel button. Closing the page also stops the worker. A timeout or a cancel reports an error instead of a stale result.

## Run and terminal

The `Run` action reads the project entry file through the normal run route.

| Input | Exit code | Output |
| --- | --- | --- |
| Valid JSON | 0 | Formatted JSON on stdout |
| Invalid JSON | 1 | Position-bearing message on stderr and no output |
| Missing file or a path outside the project | 127 | Not-run message |

The sandbox terminal offers six read-only commands. They read local files and never overwrite the source:

```text
json check <file>
json format <file>
json minify <file>
json sort <file>
json stats <file>
json get <file> <JSON Pointer>
```

Run `json help` to print this list.

JSON is data. The app provides no breakpoint debugger.

## Workspaces

A workspace can hold several local project roots. A saved workspace stores a name, its members and the editor session. The session keeps open tab order, the active file, cursors and the expanded tree of each root.

Reopening a named workspace restores that state. A workspace belongs to its own identity, so opening a plain project does not restore another project's tabs.

A saved workspace stores the project identity and the last known path. A renamed or re-registered project can still be found. A missing folder is reported without touching it.

## Bundled content

The app bundles 340 examples and 340 tutorial lessons. It loads them as local assets and never falls back to a server or another product's catalog.

| Metric | Count |
| --- | --- |
| Examples | 340 |
| Tutorial lessons | 340 |
| New entries added on top of the original 100 | 240 |
| Categories of newly added entries | 24 |
| Newly added entries per category | 10 |
| Exercise answers checked | 440 |
| Input fixtures checked | 340 |

The original 100 example identities stay intact. Each example carries a code block, an expected output and input fixtures. Ten examples also promise a patch or merge result, and the check executes that promise.

## Requirements before you build

This repository is a Flutter app. It is an independent Git repository.

The app depends on `qfli_studio_core`. Check out `qflistudio-core` next to this one:

```text
checkout-parent/
  qflistudio-core/
  qflistudio-json/
```

| Dependency | Value |
| --- | --- |
| Dart SDK | `^3.11.5` |
| Flutter | A Flutter SDK that satisfies the Dart constraint |
| Shared core | `../qflistudio-core` by path |
| Editor | `re_editor` from `../qflistudio-core/vendor/re_editor` |
| Other packages | `path`, `cupertino_icons` |
| Test packages | `flutter_test`, `flutter_lints ^6.0.0` |

OHOS builds require a matching Flutter OHOS toolchain. The standard Flutter SDK does not include that toolchain. A different Flutter channel may also work, but this checkout does not record a result for it.

The installed app works offline. Initial cloud setup may need to download dependencies. Do not install SDKs or package caches in the local workspace.

## Build and run

Local work is limited to source editing, Git operations and read-only inspection.
All builds, tests, analyzers, lint and dependency installation run on GitHub.
Clone both repositories as siblings, keeping the reviewed core commit:

```text
git clone https://github.com/azurekiln2333/qflistudio-core.git
git -C qflistudio-core checkout 8e031313ffc8d531c5a6b4d131f721f35da04c86
git clone https://github.com/azurekiln2333/qflistudio-json.git
```

Use GitHub Actions for execution. See [cloud-ci.md](cloud-ci.md).

Create a project from the `JSON` template. The template writes `src/data.json` with this content:

```json
{
  "name": "QFLI project",
  "version": 1
}
```

Project configuration can specify the entry file. Otherwise the profile tries `data.json` first and `src/data.json` second before the shared fallback names.

## Verification

The commands below are cloud-only instructions. Do not execute them locally.

Run the test suite:

```text
flutter test
```

Run static analysis and the format check:

```text
dart analyze lib test
dart format --output=none --set-exit-if-changed lib test
```

The suite has 12 test files.
It covers the workbench, the tool workers, the content catalog, the run route and the terminal.
It also covers the offline host boundary, the editor diagnostics, the cross-root case and the named workspace case.

Regenerate or check the bundled content:

```text
python tool/build_json_content.py --check
```

`--check` verifies the three assets without writing. Running the script without `--check` rewrites them.

Run the on-device audit page against the installed catalog:

```text
flutter run --dart-define=QFLI_VERIFY_CATALOG=true
```

The audit holds one report at a time. It marks the previous report as incomplete before it starts. It writes each run to `json_verification_result.json` and stamps a fresh `runId`. A report write failure marks the run as failed.

### Recorded results

| Check | Recorded result |
| --- | --- |
| Host suite on the published core revision, 2026-10-24 | 124 tests passed with concurrency 1 |
| Static analysis | No issues reported for `lib` and `test` |
| Content reproducibility | All three assets match |
| Installed audit on an OHOS API 26 x86_64 emulator | 340 runner passes, platform `ohos`, no failures |

Host evidence: [published-core verification record](../.trellis/tasks/10-22-offline-json-ide/research/host-20261024-published-core.md).

The device numbers come from the installed harness on 2026-10-22. They describe that package and those sources. Later shared-core edits fall outside that package, so they are not covered by that result.

The following gates stay unverified. Do not read the rows above as proof of them:

- Signed release distribution. Three configured signing files are absent, and the recorded device run used an unsigned package.
- Physical ARM devices. The recorded run used an x86_64 emulator only.
- Sibling products and their runtimes. JSON evidence does not prove them.
- Desktop-only tests as device proof. The two are separate evidence.

## Limits

The app refuses work that would exceed these bounds. It reports an error and leaves the source unchanged.

| Limit | Value |
| --- | --- |
| Source text | 2 Mi UTF-16 units |
| Value nodes | 50,000 |
| Nesting depth | 128 |
| Converted output | 4 Mi UTF-16 units |
| CSV cells | 200,000 |
| Cumulative patch work | 250,000 nodes |
| Tool worker deadline | 5 seconds |
| Run-route file read | 2 MiB of UTF-8 bytes |

Integers outside the signed 64-bit range fail with an instruction to store them as strings. The app never rounds a large integer silently. Decimal and exponent numbers use finite Dart doubles.

## JSON Schema support boundary

Tool 15 checks a document against a schema on your machine. The checker supports a local subset of JSON Schema 2020-12.

| Supported | Detail |
| --- | --- |
| Core keywords | `type`, `enum`, `const`, `required`, `properties`, `additionalProperties`, `items`, `prefixItems` |
| Size and count constraints | `minItems`, `maxItems`, `uniqueItems`, `minLength`, `maxLength`, `minProperties`, `maxProperties` |
| Numeric constraints | `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `multipleOf` |
| Combination rules | `allOf`, `anyOf`, `oneOf`, `not` |
| References | `$ref` to `#` or `#/` inside the same document, plus `$defs` and `definitions` |
| Annotations | `$schema`, `$id`, `title`, `description`, `default`, `examples`, `$comment` |

`pattern` uses Dart Unicode regular expressions.

The checker reports these cases as errors. It never accepts them silently.

- `format` and any keyword outside the list above.
- A reference that is not local, such as an `http` URL.
- A conditional rule.
- `patternProperties` and other regular-expression property rules.
- A nested `$id` or `$schema` that declares another resource or dialect.
- A dialect other than 2020-12.
- A schema nested deeper than the depth limit, or a reference cycle that exceeds the evaluation cap.

A pass therefore means "valid inside this subset". It does not mean "valid under the full 2020-12 specification".

## Offline boundary

The profile declares `isOffline` and `offlineOnly`. It accepts `.json` files only.

The recorded host checks confirm these properties. They may still depend on the platform and the package:

- The OHOS module and the Android release manifest request no internet permission. The Android debug and profile manifests retain Flutter development internet permission.
- The OHOS host registers no login route, no external URL route and no ability start.
- A URL value inside a document stays inert data.
- A local schema check and a URL-data check create zero HTTP clients under `HttpOverrides`.

The OHOS host requests the clipboard permission. Tools and the editor copy results through the clipboard.

## Project layout

| Path | Content |
| --- | --- |
| `../lib/main.dart` | Product profile, entry point and audit entry |
| `../lib/json/json_workbench.dart` | Parser, Pointer, diff, patch, flatten, CSV and JSON Lines |
| `../lib/json/json_schema.dart` | Local Schema subset |
| `../lib/json/json_tools.dart` | The 16 tool cards and the worker |
| `../lib/json/json_analyzer.dart` | Editor diagnostics provider |
| `../lib/json/json_runner.dart` | Run route and terminal commands |
| `../lib/json/json_document_page.dart` | Document editor with diagnostics and structure |
| `../lib/content/` | Bundled content repository |
| `../assets/content/` | Examples, tutorials and the catalog audit |
| `../tool/build_json_content.py` | Content generator and checker |
| `../test/` | Test suite |
| `.trellis/spec/json-offline.md` | Product contracts and the validation matrix |

Shared UI, the editor and the workspace store live in `../qflistudio-core`. Change them there, and keep their own tests and evidence with them.

Product contracts: [JSON offline specification](../.trellis/spec/json-offline.md).


## 原 README 技术记录（简体中文）

## 开发

本仓库是独立 Flutter 应用。它依赖兄弟仓库 `qflistudio-core`。

两个仓库必须位于同一父目录。

```text
checkout-parent/
  qflistudio-core/
  qflistudio-json/
```

`pubspec.yaml` 声明 Dart 约束 `^3.11.5`。
编辑器依赖指向 `../qflistudio-core/vendor/re_editor`。

仅在本机检出源码。
构建、测试与依赖安装全部在 GitHub 运行。
本机禁止构建、测试、分析和依赖安装。

```text
git clone https://github.com/azurekiln2333/qflistudio-core.git
git -C qflistudio-core checkout 8e031313ffc8d531c5a6b4d131f721f35da04c86
git clone https://github.com/azurekiln2333/qflistudio-json.git
```

从 GitHub Actions 发起验证。
工作流说明见 [cloud-ci.md](cloud-ci.md)。

OHOS 构建需要匹配的 Flutter OHOS 工具链。标准 Flutter SDK 不包含该工具链。
其他 Flutter 通道也许可用。此仓库尚无对应记录。

应用运行时不需要网络。
云端首次配置可能需要下载依赖。
本机不安装 SDK 或依赖缓存。

OHOS 与 Android 发行版不请求网络权限。
Android 调试与分析版保留开发网络权限。
主机测试以 `HttpOverrides` 记录 HTTP 客户端。
本地 Schema 与 URL 数据测试均记录零个。

## 校验

以下命令只允许在 GitHub 运行。
不要在本机运行这些命令。

测试套件包含 12 个测试文件。

运行测试。

```text
flutter test
```

运行静态分析。

```text
dart analyze lib test
```

校验格式。

```text
dart format --output=none --set-exit-if-changed lib test
```

校验内置内容。

```text
python tool/build_json_content.py --check
```

该命令校验三份资源。它不会改写资源。

启动课程校验入口。

```text
flutter run --dart-define=QFLI_VERIFY_CATALOG=true
```

入口校验示例、练习答案、输入样本与工具。
每次校验生成新的 `runId`。
报告写入失败会使本次校验失败。

现有校验记录如下。

| 范围 | 结果 |
| --- | --- |
| 2026-10-24 主机完整测试 | 124 项通过，并发数为 1。 |
| 同次静态分析 | `lib` 与 `test` 无问题。 |
| 同次资源校验 | 三份资源一致。 |
| 2026-10-22 OHOS 模拟器 | API 26 x86_64 通过 340 条示例。 |

历史设备结果可能不覆盖后续共享核心修改。
当前版本的全量设备通过也许尚未证实。
签名发行与实体 ARM64 设备仍缺少验收证据。

主机证据见[校验记录](../.trellis/tasks/10-22-offline-json-ide/research/host-20261024-published-core.md)。
主机测试不能证明设备通过。

JSON 证据不覆盖兄弟产品。

## Schema 边界

本地 Schema 校验支持 JSON Schema 2020-12 的子集。

- 类型规则包括 `type`、`enum`、`const`。
- 对象规则包括 `properties`、`required`、`additionalProperties`。
- 数组规则包括 `items`、`prefixItems`、`uniqueItems`。
- 组合规则包括 `allOf`、`anyOf`、`oneOf`、`not`。
- 校验器支持长度、数量与数值约束。
- `$ref` 仅接受 `#` 或 `#/` 开头的文档内引用。
- `pattern` 使用 Dart Unicode 正则。

校验器拒绝不支持的关键字。校验器不获取远程 Schema。
`format`、条件规则与 `patternProperties` 暂不受支持。
嵌套资源声明暂不受支持。

完整关键字列表见 [Schema 实现](../lib/json/json_schema.dart)。
子集校验通过不代表完整规范校验通过。

## 限制

| 项目 | 上限或行为 |
| --- | --- |
| 输入 | 2 Mi UTF-16 代码单元。 |
| 输出 | 4 Mi UTF-16 代码单元。 |
| 文档深度 | 128 层。 |
| 值节点 | 50000 个。 |
| CSV 单元格 | 200000 个。 |
| 补丁累计工作量 | 250000 个节点。 |
| 工具任务 | 5 秒后超时。用户可取消任务。 |
| 运行入口读取 | 2 MiB UTF-8 字节。 |

超出有符号 64 位范围的整数必须写成字符串。
小数与指数使用有限 Dart 双精度数。

编辑器诊断只覆盖 `.json` 文档。产品不提供断点调试器。
文档中的 URL 仅作为数据。应用不打开该 URL。

产品约定见 [JSON 离线规范](../.trellis/spec/json-offline.md)。

## 原 README 技術記錄（繁體中文）

## 開發

本倉庫是獨立 Flutter 應用程式。它依賴兄弟倉庫 `qflistudio-core`。

兩個倉庫必須位於同一父目錄。

```text
checkout-parent/
  qflistudio-core/
  qflistudio-json/
```

`pubspec.yaml` 宣告 Dart 約束 `^3.11.5`。
編輯器依賴指向 `../qflistudio-core/vendor/re_editor`。

僅在本機檢出原始碼。
建置、測試與依賴安裝全部在 GitHub 執行。
本機禁止建置、測試、分析和依賴安裝。

```text
git clone https://github.com/azurekiln2333/qflistudio-core.git
git -C qflistudio-core checkout 8e031313ffc8d531c5a6b4d131f721f35da04c86
git clone https://github.com/azurekiln2333/qflistudio-json.git
```

從 GitHub Actions 發起驗證。
工作流說明見 [cloud-ci.md](cloud-ci.md)。

OHOS 建置需要匹配的 Flutter OHOS 工具鏈。標準 Flutter SDK 不包含該工具鏈。
其他 Flutter 通道可能也能運作。

應用程式執行時不需要網路。
雲端首次設定可能需要下載依賴。
本機不安裝 SDK 或依賴快取。

## 驗證

以下指令只允許在 GitHub 執行。
不要在本機執行這些指令。

執行測試。

```text
flutter test
```

執行靜態分析。

```text
dart analyze lib test
```

驗證格式。

```text
dart format --output=none --set-exit-if-changed lib test
```

驗證內建內容。

```text
python tool/build_json_content.py --check
```

該指令驗證三份資源。它不會改寫資源。

啟動課程驗證入口。

```text
flutter run --dart-define=QFLI_VERIFY_CATALOG=true
```

入口驗證範例、練習答案、輸入樣本與工具。
每次驗證產生新的 `runId`。
報告寫入失敗會使本次驗證失敗。

現有驗證記錄如下。結果可能仍取決於平台與套件。

| 範圍 | 結果 |
| --- | --- |
| 2026-10-24 主機完整測試 | 124 項通過，並行數為 1。 |
| 同次靜態分析 | `lib` 與 `test` 沒有問題。 |
| 同次資源驗證 | 三份資源一致。 |
| 2026-10-22 OHOS 模擬器 | API 26 x86_64 通過 340 條範例。 |

歷史裝置結果可能不涵蓋後續共用核心修改。
目前版本的全量裝置通過也許尚未證實。
簽署發行與實體 ARM64 裝置仍缺少驗收證據。

主機證據見[驗證記錄](../.trellis/tasks/10-22-offline-json-ide/research/host-20261024-published-core.md)。
主機測試不能證明裝置通過。

JSON 證據不涵蓋兄弟產品。

## Schema 邊界

本機 Schema 驗證支援 JSON Schema 2020-12 的子集。

- 類型規則包含 `type`、`enum`、`const`。
- 物件規則包含 `properties`、`required`、`additionalProperties`。
- 陣列規則包含 `items`、`prefixItems`、`uniqueItems`。
- 組合規則包含 `allOf`、`anyOf`、`oneOf`、`not`。
- 驗證器支援長度、數量與數值約束。
- `$ref` 僅接受 `#` 或 `#/` 開頭的文件內參照。
- `pattern` 使用 Dart Unicode 正規表示式。

驗證器拒絕不支援的關鍵字。驗證器不取得遠端 Schema。
`format`、條件規則與 `patternProperties` 暫不受支援。
巢狀資源宣告暫不受支援。

完整關鍵字清單見 [Schema 實作](../lib/json/json_schema.dart)。
子集驗證通過不代表完整規格驗證通過。

## 限制

| 項目 | 上限或行為 |
| --- | --- |
| 輸入 | 2 Mi UTF-16 程式碼單元。 |
| 輸出 | 4 Mi UTF-16 程式碼單元。 |
| 文件深度 | 128 層。 |
| 值節點 | 50000 個。 |
| CSV 儲存格 | 200000 個。 |
| 補丁累計工作量 | 250000 個節點。 |
| 工具工作 | 5 秒後逾時。使用者可取消工作。 |
| 執行入口讀取 | 2 MiB UTF-8 位元組。 |

超出有號 64 位元範圍的整數必須寫成字串。
小數與指數使用有限 Dart 雙精度數。

編輯器診斷只涵蓋 `.json` 文件。產品不提供中斷點偵錯器。
文件中的 URL 僅作為資料。應用程式不開啟該 URL。

產品約定見 [JSON 離線規範](../.trellis/spec/json-offline.md)。
