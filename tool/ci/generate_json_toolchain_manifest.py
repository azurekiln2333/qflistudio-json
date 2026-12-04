#!/usr/bin/env python3
"""Package Core's canonical capability output and generate the installed manifest.

The generator writes the two packaged documents:

* ``assets/qfli-toolchain/capabilities.json`` -- the complete schema-1
  dual-platform capability document.
* ``assets/qfli-toolchain/manifest.json`` -- the installed manifest that embeds
  that same capability document.

The accepted Core producer supplies the exact capability bytes and their
64-byte lowercase SHA-256 file, both without a trailing LF. Python independently
checks their canonical form, digest and agreement with the versioned
``toolchain/capabilities.json`` declaration. It copies the Core bytes unchanged
and embeds the same document in the installed manifest. Missing or invalid Core
outputs never fall back to Python capability production.

The staged runtime inventory comes from ``tool/ci/prepare_json_runtime.py``.
Nothing is inferred from a language name, file suffix, host tool or previous run.

Two exit states are deliberate and separate:

* ``source-claim`` -- the capability document claims the JSON actions the source
  implements, and the runtime inventory is internally consistent. This is a
  source statement, not an availability statement.
* ``package-candidate`` -- the same documents plus a caller-supplied
  ``--staging-receipt`` whose qualification marks the runtime as qualified for
  this run. Without that receipt the generator never writes
  ``releaseQualified: true``.

Runtime availability, execution on a device, parser parity and signing are never
written by this program. They are hosted gate results recorded elsewhere.

Typical hosted use::

    python tool/ci/generate_json_toolchain_manifest.py \
        --runtime-inventory "$RUNNER_TEMP/json-runtime/runtime-inventory.json" \
        --runtime-root "$RUNNER_TEMP/json-runtime" \
        --core-capabilities "$RUNNER_TEMP/json-runtime/core-capabilities/capabilities.json" \
        --core-capabilities-sha256 "$RUNNER_TEMP/json-runtime/core-capabilities/capabilities.sha256" \
        --version 1.0.0 --assets-version 1.0.0 --revision 1 \
        --output "$RUNNER_TEMP/json-runtime/assets/qfli-toolchain" \
        --report "$RUNNER_TEMP/json-toolchain-manifest-report.json"

Exit codes: 0 written, 1 rejected input, 2 unusable invocation or environment,
3 unexpected internal failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import package_json_toolchain as inspector  # noqa: E402

CAPABILITIES_SOURCE = Path(__file__).resolve().parents[2] / "toolchain" / "capabilities.json"
APPLICATION_ID = "com.azurekiln.qfli.json.toolchain"
ABIS = ("arm64-v8a", "x86_64")
DRIVER_FILE = "libqfli_toolchain.so"
DRIVER_KIND = "pie"
VM_FILE = "libqfli_dartvm.so"
PROTOCOL = "qfli-toolchain/1"
LANGUAGE = "json"
MANIFEST_NAME = "manifest.json"
CAPABILITIES_NAME = "capabilities.json"
ASSET_ROOT = "qfli-toolchain/"
WORKER_ROWS = (
    "worker/toolchain/json_worker.dart",
    "worker/lib/json/json_toolchain_adapter.dart",
    "worker/lib/json/json_workbench.dart",
)
REQUIRED_NOTICE_PATHS = (
    "notices/PicoSHA2-LICENSE",
    "notices/nlohmann-json-LICENSE.MIT",
)
SDK_ROOT = "assets/qfli-toolchain/data/{abi}/dart-sdk/"
# Use the inspector's frozen host ceilings without duplicating their values.
HOST_LIMITS = {name: high for name, (_low, high) in inspector.LIMIT_BOUNDS.items()}

def read_bounded_regular_bytes(path: Path, what: str, limit: int) -> bytes:
    """Read a bounded regular input, without accepting a symbolic-link leaf."""
    try:
        info = path.lstat()
    except FileNotFoundError as error:
        raise inspector.Rejected(f"the {what} is missing") from error
    inspector.require(stat.S_ISREG(info.st_mode), f"the {what} is not a regular file")
    inspector.require(info.st_size <= limit, f"the {what} exceeds its byte limit")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    inspector.require(len(raw) <= limit, f"the {what} exceeds its byte limit")
    return raw


def load_capabilities() -> dict:
    """Independently validate the sole versioned capability declaration."""
    raw = read_bounded_regular_bytes(
        CAPABILITIES_SOURCE, "versioned capability source", inspector.CANONICAL_LIMIT,
    )
    document = inspector.parse_strict_json(
        raw,
        inspector.CANONICAL_LIMIT,
        "versioned capability source",
    )
    inspector.require(
        inspector.canonical_json(document) == raw,
        "the versioned capability source is not canonical JSON",
    )
    return inspector.validate_capabilities(document)


def build_capabilities(revision: int | None = None) -> dict:
    """Load the versioned capability source and optionally check its revision."""
    document = load_capabilities()
    if revision is not None:
        inspector.require(
            1 <= revision <= inspector.REVISION_MAX,
            "the expected capability revision is out of range",
        )
        inspector.require(
            revision == document["revision"],
            "the expected revision differs from the versioned capability source",
        )
    return document


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_core_capabilities(
    capabilities_path: Path,
    digest_path: Path,
    revision: int,
) -> tuple[dict, bytes, str]:
    """Check Core's actual outputs, preserving their bytes as package authority."""
    expected = build_capabilities(revision)
    raw = read_bounded_regular_bytes(
        capabilities_path, "Core capability output", inspector.CANONICAL_LIMIT,
    )
    digest_bytes = read_bounded_regular_bytes(digest_path, "Core capability digest", 64)
    inspector.require(
        re.fullmatch(rb"[0-9a-f]{64}", digest_bytes) is not None,
        "the Core capability digest must be exactly 64 lowercase hexadecimal bytes without LF",
    )
    digest = digest_bytes.decode("ascii")
    inspector.require(
        sha256_bytes(raw) == digest,
        "the Core capability digest differs from its bytes",
    )
    document = inspector.validate_capabilities(inspector.parse_strict_json(
        raw, inspector.CANONICAL_LIMIT, "Core capability output",
    ))
    inspector.require(
        inspector.canonical_json(document) == raw,
        "the Core capability output is not canonical JSON without LF",
    )
    inspector.require(
        document == expected,
        "the Core capability output differs from the versioned capability source",
    )
    return document, raw, digest


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical(document: object) -> bytes:
    return inspector.canonical_json(document)


