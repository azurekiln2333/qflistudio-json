#!/usr/bin/env python3
"""Stage the pinned standalone Android Dart runtime and JSON worker for CI.

Cloud-only producer for the shared JSON toolchain runtime. It consumes the two
immutable Termux ``.deb`` inputs named by ``toolchain/android-runtime/
runtime.lock.json``, verifies size and SHA-256, extracts them with bounded
archive rules, classifies every ELF by its real program headers, and writes one
materialized tree that the product APK and the toolchain extension both consume.
An explicit optional driver root supplies both current-run CMake ABI installs
and their byte-identical notices; no driver is recovered from staged outputs.

Acquisition truth: the VM binaries are an existing upstream Termux build. This
script never compiles the Dart VM and never claims it did. Downloading,
hash-verifying and staging locked inputs inside one run and attempt is
acquisition of preserved binaries. It is not a build, and it does not satisfy
the ``producer: null`` rule. This script emits no ``producer: null`` field and
no release record; ``releaseQualified`` stays false and no availability is
advertised. Amendment 4's preserved-binary proposal is unadopted, so this
staging grants no capability, packaging right or availability.

No package is downloaded here: the caller passes already-fetched ``.deb`` paths.
No dependency is resolved, no pub package is installed, and the worker stages as
plain Dart source with no ``package:`` import.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import lzma
import os
import posixpath
import re
import shutil
import struct
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

LOCK_PATH = (
    Path(__file__).resolve().parents[2]
    / "toolchain"
    / "android-runtime"
    / "runtime.lock.json"
)
ENTERPRISE_REPO = "azurekiln2333/qflistudio-json"

# Frozen materialized ceilings: each selected ABI's native/data plus common
# worker/notices. Archive decode bounds remain independently enforced too.
MAX_TOTAL_BYTES = 2 * 1024**3
MAX_MEMBER_BYTES = 512 * 1024**2
MAX_MEMBERS = 100_000
MAX_LINK_HOPS = 8
ABIS = ("arm64-v8a", "x86_64")
ELF_MACHINE = {"arm64-v8a": 183, "x86_64": 62}
DRIVER_FILE = "libqfli_toolchain.so"
DRIVER_NOTICES = ("PicoSHA2-LICENSE", "nlohmann-json-LICENSE.MIT")
NATIVE_BASENAME = re.compile(r"lib[A-Za-z0-9][A-Za-z0-9+._-]{0,119}\.so\Z")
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
# Termux packages the SDK under its build prefix; this is the only accepted root.
TERMUX_SDK_SUFFIX = "data/data/com.termux/files/usr/lib/dart-sdk"

PT_LOAD, PT_DYNAMIC, PT_INTERP, PT_NOTE = 1, 2, 3, 4
DT_NEEDED, DT_TEXTREL, DT_FLAGS, DT_FLAGS_1, DT_NULL = 1, 22, 30, 0x6FFFFFFB, 0
DF_TEXTREL, DF_1_PIE = 0x4, 0x08000000
ET_EXEC, ET_DYN = 2, 3
# The lock's provenance block is closed. These seven keys are the complete
# internal vocabulary, so a public `producer` or release flag has no place to
# hide and no natural-language key is inspected as data.
PROVENANCE_KEYS = frozenset(
    {
        "classification",
        "releaseQualified",
        "emitsProducerNull",
        "emitsReleaseRecord",
        "statement",
        "notAComplianceClaim",
        "forbiddenClaims",
    }
)
# Contract kinds a staged SDK ELF may carry. `data` is not one of them.
STAGED_KINDS = frozenset({"pie", "shared"})


class Blocked(ValueError):
    """A fail-closed rejection with a stable, path-free message."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise Blocked(message)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# Lock
