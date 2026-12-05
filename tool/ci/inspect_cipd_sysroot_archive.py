#!/usr/bin/env python3
"""Hosted-only evidence for one original, immutable CIPD sysroot ZIP.

This inspector never extracts, installs, executes or repairs archive contents.
It authenticates the whole raw archive before parsing ZIP metadata, then reads
only the original manifest and four fixed symlink bodies. Other member bodies,
installed contents, the other 20 packages and compiler usability are untested.
There are deliberately no command-line inputs or gate/builder integrations.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import struct
import sys
import tempfile
import time
from typing import BinaryIO
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
import zipfile
import zlib

PACKAGE_NAME = "fuchsia/third_party/sysroot/linux"
INSTANCE_ID = "dCkoVcYlgGIP_pmR61ZMIrSDgdrV81BtxcPeTRuyqlUC"
EXPECTED_SHA256 = "74292855c62580620ffe9991eb564c22b48381dad5f3506dc5c3de4d1bb2aa55"
ACQUISITION_URL = (
    "https://chrome-infra-packages.appspot.com/dl/"
    + PACKAGE_NAME + "/+/" + INSTANCE_ID
)
ORIGIN_HOST = "chrome-infra-packages.appspot.com"
REDIRECT_HOSTS = frozenset({ORIGIN_HOST, "storage.googleapis.com"})
MANIFEST_NAME = ".cipdpkg/manifest.json"
ARCHITECTURES = (
    "aarch64-linux-gnu", "arm-linux-gnueabihf",
    "i386-linux-gnu", "x86_64-linux-gnu",
)
REPOSITORY = Path(__file__).resolve().parents[2]
EXPECTED_REPOSITORY = "azurekiln2333/qflistudio-json"
MAX_RAW_BYTES = 512 * 1024**2
MAX_CENTRAL_BYTES = 32 * 1024**2
MAX_ENTRIES = 65_534  # ZIP64 is intentionally unsupported.
MAX_NAME_BYTES = 1024
MAX_EXTRA_BYTES = 4096
MAX_COMMENT_BYTES = 4096
MAX_PATH_PARTS = 64
MAX_MEMBER_BYTES = 512 * 1024**2
MAX_DECLARED_BYTES = 4 * 1024**3
MAX_MANIFEST_BYTES = 128 * 1024
MAX_TARGET_BYTES = 4096
MAX_FIXED_COMPRESSED_BYTES = 256 * 1024
MAX_REPORT_BYTES = 160 * 1024
CHUNK_BYTES = 64 * 1024
SOCKET_TIMEOUT_SECONDS = 20
TOTAL_TIMEOUT_SECONDS = 240
MAX_REDIRECTS = 4


class EvidenceError(ValueError):
    """A fixed diagnostic code; never include untrusted text or signed URLs."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code
        self.archive_identity: dict | None = None


def require(condition: bool, code: str) -> None:
    if not condition:
        raise EvidenceError(code)


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    require(seconds > 0, "total_deadline_exceeded")
    return min(SOCKET_TIMEOUT_SECONDS, seconds)


@contextmanager
def total_deadline():
    # SIGALRM also interrupts DNS/connection/reads that never return a chunk.
    # main's Linux/GitHub-hosted guard runs before this context is entered.
    def expired(_signum, _frame):
        raise EvidenceError("total_deadline_exceeded")

    previous_handler = signal.signal(signal.SIGALRM, expired)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, TOTAL_TIMEOUT_SECONDS)
    try:
        yield time.monotonic() + TOTAL_TIMEOUT_SECONDS
    finally:
        signal.setitimer(signal.ITIMER_REAL, *previous_timer)
        signal.signal(signal.SIGALRM, previous_handler)


def validated_url(url: str) -> str:
    require(
        isinstance(url, str) and 0 < len(url) <= 16_384
        and all(32 < ord(char) < 127 for char in url) and "\\" not in url,
        "unsafe_download_url",
    )
    try:
        parsed = urlsplit(url)
        valid = (
            parsed.scheme == "https" and parsed.hostname in REDIRECT_HOSTS
            and parsed.port in (None, 443) and parsed.username is None
            and parsed.password is None and not parsed.fragment
            and parsed.netloc.lower() in (parsed.hostname, parsed.hostname + ":443")
        )
    except ValueError as error:
        raise EvidenceError("unsafe_download_url") from error
    require(valid, "unsafe_download_url")
    if parsed.hostname == ORIGIN_HOST:
        require(url == ACQUISITION_URL, "unexpected_origin_download_url")
    else:
        require(parsed.path.startswith("/") and len(parsed.path) > 1, "unsafe_download_url")
    return url