def read_json(path: Path, what: str, limit: int) -> dict:
    inspector.require(path.is_file(), f"the {what} is missing")
    def reject_constant(value: str) -> object:
        raise inspector.Rejected(f"the {what} carries the non-finite token {value}")

    document = json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_no_duplicate_keys(what),
        parse_constant=reject_constant,
    )
    inspector.require(isinstance(document, dict), f"the {what} is not an object")
    inspector.require(len(path.read_bytes()) <= limit, f"the {what} exceeds its byte limit")
    return document


def _no_duplicate_keys(what: str):
    def hook(pairs: list[tuple[str, object]]) -> dict:
        result: dict[str, object] = {}
        for key, value in pairs:
            inspector.require(key not in result, f"the {what} repeats the key {key}")
            result[key] = value
        return result

    return hook


def explicit(value: object, what: str) -> object:
    """Reject a null, missing or invented placeholder value."""
    inspector.require(value is not None, f"{what} is null")
    if isinstance(value, str):
        inspector.require(value != "", f"{what} is empty")
        inspector.require(
            value.lower() not in {"unknown", "tbd", "todo", "placeholder", "n/a", "none?"},
            f"{what} is a placeholder",
        )
    return value


def runtime_native_rows(inventory: dict, runtime_root: Path) -> list[dict]:
    """Build the two-ABI native inventory from the actual staged trees."""
    rows: list[dict] = []
    abis = inventory.get("abis")
    inspector.require(isinstance(abis, list) and len(abis) == 2, "the runtime inventory must carry both ABIs")
    inspector.require([entry.get("abi") for entry in abis] == list(ABIS), "the runtime inventory ABI order differs")
    for entry in abis:
        abi = explicit(entry.get("abi"), "a runtime ABI")
        files = entry.get("native")
        inspector.require(isinstance(files, list) and files, f"runtime ABI {abi} has no native inventory")
        directory = runtime_root / "jniLibs" / abi
        inspector.require(directory.is_dir(), f"the staged jniLibs/{abi} tree is missing")
        present = sorted(path.name for path in directory.iterdir() if path.is_file())
        declared = sorted(explicit(row.get("file"), "a native file name") for row in files)
        inspector.require(present == declared, f"the staged jniLibs/{abi} tree differs from its inventory")
        for row in files:
            name = row["file"]
            kind = explicit(row.get("kind"), f"native kind for {abi}/{name}")
            inspector.require(kind in ("pie", "shared"), f"{abi}/{name} is inventoried as {kind}")
            payload = (directory / name).read_bytes()
            recorded = row.get("sha256")
            inspector.require(
                row.get("size") == len(payload),
                f"{abi}/{name} size differs from the recorded size",
            )
            inspector.require(
                recorded == sha256_bytes(payload),
                f"{abi}/{name} bytes differ from the recorded digest",
            )
            rows.append(
                {
                    "file": name,
                    "abi": abi,
                    "kind": kind,
                    "size": len(payload),
                    "sha256": recorded,
                }
            )
    for abi in ABIS:
        driver = [row for row in rows if row["abi"] == abi and row["file"] == DRIVER_FILE]
        inspector.require(len(driver) == 1 and driver[0]["kind"] == DRIVER_KIND, f"{abi} lacks the pie driver")
        vm = [row for row in rows if row["abi"] == abi and row["file"] == VM_FILE]
        inspector.require(len(vm) == 1 and vm[0]["kind"] == DRIVER_KIND, f"{abi} lacks the pie VM record")
    return rows