# --------------------------------------------------------------------------- #
def load_lock(path: Path = LOCK_PATH) -> dict:
    raw = path.read_bytes()
    lock = json.loads(raw.decode("utf-8"))
    require(lock.get("schemaVersion") == 1, "runtime lock schemaVersion must be 1")
    driver = lock["driver"]
    require(
        driver["file"] == DRIVER_FILE
        and driver["kind"] == "pie"
        and driver["abis"] == list(ABIS),
        "runtime lock must name the fixed two-ABI PIE driver",
    )
    require(
        driver["installLayout"] == "<driverRoot>/<abi>"
        and driver["noticeFiles"] == list(DRIVER_NOTICES),
        "runtime lock must name the CMake driver install layout and notices",
    )
    runtime = lock["runtime"]
    require(runtime["sdkVersion"] == "3.13.5", "unexpected pinned SDK version")
    require(
        runtime["source"]["repository"] == "dart-lang/sdk",
        "runtime source repository must be dart-lang/sdk",
    )
    require(
        len(runtime["source"]["revision"]) == 40
        and re.fullmatch(r"[0-9a-f]{40}", runtime["source"]["revision"]) is not None,
        "runtime source revision must be a full commit",
    )
    require(
        runtime["acquisition"]["producer"] == "termux",
        "runtime acquisition producer must stay termux",
    )
    for abi in ABIS:
        package = runtime["acquisition"]["packages"][abi]
        require(package["size"] > 0, f"missing locked size for {abi}")
        require(
            re.fullmatch(r"[0-9a-f]{64}", package["sha256"]) is not None,
            f"missing locked sha256 for {abi}",
        )
        require(
            package["url"].startswith("https://") and "?" not in package["url"],
            f"unstable lock URL for {abi}",
        )
    acquisition = runtime["acquisition"]
    require(
        re.fullmatch(r"[0-9a-f]{64}", acquisition["recipeSha256"] or "") is not None,
        "runtime lock must pin the exact Termux recipe bytes",
    )
    require(
        acquisition["buildFlags"]["kernelServiceEmbedded"] is True
        and acquisition["buildFlags"]["platformDillEmbedded"] is True
        and acquisition["buildFlags"]["icuEmbedded"] is True,
        "runtime lock must record the embedded frontend/ICU facts used by VM argv",
    )
    require(
        acquisition["upstreamBuildsRunInThisRepository"] is False,
        "runtime lock must record that no upstream build runs in this repository",
    )
    run_steps = acquisition["performedInThisRun"]
    require(
        isinstance(run_steps, str) and run_steps.strip(),
        "runtime lock must record the only steps a producing run performs",
    )
    run_steps = run_steps.lower()
    require(
        "download" in run_steps and "sha-256" in run_steps and "staging" in run_steps,
        "the producing-run record must name download, SHA-256 verification and staging",
    )
    # Anchored so "in this repository" cannot hide behind a substring match.
    require(
        re.search(r"\b(?:compile|compiles|compiled|compiling|build|builds|built|building)\b", run_steps)
        is None,
        "the producing run must not record a compile or a build",
    )
    require(
        runtime["argv"]
        == [
            "--disable-dart-dev",
            "<assetsRoot>/worker/toolchain/json_worker.dart",
            "--action",
            "<validate|format>",
            "--output-dir",
            "<session owned empty directory>",
        ],
        "runtime lock argv must stay the fixed raw VM invocation",
    )
    require(
        runtime["layout"]["packagedSdkRoot"] == "assets/qfli-toolchain/data/<abi>/dart-sdk",
        "runtime lock packagedSdkRoot must stay the packaged ABI layout root",
    )
    require(
        runtime["layout"]["materializedSdkRoot"] == "<assetsRoot>/dart-sdk",
        "runtime lock materializedSdkRoot must stay the VM/worker SDK root",
    )
    require(
        runtime["layout"]["workerEntry"] == "worker/toolchain/json_worker.dart",
        "runtime lock worker entry must stay the fixed relative worker layout",
    )
    require(
        runtime["layout"]["dataRowPath"] == "dart-sdk/<sdk-relative>",
        "runtime lock data rows must keep the materialized dart-sdk destination",
    )
    # The declared row path and the staged path are the same string. The ABI root
    # is the parent of the single dart-sdk layer, so ``dart-sdk/`` appears once.
    require(
        data_row_path("x") == runtime["layout"]["dataRowPath"].replace("<sdk-relative>", "x"),
        "the producer must join data rows exactly as layout.dataRowPath declares",
    )
    require(
        runtime["layout"]["packagedSdkRoot"]
        == "assets/qfli-toolchain/data/<abi>/dart-sdk",
        "packagedSdkRoot must name the single dart-sdk layer under the ABI root",
    )
    require(
        runtime["layout"]["workerRowPath"] == "worker/<worker-relative>",
        "runtime lock worker rows must keep the materialized worker destination",
    )
    require(
        runtime["layout"]["materializedWorkerRoot"] == "<assetsRoot>/worker",
        "runtime lock worker rows must materialize under <assetsRoot>/worker",
    )
    require(
        runtime["layout"]["vmFile"] == "jniLibs/<abi>/libqfli_dartvm.so",
        "runtime lock VM label must stay inside the selected ABI native layout",
    )
    require(
        runtime["layout"]["artifactId"] == "formatted-document",
        "runtime lock artifact id must stay the driver's fixed opaque id",
    )
    require(
        opaque_token(runtime["layout"]["artifactId"]),
        "runtime lock artifact id must match the amendment-4 opaque token rule",
    )
    require(
        not any(
            row.get("path", "").startswith("jniLibs/")
            for row in lock.get("runtime", {}).get("assetRows", [])
        ),
        "no asset row may materialize under jniLibs/; that label is inventory only",
    )
    require(
        lock["worker"]["entry"] == "toolchain/json_worker.dart"
        and all(
            relative.startswith(("worker/toolchain/", "worker/lib/json/"))
            for relative in lock["worker"]["relativeLayout"]
        ),
        "every worker layout file must stay inside the materialized worker root",
    )
    require(
        set(lock["worker"]["relativeLayout"])
        == set(lock["worker"]["sources"]),
        "every worker layout file must have exactly one staged source",
    )
    require(runtime["layoutLinks"] == [], "runtime lock must not need host layout links")
    provenance = require_object(lock, "provenance")
    require(
        set(provenance) == PROVENANCE_KEYS,
        "runtime lock provenance must carry exactly the closed internal key set",
    )
    require(
        provenance["classification"] == "acquired-preserved-binary",
        "runtime lock provenance must classify these bytes as an acquired preserved binary",
    )
    require(
        provenance["releaseQualified"] is False
        and provenance["emitsProducerNull"] is False
        and provenance["emitsReleaseRecord"] is False,
        "runtime lock must emit no producer:null field, no release record and no qualification",
    )
    require(
        isinstance(provenance["statement"], str) and provenance["statement"].strip(),
        "runtime lock must record the acquisition statement",
    )
    for key in ("notAComplianceClaim", "forbiddenClaims"):
        value = provenance[key]
        require(
            isinstance(value, list)
            and bool(value)
            and all(isinstance(item, str) and item.strip() for item in value),
            f"runtime lock must record {key} as a non-empty list of text",
        )
    return lock


def require_object(parent: dict, key: str) -> dict:
    """Return ``parent[key]`` only when it is a JSON object."""
    value = parent.get(key)
    require(isinstance(value, dict), f"runtime lock {key} must be an object")
    return value



def opaque_token(value: object) -> bool:
    """Amendment 4: a decoded string of 1..64 characters in U+0021..U+007E."""
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        return False
    return all(0x21 <= ord(character) <= 0x7E for character in value)


# --------------------------------------------------------------------------- #
# ar archive (a .deb is an ar container with a data.tar.* member)
# --------------------------------------------------------------------------- #
def read_ar_member(deb: Path, wanted_prefix: str) -> bytes:
    """Return the single data.tar.* member bytes from a Debian package."""
    with deb.open("rb") as stream:
        require(stream.read(8) == b"!<arch>\n", "not a Debian ar archive")
        found: bytes | None = None
        while True:
            header = stream.read(60)
            if not header:
                break
            require(len(header) == 60, "truncated ar header")
            require(header[58:60] == b"`\n", "corrupt ar header")
            name = header[0:16].decode("ascii", "strict").rstrip(" ")
            size_text = header[48:58].decode("ascii", "strict").strip()
            require(size_text.isdigit(), "corrupt ar member size")
            size = int(size_text)
            require(size <= MAX_MEMBER_BYTES, "ar member exceeds the size bound")
            if name.endswith("/"):
                name = name[:-1]
            body = stream.read(size)
            require(len(body) == size, "truncated ar member")
            if size % 2:
                stream.read(1)
            if name.startswith(wanted_prefix) and found is None:
                found = body
        require(found is not None, "Debian package has no data.tar member")
        return found


