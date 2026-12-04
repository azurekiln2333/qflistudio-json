#!/usr/bin/env python3
"""Write the run-bound staging receipt for the prepared JSON runtime.

Records where the bytes came from, what was verified, and the exact run and
attempt that produced them. It deliberately states that the VM was not compiled
in this run, so the release gate cannot read this receipt as `producer: null`
evidence.

Run this module after all driver, notice, worker, runtime and generated-document
bytes are final. It writes the receipt and regenerates ``SHA256SUMS`` last. The
receipt's file inventory excludes itself and the sums to avoid self-reference;
the final sums cover the receipt and every other staged file except the sums.
The caller must not run ``sha256sum --check`` before this step.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys

import prepare_json_runtime as runtime

WORKFLOW = ".github/workflows/json-toolchain-runtime.yml"
RECEIPT_NAME = "staging-receipt.json"
SUMS_NAME = "SHA256SUMS"
# ``SHA256SUMS`` cannot cover itself, and nothing else is excluded. The receipt
# is covered, and so is every generated document.
EXCLUDED = {SUMS_NAME}
RUNTIME_KEYS = (
    "engine",
    "sdkVersion",
    "source",
    "layout",
    "env",
    "argv",
    "acquisition",
    "vmCompiledThisRun",
    "artifactId",
    "provenance",
)
ABI_KEYS = ("abi", "package", "sdkVersion", "vm", "native", "nativeEvidence", "data", "aliases", "links")
WORKER_KEYS = (
    "entry",
    "relativeLayout",
    "imports",
    "packageResolution",
    "artifact",
    "maximumInputBytes",
    "maximumResponseBytes",
    "files",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit("staging-receipt-blocked: " + message)


def staged_file(output: Path, relative: str) -> Path:
    require(
        isinstance(relative, str) and bool(relative)
        and "\\" not in relative and ":" not in relative and "\x00" not in relative
        and all(part not in ("", ".", "..") for part in relative.split("/")),
        "inventory file path is unsafe",
    )
    path = output
    require(not path.is_symlink(), "staged output root is a link")
    for part in PurePosixPath(relative).parts:
        path = path / part
        require(not path.is_symlink(), f"inventoried file path is a link: {relative}")
    require(path.is_file(), f"inventoried file is missing: {relative}")
    return path


def verify_file_row(output: Path, relative: str, row: dict) -> Path:
    path = staged_file(output, relative)
    require(
        type(row.get("size")) is int and row["size"] == path.stat().st_size
        and row.get("sha256") == sha256_file(path),
        f"inventoried file bytes differ: {relative}",
    )
    return path


def read_inventory(output: Path) -> dict:
    path = staged_file(output, "runtime-inventory.json")
    return json.loads(path.read_text(encoding="utf-8"))


def verify_inventory(output: Path, inventory: dict) -> None:
    """Reject stale rows instead of copying them beside newly hashed files."""
    abis = inventory["abis"]
    require([entry["abi"] for entry in abis] == list(runtime.ABIS), "inventory ABI set differs")
    for entry in abis:
        abi = entry["abi"]
        native = {row["file"]: row for row in entry["native"]}
        evidence = {row["file"]: row for row in entry["nativeEvidence"]}
        require(
            len(native) == len(entry["native"]) == len(entry["nativeEvidence"])
            and set(native) == set(evidence),
            f"{abi}: native and evidence file sets differ",
        )
        directory = output / "jniLibs" / abi
        require(
            directory.is_dir()
            and {path.name for path in directory.iterdir()} == set(native),
            f"{abi}: staged native file set differs",
        )
        for name, row in native.items():
            require(runtime.NATIVE_BASENAME.fullmatch(name) is not None, "native file name is unsafe")
            require(row["abi"] == abi, f"{abi}: native row ABI differs")
            relative = f"jniLibs/{abi}/{name}"
            path = verify_file_row(output, relative, row)
            record = evidence[name]
            verify_file_row(output, relative, record)
            try:
                _elf, kind, facts = runtime.inspect_native(path.read_bytes(), abi)
            except runtime.Blocked as error:
                raise SystemExit(f"staging-receipt-blocked: {relative}: {error}") from error
            require(
                row["kind"] == record["kind"] == kind and record["evidence"] == facts,
                f"{relative}: native evidence differs from staged ELF",
            )

    def verify_asset(row: dict) -> None:
        abi, relative = row["abi"], row["path"]
        # Validate the destination spelling even though only its asset source
        # is opened here. Sources must match the producer's exact layout.
        require(
            isinstance(relative, str) and bool(relative)
            and "\\" not in relative and ":" not in relative and "\x00" not in relative
            and all(part not in ("", ".", "..") for part in relative.split("/")),
            "asset destination path is unsafe",
        )
        if abi == "common":
            require(relative.startswith(("worker/", "notices/")), "common asset path differs")
            source = "qfli-toolchain/" + relative
        else:
            require(abi in runtime.ABIS and relative.startswith("dart-sdk/"), "ABI asset path differs")
            source = f"qfli-toolchain/data/{abi}/{relative}"
        require(row["source"] == {"assetPath": source}, f"asset source differs: {relative}")
        verify_file_row(output, "assets/" + source, row)

    manifest_rows = inventory["manifestAssets"]["files"]
    manifest = {(row["abi"], row["path"]): row for row in manifest_rows}
    require(len(manifest) == len(manifest_rows), "manifest asset rows repeat a path")
    for row in manifest_rows:
        verify_asset(row)
    for entry in abis:
        for row in entry["data"]:
            require(row["abi"] == entry["abi"], "SDK data row ABI differs")
            verify_asset(row)
            require(manifest.get((row["abi"], row["path"])) == row, "SDK data and manifest rows differ")
    worker = inventory["worker"]
    require(
        sorted(row["path"] for row in worker["files"]) == sorted(worker["relativeLayout"]),
        "worker file set differs from its layout",
    )
    for row in worker["files"]:
        require(row["abi"] == "common" and row["path"].startswith("worker/"), "worker path differs")
        verify_asset(row)
        require(manifest.get(("common", row["path"])) == row, "worker and manifest rows differ")


def build_receipt(output: Path, environ: dict[str, str]) -> dict:
    inventory = read_inventory(output)

    # Fail closed on a non-compliant marking instead of copying a claim forward.
    provenance = inventory.get("runtime", {}).get("provenance") or {}
    if (
        provenance.get("classification") != "acquired-preserved-binary"
        or provenance.get("releaseQualified") is not False
        or provenance.get("emitsProducerNull") is not False
    ):
        raise SystemExit(
            "staging-receipt-blocked: the inventory marks a build or a release qualification"
        )

    missing = [
        key
        for key in (
            "GITHUB_REPOSITORY",
            "GITHUB_SHA",
            "GITHUB_REF",
            "GITHUB_RUN_ID",
            "GITHUB_RUN_ATTEMPT",
            "GITHUB_SERVER_URL",
        )
        if not environ.get(key)
    ]
    if missing:
        raise SystemExit(f"staging-receipt-blocked: missing run identity {missing}")

    verify_inventory(output, inventory)
    files = [
        {
            "path": path.relative_to(output).as_posix(),
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        for path in sorted(output.rglob("*"))
        if path.is_file() and path.relative_to(output).as_posix() not in (EXCLUDED | {RECEIPT_NAME})
    ]
    if not files:
        raise SystemExit("staging-receipt-blocked: no staged files")

    repository = environ["GITHUB_REPOSITORY"]
    base = f'{environ["GITHUB_SERVER_URL"]}/{repository}'
    return {
        "schemaVersion": 1,
        "repository": repository,
        "workflow": WORKFLOW,
        "commit": environ["GITHUB_SHA"],
        "ref": environ["GITHUB_REF"],
        "runId": environ["GITHUB_RUN_ID"],
        "runAttempt": environ["GITHUB_RUN_ATTEMPT"],
        "runUrl": f'{base}/actions/runs/{environ["GITHUB_RUN_ID"]}',
        "driver": inventory["driver"],
        "manifestAssets": inventory["manifestAssets"],
        "runtime": {key: inventory["runtime"][key] for key in RUNTIME_KEYS},
        "abis": [
            {key: entry[key] for key in ABI_KEYS} for entry in inventory["abis"]
        ],
        "worker": {key: inventory["worker"][key] for key in WORKER_KEYS},
        "files": files,
        "qualification": {
            "vmCompiledThisRun": False,
            "classification": "acquired-preserved-binary",
            "releaseQualified": False,
            "producerNullSatisfied": False,
            "emitsProducerNull": False,
            "reason": (
                "Existing upstream build acquired and verified inside this run. "
                "Acquisition of preserved binaries is not a build. Same-attempt "
                "download, hash verification and staging do not satisfy producer:null, "
                "and no signed runtimeBuildReceipt exists."
            ),
            # The strict manifest generator rejects this receipt as a
            # qualification input; it cannot promote the acquired VM.
            "availability": "not-advertised",
            "availabilityReason": (
                "No same-attempt runtime build and no signed separate runtime "
                "build receipt exists, so Android JSON stays unadvertised."
            ),
        },
    }


def write_checksums(output: Path) -> list[str]:
    """Verify inventory and receipt facts before regenerating final sums."""
    verify_inventory(output, read_inventory(output))
    receipt_path = staged_file(output, RECEIPT_NAME)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    verify_inventory(output, receipt)
    receipt_files = {row["path"]: row for row in receipt["files"]}
    present = {
        path.relative_to(output).as_posix()
        for path in output.rglob("*")
        if path.is_file() and path.relative_to(output).as_posix() not in (EXCLUDED | {RECEIPT_NAME})
    }
    require(
        len(receipt_files) == len(receipt["files"]) and set(receipt_files) == present,
        "receipt file set differs from staged files",
    )
    for relative, row in receipt_files.items():
        verify_file_row(output, relative, row)
    lines = []
    for path in sorted(output.rglob("*")):
        if not path.is_file() or path.relative_to(output).as_posix() in EXCLUDED:
            continue
        lines.append(f"{sha256_file(path)}  {path.relative_to(output).as_posix()}")
    if not any(line.endswith(f"  {RECEIPT_NAME}") for line in lines):
        raise SystemExit("staging-receipt-blocked: SHA256SUMS does not cover the receipt")
    if not any(line.endswith("  runtime-inventory.json") for line in lines):
        raise SystemExit("staging-receipt-blocked: SHA256SUMS does not cover the inventory")
    (output / SUMS_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args(argv)

    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("cloud-only: staging receipts are written in GitHub Actions")

    receipt = build_receipt(args.output_dir, dict(os.environ))
    target = args.output_dir / RECEIPT_NAME
    target.write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    lines = write_checksums(args.output_dir)
    print(
        f'staged {len(receipt["files"])} files for {len(receipt["abis"])} ABIs '
        f'in run {receipt["runId"]} attempt {receipt["runAttempt"]}'
    )
    print(f"SHA256SUMS lines: {len(lines)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