class SafeRedirects(HTTPRedirectHandler):
    def __init__(self, deadline: float):
        super().__init__()
        self.deadline = deadline
        self.hops = 0

    def redirect_request(self, request, response, code, message, headers, newurl):
        remaining(self.deadline)
        self.hops += 1
        require(self.hops <= MAX_REDIRECTS, "redirect_limit_exceeded")
        require(code in (301, 302, 303, 307, 308), "unsupported_redirect")
        require(request.get_method() == "GET", "unsupported_download_method")
        return Request(
            validated_url(newurl), method="GET",
            headers={"Accept-Encoding": "identity", "User-Agent": "qfli-cipd-evidence/1"},
        )


def download_archive(output: BinaryIO, deadline: float, *, opener=None) -> None:
    # Ignore ambient proxy settings; use the platform TLS trust store and only
    # the fixed service URL followed by validated HTTPS Google Storage redirects.
    if opener is None:
        opener = build_opener(ProxyHandler({}), SafeRedirects(deadline))
    request = Request(
        validated_url(ACQUISITION_URL), method="GET",
        headers={"Accept-Encoding": "identity", "User-Agent": "qfli-cipd-evidence/1"},
    )
    with opener.open(request, timeout=remaining(deadline)) as response:
        remaining(deadline)
        require(response.status == 200, "unexpected_download_status")
        validated_url(response.geturl())
        require(
            response.headers.get("Content-Encoding", "identity").lower() == "identity",
            "encoded_download_response",
        )
        lengths = response.headers.get_all("Content-Length", [])
        require(len(lengths) <= 1, "ambiguous_content_length")
        declared = None
        if lengths:
            require(bool(re.fullmatch(r"[0-9]{1,10}", lengths[0])), "invalid_content_length")
            declared = int(lengths[0])
            require(0 < declared <= MAX_RAW_BYTES, "download_byte_limit_exceeded")
        total = 0
        while True:
            remaining(deadline)
            requested = min(CHUNK_BYTES, MAX_RAW_BYTES - total + 1)
            chunk = response.read(requested)
            remaining(deadline)
            require(isinstance(chunk, bytes) and len(chunk) <= requested, "invalid_download_chunk")
            if not chunk:
                break
            total += len(chunk)
            require(total <= MAX_RAW_BYTES, "download_byte_limit_exceeded")
            output.write(chunk)
        require(total > 0, "empty_download")
        require(declared is None or total == declared, "download_length_mismatch")
        output.flush()


def _directory_without_links(path: Path) -> Path:
    require(path.is_absolute() and ".." not in path.parts, "unsafe_scratch_path")
    for parent in (*reversed(path.parents), path):
        mode = parent.lstat().st_mode
        require(stat.S_ISDIR(mode) and not stat.S_ISLNK(mode), "linked_scratch_path")
    return path


def hosted_context(environment: dict[str, str]) -> tuple[dict, Path]:
    require(
        sys.platform == "linux" and environment.get("GITHUB_ACTIONS") == "true"
        and environment.get("RUNNER_OS") == "Linux"
        and environment.get("RUNNER_ENVIRONMENT") == "github-hosted",
        "github_hosted_linux_required",
    )
    sha = environment.get("GITHUB_SHA", "")
    run_id = environment.get("GITHUB_RUN_ID", "")
    attempt = environment.get("GITHUB_RUN_ATTEMPT", "")
    require(bool(re.fullmatch(r"[0-9a-f]{40}", sha)), "invalid_source_revision")
    require(bool(re.fullmatch(r"[1-9][0-9]{0,19}", run_id)), "invalid_run_id")
    require(bool(re.fullmatch(r"[1-9][0-9]{0,5}", attempt)), "invalid_run_attempt")
    require(environment.get("GITHUB_REPOSITORY") == EXPECTED_REPOSITORY, "unexpected_repository")
    require(bool(environment.get("RUNNER_TEMP")) and bool(environment.get("GITHUB_WORKSPACE")), "missing_runner_paths")
    scratch_root = _directory_without_links(Path(environment["RUNNER_TEMP"]))
    workspace = _directory_without_links(Path(environment["GITHUB_WORKSPACE"]))
    source = _directory_without_links(REPOSITORY)
    require(workspace == source, "unexpected_source_checkout")
    require(not scratch_root.is_relative_to(source), "scratch_inside_source")
    return {
        "source": {"repository": EXPECTED_REPOSITORY, "sha": sha},
        "run": {"id": run_id, "attempt": attempt},
    }, scratch_root


