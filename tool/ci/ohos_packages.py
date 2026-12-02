"""Bounded, read-only checks for the unsigned JSON OHOS HAP/APP contract."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import struct
import zipfile

BUNDLE_NAME = "com.azurekiln.qfli.json"
MAX_PACKAGE = 1024 * 1024 * 1024
MAX_METADATA = 1024 * 1024
MAX_ENTRIES = 100000
SIGNING_MAGICS = (b"HAP Sig Block 42", b"<hap sign block>", b"APK Sig Block 42")
PINNED_FLUTTER_COMMIT = "adaf911c35c9136a7d18fc424d714c9ec7724e60"
OHOS_BUILD_OPTIONS = ("--release", "--target-platform", "ohos-arm64", "--no-pub", "--no-codesign")


def flutter_build_commands(executable):
    """Use Flutter's pinned HAP and APP drivers with identical build options."""
    return ([executable, "build", "hap", *OHOS_BUILD_OPTIONS],
            [executable, "build", "app", *OHOS_BUILD_OPTIONS])


class PackageError(ValueError):
    pass

def require(condition, message):
    if not condition:
        raise PackageError(message)


def file_sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def select_unsigned(roots, suffix, *, hap_anchor=None, source_root=None):
    """Allow post-assemble aliases only against the retained Flutter path/hash."""
    candidates = sorted({path.absolute() for root in roots if root.is_dir()
                         for path in root.rglob("*" + suffix)
                         if path.is_file() or path.is_symlink()})
    hashes = {}
    # Bound diagnostics and hashing if a build unexpectedly emits many outputs.
    for path in candidates[:32]:
        name = path.relative_to(source_root).as_posix() if source_root else path.as_posix()
        linked = path.is_symlink()
        size = path.stat().st_size if path.is_file() and not linked else None
        if size is not None:
            hashes[path] = file_sha(path)
        print("OHOS output candidate " + json.dumps({
            "path": name[:512], "bytes": size, "sha256": hashes.get(path),
            "linked": linked}, sort_keys=True), flush=True)
    require(len(candidates) <= 32, "oversized-ohos-output-inventory")
    require(candidates, f"missing-unsigned-{suffix[1:]}")
    require(not any(path.is_symlink() for path in candidates), "linked-ohos-output")
    require(not any(re.search(r"(?:^|[-_])signed\.(?:hap|app)$", path.name, re.I)
                    for path in candidates), "unexpected-signed-ohos-output")
    anchor = None
    if hap_anchor is not None:
        require(suffix == ".hap", "hap-anchor-requires-hap-selection")
        anchor, expected_hash = hap_anchor
        anchor = Path(anchor).absolute()
        require(anchor in candidates and anchor.name.endswith("-unsigned.hap") and
                isinstance(expected_hash, str) and re.fullmatch(r"[0-9a-f]{64}", expected_hash),
                "missing-flutter-hap-anchor")
        require(hashes[anchor] == expected_hash, "flutter-hap-anchor-drift")
    elif suffix == ".hap":
        require(all(path.name.endswith("-unsigned.hap") for path in candidates),
                "unexpected-hap-output-name")
    require(len(set(hashes.values())) == 1, f"ambiguous-unsigned-{suffix[1:]}")
    if anchor is not None:
        # Equal hashes bind every alias to these exact unsigned container bytes.
        inspect_hap(anchor)
    return anchor if anchor is not None else candidates[0]


