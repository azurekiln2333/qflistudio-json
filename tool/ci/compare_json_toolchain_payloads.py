#!/usr/bin/env python3
"""Cloud-only byte comparison of product APKs, a universal extension and a stage.

This independent, standard-library check reads ZIPs without extracting them.
It is internal comparison evidence, not a runtime build receipt, an installed
package/signature/ELF qualification, a public schema or an availability gate.
The existing package inspector still owns manifest semantics and native checks.

The stage owns all assets/qfli-toolchain/** and jniLibs/{arm64-v8a,x86_64}/*.
The extension's lib/** set is closed. The product may retain unrelated Flutter
and plugin libraries, including the exact product Git paths listed below, but
not other reserved libqfli* files. Staged native basenames remain controlled
under every ABI and path, even when they collide with the Git exemption.
Every controlled asset, including any profile file and the manifest's embedded
profile, must match the very same stage verbatim.

With --product-abi, pass a normal split or repeat --product-apk for a targeted
base/configuration set. Product APKs must supply every common and selected-ABI
file exactly once. Ordinary splits can also carry the other ABI's staged SDK
data in base assets; every such file present is compared. The extension must
supply the complete two-ABI inventory for every comparison.

CLI output is a new file outside the repository and stage. GitHub Actions only:
  python tool/ci/compare_json_toolchain_payloads.py \
    --product-apk PRODUCT.apk --extension-apk EXTENSION.apk \
    --runtime-root STAGED --source-sha "$GITHUB_SHA" \
    --run-id "$GITHUB_RUN_ID" --run-attempt "$GITHUB_RUN_ATTEMPT" \
    --output "$RUNNER_TEMP/json-payload-comparison.json"
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
from typing import BinaryIO
import zipfile
import zlib

ABIS = ("arm64-v8a", "x86_64")
ELF_MACHINE = {"arm64-v8a": 183, "x86_64": 62}
ASSET_ROOT = "assets/qfli-toolchain"
REQUIRED_ASSETS = (
    "manifest.json",
    "capabilities.json",
    "worker/toolchain/json_worker.dart",
    "worker/lib/json/json_toolchain_adapter.dart",
    "worker/lib/json/json_workbench.dart",
    "notices/PicoSHA2-LICENSE",
    "notices/nlohmann-json-LICENSE.MIT",
)
REQUIRED_DATA = (
    "lib/core/core.dart",
    "lib/_internal/vm_platform.dill",
    "LICENSE",
    "version",
)
REQUIRED_NATIVE = ("libqfli_toolchain.so", "libqfli_dartvm.so")
# Product qfli_git is pinned by pubspec.lock and native-contract.json. Its
# Android module packages this basename through the default jniLibs source set.
# native_dependencies.py owns Git byte/ABI verification. Only these exact
# product paths are unrelated here; staged basenames always take precedence.
PRODUCT_ONLY_NATIVE_PATHS = frozenset({
    "lib/armeabi-v7a/libqfli_git.so",
    "lib/arm64-v8a/libqfli_git.so",
    "lib/x86_64/libqfli_git.so",
})
NATIVE_NAME = re.compile(r"lib[A-Za-z0-9][A-Za-z0-9+._-]{0,119}\.so\Z")
MAX_APK_BYTES = 3 * 1024**3
MAX_PRODUCT_APKS = 32
MAX_MEMBER_BYTES = 512 * 1024**2
MAX_APK_UNCOMPRESSED_BYTES = 6 * 1024**3
MAX_STAGE_BYTES = 4 * 1024**3
MAX_ENTRIES = 100_000
MAX_DIRECTORY_BYTES = 64 * 1024**2
MAX_PATH_BYTES = 1024
MAX_PATH_PARTS = 64
CHUNK_BYTES = 1024**2
REPOSITORY = Path(__file__).resolve().parents[2]


class ComparisonError(ValueError):
    """An unsafe input, missing controlled member or nonidentical payload."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ComparisonError(message)


