# QFLIJson
[English](../README.md) | 简体中文 | [繁體中文](README.zh-TW.md)

QFLIJson 是面向结构化数据用户的离线 JSON 编辑器与学习应用。

## 截图

![JSON 编辑器与结构视图](../.trellis/tasks/10-22-offline-json-ide/research/ohos-ui-structure.png)

## 功能

- 在语法高亮的编辑器中定位语法错误和重复键。
- 用 JSON Pointer 浏览嵌套值。JSON Pointer 是选择文档中某个值的路径。
- 格式化、压缩 JSON，或在保留数组顺序时排序对象键。
- 比较文档后可应用 JSON Patch 或 Merge Patch。JSON Patch 是修改清单。Merge Patch 用于合并对象。
- 转换 JSON Lines、导出 CSV，或转义和还原字符串。JSON Lines 每行包含一个 JSON 值。
- 使用本地 JSON Schema 的 2020-12 子集校验文档。JSON Schema 是一组数据校验规则。
- 用工作区保存多个项目文件夹、打开文件和光标位置。
- 使用 340 条示例和 340 节教程学习 JSON。

工具页提供 16 种本地数据工具。

## 支持平台

从 [GitHub Releases](https://github.com/azurekiln2333/qflistudio-json/releases/tag/cloud-1e144e2423d6-45912230227-1) 下载已发布的预发行版。

- Android：ARM64、ARMv7 和 x86_64 APK。
- Windows：x64 安装程序和便携 ZIP 压缩包。
- Linux：x64 Debian 软件包和压缩包。
- macOS：适用于 Intel 与 Apple 芯片的通用磁盘映像和压缩包。

## 快速上手

1. 使用 JSON 模板创建项目。
2. 在项目中打开 `.json` 文件。
3. 编辑文档，并选择问题以定位到对应位置。
4. 格式化或排序 JSON，然后保存修改。
5. 打开工具页选择工具，或浏览示例与教程。

## 隐私与权限

应用在本地处理 JSON 文档，不会把文档发送到服务器。HarmonyOS 使用剪贴板权限粘贴和复制。

## 不支持

- 断点调试。
- 将 JSON 作为程序运行。
- 从远程网址加载 JSON Schema。
- 完整的 JSON Schema 2020-12 校验。

## 相关项目

- [QFLIStudioN](https://github.com/azurekiln2333/qflistudio-next)
- [QFLINote](https://github.com/azurekiln2333/qflistudio-note)
- [QFLIStudio Core](https://github.com/azurekiln2333/qflistudio-core)

## 许可证

QFLIJson 使用 [GNU 通用公共许可证第 3 版](../LICENSE)。Flutter、`re_editor` 和 `xterm` 使用各自的许可证：[Flutter](https://github.com/flutter/flutter/blob/master/LICENSE)、[re_editor](https://github.com/azurekiln2333/qflistudio-core/blob/main/vendor/re_editor/LICENSE) 和 [xterm](https://github.com/azurekiln2333/qflistudio-core/blob/main/vendor/xterm/LICENSE)。

开发文档：[docs/development.md](development.md)
