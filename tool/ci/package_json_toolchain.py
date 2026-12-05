#!/usr/bin/env python3
"""Inspect a built JSON toolchain extension APK and emit a bounded report.

``package_json_toolchain.py`` is the package gate. It reads the built APK, never
Gradle configuration or file names, and it treats the APK's own
``assets/qfli-toolchain/manifest.json`` as the sole inventory authority. It
verifies container identity, the merged manifest, the capability document, the
ZIP container, every ZIP-aligned native member, and every ELF program header.

It also owns the canonical capability serializer that produces
``capabilities.json``. Contract revision 1 amendment 4 fixes that serializer;
``--self-test`` executes the four normative byte/digest vectors and the seven
rejection vectors from ``research/capability-canonical-vectors.json``.

Scope and limits:

* Packaging evidence only. A passing report never proves foreign
  native-directory execution, action behaviour, parser parity or signing.
* Source review artifact. Nothing here builds, downloads, installs or writes
  into the repository; the report path is caller-supplied and required to stay
  outside the Git work tree.
* No signing acceptance. The report records the signing state it observed and
  deliberately does not claim the APK is release-signed.

Typical hosted use::

    python tool/ci/package_json_toolchain.py --self-test
    python tool/ci/package_json_toolchain.py --check-manifest <manifest.json>
    python tool/ci/package_json_toolchain.py --check-capabilities <capabilities.json>
    python tool/ci/package_json_toolchain.py \
        --apk build/extension/qfli-toolchain-json-1.2.3-android-arm64-x64.apk \
        --runtime-root "$RUNNER_TEMP/json-runtime" \
        --expected-version 1.2.3 \
        --expected-long-version-code 10203 \
        --signing-state unsigned \
        --report "$RUNNER_TEMP/json-toolchain-package-report.json"

Exit codes: 0 pass, 1 rejected package, document or self-test, 2 unusable
invocation or environment, 3 unexpected internal failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

# Contract revision 1 amendment 4 froze these vectors. The committed evidence
# copy is `research/capability-canonical-vectors.json` at Git blob
# e08296014837f5095f462db3e62af126d8a6bb85 in the Next contract source
# bd9a9e5fd29ed2fbdaef3309efb719ea43fcbfcd; the hosted self-test also reads
# that file directly. Expected strings carry no BOM and no final LF.
FIXTURE_PATH = "research/capability-canonical-vectors.json"
CANONICAL_VECTORS = {
    "fixture": "qfli-capability-canonical-strings/1",
    "valid": (
        {
            "id": "escape-spelling",
            "inputJson": "{\"s\":\"\\\"\\\\\\/\\b\\t\\n\\f\\r\\u0001\\u001f\"}",
            "canonical": "{\"s\":\"\\\"\\\\/\\b\\t\\n\\f\\r\\u0001\\u001f\"}",
            "byteLength": 35,
            "utf8Hex": "7b2273223a225c225c5c2f5c625c745c6e5c665c725c75303030315c7530303166227d",
            "sha256": "56b4b7ebd1f5728c1b15db55fc5817aea601450711bb434a11a57c60af0f17d6",
        },
        {
            "id": "literal-unicode",
            "inputJson": "{\"s\":\"\\u00e9\\u4e2d\\u0065\\u0301\\u2028\\u2029\\ud83d\\ude00\\u007f\"}",
            "canonical": "{\"s\":\"é中é  😀\"}",
            "byteLength": 27,
            "utf8Hex": "7b2273223a22c3a9e4b8ad65cc81e280a8e280a9f09f98807f227d",
            "sha256": "ee5ca9709ee6f94566ac103a2c469f1223458cb9463d027e4a5ea39ba78ec106",
        },
        {
            "id": "code-point-key-order",
            "inputJson": "{\"\\ud800\\udc00\":\"supplementary\",\"\\ue000\":\"bmp\",\"a\":\"ascii\"}",
            "canonical": "{\"a\":\"ascii\",\"\":\"bmp\",\"𐀀\":\"supplementary\"}",
            "byteLength": 48,
            "utf8Hex": "7b2261223a226173636969222c22ee8080223a22626d70222c22f0908080223a22737570706c656d656e74617279227d",
            "sha256": "144a1806534e5d25e81ad0b41219da80b94a75a737eb6b43658f489a26861d24",
        },
        {
            "id": "recursive-order-and-array",
            "inputJson": "{\"z\":[{\"b\":2,\"a\":1},\"e\\u0301\",\"\\u00e9\"],\"a\":true}",
            "canonical": "{\"a\":true,\"z\":[{\"a\":1,\"b\":2},\"é\",\"é\"]}",
            "byteLength": 41,
            "utf8Hex": "7b2261223a747275652c227a223a5b7b2261223a312c2262223a327d2c2265cc81222c22c3a9225d7d",
            "sha256": "37a073eae0b076a8b80773178f658e64709ce6d9bdf5c18bfef2d85889386ad8",
        },
    ),
    "reject": (
        ("nul-value", "{\"s\":\"\\u0000\"}"),
        ("nul-key", "{\"\\u0000\":\"x\"}"),
        ("lone-high-surrogate", "{\"s\":\"\\ud800\"}"),
        ("lone-low-surrogate", "{\"s\":\"\\udc00\"}"),
        ("decoded-duplicate", "{\"a\":1,\"\\u0061\":2}"),
        ("fraction-token", "{\"n\":1.0}"),
        ("exponent-token", "{\"n\":1e0}"),
    ),
}

PROTOCOL = "qfli-toolchain/1"
LANGUAGE = "json"
APPLICATION_ID = "com.azurekiln.qfli.json.toolchain"
ABIS = ("arm64-v8a", "x86_64")
ELF_MACHINE = {"arm64-v8a": 183, "x86_64": 62}
DRIVER_FILE = "libqfli_toolchain.so"
DRIVER_KIND = "pie"
MANIFEST_ASSET = "qfli-toolchain/manifest.json"
CAPABILITIES_ASSET = "qfli-toolchain/capabilities.json"
ASSET_ROOT = "qfli-toolchain/"
REQUIRED_NOTICE_PATHS = (
    "notices/PicoSHA2-LICENSE",
    "notices/nlohmann-json-LICENSE.MIT",
)
METADATA_PREFIX = "com.azurekiln.qfli.toolchain."
METADATA_KEYS = (
    "protocol",
    "language",
    "version",
    "actions",
    "commands",
    "assetsVersion",
    "manifest",
)
SCHEMA_ACTIONS = {"compile", "run", "analyze", "validate", "format", "query", "preview"}
SCHEMA_MODES = {
    "artifact",
    "source-interpreter",
    "vm",
    "native-shared-object",
    "diagnostics",
    "document",
    "project-engine",
    "document-preview",
}
SCHEMA_DELIVERY = {"jsonl", "final", "none"}
SCHEMA_PRESENTATION = {"caller", "receiver"}
SCHEMA_STDIN_POLICY = {
    "request-only",
    "request-preferred-project-input-file-fallback",
    "project-input-file",
    "none",
}
SCHEMA_COMMAND_KINDS = {"pie"}
SCHEMA_ROOT_KEYS = {"schema", "protocol", "revision", "language", "languages", "platforms"}
SCHEMA_PROFILE_KEYS = {"actions", "commands", "delivery", "presentation", "nestedPath"}
SCHEMA_ACTION_KEYS = {"action", "languages", "engine", "mode", "inputs", "outputs"}
SCHEMA_ACTION_OPTIONAL_KEYS = {
    "analysisLevel",
    "queryModes",
    "stdinPolicy",
    "acceptedExtensions",
    "commands",
}
SCHEMA_COMMAND_KEYS = {"file", "kind"}
LIMIT_BOUNDS = {
    "assetBytes": (0, 2147483648),
    "assetFiles": (0, 100000),
    "stdinBytes": (0, 1048576),
    "argvCount": (0, 64),
    "argvBytes": (0, 16384),
    "timeoutMs": (1000, 120000),
    "eventLineBytes": (1024, 65536),
    "retainedOutputBytes": (1024, 131072),
    "artifactBytes": (0, 33554432),
    "artifactFiles": (0, 64),
}
NATIVE_KINDS = {"pie", "shared", "data"}
NATIVE_SIZE_MAX = 2147483648
ANDROID_SYSTEM_LIBS = {
    "libc.so",
    "libm.so",
    "libdl.so",
    "liblog.so",
    "libandroid.so",
    "libz.so",
    "libstdc++.so",
    "libatomic.so",
}
# Contract ceiling for a decoded data/asset member, and a whole-container bound
# so a hostile APK cannot make the inspector read arbitrary bytes into memory.
MAX_ZIP_MEMBER_BYTES = 2 * 1024**3
MAX_APK_BYTES = 3 * 1024**3
CANONICAL_LIMIT = 16 * 1024
MANIFEST_LIMIT = 32 * 1024 * 1024
METADATA_ITEM_LIMIT = 16 * 1024
METADATA_TOTAL_LIMIT = 32 * 1024
ACTION_LIMIT = 7
COMMAND_LIMIT = 128
LANGUAGE_LIMIT = 16
TYPE_TOKEN = re.compile(r"[a-z][a-z0-9-]{0,47}\Z")
# Amendment 4: decoded opaque ASCII token, 1..64 characters U+0021..U+007E.
OPAQUE_TOKEN = re.compile(r"[\x21-\x7e]{1,64}\Z")
PUBLIC_COMMAND = re.compile(r"[a-z][a-z0-9+._-]{0,47}\Z")
NATIVE_BASENAME = re.compile(r"lib[A-Za-z0-9][A-Za-z0-9+._-]{0,119}\.so\Z")
VERSION_TOKEN = re.compile(r"[0-9][A-Za-z0-9._-]{0,63}\Z")
ASSET_VERSION_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
REVISION_MAX = 2147483647

# Android binary XML (AXML) and zip structures.
AXML_MAGIC = 0x0003
RES_STRING_POOL = 0x0001
RES_XML_START_ELEMENT = 0x0102
RES_XML_END_ELEMENT = 0x0103
RES_XML_RESOURCE_MAP = 0x0180
TYPE_STRING = 0x03
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_INT_BOOLEAN = 0x12
NO_INDEX = 0xFFFFFFFF
ANDROID_NAMESPACE = "http://schemas.android.com/apk/res/android"
UTF8_FLAG = 1 << 8
ZIP_LOCAL = b"PK\x03\x04"
ZIP_CENTRAL = b"PK\x01\x02"
ZIP_DESCRIPTOR = b"PK\x07\x08"
ZIP_EOCD = b"PK\x05\x06"
ZIP_EOCD64 = b"PK\x06\x06"
ZIP_EOCD64_LOCATOR = b"PK\x06\x07"
ALIGNMENT = 16384
SIGNATURE_BLOCK_MAGIC = b"APK Sig Block 42"


class Rejected(ValueError):
    """A fail-closed package rejection with a stable, path-free reason."""


class InvocationError(RuntimeError):
    """The inspector cannot produce meaningful evidence for this input."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise Rejected(reason)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# Canonical JSON (§3, gate §4)