def safe_name(name: str, *, directory: bool = False) -> str:
    require(isinstance(name, str) and bool(name), "empty member path")
    try:
        encoded = name.encode("utf-8", errors="strict")
    except UnicodeError as error:
        raise ComparisonError("member path is not Unicode scalar text") from error
    require(len(encoded) <= MAX_PATH_BYTES, "member path exceeds the byte bound")
    require(
        not any(ord(char) < 32 or ord(char) == 127 for char in name)
        and "\\" not in name and ":" not in name,
        "unsafe member path",
    )
    if directory:
        require(name.endswith("/"), "directory member lacks its slash")
        name = name[:-1]
    parts = name.split("/")
    require(
        0 < len(parts) <= MAX_PATH_PARTS
        and all(part not in ("", ".", "..") for part in parts)
        and all(len(part.encode("utf-8")) <= 255 for part in parts),
        "unsafe member path components",
    )
    return name


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _no_links(path: Path) -> Path:
    path = Path(path)
    if not path.is_absolute():
        path = Path.cwd() / path
    # Inspect the original ancestors before collapsing '..': a cancelled
    # component can still be a symlink traversed by the operating system.
    for ancestor in (*reversed(path.parents), path):
        require(not _linked(ancestor.lstat()), "input path contains a link or reparse point")
    return Path(os.path.abspath(path))


def _fingerprint(info: os.stat_result) -> tuple:
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
    )


def _regular(path: Path) -> os.stat_result:
    info = path.lstat()
    require(
        not _linked(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
        "input is not a single-link regular file",
    )
    return info


def _open_regular(stack: ExitStack, path: Path) -> tuple[BinaryIO, tuple]:
    path = _no_links(path)
    before = _regular(path)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        stream = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    stack.enter_context(stream)
    fingerprint = _fingerprint(before)
    require(_fingerprint(os.fstat(stream.fileno())) == fingerprint, "input changed while opening")
    return stream, fingerprint


def _unchanged(path: Path, stream: BinaryIO, fingerprint: tuple) -> None:
    path = _no_links(path)
    require(
        _fingerprint(_regular(path)) == fingerprint
        and _fingerprint(os.fstat(stream.fileno())) == fingerprint,
        "input changed during comparison",
    )


def _walk(root: Path) -> dict[str, tuple[Path, tuple]]:
    require(stat.S_ISDIR(root.lstat().st_mode) and not _linked(root.lstat()), "staged directory is missing or linked")
    files: dict[str, tuple[Path, tuple]] = {}
    pending = [(root, "")]
    total = 0
    visited = 0
    while pending:
        directory, prefix = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                visited += 1
                require(visited <= MAX_ENTRIES, "staged entry count exceeds the bound")
                relative = safe_name(prefix + entry.name)
                info = entry.stat(follow_symlinks=False)
                require(not _linked(info), "staged tree contains a link or reparse point")
                path = Path(entry.path)
                if stat.S_ISDIR(info.st_mode):
                    pending.append((path, relative + "/"))
                else:
                    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "staged entry is not a single-link regular file")
                    require(0 <= info.st_size <= MAX_MEMBER_BYTES, "staged member exceeds the size bound")
                    total += info.st_size
                    require(total <= MAX_STAGE_BYTES, "staged bytes exceed the bound")
                    files[relative] = (path, _fingerprint(info))
    return files