def open_tar(payload: bytes, limit: int) -> tarfile.TarFile:
    try:
        if payload[:2] == b"\x1f\x8b":
            return tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz")
        if payload[:3] == b"BZh":
            return tarfile.open(fileobj=io.BytesIO(payload), mode="r:bz2")
        if payload[:6] == b"\xfd7zXZ\x00":
            return tarfile.open(fileobj=io.BytesIO(payload), mode="r:xz")
        if payload[:4] == b"\x28\xb5\x2f\xfd":
            try:
                from compression import zstd  # Python 3.14+
            except ImportError as error:  # pragma: no cover - depends on runner
                raise Blocked(
                    "data.tar.zst needs a Python runtime with compression.zstd"
                ) from error
            return tarfile.open(
                fileobj=io.BytesIO(zstd.decompress(payload, max_length=limit)),
                mode="r:",
            )
        return tarfile.open(fileobj=io.BytesIO(payload), mode="r:")
    except (tarfile.TarError, lzma.LZMAError, OSError) as error:
        raise Blocked("Debian data member is not a readable tar archive") from error


def safe_member_path(name: str) -> PurePosixPath:
    require(name and "\x00" not in name, "archive member has an empty or NUL name")
    require("\\" not in name, "archive member uses a backslash")
    require(not name.startswith("/"), "archive member is absolute")
    require(re.fullmatch(r"[A-Za-z]:", name[:2]) is None, "archive member has a drive")
    path = PurePosixPath(name)
    for part in path.parts:
        require(part not in ("", ".", ".."), "archive member escapes its root")
    return path


def extract_sdk(deb: Path, abi: str, stage: Path, lock: dict) -> tuple[Path, dict, Path]:
    """Verify one locked .deb and materialize its dart-sdk as regular files."""
    package = lock["runtime"]["acquisition"]["packages"][abi]
    actual_size = deb.stat().st_size
    require(actual_size == package["size"], f"{abi}: Debian package size differs from lock")
    require(sha256_file(deb) == package["sha256"], f"{abi}: Debian package hash differs from lock")

    payload = read_ar_member(deb, "data.tar")
    tar = open_tar(payload, MAX_TOTAL_BYTES)
    root = stage / abi
    root.mkdir(parents=True, exist_ok=False)

    total = 0
    count = 0
    links: dict[str, str] = {}
    regular: dict[str, Path] = {}

    with tar:
        for member in tar:
            name = member.name.rstrip("/")
            if not name or name == ".":
                continue
            path = safe_member_path(name)
            # Canonicalize archive spellings such as ./data/... before indexing
            # links and files, so they share the SDK's original relative paths.
            name = path.as_posix()
            target = root.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            count += 1
            require(count <= MAX_MEMBERS, "Debian package has too many members")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            require(
                name not in regular and name not in links,
                f"{name}: archive repeats a file or link path",
            )
            if member.issym() or member.islnk():
                require(
                    "\x00" not in member.linkname and "\\" not in member.linkname,
                    f"{name}: archive link has an unusable target",
                )
                if member.islnk():
                    links[name] = member.linkname
                elif member.linkname.startswith("/"):
                    # Termux ships absolute SDK aliases inside its own prefix.
                    # Re-root them at the package root instead of rejecting them.
                    links[name] = member.linkname[1:]
                else:
                    links[name] = posixpath.normpath(
                        posixpath.join(posixpath.dirname(name), member.linkname)
                    )
                continue
            require(member.isfile(), f"{name}: archive member is not a regular file")
            require(member.size <= MAX_MEMBER_BYTES, f"{name}: archive member is too large")
            total += member.size
            require(total <= MAX_TOTAL_BYTES, "Debian package exceeds the decoded size bound")
            source = tar.extractfile(member)
            require(source is not None, f"{name}: archive member cannot be read")
            data = source.read(member.size + 1)
            require(len(data) == member.size, f"{name}: archive member is truncated")
            target.write_bytes(data)
            regular[name] = target

    # Resolve archive links inside the extracted tree; never materialize a link.
    resolved: dict[str, str] = {}
    for name, link_target in links.items():
        current = link_target
        seen = {name}
        for _ in range(MAX_LINK_HOPS):
            require(
                not current.startswith("/") and "\\" not in current,
                f"{name}: archive link leaves the package root",
            )
            normalized = posixpath.normpath(current)
            require(
                normalized not in (".", "..") and not normalized.startswith("../"),
                f"{name}: archive link escapes the package root",
            )
            require(normalized not in seen, f"{name}: archive link chain loops")
            seen.add(normalized)
            if normalized in links:
                current = links[normalized]
                continue
            require(normalized in regular, f"{name}: archive link target is missing")
            resolved[name] = normalized
            break
        else:
            raise Blocked(f"{name}: archive link chain is too long")

    candidate = root / PurePosixPath(TERMUX_SDK_SUFFIX)
    require(candidate.is_dir(), "Debian package lacks the Termux Dart SDK path")
    return candidate, resolved, root