def unsigned_zip(source):
    """Reject signed blocks as well as signing files; filenames are not proof."""
    if isinstance(source, Path):
        require(source.is_file() and not source.is_symlink(), "missing-ohos-package")
        require(0 < source.stat().st_size <= MAX_PACKAGE, "oversized-ohos-package")
        stream = source.open("rb")
    else:
        require(isinstance(source, bytes) and 0 < len(source) <= MAX_PACKAGE,
                "oversized-ohos-package")
        stream = io.BytesIO(source)
    try:
        stream.seek(0, 2)
        size = stream.tell()
        stream.seek(max(0, size - 65557))
        tail = stream.read()
        offset = tail.rfind(b"PK\x05\x06")
        require(offset >= 0 and len(tail) - offset >= 22, "invalid-ohos-zip-eocd")
        disk, cd_disk, disk_count, count, cd_size, cd_offset, comment = struct.unpack_from(
            "<4H2IH", tail, offset + 4)
        require(disk == cd_disk == 0 and disk_count == count and count < 65535,
                "unsupported-ohos-zip-layout")
        require(offset + 22 + comment == len(tail) and
                cd_offset + cd_size == size - len(tail) + offset,
                "unexpected-ohos-zip-trailer")
        if cd_offset >= 32:
            stream.seek(cd_offset - 32)
            footer = stream.read(32)
            require(not any(magic in footer for magic in SIGNING_MAGICS),
                    "signed-ohos-container")
        stream.seek(0)
        bundle = zipfile.ZipFile(stream)
        entries = bundle.infolist()
        require(0 < len(entries) <= MAX_ENTRIES, "oversized-ohos-inventory")
        require(min(item.header_offset for item in entries) == 0,
                "unexpected-ohos-zip-prefix")
        seen, total = set(), 0
        for item in entries:
            name = item.filename
            parts = PurePosixPath(name).parts
            require(name and "\\" not in name and ":" not in name and "\0" not in name and
                    not name.startswith("/") and ".." not in parts and
                    PurePosixPath(name).as_posix() == name.rstrip("/"), "unsafe-ohos-member")
            require(name.rstrip("/") not in seen, "duplicate-ohos-member")
            seen.add(name.rstrip("/"))
            require(not item.flag_bits & 1, "encrypted-ohos-member")
            require((item.external_attr >> 16) & 0o170000 != 0o120000,
                    "linked-ohos-member")
            total += item.file_size
            require(0 <= item.file_size <= MAX_PACKAGE and total <= 2 * MAX_PACKAGE,
                    "oversized-ohos-members")
            lower = name.lower()
            require(not lower.endswith((".p7b", ".p12", ".jks", ".keystore")) and
                    not re.search(r"(?:^|/)meta-inf/[^/]+\.(?:sf|rsa|dsa|ec)$", lower),
                    "signing-material-in-ohos-package")
        # Keep the backing stream alive for the caller's `with` block.
        bundle._ohos_source = stream
        return bundle
    except BaseException:
        stream.close()
        raise


def close_zip(bundle):
    bundle.close()
    bundle._ohos_source.close()


def metadata(bundle, name):
    require(name in bundle.namelist(), f"missing-ohos-{name}")
    item = bundle.getinfo(name)
    require(0 < item.file_size <= MAX_METADATA, "oversized-ohos-metadata")
    value = json.loads(bundle.read(item).decode("utf-8-sig"))
    require(isinstance(value, dict), "invalid-ohos-metadata")
    return value


def identity(app, packed=False):
    require(isinstance(app, dict), "invalid-ohos-app-identity")
    version = app.get("version") if packed else None
    if packed:
        require(isinstance(version, dict), "invalid-ohos-pack-version")
    code = version.get("code") if packed else app.get("versionCode")
    name = version.get("name") if packed else app.get("versionName")
    require(app.get("bundleName") == BUNDLE_NAME and type(code) is int and
            0 < code <= 2147483647 and isinstance(name, str) and name,
            "ohos-bundle-or-version-mismatch")
    return {"bundleName": BUNDLE_NAME, "versionCode": code, "versionName": name}


def inspect_hap(source):
    bundle = unsigned_zip(source)
    try:
        require(not any(name.lower().endswith((".hap", ".hsp", ".app"))
                        for name in bundle.namelist()), "nested-package-in-hap")
        module = metadata(bundle, "module.json")
        require(isinstance(module.get("module"), dict) and
                module["module"].get("name") == "entry", "ohos-entry-module-mismatch")
        result = identity(module.get("app"))
        if "pack.info" in bundle.namelist():
            pack = metadata(bundle, "pack.info")
            require(identity(pack.get("summary", {}).get("app"), packed=True) == result,
                    "ohos-hap-pack-identity-mismatch")
        return result
    finally:
        close_zip(bundle)