def _stage(root: Path) -> dict[str, tuple[Path, tuple]]:
    root = _no_links(root)
    native = _walk(_no_links(root / "jniLibs"))
    assets = _walk(_no_links(root / ASSET_ROOT))
    expected: dict[str, tuple[Path, tuple]] = {}
    for relative, record in native.items():
        parts = relative.split("/")
        require(
            len(parts) == 2 and parts[0] in ABIS
            and NATIVE_NAME.fullmatch(parts[1]) is not None,
            "staged native path or ABI is not controlled",
        )
        require(record[1][4] >= 64, "staged native ELF header is truncated")
        expected["lib/" + relative] = record
    # Empty or additional ABI directories must not disappear from the file map.
    with os.scandir(root / "jniLibs") as entries:
        require({entry.name for entry in entries} == set(ABIS), "staged ABI directory set differs")
    for abi in ABIS:
        for name in REQUIRED_NATIVE:
            require(f"lib/{abi}/{name}" in expected, f"staged runtime lacks {abi}/{name}")
    for relative, record in assets.items():
        if relative.startswith("data/"):
            parts = relative.split("/")
            require(
                len(parts) >= 4 and parts[1] in ABIS and parts[2] == "dart-sdk",
                "staged data path has a wrong ABI or layout",
            )
        expected[f"{ASSET_ROOT}/{relative}"] = record
    for relative in REQUIRED_ASSETS:
        require(f"{ASSET_ROOT}/{relative}" in expected, f"staged runtime lacks {relative}")
        require(expected[f"{ASSET_ROOT}/{relative}"][1][4] > 0, f"staged runtime has empty {relative}")
    for abi in ABIS:
        for relative in REQUIRED_DATA:
            require(
                f"{ASSET_ROOT}/data/{abi}/dart-sdk/{relative}" in expected,
                f"staged runtime lacks {abi} SDK data {relative}",
            )
    require(len(expected) <= MAX_ENTRIES, "controlled file count exceeds the bound")
    require(sum(record[1][4] for record in expected.values()) <= MAX_STAGE_BYTES, "controlled staged bytes exceed the bound")
    return expected


def _extras(raw: bytes) -> None:
    offset = 0
    # Find trailing alignment padding once, not once per TLV: a bounded extra
    # field may still contain thousands of empty records.
    padding_start = len(raw.rstrip(b"\x00"))
    while offset < len(raw):
        # ZIP alignment may add trailing zero padding rather than an extra TLV.
        if offset >= padding_start:
            return
        require(offset + 4 <= len(raw), "malformed ZIP extra field")
        kind, size = struct.unpack_from("<HH", raw, offset)
        offset += 4
        require(offset + size <= len(raw), "truncated ZIP extra field")
        require(kind not in (0x0001, 0x000D, 0x756E, 0x7075), "ZIP64, link or alternate-path extra field is not permitted")
        offset += size


def _zip_end(stream: BinaryIO, size: int) -> tuple[int, int, int]:
    # Bound the directory before ZipFile allocates ZipInfo objects. APKs use
    # ordinary single-disk ZIP32; no ZIP64/multi-disk ambiguity is admitted.
    stream.seek(max(0, size - 65557))
    tail = stream.read(65557)
    offset = len(tail)
    while True:
        offset = tail.rfind(b"PK\x05\x06", 0, offset)
        require(offset >= 0, "APK has no complete ZIP end record")
        if offset + 22 <= len(tail):
            values = struct.unpack_from("<4s4H2IH", tail, offset)
            if offset + 22 + values[7] == len(tail):
                break
    _, disk, central_disk, disk_count, count, central_size, central_offset, _ = values
    require(disk == central_disk == 0 and disk_count == count, "multi-disk ZIP is not permitted")
    require(count != 0xFFFF and central_size != 0xFFFFFFFF and central_offset != 0xFFFFFFFF, "ZIP64 APK is not permitted")
    require(0 < count <= MAX_ENTRIES, "ZIP entry count exceeds the bound")
    require(0 < central_size <= MAX_DIRECTORY_BYTES, "ZIP central directory exceeds the bound")
    absolute_end = size - len(tail) + offset
    require(central_offset + central_size == absolute_end, "ZIP directory offset or size is inconsistent")
    stream.seek(central_offset)
    consumed = 0
    for _ in range(count):
        header = stream.read(46)
        require(len(header) == 46 and header[:4] == b"PK\x01\x02", "ZIP directory is truncated")
        name_size, extra_size, comment_size = struct.unpack_from("<HHH", header, 28)
        require(name_size <= MAX_PATH_BYTES, "ZIP path exceeds the byte bound")
        require(struct.unpack_from("<H", header, 34)[0] == 0, "ZIP member belongs to another disk")
        consumed += 46 + name_size + extra_size + comment_size
        require(consumed <= central_size, "ZIP directory exceeds its declared size")
        stream.seek(name_size + extra_size + comment_size, os.SEEK_CUR)
    require(consumed == central_size, "ZIP directory count or size differs")
    return count, central_offset, central_size