# --------------------------------------------------------------------------- #
# ELF inspection
# --------------------------------------------------------------------------- #
class Elf:
    """Minimal ELF64 reader: kind, interpreter, dependencies, page alignment."""

    def __init__(self, data: bytes) -> None:
        require(len(data) >= 64, "ELF header is truncated")
        require(data[:4] == b"\x7fELF", "file is not an ELF object")
        require(data[4] == 2, "ELF is not 64-bit")
        require(data[5] == 1, "ELF is not little-endian")
        (self.e_type,) = struct.unpack_from("<H", data, 16)
        (self.machine,) = struct.unpack_from("<H", data, 18)
        (phoff,) = struct.unpack_from("<Q", data, 32)
        (shentsize,) = struct.unpack_from("<H", data, 54)
        (phnum,) = struct.unpack_from("<H", data, 56)
        require(shentsize == 56 and phnum > 0, "ELF program headers are unusable")
        require(phoff + phnum * shentsize <= len(data), "ELF program headers are truncated")
        self.loads: list[tuple[int, int, int, int]] = []
        self.interp: str | None = None
        self.dynamic_offset: tuple[int, int] | None = None
        for index in range(phnum):
            base = phoff + index * shentsize
            (p_type, _flags, p_offset, p_vaddr, _paddr, p_filesz, _memsz, p_align) = (
                struct.unpack_from("<IIQQQQQQ", data, base)
            )
            if p_type == PT_LOAD:
                require(p_offset + p_filesz <= len(data), "ELF load segment is truncated")
                self.loads.append((p_offset, p_vaddr, p_filesz, p_align))
            elif p_type == PT_INTERP:
                require(p_offset + p_filesz <= len(data), "ELF interpreter is truncated")
                raw = data[p_offset : p_offset + p_filesz].rstrip(b"\x00")
                require(b"\x00" not in raw, "ELF interpreter is malformed")
                self.interp = raw.decode("ascii", "strict")
            elif p_type == PT_DYNAMIC:
                self.dynamic_offset = (p_offset, p_filesz)
        require(self.loads, "ELF has no loadable segment")

    def alignment_is_16k(self) -> bool:
        for offset, vaddr, _filesz, align in self.loads:
            if align < 16384 or offset % 16384 != vaddr % 16384:
                return False
        return True

    def dynamic(self, data: bytes) -> tuple[list[str], bool, int]:
        require(self.dynamic_offset is not None, "ELF has no dynamic section")
        offset, size = self.dynamic_offset
        require(size % 16 == 0 and offset + size <= len(data), "ELF dynamic section is malformed")
        needed: list[str] = []
        textrel = False
        flags1 = 0
        strings: bytes | None = None
        # First pass: locate DT_STRTAB through the file offset of the load segment
        # that contains the string table address.
        entries: list[tuple[int, int]] = []
        for index in range(size // 16):
            tag, value = struct.unpack_from("<qQ", data, offset + index * 16)
            if tag == DT_NULL:
                break
            entries.append((tag, value))
        strtab = next((value for tag, value in entries if tag == 5), None)
        require(strtab is not None, "ELF dynamic section has no string table")
        for load_offset, vaddr, filesz, _align in self.loads:
            if vaddr <= strtab < vaddr + filesz:
                start = load_offset + (strtab - vaddr)
                require(start < len(data), "ELF string table starts past end of file")
                end_of_segment = min(start + filesz, len(data))
                strings = data[start:end_of_segment]
                break
        require(strings is not None, "ELF string table is outside its load segment")
        for tag, value in entries:
            if tag == DT_NEEDED:
                require(value < len(strings), "ELF dependency name is out of range")
                end = strings.find(b"\x00", value)
                require(end > value, "ELF dependency name is unterminated")
                needed.append(strings[value:end].decode("ascii", "strict"))
            elif tag == DT_TEXTREL or (tag == DT_FLAGS and value & DF_TEXTREL):
                textrel = True
            elif tag == DT_FLAGS_1:
                flags1 = value
        return needed, textrel, flags1

    def kind(self, data: bytes) -> tuple[str, dict]:
        """Return the contract kind plus the exact evidence used to decide it."""
        needed, textrel, flags1 = self.dynamic(data)
        require(not textrel, "ELF carries a text relocation")
        evidence = {
            "eType": "exec" if self.e_type == ET_EXEC else "dyn" if self.e_type == ET_DYN else "other",
            "interp": self.interp,
            "df1Pie": bool(flags1 & DF_1_PIE),
            "needed": sorted(needed),
            "textRelocations": False,
        }
        if self.e_type == ET_EXEC:
            # PT_INTERP alone does not make a fixed-address executable a PIE.
            kind = "data"
        elif self.e_type == ET_DYN:
            if self.interp and flags1 & DF_1_PIE:
                kind = "pie"
            elif self.interp:
                # An interpreter without DF_1_PIE is not a proven Android PIE.
                kind = "other"
            else:
                kind = "shared"
        else:
            kind = "other"
        return kind, evidence


def native_diagnostic_text(value: str) -> str:
    """Bound and escape one diagnostic field without exposing host paths."""
    encoded = json.dumps(value, ensure_ascii=True)
    return encoded if len(encoded) <= 160 else encoded[:156] + '..."'


def inspect_native(data: bytes, abi: str) -> tuple[Elf, str, dict]:
    elf = Elf(data)
    require(
        elf.machine == ELF_MACHINE[abi],
        f"{abi}: ELF machine {elf.machine} is not the selected ABI",
    )
    require(elf.alignment_is_16k(), f"{abi}: ELF lacks 16 KiB load alignment")
    kind, evidence = elf.kind(data)
    # A fixed-address ET_EXEC classifies as `data`. It must never be staged as a
    # native or asset row, so the gate is an allowlist, not `!= "other"`.
    require(
        kind in STAGED_KINDS,
        f"{abi}: ELF is neither a PIE nor a shared object "
        f"(eType={elf.e_type}, interp={native_diagnostic_text(elf.interp) if elf.interp is not None else 'null'}, "
        f"df1Pie={str(evidence['df1Pie']).lower()})",
    )
    return elf, kind, evidence


# --------------------------------------------------------------------------- #
# SDL staging
# --------------------------------------------------------------------------- #
def library_name(relative: str, sdk_version: str) -> str:
    # A staged name is derived from a fixed SDK-relative path, never from a
    # request, archive ID or any other untrusted field. The SDK version keeps the
    # 3.13 and 3.13.5 upstream builds from colliding on one staged name.
    if relative == "bin/dartvm":
        return "libqfli_dartvm.so"
    sanitized = re.sub(r"[^A-Za-z0-9_]", "_", relative)
    return f"libqfli_dart_{sdk_version}_{sanitized}.so"


def artifact_asset_path(destination: str) -> str:
    """Return the APK member named by a contract ``source.assetPath``."""
    return "qfli-toolchain/" + destination


# Native file names the dynamic loader resolves, so they must keep the basename
# that a ``DT_NEEDED`` entry names. The VM is launched by absolute path and the
# driver opens ``libqfli_dartvm.so`` inside its own native directory.
PRESERVED_NATIVE_NAMES = frozenset({"libqfli_dartvm.so"})


def staged_native_name(relative: str, sdk_version: str, needed: set[str]) -> str:
    """Pick the staged name, refusing any rename the loader could not resolve.

    The loader resolves ``DT_NEEDED`` by file name, so a member whose basename is
    referenced must keep that basename. Any other member may take the versioned
    name that keeps two upstream builds from colliding.
    """
    basename = PurePosixPath(relative).name
    candidate = library_name(relative, sdk_version)
    if basename in needed:
        require(
            NATIVE_BASENAME.fullmatch(basename) is not None,
            f"{relative}: needed basename is not a safe lib*.so name",
        )
        require(
            relative != "bin/dartvm" or candidate == basename,
            f"{relative}: needed basename conflicts with the fixed VM name",
        )
        candidate = basename
    require(
        NATIVE_BASENAME.fullmatch(candidate) is not None,
        f"{relative}: staged native name is unsafe or too long",
    )
    require(
        candidate not in ANDROID_SYSTEM_LIBS and candidate != DRIVER_FILE,
        f"{relative}: staged native name conflicts with a system library or driver",
    )
    require(
        relative == "bin/dartvm" or candidate not in PRESERVED_NATIVE_NAMES,
        f"{relative}: staged native name conflicts with the fixed VM name",
    )
    return candidate


def data_row_path(relative: str) -> str:
    """Return the §4.1 ``path`` for an SDK-relative member: ``dart-sdk/<rel>``."""
    return "dart-sdk/" + relative


def collect_tree(root: Path, skip_suffixes: tuple[str, ...]) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix()):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            # extract_sdk never materializes a link, so one here is a defect.
            raise Blocked(f"{relative}: extracted tree still contains a link")
        if path.is_dir():
            continue
        require(path.is_file(), f"{relative}: extracted entry is not a regular file")
        if any(relative.endswith(suffix) for suffix in skip_suffixes):
            continue
        found.append((relative, path))
    return found