@contextmanager
def private_archive(scratch_root: Path):
    with tempfile.TemporaryDirectory(prefix="cipd-sysroot-evidence-", dir=scratch_root) as scratch:
        directory = _directory_without_links(Path(scratch))
        require(directory.parent == scratch_root, "scratch_confinement_failed")
        require(stat.S_IMODE(directory.stat().st_mode) == 0o700, "scratch_not_private")
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        descriptor = os.open(directory / "original.zip", flags, 0o600)
        with os.fdopen(descriptor, "w+b") as archive:
            yield archive


def raw_identity(archive: BinaryIO, deadline: float) -> dict:
    archive.seek(0)
    digest = hashlib.sha256()
    size = 0
    while True:
        remaining(deadline)
        chunk = archive.read(min(CHUNK_BYTES, MAX_RAW_BYTES - size + 1))
        if not chunk:
            break
        size += len(chunk)
        require(size <= MAX_RAW_BYTES, "archive_byte_limit_exceeded")
        digest.update(chunk)
    require(size >= 22, "archive_too_small")
    return {"bytes": size, "sha256": digest.hexdigest()}


@dataclass(frozen=True)
class Entry:
    name: str
    raw_name: bytes
    kind: str
    version: int
    flags: int
    method: int
    modified_time: int
    modified_date: int
    crc: int
    compressed: int
    size: int
    external: int
    creator: int
    offset: int
    payload: int = 0


def _extras(data: bytes) -> None:
    offset = 0
    seen = set()
    while offset < len(data):
        require(offset + 4 <= len(data), "malformed_zip_extra")
        kind, size = struct.unpack_from("<HH", data, offset)
        offset += 4
        require(offset + size <= len(data), "malformed_zip_extra")
        # ZIP64 and alternate name/link metadata would change interpretation.
        require(kind not in (1, 0x7075, 0x6375, 0x000D, 0x756E), "unsupported_zip_extra")
        require(kind not in seen, "duplicate_zip_extra")
        seen.add(kind)
        offset += size


def _member_name(raw: bytes, flags: int) -> str:
    try:
        name = raw.decode("utf-8" if flags & 0x800 else "cp437", errors="strict")
    except UnicodeError as error:
        raise EvidenceError("invalid_zip_name_encoding") from error
    require(
        0 < len(raw) <= MAX_NAME_BYTES and "\\" not in name and ":" not in name
        and not any(ord(char) < 32 or ord(char) == 127 for char in name),
        "unsafe_zip_member_name",
    )
    parts = name.removesuffix("/").split("/")
    require(
        len(parts) <= MAX_PATH_PARTS and all(part not in ("", ".", "..") for part in parts)
        and all(len(part.encode("utf-8")) <= 255 for part in parts),
        "unsafe_zip_member_name",
    )
    return name


def _entry_kind(name: str, external: int, creator: int) -> str:
    require(creator >> 8 in (0, 3), "unsupported_zip_creator")
    kind = stat.S_IFMT(external >> 16)
    require(kind in (0, stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK), "unsupported_zip_entry_type")
    require(creator >> 8 == 3 or kind == 0, "ambiguous_zip_entry_type")
    if name.endswith("/"):
        require(kind in (0, stat.S_IFDIR), "zip_directory_type_mismatch")
        return "directory"
    require(kind != stat.S_IFDIR and not (external & 0x10), "zip_directory_type_mismatch")
    return "symlink" if kind == stat.S_IFLNK else "regular"