def asset_rows(inventory: dict, runtime_root: Path) -> list[dict]:
    """Build the declared asset inventory from the actual staged bytes."""
    assets = runtime_root / "assets" / "qfli-toolchain"
    inspector.require(assets.is_dir(), "the staged toolchain asset directory is missing")
    declared: list[dict] = []

    worker = inventory.get("worker")
    inspector.require(isinstance(worker, dict), "the runtime inventory lacks worker facts")
    files = worker.get("files")
    inspector.require(isinstance(files, list) and files, "the runtime inventory lacks worker files")
    worker_paths = sorted(explicit(row.get("path"), "a worker file path") for row in files)
    inspector.require(sorted(WORKER_ROWS) == worker_paths, "the worker layout differs from the frozen relative layout")
    for row in files:
        path = row["path"]
        on_disk = assets / path
        inspector.require(on_disk.is_file(), f"the staged worker member {path} is missing")
        payload = on_disk.read_bytes()
        inspector.require(row.get("size") == len(payload), f"the worker member {path} size differs from its record")
        inspector.require(row.get("sha256") == sha256_bytes(payload), f"the worker member {path} differs from its digest")
        declared.append(
            {
                "path": path,
                "size": len(payload),
                "sha256": row["sha256"],
                "abi": "common",
                "source": {"assetPath": ASSET_ROOT + path},
            }
        )

    manifest_assets = inventory.get("manifestAssets")
    inspector.require(isinstance(manifest_assets, dict), "the runtime inventory lacks manifestAssets")
    manifest_files = manifest_assets.get("files")
    inspector.require(isinstance(manifest_files, list), "the runtime inventory lacks manifest asset files")
    seen: set[tuple[str, str]] = set()
    notice_rows: dict[str, dict] = {}
    manifest_worker_paths: set[str] = set()
    for item in manifest_files:
        row = inspector.closed_object(
            item,
            {"path", "abi", "size", "sha256", "source"},
            "runtime manifest asset record",
        )
        path = explicit(row.get("path"), "a manifest asset path")
        abi = explicit(row.get("abi"), "a manifest asset ABI")
        inspector.require(abi in (*ABIS, "common"), f"manifest asset {path} names an unsupported ABI")
        inspector.require(
            isinstance(row.get("size"), int) and not isinstance(row.get("size"), bool) and row["size"] >= 0,
            f"manifest asset {path} has an invalid size",
        )
        inspector.require(
            isinstance(row.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) is not None,
            f"manifest asset {path} has an invalid digest",
        )
        key = (path, abi)
        inspector.require(key not in seen, f"manifest asset {path} repeats for {abi}")
        seen.add(key)
        source = inspector.closed_object(row.get("source"), {"assetPath"}, f"manifest asset {path} source")
        asset_path = explicit(source.get("assetPath"), f"manifest asset {path} source path")

        if path in WORKER_ROWS:
            inspector.require(abi == "common", f"worker asset {path} must be common")
            inspector.require(asset_path == ASSET_ROOT + path, f"worker asset {path} has an unexpected source")
            worker_row = next((candidate for candidate in files if candidate.get("path") == path), None)
            inspector.require(worker_row is not None, f"manifest worker asset {path} is absent from worker facts")
            inspector.require(row["size"] == worker_row["size"], f"worker asset {path} size differs from worker facts")
            inspector.require(row["sha256"] == worker_row["sha256"], f"worker asset {path} digest differs from worker facts")
            manifest_worker_paths.add(path)
            continue

        if path in REQUIRED_NOTICE_PATHS:
            inspector.require(abi == "common", f"dependency notice {path} must be common")
            inspector.require(asset_path == ASSET_ROOT + path, f"dependency notice {path} has an unexpected source")
            on_disk = assets / path
            inspector.require(on_disk.is_file(), f"the staged dependency notice {path} is missing")
            payload = on_disk.read_bytes()
            inspector.require(len(payload) == row["size"], f"dependency notice {path} size differs from its record")
            inspector.require(sha256_bytes(payload) == row["sha256"], f"dependency notice {path} differs from its digest")
            notice_rows[path] = row
            declared.append(
                {
                    "path": path,
                    "size": len(payload),
                    "sha256": row["sha256"],
                    "abi": "common",
                    "source": {"assetPath": asset_path},
                }
            )
            continue

        inspector.require(abi in ABIS, f"runtime asset {path} is outside the ABI data layout")
        inspector.require(path.startswith("dart-sdk/"), f"the data file {path} is outside dart-sdk/")
        inspector.require(
            asset_path == ASSET_ROOT + f"data/{abi}/{path}",
            f"the data file {path} names an unexpected asset path",
        )
        on_disk = assets / "data" / abi / path
        inspector.require(on_disk.is_file(), f"the staged data member {path} for {abi} is missing")
        payload = on_disk.read_bytes()
        inspector.require(sha256_bytes(payload) == row["sha256"], f"the data member {path} differs from its digest")
        inspector.require(len(payload) == row["size"], f"the data member {path} size differs from its record")
        declared.append(
            {
                "path": path,
                "size": len(payload),
                "sha256": row["sha256"],
                "abi": abi,
                "source": {"assetPath": asset_path},
            }
        )

    inspector.require(
        manifest_worker_paths == set(WORKER_ROWS),
        "the runtime manifest asset inventory omits or adds worker files",
    )
    inspector.require(
        set(notice_rows) == set(REQUIRED_NOTICE_PATHS),
        "the runtime manifest asset inventory omits or adds dependency notices",
    )
    links = manifest_assets.get("links")
    inspector.require(links in ([], None) or links == [], "the staged runtime declares layout links")
    inspector.require(declared, "the staged runtime declares no assets")
    return declared