def app_payload(path):
    bundle = unsigned_zip(path)
    try:
        names = [item.filename for item in bundle.infolist() if not item.is_dir()]
        nested = [name for name in names if name.lower().endswith((".hap", ".hsp", ".app"))]
        require(len(nested) == 1 and nested[0].endswith(".hap") and
                "/" not in nested[0], "ambiguous-ohos-app-payload")
        name = nested[0]
        require(not re.search(r"(?:^|[-_])signed\.hap$", name, re.I),
                "signed-ohos-app-payload")
        pack = metadata(bundle, "pack.info")
        packed_identity = identity(pack.get("summary", {}).get("app"), packed=True)
        data = bundle.read(name)
        compiled_identity = inspect_hap(data)
        require(packed_identity == compiled_identity, "ohos-app-pack-identity-mismatch")
        return data, {"member": name, "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest(), "identity": compiled_identity}
    finally:
        close_zip(bundle)


def inspect_pair(paths):
    paths = [Path(path) for path in paths]
    require(len(paths) == 2 and len(set(paths)) == 2 and
            sorted(path.suffix for path in paths) == [".app", ".hap"],
            "ohos-requires-exactly-one-hap-and-app")
    hap = next(path for path in paths if path.suffix == ".hap")
    app = next(path for path in paths if path.suffix == ".app")
    compiled_identity = inspect_hap(hap)
    _, nested = app_payload(app)
    hap_hash = file_sha(hap)
    require(nested["identity"] == compiled_identity, "ohos-pair-identity-mismatch")
    require(nested["bytes"] == hap.stat().st_size and nested["sha256"] == hap_hash,
            "ohos-nested-hap-bytes-mismatch")
    return {"identity": compiled_identity, "signing": "unsigned",
            "hap": {"name": hap.name, "bytes": hap.stat().st_size, "sha256": hap_hash},
            "app": {"name": app.name, "bytes": app.stat().st_size, "sha256": file_sha(app)},
            "nestedHap": nested}


def validate_build_facts(facts, pair, commit, run_id, attempt):
    require(isinstance(facts, dict) and facts.get("packageBuilt") is True and
            facts.get("appCommit") == commit and facts.get("runId") == run_id and
            facts.get("runAttempt") == attempt and facts.get("ohosPackages") == pair and
            type(facts.get("appBuildExitCode")) is int and facts["appBuildExitCode"] == 0 and
            type(facts.get("buildExitCode")) is int and facts["buildExitCode"] == 0,
            "ohos-build-facts-mismatch")
    executable = facts.get("flutterExecutable")
    command, app_command = facts.get("command"), facts.get("appCommand")
    expected_hap, expected_app = flutter_build_commands(executable)
    anchor = facts.get("flutterHapAnchor")
    before, after = facts.get("profileSha256Before"), facts.get("profileSha256After")
    profile_paths = {"ohos/build-profile.json5", "ohos/entry/build-profile.json5"}
    require(isinstance(executable, str) and Path(executable).is_absolute() and
            Path(executable).name == "flutter" and
            facts.get("flutterCommit") == PINNED_FLUTTER_COMMIT and
            isinstance(command, list) and command == expected_hap and
            isinstance(app_command, list) and app_command == expected_app and
            isinstance(anchor, dict) and set(anchor) == {"path", "bytes", "sha256"} and
            isinstance(anchor.get("path"), str) and not Path(anchor["path"]).is_absolute() and
            ".." not in Path(anchor["path"]).parts and anchor["path"].endswith("-unsigned.hap") and
            type(anchor.get("bytes")) is int and anchor["bytes"] == pair["hap"]["bytes"] and
            anchor.get("sha256") == pair["hap"]["sha256"] == pair["nestedHap"]["sha256"] and
            isinstance(before, dict) and set(before) == profile_paths and after == before and
            all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                for value in before.values()) and
            facts.get("profileSha256") == before["ohos/build-profile.json5"],
            "ohos-assemble-app-provenance-missing")


def validate_native_evidence(evidence, pair, commit, run_id, attempt):
    require(isinstance(evidence, dict) and
            (evidence.get("repository"), evidence.get("target"), evidence.get("phase"),
             evidence.get("status"), evidence.get("appCommit"), evidence.get("runId"),
             evidence.get("runAttempt"), evidence.get("ohosPackages")) ==
            ("azurekiln2333/qflistudio-json", "ohos", "verify", "verified-packaging",
             commit, run_id, attempt, pair), "ohos-native-provenance-mismatch")
    packages = evidence.get("packages")
    require(isinstance(packages, list) and len(packages) == 2 and
            all(isinstance(row, dict) and isinstance(row.get("path"), str) for row in packages),
            "ohos-native-package-coverage-mismatch")
    rows = {Path(row["path"]).name: row for row in packages}
    expected = {pair[kind]["name"]: pair[kind]["sha256"] for kind in ("hap", "app")}
    require(len(rows) == 2 and set(rows) == set(expected) and
            all(rows[name].get("sha256") == digest for name, digest in expected.items()),
            "ohos-native-package-coverage-mismatch")
    hap = rows[pair["hap"]["name"]]
    app = rows[pair["app"]["name"]]
    nested = app.get("nestedPackage")
    require(app.get("nestedHap") == pair["nestedHap"] and isinstance(nested, dict) and
            all(nested.get(key) == hap.get(key) for key in
                ("bytes", "sha256", "architectures", "qfliGit", "caMembers",
                 "nativeInventory", "identity")),
            "ohos-native-nested-payload-mismatch")