# --------------------------------------------------------------------------- #
def canonical_json(value: object) -> bytes:
    """Encode the contract canonical form: sorted keys, no whitespace, no LF."""

    def encode(item: object) -> str:
        if item is True:
            return "true"
        if item is False:
            return "false"
        if item is None:
            return "null"
        if isinstance(item, int):
            return str(item)
        if isinstance(item, float):
            raise Rejected("canonical JSON forbids a floating-point value")
        if isinstance(item, str):
            return encode_string(item)
        if isinstance(item, list):
            return "[" + ",".join(encode(child) for child in item) + "]"
        if isinstance(item, dict):
            for key in item:
                if not isinstance(key, str):
                    raise Rejected("canonical JSON forbids a non-string object key")
            ordered = sorted(item, key=lambda key: [ord(ch) for ch in key])
            return "{" + ",".join(
                encode_string(key) + ":" + encode(item[key]) for key in ordered
            ) + "}"
        raise Rejected("canonical JSON forbids this value type")

    def encode_string(text: str) -> str:
        parts = ['"']
        for ch in text:
            code = ord(ch)
            if ch == '"':
                parts.append('\\"')
            elif ch == "\\":
                parts.append("\\\\")
            elif ch == "\b":
                parts.append("\\b")
            elif ch == "\f":
                parts.append("\\f")
            elif ch == "\n":
                parts.append("\\n")
            elif ch == "\r":
                parts.append("\\r")
            elif ch == "\t":
                parts.append("\\t")
            elif code == 0:
                raise Rejected("canonical JSON rejects an unescaped NUL")
            elif code < 0x20:
                parts.append("\\u%04x" % code)
            elif 0xD800 <= code <= 0xDFFF:
                raise Rejected("canonical JSON forbids an unpaired surrogate")
            else:
                parts.append(ch)
        parts.append('"')
        return "".join(parts)

    return encode(value).encode("utf-8")


def parse_strict_json(data: bytes, limit: int, what: str) -> object:
    """Strict UTF-8 JSON: no BOM, no duplicate keys, no floats, no NUL, bounded."""
    require(len(data) <= limit, f"{what} exceeds its byte limit")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Rejected(f"{what} is not valid UTF-8") from error
    require(not text.startswith("\ufeff"), f"{what} starts with a BOM")
    require("\u0000" not in text, f"{what} contains a decoded NUL")
    try:
        return _parse_value(text, what)
    except Rejected:
        raise
    except Exception as error:  # pragma: no cover - defensive
        raise Rejected(f"{what} is not readable JSON") from error


def _parse_value(text: str, what: str) -> object:
    index, value = _parse_at(text, 0, what, 0)
    index = _skip_space(text, index)
    require(index == len(text), f"{what} has trailing data")
    return value


def _skip_space(text: str, index: int) -> int:
    while index < len(text) and text[index] in " \t\r\n":
        index += 1
    return index


def _parse_at(text: str, index: int, what: str, depth: int) -> tuple[int, object]:
    require(depth <= 64, f"{what} nests too deeply")
    index = _skip_space(text, index)
    require(index < len(text), f"{what} ends unexpectedly")
    ch = text[index]
    if ch == "{":
        return _parse_object(text, index, what, depth)
    if ch == "[":
        return _parse_array(text, index, what, depth)
    if ch == '"':
        return _parse_string(text, index, what)
    for word, value in (("true", True), ("false", False), ("null", None)):
        if text.startswith(word, index):
            return index + len(word), value
    return _parse_number(text, index, what)


def _parse_object(text: str, index: int, what: str, depth: int) -> tuple[int, object]:
    index += 1
    result: dict[str, object] = {}
    index = _skip_space(text, index)
    if text.startswith("}", index):
        return index + 1, result
    while True:
        index = _skip_space(text, index)
        require(text.startswith('"', index), f"{what} object key is not a string")
        index, key = _parse_string(text, index, what)
        require(key not in result, f"{what} repeats an object key")
        index = _skip_space(text, index)
        require(text.startswith(":", index), f"{what} object key has no value")
        index, result[key] = _parse_at(text, index + 1, what, depth + 1)
        index = _skip_space(text, index)
        if text.startswith(",", index):
            index += 1
            continue
        require(text.startswith("}", index), f"{what} object is not closed")
        return index + 1, result


def _parse_array(text: str, index: int, what: str, depth: int) -> tuple[int, object]:
    index += 1
    result: list[object] = []
    index = _skip_space(text, index)
    if text.startswith("]", index):
        return index + 1, result
    while True:
        index, value = _parse_at(text, index, what, depth + 1)
        result.append(value)
        index = _skip_space(text, index)
        if text.startswith(",", index):
            index += 1
            continue
        require(text.startswith("]", index), f"{what} array is not closed")
        return index + 1, result


_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}


def _parse_string(text: str, index: int, what: str) -> tuple[int, str]:
    index += 1
    parts: list[str] = []
    while True:
        require(index < len(text), f"{what} string is not closed")
        ch = text[index]
        index += 1
        if ch == '"':
            return index, "".join(parts)
        if ch != "\\":
            require(ch >= "\u0020", f"{what} string has a raw control character")
            require(not ("\ud800" <= ch <= "\udfff"), f"{what} has an unpaired surrogate")
            parts.append(ch)
            continue
        require(index < len(text), f"{what} escape is truncated")
        escape = text[index]
        index += 1
        if escape in _ESCAPES:
            parts.append(_ESCAPES[escape])
            continue
        require(escape == "u", f"{what} uses an unsupported escape")
        require(index + 4 <= len(text), f"{what} unicode escape is truncated")
        digits = text[index : index + 4]
        require(
            re.fullmatch(r"[0-9a-fA-F]{4}", digits) is not None,
            f"{what} unicode escape is not hexadecimal",
        )
        code_unit = int(digits, 16)
        index += 4
        if 0xD800 <= code_unit <= 0xDBFF:
            require(text.startswith("\\u", index), f"{what} has an unpaired surrogate")
            low_digits = text[index + 2 : index + 6]
            require(
                len(low_digits) == 4 and re.fullmatch(r"[0-9a-fA-F]{4}", low_digits) is not None,
                f"{what} unicode escape is not hexadecimal",
            )
            low_unit = int(low_digits, 16)
            require(0xDC00 <= low_unit <= 0xDFFF, f"{what} has an unpaired surrogate")
            parts.append(chr(0x10000 + ((code_unit - 0xD800) << 10) + low_unit - 0xDC00))
            index += 6
            continue
        require(not 0xDC00 <= code_unit <= 0xDFFF, f"{what} has an unpaired surrogate")
        parts.append(chr(code_unit))


def _parse_number(text: str, index: int, what: str) -> tuple[int, object]:
    match = re.compile(r"-?(?:0|[1-9][0-9]*)").match(text, index)
    require(match is not None, f"{what} has an invalid value")
    end = match.end()
    require(
        end >= len(text) or text[end] not in ".eE",
        f"{what} must use integer JSON numbers",
    )
    return end, int(match.group(0))


# --------------------------------------------------------------------------- #
# ZIP container
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ZipEntry:
    name: str
    method: int
    compressed_size: int
    size: int
    header: int
    data: int
    crc32: int
    end: int


def read_zip(data: bytes, limit_members: int = 200_000) -> dict[str, ZipEntry]:
    """Parse the central directory without trusting local-header duplicates."""
    return _read_zip(data, limit_members)


def _read_zip(data: bytes, limit_members: int = 200_000) -> dict[str, ZipEntry]:
    require(len(data) >= 22, "the APK is too short to be a ZIP container")
    eocd = _find_eocd(data)
    count = struct.unpack_from("<H", data, eocd + 10)[0]
    size = struct.unpack_from("<I", data, eocd + 12)[0]
    offset = struct.unpack_from("<I", data, eocd + 16)[0]
    if count == 0xFFFF or size == 0xFFFFFFFF or offset == 0xFFFFFFFF:
        locator = data.rfind(ZIP_EOCD64_LOCATOR, 0, eocd)
        require(locator >= 0, "the ZIP64 locator is missing")
        record = struct.unpack_from("<Q", data, locator + 8)[0]
        require(
            record + 56 <= len(data) and data[record : record + 4] == ZIP_EOCD64,
            "the ZIP64 end record is missing",
        )
        count = struct.unpack_from("<Q", data, record + 32)[0]
        size = struct.unpack_from("<Q", data, record + 40)[0]
        offset = struct.unpack_from("<Q", data, record + 48)[0]
    require(count <= limit_members, "the APK declares too many ZIP members")
    require(offset + size <= len(data), "the ZIP central directory overruns the file")
    entries: dict[str, ZipEntry] = {}
    position = offset
    for _ in range(count):
        require(
            position + 46 <= len(data) and data[position : position + 4] == ZIP_CENTRAL,
            "the ZIP central directory is truncated",
        )
        # ZIP32 central header: flags +8, method +10, CRC +16, sizes
        # +20/+24, variable-field lengths +28/+30/+32, local offset +42.
        flags, method = struct.unpack_from("<HH", data, position + 8)
        crc32, compressed, uncompressed = struct.unpack_from("<III", data, position + 16)
        name_length, extra_length, comment_length = struct.unpack_from("<HHH", data, position + 28)
        external_attributes, local_offset = struct.unpack_from("<II", data, position + 38)
        require(not flags & (1 | 0x40 | 0x2000), "an encrypted ZIP member is not permitted")
        require(uncompressed <= MAX_ZIP_MEMBER_BYTES, "a ZIP member exceeds its byte limit")
        end = position + 46 + name_length + extra_length + comment_length
        require(end <= offset + size, "a ZIP member header overruns the central directory")
        raw = data[position + 46 : position + 46 + name_length]
        try:
            name = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise Rejected("a ZIP member name is not valid UTF-8") from error
        require(name not in entries, "the APK repeats a ZIP member name")
        file_type = stat.S_IFMT(external_attributes >> 16)
        require(
            file_type in (0, stat.S_IFDIR if name.endswith("/") else stat.S_IFREG)
            and not external_attributes & 0x400,
            "a ZIP member is a link or special file",
        )
        require(
            local_offset + 30 <= offset and data[local_offset : local_offset + 4] == ZIP_LOCAL,
            "a ZIP local header is missing",
        )
        # ZIP32 local header: flags +6, method +8, CRC +14, sizes
        # +18/+22, name/extra lengths +26/+28. Bit 3 permits a descriptor.
        local_flags, local_method = struct.unpack_from("<HH", data, local_offset + 6)
        local_crc, local_compressed, local_size = struct.unpack_from("<III", data, local_offset + 14)
        local_name, local_extra = struct.unpack_from("<HH", data, local_offset + 26)
        data_offset = local_offset + 30 + local_name + local_extra
        require(data_offset + compressed <= offset, "a ZIP member overruns its local data area")
        require(
            data[local_offset + 30 : local_offset + 30 + local_name] == raw,
            "a ZIP local and central member name differ",
        )
        require(
            (local_flags, local_method) == (flags, method),
            "a ZIP local and central flags or method differ",
        )
        member_end = data_offset + compressed
        if flags & 8:
            require(
                local_crc in (0, crc32) and local_compressed in (0, compressed)
                and local_size in (0, uncompressed),
                "a ZIP local descriptor size or CRC differs",
            )
            member_end = _zip32_descriptor_end(
                data, member_end, offset, (crc32, compressed, uncompressed)
            )
        else:
            require(
                (local_crc, local_compressed, local_size) == (crc32, compressed, uncompressed),
                "a ZIP local and central size or CRC differ",
            )
        entries[name] = ZipEntry(
            name=name,
            method=method,
            compressed_size=compressed,
            size=uncompressed,
            header=local_offset,
            data=data_offset,
            crc32=crc32,
            end=member_end,
        )
        position = end
    require(position == offset + size, "the ZIP central directory size is inconsistent")
    _require_no_overlap(entries)
    return entries