def build_manifest(
    capabilities: dict,
    native: list[dict],
    assets: list[dict],
    version: str,
    assets_version: str,
) -> dict:
    android = capabilities["platforms"]["android"]
    manifest = {
        "schema": 1,
        "platform": "android",
        "packageName": APPLICATION_ID,
        "languages": capabilities["languages"],
        "toolchainVersion": version,
        "capabilities": capabilities,
        "actions": [item["action"] for item in android["actions"]],
        "commands": {name: entry["file"] for name, entry in android["commands"].items()},
        "driver": {"file": DRIVER_FILE, "kind": DRIVER_KIND},
        "nativeFiles": native,
        "assets": {
            "version": assets_version,
            "archives": [],
            "files": sorted(assets, key=lambda row: (row["path"], row["abi"], row["source"]["assetPath"])),
            "links": [],
        },
        "limits": dict(HOST_LIMITS),
    }
    inspector.validate_manifest(
        manifest,
        {
            "version": version,
            "longVersionCode": "1",
            "abis": list(ABIS),
            "runtimeRoot": Path("."),
        },
    )
    return manifest


def qualification(receipt_path: Path | None, inventory: dict) -> dict:
    """Decide the claim level. A missing receipt never becomes a candidate."""
    inventory_runtime = inventory.get("runtime")
    inspector.require(isinstance(inventory_runtime, dict), "the runtime inventory lacks runtime facts")
    compiled = inventory_runtime.get("vmCompiledThisRun")
    base = {
        "sourceClaim": True,
        "runtimeAvailability": False,
        "releaseQualified": False,
        "vmCompiledThisRun": compiled is True,
        "executionEvidence": False,
        "parserParity": False,
        "releaseSigning": False,
        "claim": (
            "Source statement: the declared actions are implemented in this repository "
            "and are reachable through the packaged PIE driver. It is not an availability, "
            "execution, parity or signing claim."
        ),
    }
    if receipt_path is None:
        base["packageCandidate"] = False
        base["qualification"] = "source-claim"
        return base
    receipt = read_json(receipt_path, "staging receipt", 16 * 1024 * 1024)
    mark = receipt.get("qualification")
    inspector.require(isinstance(mark, dict), "the staging receipt carries no qualification object")
    inspector.require(
        mark.get("availability") == "qualified",
        "the staging receipt does not qualify the runtime for this run",
    )
    inspector.require(mark.get("producerNullSatisfied") is True, "the staging receipt does not satisfy producer null")
    base.update(
        {
            "packageCandidate": True,
            "qualification": "package-candidate",
            "stagingReceiptSha256": sha256_file(receipt_path),
            "stagingRunId": receipt.get("runId"),
            "stagingRunAttempt": receipt.get("runAttempt"),
            "stagingCommit": receipt.get("commit"),
        }
    )
    return base