def _read_at(archive: BinaryIO, offset: int, size: int) -> bytes:
    archive.seek(offset)
    data = archive.read(size)
    require(len(data) == size, "truncated_zip_metadata")
    return data


def preflight_zip(archive: BinaryIO, raw_size: int, deadline: float) -> list[Entry]:
    # Bound the EOCD, central count and metadata before ZipFile can allocate its
    # entry objects. Multiple plausible terminating EOCDs are not accepted.
    tail_size = min(raw_size, 22 + 65_535)
    tail = _read_at(archive, raw_size - tail_size, tail_size)
    ends = []
    offset = tail.find(b"PK\x05\x06")
    while offset >= 0:
        if offset + 22 <= len(tail):
            fields = struct.unpack_from("<4s4H2IH", tail, offset)
            if offset + 22 + fields[-1] == len(tail):
                ends.append((raw_size - tail_size + offset, fields))
        offset = tail.find(b"PK\x05\x06", offset + 1)
    require(len(ends) == 1, "ambiguous_or_missing_zip_end")
    end, (_sig, disk, central_disk, disk_count, count, central_size, central, _comment) = ends[0]
    require(disk == central_disk == 0 and disk_count == count, "multidisk_zip_unsupported")
    require(count != 0xFFFF and central_size != 0xFFFFFFFF and central != 0xFFFFFFFF, "zip64_unsupported")
    require(0 < count <= MAX_ENTRIES, "zip_entry_limit_exceeded")
    require(count * 46 <= central_size <= MAX_CENTRAL_BYTES, "zip_metadata_limit_exceeded")
    require(central + central_size == end and central > 0, "zip_central_extent_mismatch")
    data = _read_at(archive, central, central_size)
    entries = []
    names = {}
    position = 0
    declared = 0
    for _ in range(count):
        remaining(deadline)
        require(position + 46 <= len(data), "truncated_zip_central_header")
        fields = struct.unpack_from("<4s6H3I5H2I", data, position)
        (signature, creator, version, flags, method, mtime, mdate, crc, compressed, size,
         name_size, extra_size, comment_size, member_disk, _internal, external, local) = fields
        require(signature == b"PK\x01\x02", "invalid_zip_central_header")
        require(version <= 20 and not (flags & ~0x080E), "unsupported_zip_features")
        require(method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "unsupported_zip_compression")
        require(method != zipfile.ZIP_STORED or not (flags & 6), "unsupported_zip_features")
        require(member_disk == 0, "multidisk_zip_unsupported")
        require(
            name_size <= MAX_NAME_BYTES and extra_size <= MAX_EXTRA_BYTES
            and comment_size <= MAX_COMMENT_BYTES, "zip_metadata_limit_exceeded",
        )
        finish = position + 46 + name_size + extra_size + comment_size
        require(finish <= len(data), "truncated_zip_central_metadata")
        raw_name = data[position + 46:position + 46 + name_size]
        name = _member_name(raw_name, flags)
        _extras(data[position + 46 + name_size:position + 46 + name_size + extra_size])
        kind = _entry_kind(name, external, creator)
        require(name.removesuffix("/") not in names, "duplicate_zip_member_name")
        names[name.removesuffix("/")] = kind
        require(0 <= size <= MAX_MEMBER_BYTES and compressed <= MAX_RAW_BYTES, "zip_member_limit_exceeded")
        require(method != zipfile.ZIP_STORED or compressed == size, "zip_stored_size_mismatch")
        require(kind != "directory" or size == 0, "nonempty_zip_directory")
        declared += size
        require(declared <= MAX_DECLARED_BYTES, "zip_declared_byte_limit_exceeded")
        entries.append(Entry(name, raw_name, kind, version, flags, method, mtime, mdate,
                             crc, compressed, size, external, creator, local))
        position = finish
    require(position == len(data), "zip_central_count_mismatch")
    for name in names:
        parts = name.split("/")
        for length in range(1, len(parts)):
            require(names.get("/".join(parts[:length]), "directory") == "directory", "zip_nondirectory_parent")
    ordered = sorted(entries, key=lambda entry: entry.offset)
    require(ordered[0].offset == 0, "zip_prefix_unsupported")
    validated = []
    for index, entry in enumerate(ordered):
        remaining(deadline)
        next_offset = ordered[index + 1].offset if index + 1 < len(ordered) else central
        require(entry.offset + 30 <= next_offset, "overlapping_zip_members")
        local = struct.unpack("<4s5H3I2H", _read_at(archive, entry.offset, 30))
        signature, version, flags, method, mtime, mdate, crc, compressed, size, name_size, extra_size = local
        require(
            signature == b"PK\x03\x04"
            and (version, flags, method, mtime, mdate)
            == (entry.version, entry.flags, entry.method, entry.modified_time, entry.modified_date),
            "zip_local_central_mismatch",
        )
        require(name_size == len(entry.raw_name) and extra_size <= MAX_EXTRA_BYTES, "zip_local_metadata_mismatch")
        payload = entry.offset + 30 + name_size + extra_size
        require(payload + entry.compressed <= next_offset, "overlapping_zip_members")
        metadata = _read_at(archive, entry.offset + 30, name_size + extra_size)
        require(metadata[:name_size] == entry.raw_name, "zip_local_name_mismatch")
        _extras(metadata[name_size:])
        expected = (entry.crc, entry.compressed, entry.size)
        gap = next_offset - payload - entry.compressed
        if flags & 8:
            require((crc, compressed, size) in ((0, 0, 0), expected), "zip_local_size_mismatch")
            require(gap in (12, 16), "invalid_zip_descriptor_extent")
            descriptor = _read_at(archive, payload + entry.compressed, gap)
            if gap == 16:
                require(descriptor[:4] == b"PK\x07\x08", "invalid_zip_descriptor")
                descriptor = descriptor[4:]
            else:
                require(descriptor[:4] != b"PK\x07\x08", "ambiguous_zip_descriptor")
            require(struct.unpack("<III", descriptor) == expected, "zip_descriptor_mismatch")
        else:
            require((crc, compressed, size) == expected and gap == 0, "zip_local_size_mismatch")
        validated.append(Entry(**{**entry.__dict__, "payload": payload}))
    return validated