def _index(archive: zipfile.ZipFile, stream: BinaryIO, end: tuple[int, int, int]) -> dict[str, zipfile.ZipInfo]:
    count, central_offset, _ = end
    infos = archive.infolist()
    require(len(infos) == count and archive.start_dir == central_offset, "ZIP directory member count or offset differs")
    result: dict[str, zipfile.ZipInfo] = {}
    kinds: dict[str, bool] = {}
    spans = []
    total = 0
    for info in infos:
        require(info.orig_filename == info.filename, "ZIP member contains a truncated NUL path")
        directory = info.is_dir()
        name = safe_name(info.filename, directory=directory)
        require(name not in kinds, "duplicate ZIP path")
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        require(
            file_type in (0, stat.S_IFDIR if directory else stat.S_IFREG)
            and not (info.external_attr & 0x400)
            and not (not directory and info.external_attr & 0x10),
            "ZIP member is a link, special file or conflicting directory",
        )
        require(not info.flag_bits & (1 | 0x40 | 0x2000), "encrypted ZIP member is not permitted")
        require(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "unsupported ZIP compression")
        require(0 <= info.file_size <= MAX_MEMBER_BYTES, "ZIP member exceeds the size bound")
        require(0 <= info.compress_size <= MAX_APK_BYTES, "compressed ZIP member exceeds the bound")
        require(not directory or info.file_size == 0, "ZIP directory contains payload bytes")
        total += info.file_size
        require(total <= MAX_APK_UNCOMPRESSED_BYTES, "ZIP expanded byte total exceeds the bound")
        _extras(info.extra)
        stream.seek(info.header_offset)
        header = stream.read(30)
        require(len(header) == 30 and header[:4] == b"PK\x03\x04", "ZIP local header is missing")
        _, _, flags, method, _, _, crc, compressed, expanded, name_size, extra_size = struct.unpack("<4s5H3I2H", header)
        local_name = stream.read(name_size)
        local_extra = stream.read(extra_size)
        require(len(local_name) == name_size and len(local_extra) == extra_size, "ZIP local header is truncated")
        encoding = "utf-8" if flags & 0x800 else "cp437"
        require(local_name.decode(encoding, errors="strict") == info.orig_filename, "ZIP local and central paths differ")
        require(flags == info.flag_bits and method == info.compress_type, "ZIP local and central flags or method differ")
        if flags & 8:
            require(crc in (0, info.CRC) and compressed in (0, info.compress_size) and expanded in (0, info.file_size), "ZIP local descriptor sizes differ")
        else:
            require((crc, compressed, expanded) == (info.CRC, info.compress_size, info.file_size), "ZIP local and central sizes or CRC differ")
        _extras(local_extra)
        data_offset = info.header_offset + 30 + name_size + extra_size
        require(0 <= info.header_offset < data_offset <= central_offset and data_offset + info.compress_size <= central_offset, "ZIP local member exceeds its container")
        spans.append((info.header_offset, data_offset + info.compress_size))
        kinds[name] = directory
        if not directory:
            result[name] = info
    previous_end = 0
    for start, finish in sorted(spans):
        require(start >= previous_end, "ZIP members overlap or alias a local header")
        previous_end = finish
    for name in kinds:
        parts = name.split("/")
        for index in range(1, len(parts)):
            require(kinds.get("/".join(parts[:index]), True), "ZIP path traverses a file member")
    return result