def generate(
    inventory_path: Path,
    runtime_root: Path,
    version: str,
    assets_version: str,
    revision: int,
    output: Path,
    receipt_path: Path | None,
    *,
    core_capabilities: Path,
    core_capabilities_sha256: Path,
) -> dict:
    inspector.require(
        re.fullmatch(r"[0-9][A-Za-z0-9._-]{0,63}", version) is not None,
        "the declared version is not a release token",
    )
    inspector.require(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", assets_version) is not None,
        "the declared assets version is not a token",
    )
    inspector.require(runtime_root.is_dir(), "the staged runtime root is missing")
    inventory = read_json(inventory_path, "runtime inventory", 64 * 1024 * 1024)
    inspector.require(inventory.get("language") == LANGUAGE, "the runtime inventory names a different language")
    inspector.require(inventory.get("applicationId") == APPLICATION_ID, "the runtime inventory names a different application id")
    driver = inventory.get("driver")
    inspector.require(isinstance(driver, dict) and driver.get("file") == DRIVER_FILE, "the runtime inventory names a different driver")
    capabilities, capability_bytes, capability_digest = load_core_capabilities(
        core_capabilities, core_capabilities_sha256, revision,
    )
    android_actions = capabilities["platforms"]["android"]["actions"]
    action_names = [row["action"] for row in android_actions]
    inspector.require(
        action_names == ["validate", "format"],
        "the JSON Android profile must declare validate then format",
    )
    native = runtime_native_rows(inventory, runtime_root)
    assets = asset_rows(inventory, runtime_root)
    inspector.require(
        set(REQUIRED_NOTICE_PATHS) <= {row["path"] for row in assets if row["abi"] == "common"},
        "a manifest requires both verified dependency notices",
    )
    manifest = build_manifest(capabilities, native, assets, version, assets_version)
    mark = qualification(receipt_path, inventory)

    manifest_bytes = canonical(manifest)
    inspector.require(
        canonical(manifest["capabilities"]) == capability_bytes,
        "the installed manifest does not embed the canonical capability document",
    )
    inspector.require(len(capability_bytes) <= inspector.CANONICAL_LIMIT, "the capability document exceeds 16 KiB")
    inspector.require(len(manifest_bytes) <= inspector.MANIFEST_LIMIT, "the installed manifest exceeds 32 MiB")

    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
        (output / CAPABILITIES_NAME).write_bytes(capability_bytes)
        (output / MANIFEST_NAME).write_bytes(manifest_bytes)

    report = {
        "schema": 1,
        "reportType": "qfli-json-toolchain-manifest-report",
        "status": "manifest-written" if output is not None else "manifest-validated",
        **mark,
        "capabilities": {
            "sha256": capability_digest,
            "bytes": len(capability_bytes),
            "revision": capabilities["revision"],
            "androidActions": [item["action"] for item in capabilities["platforms"]["android"]["actions"]],
            "ohosActions": [item["action"] for item in capabilities["platforms"]["ohos"]["actions"]],
            "ohosDelivery": capabilities["platforms"]["ohos"]["delivery"],
        },
        "manifest": {
            "sha256": sha256_bytes(manifest_bytes),
            "bytes": len(manifest_bytes),
            "packageName": manifest["packageName"],
            "toolchainVersion": manifest["toolchainVersion"],
            "assetsVersion": manifest["assets"]["version"],
            "actions": manifest["actions"],
            "commands": manifest["commands"],
            "driver": manifest["driver"],
            "nativeByAbi": {
                abi: sorted(row["file"] for row in native if row["abi"] == abi) for abi in ABIS
            },
            "assetFiles": len(manifest["assets"]["files"]),
        },
        "runtime": {
            "engine": inventory["runtime"].get("engine"),
            "sdkVersion": inventory["runtime"].get("sdkVersion"),
            "acquisitionProducer": (inventory["runtime"].get("acquisition") or {}).get("producer"),
            "vmCompiledThisRun": inventory["runtime"].get("vmCompiledThisRun") is True,
        },
    }
    return report