def read_fixed(archive: BinaryIO, entry: Entry, limit: int, deadline: float) -> bytes:
    remaining(deadline)
    require(entry.size <= limit and entry.compressed <= MAX_FIXED_COMPRESSED_BYTES, "fixed_member_limit_exceeded")
    compressed = _read_at(archive, entry.payload, entry.compressed)
    if entry.method == zipfile.ZIP_STORED:
        payload = compressed
    else:
        decompressor = zlib.decompressobj(-15)
        try:
            payload = decompressor.decompress(compressed, limit + 1)
        except zlib.error as error:
            raise EvidenceError("invalid_fixed_deflate_stream") from error
        require(
            decompressor.eof and not decompressor.unused_data and not decompressor.unconsumed_tail,
            "incomplete_or_trailing_fixed_deflate_stream",
        )
    require(len(payload) == entry.size and len(payload) <= limit, "fixed_member_size_mismatch")
    require(zlib.crc32(payload) & 0xFFFFFFFF == entry.crc, "fixed_member_crc_mismatch")
    remaining(deadline)
    return payload


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_manifest_key")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise EvidenceError("invalid_manifest_number")


def inspect_archive(archive: BinaryIO, deadline: float) -> dict:
    identity = raw_identity(archive, deadline)
    try:
        require(identity["sha256"] == EXPECTED_SHA256, "archive_sha256_mismatch")
        entries = preflight_zip(archive, identity["bytes"], deadline)
        # Confirm that the standard parser sees exactly the prevalidated map.
        # Only fixed small bodies are decompressed below, with strict completion
        # and CRC checks rather than trusting declared sizes as output limits.
        archive.seek(0)
        with zipfile.ZipFile(archive) as parsed:
            actual = sorted(parsed.infolist(), key=lambda entry: entry.header_offset)
            require(len(actual) == len(entries), "zip_parser_count_mismatch")
            for info, entry in zip(actual, entries):
                require(
                    (info.filename, info.header_offset, info.flag_bits, info.compress_type,
                     info.CRC, info.compress_size, info.file_size, info.external_attr,
                     info.extract_version, info.create_system)
                    == (entry.name, entry.offset, entry.flags, entry.method, entry.crc,
                        entry.compressed, entry.size, entry.external, entry.version, entry.creator >> 8),
                    "zip_parser_metadata_mismatch",
                )
        by_name = {entry.name: entry for entry in entries}
        manifest_entry = by_name.get(MANIFEST_NAME)
        require(manifest_entry is not None and manifest_entry.kind == "regular", "missing_regular_original_manifest")
        manifest_raw = read_fixed(archive, manifest_entry, MAX_MANIFEST_BYTES, deadline)
        try:
            manifest = json.loads(
                manifest_raw.decode("utf-8", errors="strict"),
                object_pairs_hook=_unique_object, parse_constant=_invalid_constant,
            )
        except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
            raise EvidenceError("invalid_original_manifest_json") from error
        require(isinstance(manifest, dict), "invalid_original_manifest_object")
        require(manifest.get("package_name") == PACKAGE_NAME, "original_manifest_package_mismatch")
        require(manifest.get("format_version") in ("1", "1.1"), "unsupported_original_manifest_version")
        links = []
        for architecture in ARCHITECTURES:
            name = f"usr/lib/{architecture}/libGL.so"
            sibling = f"usr/lib/{architecture}/libGL.so.1.2.0"
            entry = by_name.get(name)
            raw_target = None
            text_target = None
            if entry is not None and entry.kind == "symlink":
                raw_target = read_fixed(archive, entry, MAX_TARGET_BYTES, deadline)
                try:
                    text_target = raw_target.decode("utf-8", errors="strict")
                except UnicodeError:
                    pass  # The exact bytes remain observable as hexadecimal.
            links.append({
                "name": name, "entry_type": entry.kind if entry else "absent",
                "raw_target_hex": raw_target.hex() if raw_target is not None else None,
                "raw_target_utf8": text_target,
                "sibling_name": sibling, "sibling_present": sibling in by_name,
            })
        return {
            "archive": identity,
            "original_manifest": {
                "name": MANIFEST_NAME, "package_name": manifest["package_name"],
                "format_version": manifest["format_version"],
                "bytes": len(manifest_raw), "sha256": hashlib.sha256(manifest_raw).hexdigest(),
            },
            "central_name_count": len(entries), "fixed_entries": links,
        }
    except EvidenceError as error:
        error.archive_identity = identity
        raise
    except (OSError, ValueError, struct.error, zipfile.BadZipFile) as error:
        failure = EvidenceError("invalid_archive_structure")
        failure.archive_identity = identity
        raise failure from error


