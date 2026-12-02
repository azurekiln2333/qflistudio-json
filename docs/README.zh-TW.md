# QFLIJson
[English](../README.md) | [简体中文](README.zh-CN.md) | 繁體中文

QFLIJson 是面向結構化資料使用者的離線 JSON 編輯器與學習應用程式。

## 截圖

![JSON 編輯器與結構檢視](../.trellis/tasks/10-22-offline-json-ide/research/ohos-ui-structure.png)

## 功能

- 在具備語法醒目提示的編輯器中編輯 JSON，並定位語法錯誤和重複鍵。
- 使用 JSON Pointer 瀏覽巢狀值。JSON Pointer 是選取文件中某個值的路徑。
- 格式化、壓縮 JSON，或在保留陣列順序時排序物件鍵。
- 比較文件後可套用 JSON Patch 或 Merge Patch。JSON Patch 是變更清單。Merge Patch 用於合併物件。
- 轉換 JSON Lines、匯出 CSV，或跳脫和還原字串。JSON Lines 每行包含一個 JSON 值。
- 使用本機 JSON Schema 的 2020-12 子集驗證文件。JSON Schema 是一組驗證規則。
- 使用工作區保存多個專案資料夾、開啟檔案和游標位置。
- 使用 340 條範例和 340 節教學學習 JSON。

工具頁提供 16 個本機資料工具。

## 支援平台

從 [GitHub Releases](https://github.com/azurekiln2333/qflistudio-json/releases/tag/cloud-1e144e2423d6-45912230227-1) 下載已發布的預發行版。

- Android：ARM64、ARMv7 和 x86_64 APK。
- Windows：x64 安裝程式和可攜式 ZIP 壓縮檔。
- Linux：x64 Debian 套件和壓縮檔。
- macOS：適用於 Intel 與 Apple 晶片的通用磁碟映像檔和壓縮檔。

## 快速開始

1. 使用 JSON 範本建立專案。
2. 在專案中開啟 `.json` 檔案。
3. 編輯文件，並選擇問題以定位對應位置。
4. 格式化或排序 JSON，然後儲存變更。
5. 開啟工具頁選擇工具，或瀏覽範例與教學。

## 隱私與權限

應用程式在本機處理 JSON 文件，不會將文件傳送到伺服器。HarmonyOS 使用剪貼簿權限貼上和複製。

## 不支援

- 中斷點偵錯。
- 將 JSON 作為程式執行。
- 從遠端網址載入 JSON Schema。
- 完整的 JSON Schema 2020-12 驗證。

## 相關專案

- [QFLIStudioN](https://github.com/azurekiln2333/qflistudio-next)
- [QFLINote](https://github.com/azurekiln2333/qflistudio-note)
- [QFLIStudio Core](https://github.com/azurekiln2333/qflistudio-core)

## 授權條款

QFLIJson 使用 [GNU General Public License v3](../LICENSE)。Flutter、`re_editor` 和 `xterm` 使用各自的授權條款：[Flutter](https://github.com/flutter/flutter/blob/master/LICENSE)、[re_editor](https://github.com/azurekiln2333/qflistudio-core/blob/main/vendor/re_editor/LICENSE) 和 [xterm](https://github.com/azurekiln2333/qflistudio-core/blob/main/vendor/xterm/LICENSE)。

開發文件：[docs/development.md](development.md)