def guard_output_path(path: Path, what: str) -> Path:
    resolved = path.resolve()
    repository = Path(__file__).resolve().parents[2]
    inspector.require(
        not resolved.is_relative_to(repository),
        f"the {what} must be written outside the repository work tree",
    )
    inspector.require(not path.is_symlink(), f"the {what} path must not be a symbolic link")
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runtime-inventory", required=True, type=Path)
    parser.add_argument("--runtime-root", required=True, type=Path)
    parser.add_argument(
        "--core-capabilities", required=True, type=Path,
        help="exact canonical capability bytes emitted by the accepted Core producer",
    )
    parser.add_argument(
        "--core-capabilities-sha256", required=True, type=Path,
        help="Core's exact 64-byte lowercase hexadecimal digest file without LF",
    )
    parser.add_argument("--version", required=True)
    parser.add_argument("--assets-version", required=True)
    parser.add_argument(
        "--revision",
        required=True,
        type=int,
        help="must match the revision in toolchain/capabilities.json",
    )
    parser.add_argument("--output", type=Path, help="write manifest.json and capabilities.json here")
    parser.add_argument("--staging-receipt", type=Path, help="qualifying run-bound staging receipt")
    parser.add_argument("--report", type=Path, help="write the JSON report here instead of stdout")
    args = parser.parse_args(argv)

    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("manifest-unusable: generation runs on GitHub Actions", file=sys.stderr)
        return 2
    try:
        if args.output is not None:
            guard_output_path(args.output, "asset output directory")
        if args.report is not None:
            guard_output_path(args.report, "manifest report")
        report = generate(
            args.runtime_inventory,
            args.runtime_root,
            args.version,
            args.assets_version,
            args.revision,
            args.output,
            args.staging_receipt,
            core_capabilities=args.core_capabilities,
            core_capabilities_sha256=args.core_capabilities_sha256,
        )
    except inspector.Rejected as error:
        print(f"manifest-blocked: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"manifest-unusable: {type(error).__name__}", file=sys.stderr)
        return 2

    encoded = json.dumps(report, indent=2, sort_keys=False, ensure_ascii=False) + "\n"
    if args.report is None:
        sys.stdout.write(encoded)
    else:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(encoded, encoding="utf-8", newline="\n")
    print(
        f"manifest-{report['status']}: capabilities {report['capabilities']['sha256']} "
        f"manifest {report['manifest']['sha256']} qualification {report['qualification']}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as error:  # pragma: no cover - defensive boundary
        print(f"manifest-internal: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(3) from error