def _controlled(name: str, native_names: set[str], *, extension: bool) -> bool:
    if name == ASSET_ROOT or name.startswith(ASSET_ROOT + "/"):
        return True
    if name == "lib" or name.startswith("lib/"):
        basename = name.rsplit("/", 1)[-1]
        return (
            extension or basename in native_names
            or (basename.startswith("libqfli") and name not in PRODUCT_ONLY_NATIVE_PATHS)
        )
    return False


def _elf_header(header: bytes, abi: str) -> None:
    require(
        len(header) >= 64 and header[:7] == b"\x7fELF\x02\x01\x01"
        and struct.unpack_from("<H", header, 16)[0] == 3
        and struct.unpack_from("<H", header, 18)[0] == ELF_MACHINE[abi]
        and struct.unpack_from("<I", header, 20)[0] == 1
        and struct.unpack_from("<H", header, 52)[0] == 64,
        f"controlled native ELF header has a wrong ABI or layout: {abi}",
    )


def _digest(stream: BinaryIO) -> str:
    stream.seek(0)
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(CHUNK_BYTES), b""):
        digest.update(block)
    return digest.hexdigest()


def _identity(source_sha: str, run_id: str, run_attempt: str) -> None:
    require(os.environ.get("GITHUB_ACTIONS") == "true", "comparison runs only on GitHub Actions")
    require(isinstance(source_sha, str) and re.fullmatch(r"[0-9a-f]{40}", source_sha) is not None, "source SHA must be 40 lowercase hex characters")
    for name, value in (("run ID", run_id), ("run attempt", run_attempt)):
        require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None, f"{name} must be a positive decimal string")
    for key, value in (("GITHUB_SHA", source_sha), ("GITHUB_RUN_ID", run_id), ("GITHUB_RUN_ATTEMPT", run_attempt)):
        require(os.environ.get(key) == value, f"comparison identity differs from {key}")


@dataclass
class _Apk:
    path: Path
    stream: BinaryIO
    fingerprint: tuple
    archive: zipfile.ZipFile
    files: dict[str, zipfile.ZipInfo]
    sha256: str

    def record(self) -> dict:
        return {"file": self.path.name, "size": self.fingerprint[4], "sha256": self.sha256}


def compare_payloads(
    product_apk: Path | list[Path] | tuple[Path, ...],
    extension_apk: Path,
    runtime_root: Path,
    *,
    source_sha: str,
    run_id: str,
    run_attempt: str,
    product_abi: str | None = None,
) -> dict:
    """Compare a universal product APK or the selected ABI of one product set."""
    _identity(source_sha, run_id, run_attempt)
    try:
        root = _no_links(Path(runtime_root))
        paths = product_apk if isinstance(product_apk, (list, tuple)) else [product_apk]
        require(0 < len(paths) <= MAX_PRODUCT_APKS, "product APK count exceeds the bound or is empty")
        require(product_abi is None or product_abi in ABIS, "unsupported selected product ABI")
        require(len(paths) == 1 or product_abi is not None, "multiple product APKs require a selected product ABI")
        return _compare([Path(path) for path in paths], Path(extension_apk), root, source_sha, run_id, run_attempt, product_abi)
    except ComparisonError:
        raise
    except (OSError, ValueError, UnicodeError, zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, struct.error) as error:
        raise ComparisonError(f"unreadable or malformed comparison input: {type(error).__name__}") from error