def _zip32_descriptor_end(
    data: bytes, position: int, central: int, expected: tuple[int, int, int]
) -> int:
    """Match both ZIP32 spellings; a CRC equal to the signature is not a prefix."""
    ends: list[int] = []
    if position + 12 <= central and struct.unpack_from("<III", data, position) == expected:
        ends.append(position + 12)
    if (
        position + 16 <= central and data[position : position + 4] == ZIP_DESCRIPTOR
        and struct.unpack_from("<III", data, position + 4) == expected
    ):
        ends.append(position + 16)
    require(ends, "a ZIP data descriptor is missing, truncated or conflicts with the central record")
    require(len(ends) == 1, "a ZIP data descriptor has an ambiguous signature")
    return ends[0]


def _find_eocd(data: bytes) -> int:
    start = max(0, len(data) - 65557)
    position = data.rfind(ZIP_EOCD, start)
    require(position >= 0, "the APK has no ZIP end record")
    return position


def _require_no_overlap(entries: dict[str, ZipEntry]) -> None:
    ordered = sorted(entries.values(), key=lambda entry: entry.header)
    previous = 0
    for entry in ordered:
        require(entry.header >= previous, "two ZIP members overlap")
        previous = entry.end


def extract_member(data: bytes, entry: ZipEntry) -> bytes:
    return _extract_member(data, entry)


def _extract_member(data: bytes, entry: ZipEntry) -> bytes:
    require(entry.size <= MAX_ZIP_MEMBER_BYTES, "a ZIP member exceeds its byte limit")
    raw = data[entry.data : entry.data + entry.compressed_size]
    if entry.method == 0:
        require(len(raw) == entry.size, "a stored ZIP member has an inconsistent size")
        value = raw
    else:
        require(entry.method == 8, "a ZIP member uses an unsupported compression method")
        inflater = zlib.decompressobj(-15)
        try:
            value = inflater.decompress(raw, entry.size + 1)
        except zlib.error as error:
            raise Rejected("a ZIP member cannot be decompressed") from error
        require(len(value) == entry.size, "a deflated ZIP member has an inconsistent size")
        require(
            inflater.eof and not inflater.unused_data and not inflater.unconsumed_tail,
            "a deflated ZIP member has an incomplete or trailing stream",
        )
    require(zlib.crc32(value) == entry.crc32, "a ZIP member CRC differs from its payload")
    return value


# ---------------------------------------------------------------------------
# Android binary XML
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AxmlElement:
    tag: str
    attributes: tuple[tuple[str, str], ...]

    def get(self, name: str) -> str | None:
        for key, value in self.attributes:
            if key == name:
                return value
        return None


def apk_asset_member(asset_path: str) -> str:
    require(asset_path.startswith(ASSET_ROOT), "an asset path is outside its root")
    return "assets/" + asset_path


def parse_axml(data: bytes) -> list[AxmlElement]:
    return _parse_axml(data)


def _parse_axml(data: bytes) -> list[AxmlElement]:
    require(len(data) >= 8, "the merged manifest is not Android binary XML")
    require(struct.unpack_from("<H", data, 0)[0] == AXML_MAGIC, "the merged manifest is not Android binary XML")
    strings: list[str] = []
    elements: list[AxmlElement] = []
    position = struct.unpack_from("<H", data, 2)[0]
    while position + 8 <= len(data):
        kind, header, size = struct.unpack_from("<HHI", data, position)
        require(header >= 8 and size >= header, "a manifest chunk is malformed")
        require(position + size <= len(data), "a manifest chunk overruns its file")
        if kind == RES_STRING_POOL:
            require(not strings, "the merged manifest has two string pools")
            strings = _parse_string_pool(data, position)
        elif kind == RES_XML_START_ELEMENT:
            elements.append(_parse_start_element(data, position + header, strings))
        elif kind in (RES_XML_END_ELEMENT, RES_XML_RESOURCE_MAP):
            pass
        else:
            require(kind < 0x0200, "the merged manifest has an unknown chunk")
        position += size
    require(strings, "the merged manifest has no string pool")
    return elements


def _parse_string_pool(data: bytes, chunk: int) -> list[str]:
    count, _styles, flags, strings_start, _styles_start = struct.unpack_from(
        "<IIIII", data, chunk + 8
    )
    utf8 = bool(flags & UTF8_FLAG)
    require(count <= 1_000_000, "the manifest string pool is too large")
    offsets = chunk + 28
    require(offsets + 4 * count <= len(data), "the manifest string pool is truncated")
    base = chunk + strings_start
    result: list[str] = []
    for index in range(count):
        offset = struct.unpack_from("<I", data, offsets + 4 * index)[0]
        position = base + offset
        require(position < len(data), "a manifest string offset overruns the pool")
        if utf8:
            _length, position = _read_length(data, position, True)
            length, position = _read_length(data, position, True)
            require(position + length <= len(data), "a manifest string overruns the pool")
            raw = data[position : position + length]
            try:
                result.append(raw.decode("utf-8"))
            except UnicodeDecodeError as error:
                raise Rejected("a manifest string is not valid UTF-8") from error
        else:
            length, position = _read_length(data, position, False)
            require(position + 2 * length <= len(data), "a manifest string overruns the pool")
            raw = data[position : position + 2 * length]
            try:
                result.append(raw.decode("utf-16-le"))
            except UnicodeDecodeError as error:
                raise Rejected("a manifest string is not valid UTF-16") from error
    return result


def _read_length(data: bytes, position: int, utf8: bool) -> tuple[int, int]:
    require(position < len(data), "a manifest string length is truncated")
    first = data[position]
    if not utf8 or first < 0x80:
        if utf8:
            return first, position + 1
        require(position + 2 <= len(data), "a manifest string length is truncated")
        return struct.unpack_from("<H", data, position)[0], position + 2
    require(position + 1 < len(data), "a manifest string length is truncated")
    return ((first & 0x7F) << 8) | data[position + 1], position + 2


def _string_at(strings: list[str], index: int, what: str) -> str:
    require(index != NO_INDEX and index < len(strings), f"{what} points outside the string pool")
    return strings[index]


def _parse_start_element(data: bytes, body: int, strings: list[str]) -> AxmlElement:
    require(body + 20 <= len(data), "a manifest element is truncated")
    _namespace, name, attribute_start, attribute_size, attribute_count = struct.unpack_from(
        "<IIHHH", data, body
    )
    tag = _string_at(strings, name, "an element name")
    require(attribute_size >= 20, "a manifest attribute is malformed")
    attributes: list[tuple[str, str]] = []
    for index in range(attribute_count):
        offset = body + attribute_start + index * attribute_size
        require(offset + 20 <= len(data), "a manifest attribute is truncated")
        _ns, attr_name, raw_value = struct.unpack_from("<III", data, offset)
        value_size, reserved, value_type, value_data = struct.unpack_from("<HBBI", data, offset + 12)
        require(value_size == 8 and reserved == 0, "a manifest typed value is malformed")
        name_text = _string_at(strings, attr_name, "an attribute name")
        if value_type == TYPE_STRING:
            value = _string_at(strings, value_data, "an attribute value")
        elif value_type == TYPE_INT_BOOLEAN:
            value = "true" if value_data else "false"
        elif value_type in (TYPE_INT_DEC, TYPE_INT_HEX):
            value = str(value_data)
        elif raw_value != NO_INDEX:
            value = _string_at(strings, raw_value, "an attribute value")
        else:
            raise Rejected("a manifest attribute value is not representable")
        attributes.append((name_text, value))
    return AxmlElement(tag=tag, attributes=tuple(attributes))


# ---------------------------------------------------------------------------
# ELF evidence
# ---------------------------------------------------------------------------
ELF_PT_LOAD = 1
ELF_PT_DYNAMIC = 2
ELF_PT_INTERP = 3
ELF_DT_NEEDED = 1
ELF_DT_STRTAB = 5
ELF_DT_STRSZ = 10
ELF_DT_SYMTAB = 6
ELF_DT_SYMENT = 11
ELF_DT_REL = 17
ELF_DT_RELSZ = 18
ELF_DT_RELA = 7
ELF_DT_RELASZ = 8
ELF_DT_FLAGS_1 = 0x6FFFFFFB
ELF_DT_TEXTREL = 0x16
ELF_DF_1_PIE = 0x08000000


@dataclass(frozen=True)
class ElfInfo:
    machine: int
    kind: int
    interpreter: str | None
    needed: tuple[str, ...]
    load_alignments: tuple[int, ...]
    text_relocations: int
    pie_flag: bool


def inspect_elf(payload: bytes) -> ElfInfo:
    return _inspect_elf(payload)