def emit_report(report: dict) -> None:
    encoded = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    require(len(encoded.encode("ascii")) <= MAX_REPORT_BYTES, "report_byte_limit_exceeded")
    print(encoded, flush=True)


def main() -> int:
    report = {
        "schema": 1, "status": "unavailable",
        "package_name": PACKAGE_NAME, "instance_id": INSTANCE_ID,
        "acquisition_url": ACQUISITION_URL, "expected_sha256": EXPECTED_SHA256,
        "qualification": {
            "scope": "original_sysroot_archive_and_four_fixed_entries",
            "all_member_bodies_verified": False, "installed_content_verified": False,
            "all_21_packages_verified": False, "compiler_usability_verified": False,
            "cipd_gate_acceptance": False,
        },
    }
    try:
        require(len(sys.argv) == 1, "arguments_not_supported")
        context, scratch_root = hosted_context(dict(os.environ))
        report.update(context)
        with total_deadline() as deadline:
            with private_archive(scratch_root) as archive:
                download_archive(archive, deadline)
                report.update(inspect_archive(archive, deadline))
        report["status"] = "archive_evidence_recorded"
    except EvidenceError as error:
        report["error"] = error.code
        if error.archive_identity is not None:
            report["archive"] = error.archive_identity
    except Exception:
        # Network exceptions can contain signed URLs, headers or server text.
        # Keep the failure code fixed and preserve the nonzero result.
        report["error"] = "acquisition_or_inspection_failed"
    emit_report(report)
    return 0 if report["status"] == "archive_evidence_recorded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