def read_abi_inputs(
    deb: Path, abi: str, lock: dict, stage: Path
) -> tuple[str, list[tuple[str, Path]], dict[str, str]]:
    """Extract into scratch and resolve input paths without writing any output."""
    sdk, resolved_links, package_root = extract_sdk(deb, abi, stage, lock)
    runtime = lock["runtime"]
    sdk_prefix = TERMUX_SDK_SUFFIX + "/"
    for name, target in resolved_links.items():
        if name.startswith(sdk_prefix):
            require(
                target.startswith(sdk_prefix),
                f"{abi}: SDK alias resolves outside the SDK root",
            )
    alias_for = {
        name[len(sdk_prefix):]: target[len(sdk_prefix):]
        for name, target in resolved_links.items()
        if name.startswith(sdk_prefix) and target.startswith(sdk_prefix)
    }
    for name in runtime["requiredFiles"]:
        if not (sdk / PurePosixPath(name)).is_file() and name not in alias_for:
            raise Blocked(f"{abi}: SDK lacks required file {name}")

    version_file = sdk / PurePosixPath(alias_for.get("version", "version"))
    require(version_file.is_file(), f"{abi}: SDK has no version file")
    version = version_file.read_text(encoding="utf-8").strip()
    require(version == runtime["sdkVersion"], f"{abi}: SDK version differs from the lock")

    entries = collect_tree(sdk, tuple(runtime["ignoredSuffixes"]))
    present = {relative for relative, _path in entries}
    for alias, target in sorted(alias_for.items()):
        require(alias not in present, f"{abi}: alias collides with a real file")
        entries.append((alias, package_root / PurePosixPath(sdk_prefix + target)))
    require(
        len({relative for relative, _path in entries}) == len(entries),
        f"{abi}: two members share one SDK-relative path",
    )

    return version, entries, alias_for


def preflight_materialized(
    abi_inputs: dict[str, tuple[str, list[tuple[str, Path]], dict[str, str]]],
    worker: dict[str, bytes],
    drivers: dict[str, tuple[bytes, dict]],
    notices: dict[str, bytes],
) -> dict[str, dict[str, int]]:
    """Bound each selected ABI plus common bytes before any output write.

    A resolved alias still consumes its own file and byte budget. Native SDK
    members and the optional driver count too; common worker/notices count once
    in each ABI's materialized tree, not once per package or once per target.
    """
    common = [*worker.values(), *notices.values()]
    for payload in common:
        require(len(payload) <= MAX_MEMBER_BYTES, "common file exceeds the single-file size bound")
    common_bytes = sum(len(payload) for payload in common)
    sizes: dict[str, dict[str, int]] = {}
    for abi in ABIS:
        entries = abi_inputs[abi][1]
        sizes[abi] = {}
        total = common_bytes
        count = len(common)
        for relative, path in entries:
            size = path.stat().st_size
            require(size <= MAX_MEMBER_BYTES, f"{abi}: {relative} exceeds the single-file size bound")
            sizes[abi][relative] = size
            total += size
            count += 1
        if abi in drivers:
            size = len(drivers[abi][0])
            require(size <= MAX_MEMBER_BYTES, f"{abi}: driver exceeds the single-file size bound")
            total += size
            count += 1
        require(total <= MAX_TOTAL_BYTES, f"{abi}: materialized bytes exceed the selected-ABI size bound")
        require(count <= MAX_MEMBERS, f"{abi}: materialized files exceed the selected-ABI count bound")
    return sizes