def _inspect_elf(payload: bytes) -> ElfInfo:
    require(len(payload) >= 64, "a native member is not an ELF file")
    require(payload[:4] == b"\x7fELF", "a native member does not start with an ELF header")
    require(payload[4] == 2 and payload[5] == 1, "a native member is not a little-endian ELF64")
    kind, machine = struct.unpack_from("<HH", payload, 16)
    program_offset = struct.unpack_from("<Q", payload, 32)[0]
    program_size, program_count = struct.unpack_from("<HH", payload, 54)
    require(program_count <= 4096 and program_size >= 56, "a native member has an invalid program table")
    require(
        program_offset + program_size * program_count <= len(payload),
        "a native member program table overruns the file",
    )

    interpreter: str | None = None
    load_alignments: list[int] = []
    dynamic_offset = 0
    dynamic_size = 0
    for index in range(program_count):
        offset = program_offset + index * program_size
        p_type = struct.unpack_from("<I", payload, offset)[0]
        p_offset, _vaddr, _paddr, p_filesz = struct.unpack_from("<QQQQ", payload, offset + 8)
        p_align = struct.unpack_from("<Q", payload, offset + 48)[0]
        if p_type == ELF_PT_INTERP:
            require(p_offset + p_filesz <= len(payload), "a native member interpreter overruns")
            raw = payload[p_offset : p_offset + p_filesz].split(b"\x00")[0]
            interpreter = raw.decode("utf-8")
        elif p_type == ELF_PT_LOAD:
            require(p_align > 0 and p_align & (p_align - 1) == 0, "a native member has an invalid segment alignment")
            load_alignments.append(p_align)
        elif p_type == ELF_PT_DYNAMIC:
            dynamic_offset, dynamic_size = p_offset, p_filesz
    require(load_alignments, "a native member has no loadable segment")

    tags: dict[int, int] = {}
    if dynamic_size:
        require(dynamic_offset + dynamic_size <= len(payload), "a native member dynamic table overruns")
        for index in range(dynamic_size // 16):
            tag, value = struct.unpack_from("<QQ", payload, dynamic_offset + index * 16)
            if tag == 0:
                break
            tags.setdefault(tag, value)

    def strings(base: int, offsets: list[int]) -> list[str]:
        size = tags.get(ELF_DT_STRSZ, 0)
        require(size > 0, "a native member dynamic table has no string table")
        require(base + size <= len(payload), "a native member string table overruns")
        table = payload[base : base + size]
        result: list[str] = []
        for offset in offsets:
            require(offset < size, "a native member dynamic name is outside its string table")
            end = table.find(b"\x00", offset)
            require(end >= 0, "a native member dynamic name is unterminated")
            result.append(table[offset:end].decode("utf-8"))
        return result

    # DT_NEEDED values are string-table offsets. Map DT_STRTAB back to a file
    # offset through the PT_LOAD that contains it; the fixture and a real
    # SDK both keep that mapping one-to-one.
    needed: list[str] = []
    if dynamic_size:
        loads: list[tuple[int, int, int]] = []
        for index in range(program_count):
            offset = program_offset + index * program_size
            if struct.unpack_from("<I", payload, offset)[0] != ELF_PT_LOAD:
                continue
            p_offset, p_vaddr = struct.unpack_from("<QQ", payload, offset + 8)
            p_filesz = struct.unpack_from("<Q", payload, offset + 32)[0]
            loads.append((p_vaddr, p_offset, p_filesz))
        name_address = tags.get(ELF_DT_STRTAB, 0)
        base = next(
            (
                file_offset + name_address - vaddr
                for vaddr, file_offset, span in loads
                if vaddr <= name_address < vaddr + max(span, 1)
            ),
            None,
        )
        require(base is not None, "a native member string table is not mappable")
        offsets = [
            value
            for tag, value in _dynamic_pairs(payload, dynamic_offset, dynamic_size)
            if tag == ELF_DT_NEEDED
        ]
        needed = strings(base, offsets)

    text_relocations = 1 if ELF_DT_TEXTREL in tags else 0

    flags = tags.get(ELF_DT_FLAGS_1, 0)
    return ElfInfo(
        machine=machine,
        kind=kind,
        interpreter=interpreter,
        needed=tuple(needed),
        load_alignments=tuple(load_alignments),
        text_relocations=text_relocations,
        pie_flag=bool(flags & ELF_DF_1_PIE),
    )


def _dynamic_pairs(payload: bytes, offset: int, size: int) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    for index in range(size // 16):
        tag, value = struct.unpack_from("<QQ", payload, offset + index * 16)
        if tag == 0:
            break
        pairs.append((tag, value))
    return pairs
# ---------------------------------------------------------------------------
# Shared shape helpers
# ---------------------------------------------------------------------------
def safe_relative(text: str, what: str) -> str:
    require(isinstance(text, str), f"{what} must be a string")
    encoded = text.encode("utf-8")
    require(1 <= len(encoded) <= 240, f"{what} is outside the 1..240 byte bound")
    require(text[0] != "/" and not re.match(r"[A-Za-z]:", text), f"{what} is not relative")
    for ch in text:
        require(ord(ch) > 0x1F and ch != "\x7f" and ch != "\\" and ch != ":", f"{what} has a forbidden character")
    for part in text.split("/"):
        require(part not in ("", ".", ".."), f"{what} has an empty or dot path segment")
    return text


def safe_member_name(text: str) -> str:
    require(isinstance(text, str) and text, "a ZIP member name must be a nonempty string")
    require(not text.startswith("/") and "\\" not in text, "a ZIP member name is not a relative path")
    for part in text.rstrip("/").split("/"):
        require(part not in ("", ".", ".."), "a ZIP member name has an unsafe component")
    return text


def unique_strings(value: object, what: str, minimum: int, maximum: int) -> list[str]:
    require(isinstance(value, list), f"{what} must be an array")
    require(minimum <= len(value) <= maximum, f"{what} is outside its length bound")
    result: list[str] = []
    for item in value:
        require(isinstance(item, str), f"{what} must contain strings")
        require(item not in result, f"{what} repeats an entry")
        result.append(item)
    return result


def closed_object(value: object, keys: set[str], what: str) -> dict:
    require(isinstance(value, dict), f"{what} must be an object")
    require(set(value) == keys, f"{what} does not carry exactly the required keys")
    return value


def require_enum(value: object, allowed: set[str], what: str) -> str:
    require(isinstance(value, str) and value in allowed, f"{what} is outside the closed enum")
    return value


def require_int(value: object, low: int, high: int, what: str) -> int:
    """Bounded integer test that rejects booleans and non-integers."""
    require(
        isinstance(value, int) and not isinstance(value, bool) and low <= value <= high,
        f"{what} is out of range",
    )
    return value


def opaque_token(value: object, what: str) -> str:
    """Amendment 4: decoded opaque ASCII token, 1..64 characters U+0021..U+007E."""
    require(isinstance(value, str), f"{what} must be a string")
    require(OPAQUE_TOKEN.match(value) is not None, f"{what} is not an opaque ASCII token")
    return value
# ---------------------------------------------------------------------------
# Capability document (§3)
# ---------------------------------------------------------------------------
def capabilities_digest(document: object) -> tuple[bytes, str]:
    """Return the canonical bytes and SHA-256 of a complete capability document."""
    encoded = canonical_json(document)
    require(len(encoded) <= CANONICAL_LIMIT, "canonical capability document exceeds 16 KiB")
    require(b"\x00" not in encoded, "canonical capability document contains a decoded NUL")
    return encoded, sha256_bytes(encoded)


def validate_capabilities(document: object) -> dict:
    """Validate the complete schema-1 dual-profile document or reject it whole."""
    root = closed_object(document, SCHEMA_ROOT_KEYS, "capability document")
    require_int(root["schema"], 1, 1, "capability document schema")
    require(root["protocol"] == PROTOCOL, "capability document protocol differs")
    require_int(root["revision"], 1, REVISION_MAX, "capability document revision")
    language = root["language"]
    require(isinstance(language, str) and language, "capability document language is unusable")
    require(language == LANGUAGE, "capability document language must be json")
    languages = unique_strings(root["languages"], "capability languages", 1, LANGUAGE_LIMIT)
    require(language in languages, "capability languages must include the primary language")
    require(languages == sorted(languages), "capability languages must be sorted")

    platforms = closed_object(root["platforms"], {"android", "ohos"}, "capability platforms")
    for name in ("android", "ohos"):
        validate_profile(platforms[name], name, languages)

    capabilities_digest(root)
    return root


def validate_profile(value: object, platform: str, languages: list[str]) -> None:
    what = f"capability {platform} profile"
    profile = closed_object(value, SCHEMA_PROFILE_KEYS, what)
    require(isinstance(profile["nestedPath"], bool), f"{what} nestedPath must be a boolean")
    require_enum(profile["delivery"], SCHEMA_DELIVERY, f"{what} delivery")
    require_enum(profile["presentation"], SCHEMA_PRESENTATION, f"{what} presentation")
    actions = profile["actions"]
    require(isinstance(actions, list), f"{what} actions must be an array")
    require(len(actions) <= ACTION_LIMIT, f"{what} declares too many actions")

    names: list[str] = []
    for item in actions:
        require(isinstance(item, dict), f"{what} action descriptor must be an object")
        descriptor: dict = item
        require(
            SCHEMA_ACTION_KEYS <= set(descriptor),
            f"{what} action descriptor lacks a mandatory field",
        )
        require(
            set(descriptor) - SCHEMA_ACTION_KEYS <= SCHEMA_ACTION_OPTIONAL_KEYS,
            f"{what} action descriptor has an unknown field",
        )
        name = require_enum(descriptor["action"], SCHEMA_ACTIONS, f"{what} action")
        require(name not in names, f"{what} repeats an action")
        names.append(name)
        require_enum(descriptor["mode"], SCHEMA_MODES, f"{what} {name} mode")
        opaque_token(descriptor["engine"], f"{what} {name} engine")
        action_languages = unique_strings(
            descriptor["languages"], f"{what} {name} languages", 1, LANGUAGE_LIMIT
        )
        for language in action_languages:
            require(language in languages, f"{what} {name} names a language outside the document")
        inputs = unique_strings(descriptor["inputs"], f"{what} {name} inputs", 1, 16)
        outputs = unique_strings(descriptor["outputs"], f"{what} {name} outputs", 0, 16)
        for token in [*inputs, *outputs]:
            require(TYPE_TOKEN.match(token) is not None, f"{what} {name} uses an invalid type token")
        if name == "validate":
            require(outputs == ["diagnostics"], f"{what} validate outputs must be [diagnostics]")
        if name == "format":
            require(
                outputs == ["diagnostics", "formatted-document"],
                f"{what} format outputs must be [diagnostics, formatted-document]",
            )
        if "analysisLevel" in descriptor:
            require(
                descriptor["analysisLevel"] in ("syntax", "semantic"),
                f"{what} {name} analysisLevel is outside the closed enum",
            )
        if name == "analyze":
            require("analysisLevel" in descriptor, f"{what} analyze requires analysisLevel")
        if name != "analyze" and "analysisLevel" in descriptor:
            raise Rejected(f"{what} {name} must not declare analysisLevel")
        if name == "query":
            require("queryModes" in descriptor, f"{what} query requires queryModes")
        elif "queryModes" in descriptor:
            raise Rejected(f"{what} {name} must not declare queryModes")
        if "stdinPolicy" in descriptor:
            require(
                descriptor["stdinPolicy"] in SCHEMA_STDIN_POLICY,
                f"{what} {name} stdinPolicy is outside the closed enum",
            )
        if "queryModes" in descriptor:
            modes = unique_strings(descriptor["queryModes"], f"{what} {name} queryModes", 1, 2)
            for mode in modes:
                require(mode in ("statement", "script"), f"{what} {name} queryModes is invalid")
        if "acceptedExtensions" in descriptor:
            extensions = unique_strings(
                descriptor["acceptedExtensions"], f"{what} {name} acceptedExtensions", 1, 16
            )
            for extension in extensions:
                require(
                    re.fullmatch(r"\.[a-z0-9][a-z0-9._-]{0,15}", extension) is not None,
                    f"{what} {name} acceptedExtensions is not a canonical suffix",
                )
        if "commands" in descriptor:
            for command in unique_strings(
                descriptor["commands"], f"{what} {name} commands", 0, COMMAND_LIMIT
            ):
                require(
                    PUBLIC_COMMAND.match(command) is not None,
                    f"{what} {name} names an invalid public command",
                )

    commands = profile["commands"]
    require(isinstance(commands, dict), f"{what} commands must be an object")
    require(len(commands) <= COMMAND_LIMIT, f"{what} maps too many commands")
    for name, target in commands.items():
        require(PUBLIC_COMMAND.match(name) is not None, f"{what} has an invalid command name")
        entry = closed_object(target, SCHEMA_COMMAND_KEYS, f"{what} command {name}")
        require_enum(entry["kind"], SCHEMA_COMMAND_KINDS, f"{what} command {name} kind")
        require(
            isinstance(entry["file"], str) and NATIVE_BASENAME.match(entry["file"]) is not None,
            f"{what} command {name} does not name a native basename",
        )
    require(
        not names or profile["delivery"] != "none",
        f"{what} declares actions but no delivery",
    )
    require(
        not commands or profile["delivery"] != "none",
        f"{what} declares commands but no delivery",
    )
# ---------------------------------------------------------------------------
# Installed manifest (§4)
# ---------------------------------------------------------------------------
MANIFEST_KEYS = {
    "schema",
    "platform",
    "packageName",
    "languages",
    "toolchainVersion",
    "capabilities",
    "actions",
    "commands",
    "driver",
    "nativeFiles",
    "assets",
    "limits",
}


def validate_manifest(document: object, expected: dict) -> dict:
    """Validate the whole installed manifest against the frozen §4 shape."""
    manifest = closed_object(document, MANIFEST_KEYS, "installed manifest")
    require_int(manifest["schema"], 1, 1, "installed manifest schema")
    require(manifest["platform"] == "android", "installed manifest platform must be android")
    require(manifest["packageName"] == APPLICATION_ID, "installed manifest packageName differs")
    languages = unique_strings(manifest["languages"], "installed manifest languages", 1, LANGUAGE_LIMIT)
    require(languages == [LANGUAGE], "installed manifest languages must be [json]")
    require(manifest["toolchainVersion"] == expected["version"], "installed manifest version differs")

    capabilities = validate_capabilities(manifest["capabilities"])
    require(
        capabilities["languages"] == languages,
        "installed manifest languages differ from the capability document",
    )
    require(
        capabilities["platforms"]["android"]["delivery"] == "jsonl",
        "the Android profile delivery must be jsonl",
    )
    android = capabilities["platforms"]["android"]
    profile_actions = [item["action"] for item in android["actions"]]
    actions = unique_strings(manifest["actions"], "installed manifest actions", 0, ACTION_LIMIT)
    require(actions == profile_actions, "installed manifest actions differ from the Android profile")
    for name in actions:
        require(name in SCHEMA_ACTIONS, "installed manifest declares an action outside the closed enum")

    commands = manifest["commands"]
    require(isinstance(commands, dict), "installed manifest commands must be an object")
    require(len(commands) <= COMMAND_LIMIT, "installed manifest maps too many commands")
    profile_commands = android["commands"]
    require(
        set(commands) == set(profile_commands),
        "installed manifest commands differ from the Android profile",
    )
    for name, target in commands.items():
        require(PUBLIC_COMMAND.match(name) is not None, "installed manifest has an invalid command name")
        require(
            isinstance(target, str) and NATIVE_BASENAME.match(target) is not None,
            "installed manifest command target is not a native basename",
        )
        require(
            profile_commands[name]["file"] == target,
            "installed manifest command target differs from the Android profile",
        )

    driver = closed_object(manifest["driver"], {"file", "kind"}, "installed manifest driver")
    require(driver["file"] == DRIVER_FILE, "installed manifest driver file must be the frozen name")
    require(driver["kind"] == DRIVER_KIND, "installed manifest driver kind must be pie")

    native = validate_native_files(manifest["nativeFiles"], expected["abis"])
    for abi in expected["abis"]:
        match = [row for row in native if row["abi"] == abi and row["file"] == DRIVER_FILE]
        require(len(match) == 1 and match[0]["kind"] == "pie", f"{abi} lacks a pie driver record")
    for name, target in commands.items():
        for abi in expected["abis"]:
            match = [row for row in native if row["abi"] == abi and row["file"] == target]
            require(
                len(match) == 1 and match[0]["kind"] == "pie",
                f"command {name} is not a pie record for {abi}",
            )

    validate_assets(manifest["assets"], native, expected["abis"])
    limits = validate_limits(manifest["limits"])
    required_artifact_files = 2 if "format" in actions else (1 if "validate" in actions else 0)
    require(
        limits["artifactFiles"] >= required_artifact_files,
        "the JSON actions require enough artifact slots",
    )
    require(
        limits["artifactBytes"] == 33554432,
        "the JSON aggregate artifact budget must be 32 MiB",
    )
    return {
        "manifest": manifest,
        "capabilities": capabilities,
        "androidProfile": android,
        "actions": actions,
        "commands": commands,
        "native": native,
        "limits": limits,
    }


def validate_native_files(value: object, abis: list[str]) -> list[dict]:
    require(isinstance(value, list), "installed manifest nativeFiles must be an array")
    require(1 <= len(value) <= 4096, "installed manifest nativeFiles has an impossible length")
    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in value:
        row = closed_object(item, {"file", "abi", "kind", "size", "sha256"}, "native file record")
        name = row["file"]
        require(isinstance(name, str) and NATIVE_BASENAME.match(name) is not None, "native file name is invalid")
        require_enum(row["abi"], set(abis), "native file record abi")
        require_enum(row["kind"], NATIVE_KINDS, "native file record kind")
        require_int(row["size"], 1, NATIVE_SIZE_MAX, "native file record size")
        digest = row["sha256"]
        require(
            isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None,
            "native file record digest is not lowercase SHA-256",
        )
        key = (row["abi"], name)
        require(key not in seen, "native file record repeats an (abi, file) pair")
        seen.add(key)
        rows.append(row)
    present = {row["abi"] for row in rows}
    require(present == set(abis), "native file records must cover exactly the required ABIs")
    return rows


def validate_assets(value: object, native: list[dict], abis: list[str]) -> None:
    assets = closed_object(value, {"version", "archives", "files", "links"}, "installed manifest assets")
    version = assets["version"]
    require(isinstance(version, str) and ASSET_VERSION_TOKEN.match(version) is not None, "assets.version is invalid")

    archives = assets["archives"]
    require(isinstance(archives, list), "assets.archives must be an array")
    require(len(archives) <= 32, "assets.archives exceeds its bound")
    archive_ids: list[str] = []
    for item in archives:
        row = closed_object(item, {"id", "assetPath", "abi", "size", "sha256"}, "asset archive record")
        identifier = opaque_token(row["id"], "asset archive id")
        require(identifier not in archive_ids, "asset archive id repeats")
        archive_ids.append(identifier)
        path = row["assetPath"]
        require(isinstance(path, str), "asset archive path must be a string")
        safe_relative(path, "asset archive path")
        require(path.startswith(ASSET_ROOT), "asset archive path must stay under qfli-toolchain/")
        require(row["abi"] in (*abis, "common"), "asset archive names an unsupported ABI")
        require_int(row["size"], 1, MAX_ZIP_MEMBER_BYTES, "asset archive size")
        require(
            isinstance(row["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) is not None,
            "asset archive digest is not lowercase SHA-256",
        )
    files = assets["files"]
    require(isinstance(files, list), "assets.files must be an array")
    require(len(files) <= 100_000, "assets.files exceeds its bound")
    # Destination collision checks apply independently to each materialized
    # layout: common plus arm64-v8a, and common plus x86_64 (§4.1).
    layouts: dict[str, set[str]] = {abi: set() for abi in abis}
    for item in files:
        row = closed_object(item, {"path", "size", "sha256", "abi", "source"}, "asset file record")
        path = row["path"]
        require(isinstance(path, str), "asset file path must be a string")
        safe_relative(path, "asset file path")
        require(row["abi"] in (*abis, "common"), "asset file names an unsupported ABI")
        require_int(row["size"], 0, MAX_ZIP_MEMBER_BYTES, "asset file size")
        require(
            isinstance(row["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) is not None,
            "asset file digest is not lowercase SHA-256",
        )
        source = closed_object(row["source"], {"assetPath"}, "asset file source")
        asset_path = source["assetPath"]
        require(isinstance(asset_path, str), "asset file source must be a string")
        safe_relative(asset_path, "asset file source")
        require(asset_path.startswith(ASSET_ROOT), "asset file source must stay under qfli-toolchain/")
        for abi in ([row["abi"]] if row["abi"] != "common" else list(abis)):
            require(path not in layouts[abi], f"asset file path repeats in the {abi} layout")
            layouts[abi].add(path)
    for abi, paths in layouts.items():
        for path in paths:
            parts = path.split("/")
            for end in range(1, len(parts)):
                require("/".join(parts[:end]) not in paths, f"an asset path is both a file and a directory in the {abi} layout")
    notice_rows = {
        row["path"]: row
        for row in files
        if row["abi"] == "common" and row["path"] in REQUIRED_NOTICE_PATHS
    }
    require(
        set(notice_rows) == set(REQUIRED_NOTICE_PATHS),
        "installed manifest assets must carry both dependency notices",
    )
    for path, row in notice_rows.items():
        require(
            row["source"]["assetPath"] == ASSET_ROOT + path,
            f"notice {path} has an unexpected asset source",
        )

    links = assets["links"]
    require(isinstance(links, list), "assets.links must be an array")
    require(len(links) <= 4096, "assets.links exceeds its bound")
    known = {(row["abi"], row["file"]) for row in native}
    for item in links:
        row = closed_object(item, {"path", "nativeFile", "abi"}, "asset link record")
        path = row["path"]
        require(isinstance(path, str), "asset link path must be a string")
        safe_relative(path, "asset link path")
        require(row["abi"] in abis, "asset link names an unsupported ABI")
        target = row["nativeFile"]
        require(isinstance(target, str) and NATIVE_BASENAME.match(target) is not None, "asset link target is not a native basename")
        require((row["abi"], target) in known, "asset link target is not an inventoried native file")
        require(path not in layouts[row["abi"]], "an asset link collides with a file destination")
        layouts[row["abi"]].add(path)


def validate_limits(value: object) -> dict:
    limits = closed_object(value, set(LIMIT_BOUNDS), "installed manifest limits")
    for name, (low, high) in LIMIT_BOUNDS.items():
        require_int(limits[name], low, high, f"installed manifest limit {name}")
    return limits


FORBIDDEN_TAGS = {
    "uses-permission",
    "uses-permission-sdk-23",
    "uses-permission-sdk-m",
    "activity",
    "activity-alias",
    "service",
    "receiver",
    "provider",
    "uses-library",
}
FLUTTER_MARKERS = (
    "assets/flutter_assets/",
    "libflutter.so",
    "libapp.so",
    "io/flutter/",
    "androidx/",
)
ALLOWED_TOP_LEVEL = {"AndroidManifest.xml", "resources.arsc"}
ALLOWED_TOP_PREFIXES = ("lib/", "assets/", "res/", "META-INF/")


def validate_member_surface(names: set[str]) -> None:
    for name in names:
        safe_member_name(name)
        require(name in ALLOWED_TOP_LEVEL or name.startswith(ALLOWED_TOP_PREFIXES), f"the APK carries an unexpected member {name}")
        require("classes.dex" != name, "the extension must not carry Dex code")
        for marker in FLUTTER_MARKERS:
            require(marker not in name, "the extension must not carry Flutter or AndroidX content")
def validate_container(
    entries: dict[str, ZipEntry],
    data: bytes,
    expected: dict,
    staged: dict,
) -> dict:
    """Check the container surface, merged manifest and native inventory."""
    names = set(entries)
    validate_member_surface(names)
    manifest_member = apk_asset_member(MANIFEST_ASSET)
    capabilities_member = apk_asset_member(CAPABILITIES_ASSET)
    require(manifest_member in names, "the APK lacks the installed manifest asset")
    require(capabilities_member in names, "the APK lacks the standalone capability document")

    manifest_bytes = extract_member(data, entries[manifest_member])
    capabilities_bytes = extract_member(data, entries[capabilities_member])
    return _validate_container(
        entries,
        data,
        expected,
        staged,
        manifest_bytes,
        capabilities_bytes,
    )


def _validate_container(
    entries: dict[str, ZipEntry],
    data: bytes,
    expected: dict,
    staged: dict,
    manifest_bytes: bytes,
    capabilities_bytes: bytes,
) -> dict:
    root = expected["runtimeRoot"]
    staged_manifest = (root / "assets" / MANIFEST_ASSET).read_bytes()
    staged_capabilities = (root / "assets" / CAPABILITIES_ASSET).read_bytes()
    require(manifest_bytes == staged_manifest, "the packaged installed manifest differs from the staged bytes")
    require(capabilities_bytes == staged_capabilities, "the packaged capability document differs from the staged bytes")

    elements = parse_axml(extract_member(data, entries["AndroidManifest.xml"]))
    merged = check_manifest_elements(elements, expected)

    native_by_abi: dict[str, list[dict]] = {abi: [] for abi in expected["abis"]}
    for row in staged["native"]:
        member = f"lib/{row['abi']}/{row['file']}"
        require(member in entries, f"the APK lacks an inventoried native member {member}")
        payload = extract_member(data, entries[member])
        require(len(payload) == row["size"], f"native member {member} size differs from its record")
        require(sha256_bytes(payload) == row["sha256"], f"native member {member} digest differs from its record")
        info = inspect_elf(payload)
        require(info.machine == ELF_MACHINE[row["abi"]], f"native member {member} has the wrong ELF machine")
        require(info.kind == 3, f"native member {member} is not ET_DYN")
        kind = "pie" if info.interpreter is not None and info.pie_flag else "shared"
        require(
            row["kind"] in ("pie", "shared"),
            f"native member {member} is inventoried as data inside the native directory",
        )
        require(
            kind == row["kind"],
            f"native member {member} is really {kind}, not {row['kind']}",
        )
        require(info.text_relocations == 0, f"native member {member} has text relocations")
        require(all(alignment >= ALIGNMENT for alignment in info.load_alignments), f"native member {member} is not 16 KiB aligned")
        for dependency in info.needed:
            if dependency in ANDROID_SYSTEM_LIBS:
                continue
            require(
                any(dependency == other["file"] for other in staged["native"]),
                f"native member {member} depends on an uninventoried library {dependency}",
            )
        native_by_abi[row["abi"]].append({**row, "loadAlignments": list(info.load_alignments), "needed": list(info.needed)})

    for abi in expected["abis"]:
        members = {name for name in entries if name.startswith(f"lib/{abi}/")}
        declared = {f"lib/{abi}/{row['file']}" for row in staged["native"] if row["abi"] == abi}
        require(members == declared, f"the APK carries an undeclared or missing native member for {abi}")
        require(len(native_by_abi[abi]) >= 1, f"the APK carries no native inventory for {abi}")
        require(
            any(row["file"] == DRIVER_FILE and row["kind"] == "pie" for row in native_by_abi[abi]),
            f"the {abi} inventory lacks the pie driver",
        )

    asset_members = validate_asset_members(entries, data, staged["manifest"]["assets"])
    archives = validate_archives(entries, data, staged["manifest"]["assets"]["archives"])
    expected_assets = {apk_asset_member(MANIFEST_ASSET), apk_asset_member(CAPABILITIES_ASSET)} | {
        apk_asset_member(row["source"]["assetPath"]) for row in staged["manifest"]["assets"]["files"]
    }
    present_assets = {name for name in entries if name.startswith("assets/")}
    require(
        present_assets == expected_assets,
        "the APK carries an undeclared asset member or lacks a declared one",
    )
    return {
        "mergedManifest": merged,
        "native": [row for abi in expected["abis"] for row in native_by_abi[abi]],
        "nativeByAbi": native_by_abi,
        "assetMembers": asset_members,
        "archives": archives,
    }
def check_manifest_elements(elements: list[AxmlElement], expected: dict) -> dict:
    """Assert the merged manifest is the pure toolchain surface from §13.3."""
    for element in elements:
        if element.tag in FORBIDDEN_TAGS:
            raise Rejected(f"the merged manifest declares a forbidden {element.tag} element")
        if element.tag == "meta-data" and element.get("intent-filter") is not None:
            raise Rejected("the merged manifest declares an intent-filter")
        if element.tag == "intent-filter":
            for child in ("action", "category", "data"):
                if element.get(child) is not None:
                    raise Rejected("the merged manifest declares an intent-filter")
    roots = [element for element in elements if element.tag == "manifest"]
    require(len(roots) == 1, "the merged manifest has no single manifest root")
    applications = [element for element in elements if element.tag == "application"]
    require(len(applications) == 1, "the merged manifest has no single application element")
    application = applications[0]
    require(
        application.get("hasCode") == "false",
        "the extension must explicitly declare hasCode=false",
    )

    join = [element for element in elements if element.tag in ("action", "category", "data")]
    require(not join, "the merged manifest declares an intent-filter member")

    metadata: dict[str, str] = {}
    for element in elements:
        if element.tag != "meta-data":
            continue
        name = element.get("name")
        require(isinstance(name, str) and name.startswith(METADATA_PREFIX), "the extension declares a foreign meta-data key")
        suffix = name[len(METADATA_PREFIX) :]
        require(suffix in METADATA_KEYS, f"the extension declares an unknown meta-data key {suffix}")
        require(suffix not in metadata, f"the extension repeats meta-data key {suffix}")
        value = element.get("value")
        require(isinstance(value, str), f"meta-data {suffix} has no string value")
        require(
            len(value.encode("utf-8")) <= METADATA_ITEM_LIMIT,
            f"meta-data {suffix} exceeds 16 KiB",
        )
        metadata[suffix] = value
    require(set(metadata) == set(METADATA_KEYS), "the extension does not declare all seven meta-data keys")
    require(
        sum(len(metadata[key].encode("utf-8")) for key in METADATA_KEYS) <= METADATA_TOTAL_LIMIT,
        "the extension meta-data exceeds 32 KiB",
    )

    require(metadata["protocol"] == PROTOCOL, "meta-data protocol differs")
    require(metadata["language"] == LANGUAGE, "meta-data language differs")
    require(metadata["manifest"] == MANIFEST_ASSET, "meta-data manifest path differs")
    require(VERSION_TOKEN.match(metadata["version"]) is not None, "meta-data version is not a release token")
    require(
        ASSET_VERSION_TOKEN.match(metadata["assetsVersion"]) is not None,
        "meta-data assetsVersion is not a token",
    )

    actions = _metadata_json(metadata["actions"], "actions")
    require(isinstance(actions, list) and all(isinstance(item, str) for item in actions), "meta-data actions is not a string array")
    require(len(actions) == len(set(actions)), "meta-data actions repeats a name")
    commands = _metadata_json(metadata["commands"], "commands")
    require(isinstance(commands, dict), "meta-data commands is not an object")
    return {
        "metadata": metadata,
        "actions": actions,
        "commands": commands,
        "application": {
            "label": application.get("label"),
            "hasCode": application.get("hasCode"),
        },
    }


def _metadata_json(value: str, what: str) -> object:
    encoded = value.encode("utf-8")
    require(len(encoded) <= METADATA_ITEM_LIMIT, f"meta-data {what} exceeds 16 KiB")
    return parse_strict_json(encoded, METADATA_ITEM_LIMIT, f"meta-data {what}")
def validate_asset_members(entries: dict[str, ZipEntry], data: bytes, assets: dict) -> list[dict]:
    """Verify every declared asset file against its packaged bytes."""
    result: list[dict] = []
    for row in assets["files"]:
        member = apk_asset_member(row["source"]["assetPath"])
        require(member in entries, f"the APK lacks a declared asset member {member}")
        payload = extract_member(data, entries[member])
        require(len(payload) == row["size"], f"asset member {member} size differs from its record")
        require(sha256_bytes(payload) == row["sha256"], f"asset member {member} digest differs from its record")
        require(payload[:4] != b"\x7fELF", f"asset member {member} is ELF code outside the native directory")
        result.append({"assetPath": row["source"]["assetPath"], "size": row["size"], "abi": row["abi"]})
    return result


def validate_archives(entries: dict[str, ZipEntry], data: bytes, archives: list[dict]) -> list[dict]:
    """Verify each declared nested ZIP asset against its recorded size and digest."""
    result: list[dict] = []
    for row in archives:
        member = apk_asset_member(row["assetPath"])
        require(member in entries, f"the APK lacks a declared archive member {member}")
        payload = extract_member(data, entries[member])
        require(len(payload) == row["size"], f"archive member {member} size differs from its record")
        require(sha256_bytes(payload) == row["sha256"], f"archive member {member} digest differs from its record")
        result.append({"id": row["id"], "assetPath": row["assetPath"], "size": row["size"]})
    return result


def scan_alignment(entries: dict[str, ZipEntry]) -> dict:
    """Report ZIP 4-byte and 16 KiB alignment for every stored native member."""
    result = {
        "zipAlign4": True,
        "zipAlign16k": True,
        "checkedMembers": [],
        "misligned": [],
    }
    for name in sorted(entries):
        entry = entries[name]
        offset = entry.data
        if offset % 4:
            result["zipAlign4"] = False
            result["misligned"].append(name)
        if name.startswith("lib/") and entry.method == 0:
            result["checkedMembers"].append(name)
            if offset % ALIGNMENT:
                result["zipAlign16k"] = False
                result["misligned"].append(name)
    return result


def signature_state(data: bytes, entries: dict[str, ZipEntry]) -> dict:
    """Describe signing material without claiming signature verification."""
    jar_signature_members = sorted(name for name in entries if _is_signature_member(name))
    signing_block = False
    eocd = data.rfind(ZIP_EOCD)
    if eocd >= 0:
        central = struct.unpack_from("<I", data, eocd + 16)[0]
        block_magic = SIGNATURE_BLOCK_MAGIC
        if central >= len(block_magic) + 8 and data[central - len(block_magic) : central] == block_magic:
            signing_block = True
    return {
        "apkSigningBlockPresent": signing_block,
        "jarSignatureMembers": jar_signature_members,
        "verified": False,
        "note": "presence only; apksigner verification happens in the release repository",
    }
def inspect_package(
    apk: Path,
    runtime_root: Path,
    version: str,
    long_version_code: str,
    signing_state_claim: str,
    inventory_path: Path | None = None,
) -> dict:
    """Inspect one built APK against the staged root and the declared identity."""
    require(apk.is_file(), "the APK path is not a regular file")
    require(not apk.is_symlink(), "the APK path is a symbolic link")
    require(runtime_root.is_dir(), "the staged runtime root is not a directory")
    require(VERSION_TOKEN.match(version) is not None, "the declared version is not a release token")
    require(
        re.fullmatch(r"[1-9][0-9]{0,18}", long_version_code) is not None,
        "the declared longVersionCode is not a positive decimal string",
    )
    require(
        signing_state_claim in ("unsigned", "debug"),
        "the declared signing state must be unsigned or debug",
    )

    apk_size = apk.stat().st_size
    require(apk_size > 0, "the APK is empty")
    require(apk_size <= MAX_APK_BYTES, "the APK exceeds the inspector's container bound")
    data = apk.read_bytes()
    entries = read_zip(data)

    # The installed manifest is the sole inventory authority (§4), and it
    # embeds the complete canonical capability document. The standalone
    # capabilities.json member is required (§2 layout) and must decode to that
    # same canonical document, so a processor that reads either file reaches
    # one decision.
    manifest_path = runtime_root / "assets" / MANIFEST_ASSET
    capabilities_path = runtime_root / "assets" / CAPABILITIES_ASSET
    require(manifest_path.is_file(), "the staged runtime has no installed manifest")
    require(capabilities_path.is_file(), "the staged runtime has no capability document")
    manifest_bytes = manifest_path.read_bytes()
    capabilities_bytes = capabilities_path.read_bytes()
    manifest_document = parse_strict_json(manifest_bytes, MANIFEST_LIMIT, "installed manifest")
    capabilities_document = parse_strict_json(capabilities_bytes, CANONICAL_LIMIT, "capability document")
    require(
        canonical_json(capabilities_document) == capabilities_bytes,
        "the staged capability document is not canonical JSON",
    )

    expected = {
        "version": version,
        "longVersionCode": long_version_code,
        "abis": list(ABIS),
        "runtimeRoot": runtime_root,
    }
    staged = validate_manifest(manifest_document, expected)
    embedded = canonical_json(staged["capabilities"])
    require(
        embedded == capabilities_bytes,
        "the standalone capability document differs from the installed manifest",
    )

    container = validate_container(entries, data, expected, staged)
    # Cross-representation agreement: metadata == manifest == profile.
    merged = container["mergedManifest"]
    require(
        merged["metadata"]["version"] == manifest_document["toolchainVersion"],
        "meta-data version differs from the installed manifest version",
    )
    require(
        merged["metadata"]["assetsVersion"] == manifest_document["assets"]["version"],
        "meta-data assetsVersion differs from the installed manifest",
    )
    require(
        merged["metadata"]["language"] == manifest_document["languages"][0],
        "meta-data language differs from the installed manifest languages",
    )
    require(
        merged["actions"] == manifest_document["actions"],
        "meta-data actions differ from the installed manifest actions",
    )
    require(
        merged["commands"] == manifest_document["commands"],
        "meta-data commands differ from the installed manifest commands",
    )
    require(
        merged["metadata"]["manifest"] == MANIFEST_ASSET,
        "meta-data does not name the frozen installed manifest path",
    )

    alignment = scan_alignment(entries)
    require(alignment["zipAlign4"], "the APK is not 4-byte ZIP-aligned")
    require(alignment["zipAlign16k"], "a stored native member is not 16 KiB ZIP-aligned")
    signing = signature_state(data, entries)
    # The declared producer signing state must match what the container holds.
    # This is not a signature verification: it only rejects a receipt that
    # claims a state the bytes contradict.
    signed_material = signing["apkSigningBlockPresent"] or bool(signing["jarSignatureMembers"])
    if signing_state_claim == "unsigned":
        require(not signed_material, "the package declares unsigned but carries signing material")
    else:
        require(signed_material, "the package declares debug signing but carries no signature")
    expected_name = f"qfli-toolchain-json-{version}-android-arm64-x64.apk"
    require(
        apk.name == expected_name,
        "the APK is not the frozen revision-1 universal artifact name",
    )

    payload_inventory = [
        {
            "path": name,
            "size": entries[name].size,
            "sha256": sha256_bytes(extract_member(data, entries[name])),
        }
        for name in sorted(entries)
        if not _is_signature_member(name)
    ]
    payload_digest = sha256_bytes(canonical_json(payload_inventory))
    if inventory_path is not None:
        # The gate record references this file, and its SHA-256 must equal
        # payload.sha256. Write exactly the canonical bytes: no trailing LF.
        inventory_path.write_bytes(canonical_json(payload_inventory))

    capabilities_digest = sha256_bytes(embedded)
    manifest_digest = sha256_bytes(manifest_bytes)
    require(
        len(capabilities_bytes) <= CANONICAL_LIMIT,
        "the canonical capability document exceeds 16 KiB",
    )
    return {
        "schema": 1,
        "reportType": "qfli-json-toolchain-package-report",
        "status": "package-gate-passed",
        "acceptance": {
            "packaging": True,
            "canonicalVectors": True,
            "foreignNativeDirectoryExecution": False,
            "actionBehaviour": False,
            "parserParity": False,
            "releaseSigning": False,
            "claim": "packaging and canonical-vector evidence only; it does not prove execution, parity or signing",
        },
        "apk": {
            "name": apk.name,
            "expectedName": expected_name,
            "size": apk_size,
            "sha256": sha256_file(apk),
        },
        "identity": {
            "applicationId": APPLICATION_ID,
            "version": version,
            "longVersionCode": long_version_code,
            "abis": list(ABIS),
            "protocol": PROTOCOL,
            "language": LANGUAGE,
        },
        "manifest": {
            "sha256": manifest_digest,
            "assetsVersion": manifest_document["assets"]["version"],
            "driver": manifest_document["driver"],
            "actions": manifest_document["actions"],
            "commands": manifest_document["commands"],
        },
        "capabilities": {
            "sha256": capabilities_digest,
            "revision": staged["capabilities"]["revision"],
            "canonicalBytes": len(capabilities_bytes),
            "androidActions": [item["action"] for item in staged["androidProfile"]["actions"]],
            "androidDelivery": staged["androidProfile"]["delivery"],
            "androidNestedPath": staged["androidProfile"]["nestedPath"],
            "ohosActions": [
                item["action"]
                for item in staged["capabilities"]["platforms"]["ohos"]["actions"]
            ],
            "ohosDelivery": staged["capabilities"]["platforms"]["ohos"]["delivery"],
        },
        "metadata": merged["metadata"],
        "application": merged["application"],
        "limits": staged["limits"],
        "native": [
            {
                "file": row["file"],
                "abi": row["abi"],
                "kind": row["kind"],
                "size": row["size"],
                "sha256": row["sha256"],
                "needed": row["needed"],
                "loadAlignments": row["loadAlignments"],
            }
            for row in container["native"]
        ],
        "nativeByAbi": {abi: len(rows) for abi, rows in container["nativeByAbi"].items()},
        "assets": {
            "members": len(container["assetMembers"]),
            "declaredFiles": len(manifest_document["assets"]["files"]),
            "declaredArchives": len(manifest_document["assets"]["archives"]),
            "declaredLinks": len(manifest_document["assets"]["links"]),
        },
        "alignment": alignment,
        "signing": {
            **signing,
            "state": signing_state_claim,
        },
        "payload": {
            "algorithm": "apk-entry-inventory/1",
            "sha256": payload_digest,
            "members": len(payload_inventory),
            "inventoryWritten": inventory_path is not None,
        },
        "fileInventory": sorted(entries),
    }


def _is_signature_member(name: str) -> bool:
    """Exact signature-envelope classifier, per the gate's inventory rule.

    Only the JAR-signature files apksigner writes directly under META-INF are
    envelope. Every other member, including unrelated META-INF resources, is
    payload and must appear in the inventory.
    """
    if not name.startswith("META-INF/"):
        return False
    if "/" in name[len("META-INF/") :]:
        return False
    return name.rsplit(".", 1)[-1].upper() in ("SF", "RSA", "DSA", "EC")
# ---------------------------------------------------------------------------
# Amendment 4 canonical self-test
# ---------------------------------------------------------------------------
def load_frozen_vectors() -> dict:
    """Read the committed amendment-4 fixture and compare it with the frozen copy.

    The file is the authority; the embedded copy catches an accidental edit to
    either one, because the two must stay byte-identical after canonical
    encoding of the decoded values.
    """
    source = Path(__file__).resolve().parents[2] / ".trellis/tasks/12-02-cross-app-toolchains" / FIXTURE_PATH
    require(source.is_file(), "the committed canonical fixture is missing")
    raw = source.read_bytes()
    document = parse_strict_json(raw, CANONICAL_LIMIT, "canonical fixture")
    require(isinstance(document, dict), "the canonical fixture is not an object")
    require(document.get("fixture") == CANONICAL_VECTORS["fixture"], "the canonical fixture name differs")
    valid = document.get("valid")
    reject = document.get("reject")
    require(isinstance(valid, list) and len(valid) == len(CANONICAL_VECTORS["valid"]), "the fixture carries a different number of accept vectors")
    require(isinstance(reject, list) and len(reject) == len(CANONICAL_VECTORS["reject"]), "the fixture carries a different number of reject vectors")
    for index, vector in enumerate(CANONICAL_VECTORS["valid"]):
        row = valid[index]
        require(isinstance(row, dict), "a fixture accept vector is not an object")
        require(row.get("id") == vector["id"], "a fixture accept vector has a different id")
        require(row.get("inputJson") == vector["inputJson"], f"fixture vector {vector['id']} input differs from the frozen copy")
        require(row.get("canonical") == vector["canonical"], f"fixture vector {vector['id']} expected string differs from the frozen copy")
        require(row.get("byteLength") == vector["byteLength"], f"fixture vector {vector['id']} length differs from the frozen copy")
        require(row.get("utf8Hex") == vector["utf8Hex"], f"fixture vector {vector['id']} hex differs from the frozen copy")
        require(row.get("sha256") == vector["sha256"], f"fixture vector {vector['id']} digest differs from the frozen copy")
    for index, (identifier, payload) in enumerate(CANONICAL_VECTORS["reject"]):
        row = reject[index]
        require(isinstance(row, dict), "a fixture reject vector is not an object")
        require(row.get("id") == identifier and row.get("inputJson") == payload, f"fixture reject vector {identifier} differs from the frozen copy")
    return document


def detect_surrogate_escapes(document: dict) -> list[str]:
    """Report an unexpected UTF-16 surrogate escape in a decoded expected string.

    A surrogate code unit cannot be UTF-8 encoded, so a Python string holding
    one means the fixture spells a lone surrogate as its expected output. The
    frozen accept vectors must carry none.
    """
    failures: list[str] = []
    for vector in document["valid"]:
        for tool in (vector["canonical"], vector["inputJson"]):
            if any(0xD800 <= ord(ch) <= 0xDFFF for ch in tool):
                failures.append(
                    f"{vector['id']}: a decoded string holds a UTF-16 surrogate, so the fixture was written with an escape-processed writer"
                )
    return failures


def run_canonical_self_test() -> dict:
    """Execute the frozen canonical vectors without trusting local Python only."""
    failures: list[str] = []
    results: list[dict] = []
    document = load_frozen_vectors()
    for vector in document["valid"]:
        identifier = vector["id"]
        try:
            parsed = parse_strict_json(
                vector["inputJson"].encode("utf-8"), CANONICAL_LIMIT, f"vector {identifier}"
            )
            encoded = canonical_json(parsed)
        except Rejected as error:
            failures.append(f"{identifier}: rejected ({error})")
            continue
        expected = vector["canonical"].encode("utf-8")
        checks = {
            "canonical": encoded == expected,
            "byteLength": len(encoded) == vector["byteLength"],
            "utf8Hex": encoded.hex() == vector["utf8Hex"],
            "sha256": sha256_bytes(encoded) == vector["sha256"],
            "noBomNoTrailingLf": not encoded.startswith(b"\xef\xbb\xbf") and not encoded.endswith(b"\n"),
        }
        for name, passed in checks.items():
            if not passed:
                failures.append(f"{identifier}: {name} differs")
        results.append({"id": identifier, **checks})
    for vector in document["reject"]:
        identifier = vector["id"]
        try:
            canonical_json(parse_strict_json(vector["inputJson"].encode("utf-8"), CANONICAL_LIMIT, f"vector {identifier}"))
        except Rejected:
            results.append({"id": identifier, "rejected": True})
        else:
            failures.append(f"{identifier}: accepted a rejected vector")
            results.append({"id": identifier, "rejected": False})
    failures.extend(detect_surrogate_escapes(document))
    # Amendment 4 opaque token rule (A45): decoded range and exact identity.
    token_cases = {
        "!": True,
        "~": True,
        "/": True,
        "\\": True,
        ":": True,
        '"': True,
        "a" * 64: True,
        "": False,
        " ": False,
        " a": False,
        "a ": False,
        "a b": False,
        "\x00": False,
        "\t": False,
        "a\n": False,
        "\x7f": False,
        "\u0080": False,
        "\u00e9": False,
        "\u4e2d": False,
        "a" * 65: False,
        "../x": True,
    }
    for text, accepted in token_cases.items():
        actual = OPAQUE_TOKEN.match(text) is not None
        if actual != accepted:
            failures.append(f"opaque-token: {text!r} was {'accepted' if actual else 'rejected'}")
    return {
        "schema": 1,
        "fixture": CANONICAL_VECTORS["fixture"],
        "status": "self-test-passed" if not failures else "self-test-failed",
        "vectors": results,
        "failures": failures,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def guard_output_path(path: Path, what: str) -> Path:
    """Keep generated evidence out of the Git work tree."""
    resolved = path.resolve()
    repository = Path(__file__).resolve().parents[2]
    require(
        not resolved.is_relative_to(repository),
        f"the {what} must be written outside the repository work tree",
    )
    require(not path.is_symlink(), f"the {what} path must not be a symbolic link")
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--self-test", action="store_true", help="run the frozen canonical vectors and exit")
    parser.add_argument(
        "--check-manifest",
        type=Path,
        help="validate an installed manifest (and its embedded capability document) and exit",
    )
    parser.add_argument("--check-capabilities", type=Path, help="validate a standalone capability document and exit")
    parser.add_argument("--apk", type=Path, help="built universal extension APK")
    parser.add_argument(
        "--runtime-root",
        type=Path,
        help="staged runtime root holding assets/qfli-toolchain/manifest.json",
    )
    parser.add_argument("--expected-version", help="owner-declared release version")
    parser.add_argument(
        "--expected-long-version-code",
        help="decimal longVersionCode, as a string",
    )
    parser.add_argument(
        "--signing-state",
        choices=("unsigned", "debug"),
        help="declared producer signing state; never a release-signing claim",
    )
    parser.add_argument("--report", type=Path, help="write the JSON report here instead of stdout")
    parser.add_argument(
        "--inventory",
        type=Path,
        help="write the canonical apk-entry-inventory/1 payload inventory here",
    )
    args = parser.parse_args(argv)
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("package-unusable: the package gate runs on GitHub Actions", file=sys.stderr)
        return 2

    if args.self_test:
        result = run_canonical_self_test()
        encoded = json.dumps(result, indent=2, sort_keys=False, ensure_ascii=True) + "\n"
        sys.stdout.write(encoded)
        if result["failures"]:
            print(f"canonical-self-test-failed: {len(result['failures'])} check(s)", file=sys.stderr)
            return 1
        print("canonical-self-test-passed: 4 accept, 7 reject, opaque tokens", file=sys.stderr)
        return 0

    if args.check_capabilities is not None:
        if not args.check_capabilities.is_file():
            print("package-unusable: the capability document path does not exist", file=sys.stderr)
            return 2
        raw = args.check_capabilities.read_bytes()
        try:
            document = validate_capabilities(parse_strict_json(raw, CANONICAL_LIMIT, "capability document"))
            require(canonical_json(document) == raw, "the capability document is not canonical JSON")
        except Rejected as error:
            print(f"capability-blocked: {error}", file=sys.stderr)
            return 1
        print(f"capability-valid: {sha256_bytes(raw)} revision {document['revision']}", file=sys.stderr)
        return 0

    if args.check_manifest is not None:
        if not args.check_manifest.is_file():
            print("package-unusable: the manifest path does not exist", file=sys.stderr)
            return 2
        raw = args.check_manifest.read_bytes()
        try:
            document = parse_strict_json(raw, MANIFEST_LIMIT, "installed manifest")
            require(canonical_json(document) == raw, "the installed manifest is not canonical JSON")
            staged = validate_manifest(
                document,
                {
                    "version": document.get("toolchainVersion"),
                    "longVersionCode": "1",
                    "abis": list(ABIS),
                    "runtimeRoot": Path("."),
                },
            )
        except Rejected as error:
            print(f"manifest-blocked: {error}", file=sys.stderr)
            return 1
        print(
            f"manifest-valid: {sha256_bytes(raw)} capabilities "
            f"{sha256_bytes(canonical_json(staged['capabilities']))} actions {staged['actions']}",
            file=sys.stderr,
        )
        return 0

    missing = [
        name
        for name, value in (
            ("--apk", args.apk),
            ("--runtime-root", args.runtime_root),
            ("--expected-version", args.expected_version),
            ("--expected-long-version-code", args.expected_long_version_code),
            ("--signing-state", args.signing_state),
        )
        if value is None
    ]
    if missing:
        print(f"package-unusable: missing {missing}", file=sys.stderr)
        return 2

    if not args.apk.is_file():
        print("package-unusable: the APK path does not exist", file=sys.stderr)
        return 2
    if not args.runtime_root.is_dir():
        print("package-unusable: the staged runtime root does not exist", file=sys.stderr)
        return 2
    try:
        if args.report is not None:
            guard_output_path(args.report, "package report")
        if args.inventory is not None:
            guard_output_path(args.inventory, "payload inventory")
    except Rejected as error:
        print(f"package-unusable: {error}", file=sys.stderr)
        return 2

    try:
        report = inspect_package(
            args.apk,
            args.runtime_root,
            args.expected_version,
            args.expected_long_version_code,
            args.signing_state,
            args.inventory,
        )
    except Rejected as error:
        print(f"package-blocked: {error}", file=sys.stderr)
        return 1
    except InvocationError as error:
        print(f"package-unusable: {error}", file=sys.stderr)
        return 2

    encoded = json.dumps(report, indent=2, sort_keys=False, ensure_ascii=False) + "\n"
    if args.report is None:
        sys.stdout.write(encoded)
    else:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(encoded, encoding="utf-8", newline="\n")
    print(
        f"package-gate-passed: {report['apk']['sha256']} "
        f"payload {report['payload']['sha256']} "
        f"capabilities {report['capabilities']['sha256']}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as error:  # pragma: no cover - defensive boundary
        print(f"package-internal: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(3) from error