def _open_apks(stack: ExitStack, paths: list[Path]) -> list[_Apk]:
    # Apply the existing per-product ZIP budgets to the entire selected set.
    sizes = entries = directory_bytes = expanded = 0
    apks = []
    identities = set()
    for path in paths:
        stream, fingerprint = _open_regular(stack, path)
        require(fingerprint[:2] not in identities, "APK set contains duplicate input files")
        identities.add(fingerprint[:2])
        sizes += fingerprint[4]
        require(fingerprint[4] > 0 and sizes <= MAX_APK_BYTES, "APK size is empty or exceeds the bound for the set")
        end = _zip_end(stream, fingerprint[4])
        entries += end[0]
        directory_bytes += end[2]
        require(entries <= MAX_ENTRIES and directory_bytes <= MAX_DIRECTORY_BYTES, "APK set ZIP directory exceeds the bound")
        archive = stack.enter_context(zipfile.ZipFile(stream, "r"))
        files = _index(archive, stream, end)
        expanded += sum(member.file_size for member in files.values())
        require(expanded <= MAX_APK_UNCOMPRESSED_BYTES, "APK set expanded byte total exceeds the bound")
        apks.append(_Apk(path, stream, fingerprint, archive, files, _digest(stream)))
    return apks


def _product_members(products: list[_Apk], names: set[str], native_names: set[str], abi: str | None) -> dict[str, int]:
    """Map every product-controlled file to its unique supplying APK."""
    required = names
    allowed = names
    parents = set()
    if abi is not None:
        allowed = {name for name in names if not name.startswith("lib/") or name.startswith(f"lib/{abi}/")}
        data = f"{ASSET_ROOT}/data/"
        required = {name for name in allowed if not name.startswith(data) or name.startswith(f"{data}{abi}/")}
        for name in allowed:
            parts = name.split("/")
            parents.update("/".join(parts[:i]) for i in range(1, len(parts)))

    suppliers = {}
    for index, apk in enumerate(products):
        if abi is not None:
            for info in apk.archive.infolist():
                name = info.filename.rstrip("/")
                if not info.is_dir():
                    require(name not in parents, "product APK file shadows a controlled directory")
                    require(not name.startswith("lib/") or name.startswith(f"lib/{abi}/"), "product APK contains a foreign ABI native member")
                # ZIPs may omit directory entries. Check implicit ancestors too.
                directory = name if info.is_dir() else name.rpartition("/")[0]
                while directory:
                    require(directory not in allowed, "product APK directory shadows a controlled file")
                    directory = directory.rpartition("/")[0]
        for name in apk.files:
            if _controlled(name, native_names, extension=False):
                require(name not in suppliers, "duplicate controlled member across product APKs")
                suppliers[name] = index
    missing = required - suppliers.keys()
    extra = suppliers.keys() - allowed
    require(not missing and not extra, f"product controlled payload set differs (missing={len(missing)}, extra={len(extra)})")
    return suppliers


