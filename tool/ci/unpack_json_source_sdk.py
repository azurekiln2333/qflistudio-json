#!/usr/bin/env python3
"""Import both same-attempt SDK tar transports without trusting archive paths.

This consumes build_json_android_sdk.py's uncompressed PAX archives. It checks
the original producer records, archive bytes and complete SDK trees before
creating output. It neither compiles nor qualifies a runtime. Native admission
remains prepare_json_runtime.py's responsibility after this transport step.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
from typing import BinaryIO

import prepare_json_runtime as runtime

Blocked = runtime.Blocked
require = runtime.require
ABIS = runtime.ABIS
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MAX_MEMBER_BYTES = runtime.MAX_MEMBER_BYTES
MAX_TOTAL_BYTES = runtime.MAX_TOTAL_BYTES
MAX_MEMBERS = runtime.MAX_MEMBERS
MAX_ARCHIVE_BYTES = MAX_TOTAL_BYTES + MAX_MEMBERS * 4096
MAX_PAX_BYTES = 4096
CHUNK_BYTES = 1024 * 1024
BLOCK_BYTES = 512


@dataclass(frozen=True)
class Member:
    path: str
    offset: int
    size: int
    sha256: str
    mode: int


def _identity(path: Path, stream: BinaryIO, original: tuple) -> None:
    runtime._no_compiled_links(path)
    require(
        runtime._file_identity(path.lstat()) == original
        and runtime._file_identity(os.fstat(stream.fileno())) == original,
        "source SDK archive changed during import",
    )


def _open_archive(stack: ExitStack, path: Path, record: dict) -> tuple[BinaryIO, tuple]:
    runtime._no_compiled_links(path)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
            "source SDK archive must be a single-link regular file")
    require(0 < info.st_size <= MAX_ARCHIVE_BYTES and info.st_size == record["archive"]["bytes"],
            "source SDK archive size differs")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    stream = stack.enter_context(os.fdopen(descriptor, "rb"))
    original = runtime._file_identity(info)
    _identity(path, stream, original)
    _archive_hash(stream, record)
    _identity(path, stream, original)
    return stream, original


def _archive_hash(stream: BinaryIO, record: dict) -> None:
    stream.seek(0)
    digest, size = hashlib.sha256(), 0
    while block := stream.read(CHUNK_BYTES):
        size += len(block)
        require(size <= record["archive"]["bytes"], "source SDK archive grew during import")
        digest.update(block)
    require(size == record["archive"]["bytes"] and digest.hexdigest() == record["archive"]["sha256"],
            "source SDK archive bytes differ from the producer record")
    stream.seek(0)


def _read(stream: BinaryIO, size: int) -> bytes:
    payload = stream.read(size)
    require(len(payload) == size, "source SDK archive is truncated")
    return payload


def _padding(stream: BinaryIO, size: int) -> None:
    require(not any(_read(stream, (-size) % BLOCK_BYTES)), "source SDK tar padding is not zero")


def _member_name(name: str) -> str:
    require(name.startswith("dart-sdk/"), "source SDK member is outside dart-sdk")
    relative = name[len("dart-sdk/"):]
    parts = relative.split("/")
    require(
        0 < len(relative.encode("utf-8", "strict")) <= 1024
        and len(parts) <= 64
        and all(part not in ("", ".", "..") and len(part.encode("utf-8")) <= 255 for part in parts)
        and "\\" not in relative and ":" not in relative
        and not any(ord(char) < 32 or ord(char) == 127 for char in relative),
        "source SDK member path is unsafe or noncanonical",
    )
    return relative


def _pax_path(payload: bytes) -> str:
    # The real producer only needs a local `path` record for long/Unicode names.
    # Reject size overrides, sparse data, global headers and unknown metadata.
    separator = payload.find(b" ")
    require(0 < separator <= 4, "source SDK PAX length is invalid")
    length = payload[:separator]
    require(length.isdigit() and length == str(len(payload)).encode("ascii"),
            "source SDK PAX record is incomplete or repeated")
    body = payload[separator + 1:]
    require(body.startswith(b"path=") and body.endswith(b"\n") and body.count(b"\n") == 1,
            "source SDK PAX metadata is not one path record")
    name = body[5:-1].decode("utf-8", "strict")
    _member_name(name)
    return name


def inspect_archive(stream: BinaryIO, record: dict) -> list[Member]:
    """Read bounded raw headers so hidden PAX metadata cannot allocate freely."""
    stream.seek(0)
    members: list[Member] = []
    files: set[str] = set()
    directories: set[str] = set()
    pending_path = None
    total = headers = 0
    while True:
        header = _read(stream, BLOCK_BYTES)
        if header == bytes(BLOCK_BYTES):
            require(pending_path is None, "source SDK PAX path has no file")
            require(_read(stream, BLOCK_BYTES) == bytes(BLOCK_BYTES), "source SDK tar lacks its final zero blocks")
            tail = stream.read(tarfile.RECORDSIZE + 1)
            require(len(tail) <= tarfile.RECORDSIZE and not any(tail),
                    "source SDK tar has trailing data or excessive padding")
            break
        headers += 1
        require(headers <= 2 * MAX_MEMBERS, "source SDK tar header count exceeds its bound")
        require(header[257:265] == b"ustar\x0000", "source SDK tar is not the producer's POSIX format")
        info = tarfile.TarInfo.frombuf(header, "utf-8", "strict")
        require(info.linkname == "", "source SDK tar contains link metadata")
        if info.type == tarfile.XHDTYPE:
            require(pending_path is None and 0 < info.size <= MAX_PAX_BYTES,
                    "source SDK PAX metadata exceeds its bound or is repeated")
            pending_path = _pax_path(_read(stream, info.size))
            _padding(stream, info.size)
            continue
        require(info.type in (tarfile.REGTYPE, tarfile.AREGTYPE),
                "source SDK tar member is not a regular file")
        require(info.mode in (0o644, 0o755), "source SDK file mode differs from the producer")
        relative = _member_name(pending_path if pending_path is not None else info.name)
        pending_path = None
        parents = {relative[:index] for index, char in enumerate(relative) if char == "/"}
        require(relative not in files and relative not in directories and not (parents & files),
                "source SDK tar has duplicate or conflicting paths")
        files.add(relative)
        directories.update(parents)
        require(len(files) + len(directories) <= MAX_MEMBERS, "source SDK tree entry count exceeds its bound")
        require(0 <= info.size <= MAX_MEMBER_BYTES, "source SDK member exceeds its byte bound")
        total += info.size
        require(total <= MAX_TOTAL_BYTES, "source SDK tree exceeds its byte bound")
        offset, remaining, digest = stream.tell(), info.size, hashlib.sha256()
        while remaining:
            block = _read(stream, min(remaining, CHUNK_BYTES))
            digest.update(block)
            remaining -= len(block)
        _padding(stream, info.size)
        members.append(Member(relative, offset, info.size, digest.hexdigest(), info.mode))
    listing = "".join(f"{item.sha256}  {item.path}\n" for item in sorted(members, key=lambda item: item.path))
    require(len(members) == record["fileCount"] and total == record["totalBytes"]
            and hashlib.sha256(listing.encode("utf-8")).hexdigest() == record["treeSha256"],
            "source SDK tree differs from the producer record")
    return members


def _output_path(output: Path, input_root: Path) -> Path:
    require(".." not in output.parts, "source SDK output path contains a parent traversal")
    output = Path(os.path.abspath(output))
    ancestor = output
    while not ancestor.exists() and not ancestor.is_symlink():
        ancestor = ancestor.parent
    runtime._no_compiled_links(ancestor)
    require(ancestor.is_dir(), "source SDK output ancestor is not a directory")
    require(not output.is_relative_to(REPOSITORY_ROOT) and not REPOSITORY_ROOT.is_relative_to(output),
            "source SDK output must be outside the repository")
    require(not output.is_relative_to(input_root) and not input_root.is_relative_to(output),
            "source SDK input and output must be disjoint")
    if output.exists():
        runtime._no_compiled_links(output)
        require(output.is_dir() and not any(output.iterdir()), "source SDK output must be absent or empty")
    return output


def _mkdir(path: Path) -> None:
    missing = []
    ancestor = path
    while not ancestor.exists() and not ancestor.is_symlink():
        missing.append(ancestor)
        ancestor = ancestor.parent
    runtime._no_compiled_links(ancestor)
    require(ancestor.is_dir(), "source SDK output parent is not a directory")
    for directory in reversed(missing):
        directory.mkdir(mode=0o700)
        runtime._no_compiled_links(directory)
    runtime._no_compiled_links(path)
    require(path.is_dir(), "source SDK output parent is not a directory")


def _directory_members(path: Path, expected: set[str]) -> None:
    require(path.is_dir(), "source SDK transport directory is missing")
    names = set()
    for child in path.iterdir():
        names.add(child.name)
        require(len(names) <= len(expected), "source SDK transport member set differs")
    require(names == expected, "source SDK transport member set differs")


def _copy_member(stream: BinaryIO, member: Member, target: Path) -> None:
    _mkdir(target.parent)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), member.mode)
    digest = hashlib.sha256()
    with os.fdopen(descriptor, "wb") as output:
        stream.seek(member.offset)
        remaining = member.size
        while remaining:
            block = _read(stream, min(remaining, CHUNK_BYTES))
            output.write(block)
            digest.update(block)
            remaining -= len(block)
        output.flush()
        info = os.fstat(output.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == member.size,
                "source SDK output is not the original regular file")
    runtime._no_compiled_links(target)
    require(digest.hexdigest() == member.sha256, "source SDK member changed after admission")
    original = runtime._file_identity(info)
    require(runtime._file_identity(target.lstat()) == original, "source SDK output identity changed")
    require(runtime.sha256_file(target) == member.sha256, "source SDK written bytes differ")
    runtime._no_compiled_links(target)
    require(runtime._file_identity(target.lstat()) == original, "source SDK output identity changed")


def unpack_sources(
    input_root: Path, output_root: Path, *, lock: dict | None = None,
    input_lock: Path = runtime.SOURCE_BUILD_LOCK_PATH, environ: dict[str, str] | None = None,
) -> dict:
    """Import both ABI transports after complete bounded admission."""
    environment = os.environ if environ is None else environ
    require(environment.get("GITHUB_ACTIONS") == "true" and environment.get("RUNNER_ENVIRONMENT") == "github-hosted",
            "source SDK transport requires GitHub-hosted Actions")
    try:
        lock = runtime.load_lock() if lock is None else lock
        input_root = runtime._no_compiled_links(Path(input_root))
        _directory_members(input_root, set(ABIS))
        output_root = _output_path(Path(output_root), input_root)
        admitted = {}
        with ExitStack() as stack:
            for abi in ABIS:
                directory = runtime._no_compiled_links(input_root / abi)
                _directory_members(directory, {"dart-sdk.tar", "producer-record.json"})
                raw = runtime._compiled_bytes(directory / "producer-record.json", runtime.MAX_BUILD_RECORD_BYTES)
                record = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=runtime._closed_record)
                runtime.validate_compiled_record(record, abi, lock, input_lock, environ=environment)
                path = directory / "dart-sdk.tar"
                stream, original = _open_archive(stack, path, record)
                members = inspect_archive(stream, record)
                _identity(path, stream, original)
                admitted[abi] = (raw, record, path, stream, original, members)
            # A bad second ABI cannot leave a seemingly usable first ABI.
            _output_path(output_root, input_root)
            _mkdir(output_root)
            for abi, (_raw, _record, _path, stream, _original, members) in admitted.items():
                for member in members:
                    _copy_member(stream, member, output_root / abi / "dart-sdk" / member.path)
            for abi, (raw, record, path, stream, original, _members) in admitted.items():
                _archive_hash(stream, record)
                _identity(path, stream, original)
                require(runtime._compiled_bytes(path.parent / "producer-record.json", runtime.MAX_BUILD_RECORD_BYTES) == raw,
                        "source SDK producer record changed during import")
                runtime.validate_compiled_record(record, abi, lock, input_lock, environ=environment)
            for abi, (raw, _record, _path, _stream, _original, _members) in admitted.items():
                target = output_root / abi / "producer-record.json"
                runtime._no_compiled_links(target.parent)
                with target.open("xb") as record_output:
                    record_output.write(raw)
                require(runtime._compiled_bytes(target, runtime.MAX_BUILD_RECORD_BYTES) == raw,
                        "source SDK imported record bytes differ")
            return {abi: {key: admitted[abi][1][key] for key in ("treeSha256", "fileCount", "totalBytes")} for abi in ABIS}
    except Blocked:
        raise
    except (OSError, ValueError, UnicodeError, KeyError, TypeError, RecursionError, tarfile.TarError) as error:
        raise Blocked(f"source SDK transport is unreadable or malformed: {type(error).__name__}") from error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        unpack_sources(args.input_root, args.output_root)
    except Blocked as error:
        raise SystemExit(f"source-sdk-transport-blocked: {error}") from error
    print("source-sdk-transport: imported both exact SDK trees; native admission remains required")
    return 0


if __name__ == "__main__":
    sys.exit(main())
