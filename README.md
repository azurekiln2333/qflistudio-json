# QFLIJson
English | [简体中文](docs/README.zh-CN.md) | [繁體中文](docs/README.zh-TW.md)

QFLIJson is an offline JSON editor and learning app for people who work with structured data.

## Screenshots

![JSON editor and structure view](.trellis/tasks/10-22-offline-json-ide/research/ohos-ui-structure.png)

## Features

- Edit JSON with syntax highlighting and locations for syntax errors and duplicate keys.
- Browse nested values with JSON Pointer, a path format for selecting values in a document.
- Format, minify, and sort object keys while keeping array order.
- Compare documents and apply JSON Patch or Merge Patch changes.
- Convert JSON Lines and export CSV, or escape and unescape strings.
- Check documents with JSON Schema, a set of validation rules, using a local subset of the 2020-12 specification.
- Save workspaces with several project folders, open files, and cursor positions.
- Learn from 340 examples and 340 tutorial lessons.

The Tools page includes 16 local data tools.

## Platforms

The linked published release is a prerelease, not a stable release: [GitHub Releases](https://github.com/azurekiln2333/qflistudio-json/releases/tag/cloud-1e144e2423d6-45912230227-1).

- Android: ARM64, ARMv7, and x86_64 APKs.
- Windows: x64 installer and portable ZIP.
- Linux: x64 Debian package and archive.
- macOS: universal disk image and archive for Intel and Apple silicon.
- iOS and HarmonyOS (OHOS): developer builds.

## Getting started

1. Create a project from the JSON template.
2. Open a `.json` file in the project.
3. Edit the document and select a problem to navigate to its position.
4. Format or sort the JSON, then save your changes.
5. Open Tools to choose a tool, or browse the examples and tutorials.

## Privacy

The app processes JSON files locally and sends no documents to a server. HarmonyOS uses clipboard access for paste and copy.

## Not supported

- Breakpoint debugging.
- Running JSON as a program.
- Loading JSON Schemas from remote URLs.
- Full JSON Schema 2020-12 validation.

## Related projects

- [QFLIStudioN](https://github.com/azurekiln2333/qflistudio-next)
- [QFLINote](https://github.com/azurekiln2333/qflistudio-note)
- [QFLIStudio Core](https://github.com/azurekiln2333/qflistudio-core)

## License

QFLIJson uses the [GNU General Public License v3](LICENSE). Flutter, `re_editor`, and `xterm` retain their own licenses: [Flutter](https://github.com/flutter/flutter/blob/master/LICENSE), [re_editor](https://github.com/azurekiln2333/qflistudio-core/blob/main/vendor/re_editor/LICENSE), and [xterm](https://github.com/azurekiln2333/qflistudio-core/blob/main/vendor/xterm/LICENSE).

Developer documentation: [docs/development.md](docs/development.md)