def _compare(product_paths: list[Path], extension_apk: Path, runtime_root: Path, source_sha: str, run_id: str, run_attempt: str, product_abi: str | None) -> dict:
    expected = _stage(runtime_root)
    names = set(expected)
    native_names = {name.rsplit("/", 1)[-1] for name in names if name.startswith("lib/")}
    rows = []
    with ExitStack() as stack:
        products = _open_apks(stack, product_paths)
        require(len({apk.sha256 for apk in products}) == len(products), "product APK set contains duplicate APK bytes")
        suppliers = _product_members(products, names, native_names, product_abi)
        extension = _open_apks(stack, [extension_apk])[0]
        for apk in products:
            require(apk.fingerprint[:2] != extension.fingerprint[:2], "product and extension must be distinct input files")
        controlled = {name for name in extension.files if _controlled(name, native_names, extension=True)}
        require(controlled == names, f"extension controlled payload set differs (missing={len(names - controlled)}, extra={len(controlled - names)})")
        for name in sorted(expected):
            path, staged_fingerprint = expected[name]
            archives = [extension]
            if name in suppliers:
                archives.append(products[suppliers[name]])
            with ExitStack() as members:
                staged, fingerprint = _open_regular(members, path)
                require(fingerprint == staged_fingerprint, "staged payload changed before comparison")
                streams = [staged]
                for apk in archives:
                    member = apk.files[name]
                    require(member.file_size == staged_fingerprint[4], f"controlled member size differs: {name}")
                    streams.append(members.enter_context(apk.archive.open(member)))
                digest = hashlib.sha256()
                count = 0
                first = True
                while True:
                    blocks = [stream.read(CHUNK_BYTES) for stream in streams]
                    require(all(block == blocks[0] for block in blocks[1:]), f"controlled payload bytes differ: {name}")
                    if not blocks[0]:
                        break
                    if first:
                        if name.startswith("lib/"):
                            _elf_header(blocks[0][:64], name.split("/")[1])
                        else:
                            require(not blocks[0].startswith(b"\x7fELF"), "ELF payload is hidden in controlled assets")
                        first = False
                    count += len(blocks[0])
                    require(count <= staged_fingerprint[4], "controlled stream exceeds its declared size")
                    digest.update(blocks[0])
                require(count == staged_fingerprint[4], "controlled payload size differs")
                _unchanged(path, staged, fingerprint)
            rows.append({
                "path": name,
                "stagePath": path.relative_to(runtime_root).as_posix(),
                "size": count,
                "sha256": digest.hexdigest(),
            })
        require(_stage(runtime_root) == expected, "staged payload tree changed during comparison")
        for apk in (*products, extension):
            require(_digest(apk.stream) == apk.sha256, "APK bytes changed during comparison")
            _unchanged(apk.path, apk.stream, apk.fingerprint)
    inventory = json.dumps(rows, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    evidence = {
        "kind": "internal-json-toolchain-payload-comparison",
        "sourceSha": source_sha,
        "runId": run_id,
        "runAttempt": run_attempt,
        "abis": list(ABIS),
        "extensionApk": extension.record(),
        "stagedControlledTreeSha256": hashlib.sha256(inventory).hexdigest(),
        "controlledFileCount": len(rows),
        "controlledBytes": sum(row["size"] for row in rows),
        "files": rows,
        "comparison": "byte-identical-in-stage-product-and-extension",
        "claims": {
            "runtimeBuildReceipt": False,
            "releaseQualification": False,
            "availability": False,
            "publicSchema": False,
        },
        "limits": "ZIP32 stored/deflated members; controlled bytes only. No signature, package identity, native execution, full ELF or provenance qualification.",
    }
    if product_abi is None:
        evidence["productApk"] = products[0].record()
    else:
        evidence["productAbi"] = product_abi
        evidence["productApks"] = [apk.record() for apk in products]
        evidence["comparison"] = "complete-stage-and-extension-with-selected-product-abi"
        for row in rows:
            row["productApkIndex"] = suppliers.get(row["path"])
    return evidence


def _output_path(path: Path) -> Path:
    path = Path(path)
    path = _no_links(path.parent) / path.name
    require(not path.exists() and not path.is_symlink(), "evidence output must be a new file")
    require(not path.is_relative_to(REPOSITORY), "evidence output must be outside the repository")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--product-apk", required=True, type=Path, action="append")
    parser.add_argument("--product-abi", choices=ABIS)
    parser.add_argument("--extension-apk", required=True, type=Path)
    parser.add_argument("--runtime-root", required=True, type=Path)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        output = _output_path(args.output)
        require(
            not output.is_relative_to(Path(os.path.abspath(args.runtime_root))),
            "evidence output must be outside the staged runtime",
        )
        evidence = compare_payloads(
            args.product_apk, args.extension_apk, args.runtime_root,
            source_sha=args.source_sha, run_id=args.run_id, run_attempt=args.run_attempt, product_abi=args.product_abi,
        )
        encoded = json.dumps(evidence, ensure_ascii=True, sort_keys=True, indent=2) + "\n"
        with output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(encoded)
        print(encoded, end="")
        return 0
    except (ComparisonError, OSError) as error:
        print(f"json-payload-comparison-blocked: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