def stage_abi(
    inputs: tuple[str, list[tuple[str, Path]], dict[str, str]],
    abi: str,
    lock: dict,
    output: Path,
    sizes: dict[str, int],
    extra_needed: set[str] | None = None,
) -> dict:
    version, entries, alias_for = inputs
    runtime = lock["runtime"]
    native_dir = output / "jniLibs" / abi
    # One ABI root. A data row path is the SDK-relative member and is joined
    # here exactly once, so ``dart-sdk/`` appears once on disk and once in the
    # inventory row named by layout.dataRowPath.
    data_dir = output / "assets" / "qfli-toolchain" / "data" / abi
    native_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    native: list[dict] = []
    data: list[dict] = []
    aliases: list[dict] = []
    staged_names: set[str] = set()
    evidence_records: list[dict] = []
    # Payloads stay private to staging; evidence must be JSON-serializable.
    native_payloads: dict[str, bytes] = {}

    for relative, path in entries:
        payload = path.read_bytes()
        require(
            len(payload) == sizes[relative],
            f"{abi}: {relative} size changed after materialized preflight",
        )
        digest = sha256_bytes(payload)
        if payload[:4] == b"\x7fELF":
            try:
                _elf, kind, evidence = inspect_native(payload, abi)
            except Blocked as error:
                raise Blocked(
                    f"{error}; sdkPath={native_diagnostic_text(relative)}"
                ) from error
            native_payloads[relative] = payload
            evidence_records.append(
                {
                    "sdkPath": relative,
                    "size": len(payload),
                    "kind": kind,
                    "sha256": digest,
                    "evidence": evidence,
                }
            )
            continue
        # Resolve only the bytes, never the destination spelling. Each original
        # SDK path, including an alias, owns exactly one regular staged file.
        destination = data_row_path(relative)
        destination_path = data_dir.joinpath(*PurePosixPath(destination).parts)
        require(not destination_path.exists(), f"{abi}: duplicate data destination {destination}")
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        destination_path.write_bytes(payload)
        data.append(
            {
                "path": destination,
                "abi": abi,
                "size": len(payload),
                "sha256": digest,
                "source": {"assetPath": artifact_asset_path(f"data/{abi}/{destination}")},
            }
        )
        if relative in alias_for:
            aliases.append({"path": destination, "target": data_row_path(alias_for[relative])})

    # Keep safe loader-visible basenames, including dependencies of the driver.
    needed = {
        dependency
        for record in evidence_records
        for dependency in record["evidence"]["needed"]
    } | (extra_needed or set())
    for record in evidence_records:
        relative = record["sdkPath"]
        require(
            relative not in alias_for,
            f"{abi}: alias {relative} names a native file, which cannot be staged",
        )
        name = staged_native_name(relative, runtime["sdkVersion"], needed)
        if relative == "bin/dartvm":
            require(
                name == "libqfli_dartvm.so",
                f"{abi}: the VM must keep the name the driver opens",
            )
        require(name not in staged_names, f"{abi}: duplicate staged file name {name}")
        staged_names.add(name)
        (native_dir / name).write_bytes(native_payloads[relative])
        native.append(
            {
                "file": name,
                "abi": abi,
                "kind": record["kind"],
                "size": record["size"],
                "sha256": record["sha256"],
            }
        )
        record["file"] = name

    # The declared row path and the staged path are the same string for every
    # data row, so the host can place exactly what the inventory declares.
    abi_root = output / "assets" / "qfli-toolchain" / "data" / abi
    for row in data:
        staged = abi_root.joinpath(*PurePosixPath(row["path"]).parts)
        require(
            staged.is_file(),
            f"{abi}: declared data row {row['path']} has no staged file",
        )
        require(
            row["path"].startswith("dart-sdk/") and not row["path"].startswith("dart-sdk/dart-sdk/"),
            f"{abi}: data row {row['path']} is outside the single dart-sdk layer",
        )
    require(
        not (abi_root / "dart-sdk" / "dart-sdk").exists(),
        f"{abi}: the staged tree nests a second dart-sdk layer",
    )

    vm = next((item for item in evidence_records if item["sdkPath"] == "bin/dartvm"), None)
    require(vm is not None, f"{abi}: SDK has no bin/dartvm")
    require(vm["file"] == "libqfli_dartvm.so", f"{abi}: VM must stage as libqfli_dartvm.so")
    vm_record = next(item for item in native if item["file"] == "libqfli_dartvm.so")
    require(vm_record["kind"] == "pie", f"{abi}: VM is not a proven PIE")
    require(
        lock["runtime"]["layout"]["vmFile"] == "jniLibs/<abi>/libqfli_dartvm.so",
        "runtime lock vmFile must stay the staged VM location",
    )

    return {
        "abi": abi,
        "package": {
            "filename": lock["runtime"]["acquisition"]["packages"][abi]["filename"],
            "size": lock["runtime"]["acquisition"]["packages"][abi]["size"],
            "sha256": lock["runtime"]["acquisition"]["packages"][abi]["sha256"],
            "sizeVerified": True,
            "hashVerified": True,
        },
        "sdkVersion": version,
        "native": sorted(native, key=lambda item: item["file"]),
        "nativeEvidence": sorted(evidence_records, key=lambda item: item["file"]),
        "data": sorted(data, key=lambda item: item["path"]),
        "aliases": sorted(aliases, key=lambda item: item["path"]),
        "links": [],
        "vm": vm["file"],
    }


# --------------------------------------------------------------------------- #
# Worker
# --------------------------------------------------------------------------- #
def read_worker_inputs(app_dir: Path, lock: dict) -> dict[str, bytes]:
    """Validate and snapshot common worker bytes before materialized preflight."""
    worker = lock["worker"]
    payloads: dict[str, bytes] = {}
    for destination, source in sorted(worker["sources"].items()):
        source_path = app_dir / PurePosixPath(source)
        require(source_path.is_file(), f"worker source is missing: {source}")
        payload = source_path.read_bytes()
        require(len(payload) <= MAX_MEMBER_BYTES, f"{source}: worker source is too large")
        require(payload[:4] != b"\x7fELF", f"{source}: worker source is an ELF object")
        require(b"package:" not in payload, f"{source}: worker source needs pub resolution")
        require(
            destination == "worker/" + source,
            f"{source}: worker row must materialize at worker/<relative>",
        )
        require(destination not in payloads, f"{source}: worker row repeats")
        payloads[destination] = payload
    require(
        set(worker["relativeLayout"]) == set(payloads),
        "worker layout is incomplete",
    )
    return payloads


def stage_worker(output: Path, payloads: dict[str, bytes]) -> list[dict]:
    records: list[dict] = []
    for destination, payload in sorted(payloads.items()):
        target = output / "assets" / "qfli-toolchain" / PurePosixPath(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        records.append(
            {
                "path": destination,
                "abi": "common",
                "size": len(payload),
                "sha256": sha256_bytes(payload),
                "source": {"assetPath": artifact_asset_path(destination)},
            }
        )
    return records


def verify_no_elf_in_data(output: Path) -> None:
    """Native code belongs in jniLibs; reject any ELF that reached a data path."""
    data_root = output / "assets" / "qfli-toolchain"
    for path in sorted(data_root.rglob("*")):
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            magic = stream.read(4)
        require(
            magic != b"\x7fELF",
            f"{path.relative_to(output).as_posix()}: ELF file in a data path",
        )


# --------------------------------------------------------------------------- #
# Inventory
# --------------------------------------------------------------------------- #
def build_inventory(
    lock: dict, abis: list[dict], worker: list[dict], notices: list[dict] | None = None
) -> dict:
    runtime = lock["runtime"]
    acquisition = runtime["acquisition"]
    provenance = lock["provenance"]
    # §4.1 inventory rows, ready for ``assets.files`` in the installed manifest.
    # Only destinations the host can materialize are listed. The staged native
    # names are diagnostics; the VM keeps its ``jniLibs/<abi>/`` label.
    asset_files = [
        {
            "path": record["path"],
            "abi": record["abi"],
            "size": record["size"],
            "sha256": record["sha256"],
            "source": record["source"],
        }
        for record in (*worker, *(notices or []), *(row for abi in abis for row in abi["data"]))
    ]
    asset_files.sort(key=lambda item: (item["path"], item["abi"]))
    seen: set[tuple[str, str]] = set()
    for row in asset_files:
        key = (row["path"], row["abi"])
        require(key not in seen, f"duplicate asset row {row['path']} for {row['abi']}")
        seen.add(key)
    return {
        "schemaVersion": 1,
        "language": lock["language"],
        "applicationId": lock["applicationId"],
        "driver": lock["driver"],
        "runtime": {
            "engine": runtime["engine"],
            "sdkVersion": runtime["sdkVersion"],
            "source": runtime["source"],
            "layout": runtime["layout"],
            "env": runtime["env"],
            "argv": runtime["argv"],
            "acquisition": {
                "producer": acquisition["producer"],
                "recipeRepository": acquisition["recipeRepository"],
                "recipeCommit": acquisition["recipeCommit"],
                "recipePath": acquisition["recipePath"],
                "buildCommand": acquisition["buildCommand"],
                "buildFlags": acquisition["buildFlags"],
                "binaryProducer": acquisition["binaryProducer"],
            },
            "vmCompiledThisRun": False,
            # The formatted-document identity is an opaque token, not a path.
            # The driver maps worker stdout to json-diagnostics separately;
            # that output does not change the frozen worker artifact identity.
            "artifactId": runtime["layout"]["artifactId"],
            "provenance": {
                "classification": provenance["classification"],
                "releaseQualified": provenance["releaseQualified"],
                "emitsProducerNull": provenance["emitsProducerNull"],
                "statement": provenance["statement"],
                "notAComplianceClaim": provenance["notAComplianceClaim"],
            },
        },
        "abis": abis,
        "worker": {
            "entry": lock["worker"]["entry"],
            "relativeLayout": lock["worker"]["relativeLayout"],
            "imports": lock["worker"]["imports"],
            "packageResolution": lock["worker"]["packageResolution"],
            "artifact": lock["worker"]["artifact"],
            "maximumInputBytes": lock["worker"]["maximumInputBytes"],
            "maximumResponseBytes": lock["worker"]["maximumResponseBytes"],
            "files": sorted(worker, key=lambda item: item["path"]),
        },
        "manifestAssets": {
            "archives": [],
            "files": asset_files,
            "links": [],
        },
        "links": [],
    }


def write_json(path: Path, value: dict) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=False, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def write_checksums(output: Path, extra_excluded: tuple[str, ...] = ()) -> None:
    # ``SHA256SUMS`` cannot list itself. Every other staged file, including
    # ``runtime-inventory.json`` and any file the caller names, must be covered so
    # a later receipt or upload cannot drop it silently.
    excluded = {"SHA256SUMS", *extra_excluded}
    lines = []
    for path in sorted(output.rglob("*")):
        if not path.is_file() or path.relative_to(output).as_posix() in excluded:
            continue
        lines.append(f"{sha256_file(path)}  {path.relative_to(output).as_posix()}")
    require(
        any(line.endswith("  runtime-inventory.json") for line in lines),
        "SHA256SUMS must cover the runtime inventory",
    )
    (output / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def prepare(
    arm64_deb: Path,
    x64_deb: Path,
    app_dir: Path,
    output: Path,
    stage: Path,
    lock: dict | None = None,
    *,
    driver_root: Path | None = None,
) -> dict:
    lock = lock or load_lock()
    require(arm64_deb.is_file(), "arm64 Debian input is missing")
    require(x64_deb.is_file(), "x64 Debian input is missing")
    require(app_dir.is_dir(), "application directory is missing")
    if output.exists():
        require(
            not any(output.iterdir()),
            "output directory must be absent or empty",
        )
    output_root, scratch_root = output.resolve(), stage.resolve()
    require(
        not scratch_root.is_relative_to(output_root)
        and not output_root.is_relative_to(scratch_root),
        "scratch and output directories must not overlap",
    )
    drivers, notice_payloads = read_driver_inputs(driver_root, lock)
    worker_payloads = read_worker_inputs(app_dir, lock)
    stage.mkdir(parents=True, exist_ok=True)
    abi_inputs = {
        abi: read_abi_inputs(deb, abi, lock, stage)
        for abi, deb in zip(ABIS, (arm64_deb, x64_deb))
    }
    sizes = preflight_materialized(abi_inputs, worker_payloads, drivers, notice_payloads)
    output.mkdir(parents=True, exist_ok=True)

    abis = [
        stage_abi(
            abi_inputs[abi], abi, lock, output, sizes[abi],
            set(drivers[abi][1]["needed"]) if abi in drivers else set(),
        )
        for abi in ABIS
    ]
    notices = stage_drivers(output, abis, drivers, notice_payloads)
    for entry in abis:
        verify_native_dependencies(entry)
    worker = stage_worker(output, worker_payloads)
    verify_no_elf_in_data(output)
    inventory = build_inventory(lock, abis, worker, notices)
    write_json(output / "runtime-inventory.json", inventory)
    write_checksums(output)
    return inventory


def read_driver_inputs(
    driver_root: Path | None, lock: dict
) -> tuple[dict[str, tuple[bytes, dict]], dict[str, bytes]]:
    """Read both CMake install trees explicitly, never a previous staged output."""
    if driver_root is None:
        return {}, {}
    require(
        driver_root.is_dir() and not driver_root.is_symlink(),
        "driver root must be a regular directory",
    )
    drivers: dict[str, tuple[bytes, dict]] = {}
    notices: dict[str, bytes] = {}
    for abi in ABIS:
        abi_root = driver_root / abi
        notice_root = abi_root / "notices"
        for directory in (abi_root, notice_root):
            require(
                directory.is_dir() and not directory.is_symlink(),
                f"{abi}: driver install directory is missing or is a link",
            )
        payloads = {}
        for relative in (DRIVER_FILE, *(f"notices/{name}" for name in DRIVER_NOTICES)):
            path = abi_root / relative
            require(
                path.is_file() and not path.is_symlink(),
                f"{abi}: driver input {relative} is missing or is a link",
            )
            require(
                0 < path.stat().st_size <= MAX_MEMBER_BYTES,
                f"{abi}: driver input {relative} is empty or too large",
            )
            payloads[relative] = path.read_bytes()
        payload = payloads[DRIVER_FILE]
        _elf, kind, evidence = inspect_native(payload, abi)
        require(kind == lock["driver"]["kind"] == "pie", f"{abi}: driver is not a proven PIE")
        drivers[abi] = (payload, evidence)
        for name in DRIVER_NOTICES:
            payload = payloads[f"notices/{name}"]
            require(payload[:4] != b"\x7fELF", f"{abi}: driver notice {name} is an ELF object")
            if name in notices:
                require(notices[name] == payload, f"{name}: driver notices differ between ABIs")
            else:
                notices[name] = payload
    return drivers, notices


def stage_drivers(
    output: Path,
    abis: list[dict],
    drivers: dict[str, tuple[bytes, dict]],
    notices: dict[str, bytes],
) -> list[dict]:
    """Stage exact installed driver bytes and the byte-identical common notices."""
    for entry in abis:
        abi = entry["abi"]
        if abi not in drivers:
            continue
        payload, evidence = drivers[abi]
        target = output / "jniLibs" / abi / DRIVER_FILE
        require(not target.exists(), f"{abi}: driver collides with a runtime member")
        target.write_bytes(payload)
        row = {
            "file": DRIVER_FILE,
            "abi": abi,
            "kind": "pie",
            "size": len(payload),
            "sha256": sha256_bytes(payload),
        }
        entry["native"].append(row)
        entry["native"].sort(key=lambda item: item["file"])
        entry["nativeEvidence"].append({
            "file": DRIVER_FILE,
            "sourcePath": f"{abi}/{DRIVER_FILE}",
            "kind": "pie",
            "size": row["size"],
            "sha256": row["sha256"],
            "evidence": evidence,
        })
        entry["nativeEvidence"].sort(key=lambda item: item["file"])
    rows = []
    for name, payload in sorted(notices.items()):
        destination = "notices/" + name
        target = output / "assets" / "qfli-toolchain" / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        rows.append({
            "path": destination,
            "abi": "common",
            "size": len(payload),
            "sha256": sha256_bytes(payload),
            "source": {"assetPath": artifact_asset_path(destination)},
        })
    return rows


def verify_native_dependencies(entry: dict) -> None:
    """Resolve each DT_NEEDED against system libraries or actual staged names."""
    abi = entry["abi"]
    native = {row["file"]: row for row in entry["native"]}
    for record in entry["nativeEvidence"]:
        for dependency in record["evidence"]["needed"]:
            require(
                NATIVE_BASENAME.fullmatch(dependency) is not None,
                f"{abi}: {record['file']} has an unsafe dependency name",
            )
            if dependency in ANDROID_SYSTEM_LIBS:
                continue
            require(
                dependency in native,
                f"{abi}: {record['file']} depends on unknown library {dependency}",
            )
            require(
                native[dependency]["kind"] == "shared",
                f"{abi}: {record['file']} depends on a non-shared member {dependency}",
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm64-deb", required=True, type=Path)
    parser.add_argument("--x64-deb", required=True, type=Path)
    parser.add_argument("--app-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--stage-dir", type=Path)
    parser.add_argument("--driver-root", type=Path, help="CMake installs under ROOT/<abi>/ with notices/")
    args = parser.parse_args(argv)

    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("cloud-only: runtime preparation runs in GitHub Actions")

    stage = args.stage_dir or Path(tempfile.mkdtemp(prefix="qfli-json-runtime-"))
    try:
        inventory = prepare(
            args.arm64_deb, args.x64_deb, args.app_dir, args.output_dir, stage,
            driver_root=args.driver_root,
        )
    except Blocked as error:
        print(f"runtime-blocked: {error}", file=sys.stderr)
        return 2
    finally:
        if args.stage_dir is None:
            shutil.rmtree(stage, ignore_errors=True)

    for abi in inventory["abis"]:
        native = len(abi["native"])
        data = len(abi["data"])
        print(f"{abi['abi']}: {native} native files, {data} data files")
    print(f"Runtime inventory: {args.output_dir / 'runtime-inventory.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
