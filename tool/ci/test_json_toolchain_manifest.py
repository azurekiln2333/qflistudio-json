"""Cloud-only regressions for the JSON manifest and capability generator.

Every case builds its own synthetic staged runtime root inside ``tempfile`` and
runs the real generator and the real canonical self-test. Nothing here mocks the
manifest, the capability document or the canonicalizer.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import warnings
import zipfile

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("cloud-only: manifest regressions run in GitHub Actions")

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import generate_json_toolchain_manifest as generator  # noqa: E402
import package_json_toolchain as inspector  # noqa: E402

SOURCE = Path(__file__).resolve().parents[2]
VECTORS_BLOB = "e08296014837f5095f462db3e62af126d8a6bb85"
WORKER_ROWS = (
    "worker/toolchain/json_worker.dart",
    "worker/lib/json/json_toolchain_adapter.dart",
    "worker/lib/json/json_workbench.dart",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def elf(machine=183, kind="pie", alignment=16384, needed=(b"libc.so",), textrel=False):
    """Make a synthetic ELF64 for parser checks, not executable runtime evidence."""
    header_size, program_size = 64, 56
    program_offset = header_size
    program_count = 3 if kind == "pie" else 2
    interpreter = b"/system/bin/linker64\0" if kind == "pie" else b""
    interpreter_offset = program_offset + program_size * program_count
    payload = b"native-text-payload"
    payload_offset = (interpreter_offset + len(interpreter) + 7) & ~7
    dynamic_offset = (payload_offset + len(payload) + 7) & ~7

    strings = bytearray(b"\0")
    tags = []
    for name in needed:
        tags.append((inspector.ELF_DT_NEEDED, len(strings)))
        strings.extend(name + b"\0")
    tags.extend(((inspector.ELF_DT_STRTAB, 0), (inspector.ELF_DT_STRSZ, len(strings))))
    if textrel:
        tags.append((inspector.ELF_DT_TEXTREL, 0))
    if kind == "pie":
        tags.append((inspector.ELF_DT_FLAGS_1, inspector.ELF_DF_1_PIE))
    tags.append((0, 0))
    string_offset = dynamic_offset + 16 * len(tags)
    dynamic = b"".join(
        struct.pack("<qQ", tag, string_offset if tag == inspector.ELF_DT_STRTAB else value)
        for tag, value in tags
    )
    blob = bytearray(string_offset + len(strings))

    def phdr(p_type, p_flags, offset, filesz, p_align):
        return struct.pack("<IIQQQQQQ", p_type, p_flags, offset, offset, offset, filesz, filesz, p_align)

    phdrs = []
    if interpreter:
        phdrs.append(phdr(inspector.ELF_PT_INTERP, 4, interpreter_offset, len(interpreter), 1))
    phdrs.append(phdr(inspector.ELF_PT_LOAD, 5, 0, len(blob), alignment))
    phdrs.append(phdr(inspector.ELF_PT_DYNAMIC, 4, dynamic_offset, len(dynamic), 8))

    blob[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHI", blob, 16, 3, machine, 1)
    struct.pack_into("<QQQ", blob, 24, payload_offset if kind == "pie" else 0, program_offset, 0)
    struct.pack_into("<IHHHHHH", blob, 48, 0, header_size, program_size, program_count, 0, 0, 0)
    blob[program_offset:interpreter_offset] = b"".join(phdrs)
    blob[interpreter_offset:interpreter_offset + len(interpreter)] = interpreter
    blob[payload_offset:payload_offset + len(payload)] = payload
    blob[dynamic_offset:string_offset] = dynamic
    blob[string_offset:] = strings
    return bytes(blob)


def stage_root(root: Path, *, extra_native: int = 0, broken_worker: bool = False) -> dict:
    """Write a staged runtime root and its runtime inventory."""
    abis = []
    for abi, machine in (("arm64-v8a", 183), ("x86_64", 62)):
        native_dir = root / "jniLibs" / abi
        native_dir.mkdir(parents=True, exist_ok=True)
        native = []
        for name, payload in (
            (generator.DRIVER_FILE, elf(machine=machine)),
            (generator.VM_FILE, elf(machine=machine)),
        ):
            (native_dir / name).write_bytes(payload)
            native.append(
                {
                    "file": name,
                    "abi": abi,
                    "kind": "pie",
                    "size": len(payload),
                    "sha256": sha256(payload),
                }
            )
        for index in range(extra_native):
            name = f"libqfli_dart_extra_{index}.so"
            payload = elf(machine=machine, kind="shared", needed=(b"libc.so",))
            (native_dir / name).write_bytes(payload)
            native.append(
                {
                    "file": name,
                    "abi": abi,
                    "kind": "shared",
                    "size": len(payload),
                    "sha256": sha256(payload),
                }
            )
        data = []
        for relative in ("dart-sdk/version", "dart-sdk/lib/core/core.dart"):
            target = root / "assets" / "qfli-toolchain" / "data" / abi / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            payload = (b"3.13.5\n" if relative.endswith("version") else b"// core\n")
            target.write_bytes(payload)
            data.append(
                {
                    "path": relative,
                    "abi": abi,
                    "size": len(payload),
                    "sha256": sha256(payload),
                    "source": {"assetPath": f"qfli-toolchain/data/{abi}/{relative}"},
                }
            )
        abis.append({"abi": abi, "native": sorted(native, key=lambda row: row["file"]), "data": data})

    worker = []
    for relative in WORKER_ROWS:
        target = root / "assets" / "qfli-toolchain" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = f"// {relative}\n".encode() if not broken_worker else b"package:flutter/foundation.dart\n"
        target.write_bytes(payload)
        worker.append(
            {
                "path": relative,
                "abi": "common",
                "size": len(payload),
                "sha256": sha256(payload),
                "source": {"assetPath": f"qfli-toolchain/{relative}"},
            }
        )

    notices = []
    for relative in generator.REQUIRED_NOTICE_PATHS:
        target = root / "assets" / "qfli-toolchain" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = f"Synthetic dependency notice for {relative}\n".encode()
        target.write_bytes(payload)
        notices.append(
            {
                "path": relative,
                "abi": "common",
                "size": len(payload),
                "sha256": sha256(payload),
                "source": {"assetPath": f"qfli-toolchain/{relative}"},
            }
        )

    inventory = {
        "schemaVersion": 1,
        "language": "json",
        "applicationId": generator.APPLICATION_ID,
        "driver": {"file": generator.DRIVER_FILE, "kind": "pie", "abis": ["arm64-v8a", "x86_64"]},
        "runtime": {
            "engine": "dart-3.13.5",
            "sdkVersion": "3.13.5",
            "source": {"repository": "dart-lang/sdk", "revision": "0" * 40},
            "acquisition": {"producer": "termux"},
            "vmCompiledThisRun": False,
            "claim": "acquisition chain only",
        },
        "abis": abis,
        "worker": {"entry": "toolchain/json_worker.dart", "files": sorted(worker, key=lambda row: row["path"])},
        "manifestAssets": {
            "archives": [],
            "files": sorted(
                [dict(row) for row in (*worker, *notices, *(row for entry in abis for row in entry["data"]))],
                key=lambda row: (row["path"], row["abi"]),
            ),
            "links": [],
        },
    }
    (root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
    return inventory


class CanonicalVectorTests(unittest.TestCase):
    def test_committed_fixture_is_the_frozen_blob(self):
        path = SOURCE / ".trellis/tasks/12-02-cross-app-toolchains" / inspector.FIXTURE_PATH
        blob = hashlib.sha1(b"blob %d\0" % path.stat().st_size + path.read_bytes()).hexdigest()
        self.assertEqual(blob, VECTORS_BLOB, "the committed fixture is not the frozen amendment-4 blob")

    def test_self_test_passes_every_vector(self):
        result = inspector.run_canonical_self_test()
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["status"], "self-test-passed")
        self.assertEqual(len([row for row in result["vectors"] if "canonical" in row]), 4)
        self.assertEqual(len([row for row in result["vectors"] if row.get("rejected")]), 7)

    def test_literal_del_and_escaped_surrogate_pair_are_valid_scalars(self):
        parsed = inspector.parse_strict_json(b'{"\\ud83d\\ude00":"\\u007f"}', 4096, "scalar vector")
        self.assertEqual(parsed, {"😀": "\x7f"})
        self.assertEqual(inspector.canonical_json(parsed), '{"😀":"\x7f"}'.encode("utf-8"))

    def test_lone_surrogate_escapes_are_rejected(self):
        for payload in (b'{"s":"\\ud800"}', b'{"s":"\\udc00"}'):
            with self.subTest(payload=payload), self.assertRaises(inspector.Rejected):
                inspector.parse_strict_json(payload, 4096, "surrogate vector")

    def test_expected_strings_hold_no_surrogate_escape(self):
        document = inspector.load_frozen_vectors()
        self.assertEqual(inspector.detect_surrogate_escapes(document), [])

    def test_canonical_bytes_match_each_vector(self):
        document = inspector.load_frozen_vectors()
        for vector in document["valid"]:
            encoded = inspector.canonical_json(
                inspector.parse_strict_json(vector["inputJson"].encode("utf-8"), inspector.CANONICAL_LIMIT, vector["id"])
            )
            self.assertEqual(encoded, vector["canonical"].encode("utf-8"), vector["id"])
            self.assertEqual(encoded.hex(), vector["utf8Hex"], vector["id"])
            self.assertEqual(sha256(encoded), vector["sha256"], vector["id"])
            self.assertFalse(encoded.endswith(b"\n"), vector["id"])

    def test_tampered_fixture_is_rejected(self):
        original = inspector.CANONICAL_VECTORS
        try:
            broken = {"fixture": original["fixture"], "valid": list(original["valid"]), "reject": list(original["reject"])}
            first = dict(broken["valid"][0])
            first["sha256"] = "0" * 64
            broken["valid"][0] = first
            inspector.CANONICAL_VECTORS = broken
            with self.assertRaises(inspector.Rejected):
                inspector.load_frozen_vectors()
        finally:
            inspector.CANONICAL_VECTORS = original


class OpaqueTokenTests(unittest.TestCase):
    def test_accepts_visible_ascii(self):
        for text in ("!", "~", "/", "\\", ":", '"', "a" * 64, "../x"):
            self.assertIsNotNone(inspector.OPAQUE_TOKEN.match(text), text)

    def test_rejects_outside_range(self):
        for text in ("", " ", " a", "a ", "a b", "\x00", "\t", "\x7f", "\u0080", "\u00e9", "a" * 65):
            self.assertIsNone(inspector.OPAQUE_TOKEN.match(text), repr(text))

    def test_escape_spelling_keeps_identity(self):
        self.assertEqual(
            inspector.canonical_json(inspector.parse_strict_json(b'{"\\/":1}', 4096, "t")),
            inspector.canonical_json(inspector.parse_strict_json(b'{"/":1}', 4096, "t")),
        )
        self.assertNotEqual(b"/", b"%2F")


class CapabilityDocumentTests(unittest.TestCase):
    def test_versioned_source_is_canonical_and_loads(self):
        source = Path(__file__).resolve().parents[2] / "toolchain/capabilities.json"
        raw = source.read_bytes()
        document = inspector.parse_strict_json(raw, inspector.CANONICAL_LIMIT, "capability source")
        self.assertEqual(inspector.canonical_json(document), raw)
        self.assertEqual(generator.load_capabilities(), document)

    def test_source_claim_validates(self):
        document = generator.build_capabilities()
        inspector.validate_capabilities(document)
        self.assertEqual(
            [item["action"] for item in document["platforms"]["android"]["actions"]],
            ["validate", "format"],
        )
        self.assertEqual(document["platforms"]["ohos"]["actions"], [])
        self.assertEqual(document["platforms"]["ohos"]["delivery"], "none")

    def test_canonical_bytes_are_stable(self):
        first = inspector.canonical_json(generator.build_capabilities())
        second = inspector.canonical_json(generator.build_capabilities())
        self.assertEqual(first, second)
        self.assertFalse(first.endswith(b"\n"))

    def test_revision_must_match_versioned_capability_source(self):
        with self.assertRaises(inspector.Rejected):
            generator.build_capabilities(2)

    def test_unknown_key_rejects_the_document(self):
        document = generator.build_capabilities()
        document["verified"] = True
        with self.assertRaises(inspector.Rejected):
            inspector.validate_capabilities(document)

    def test_ohos_may_not_mirror_android(self):
        document = generator.build_capabilities()
        ohos = document["platforms"]["ohos"]
        self.assertEqual(ohos["delivery"], "none")
        self.assertEqual(ohos["actions"], [])
        ohos["actions"] = json.loads(json.dumps(document["platforms"]["android"]["actions"]))
        with self.assertRaisesRegex(
            inspector.Rejected, "capability ohos profile declares actions but no delivery"
        ):
            inspector.validate_capabilities(document)

    def test_analyze_requires_analysis_level(self):
        document = generator.build_capabilities()
        document["platforms"]["android"]["actions"][0]["action"] = "analyze"
        with self.assertRaises(inspector.Rejected):
            inspector.validate_capabilities(document)

    def test_query_modes_forbidden_elsewhere(self):
        document = generator.build_capabilities()
        document["platforms"]["android"]["actions"][0]["queryModes"] = ["statement"]
        with self.assertRaises(inspector.Rejected):
            inspector.validate_capabilities(document)

    def test_engine_token_rejects_space(self):
        document = generator.build_capabilities()
        document["platforms"]["android"]["actions"][0]["engine"] = "dart 3"
        with self.assertRaises(inspector.Rejected):
            inspector.validate_capabilities(document)


class ManifestGenerationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "runtime"
        self.root.mkdir()
        self.inventory = stage_root(self.root)
        self.out = Path(self.temporary.name) / "out"

    def tearDown(self):
        self.temporary.cleanup()

    def run_generator(self, **overrides):
        arguments = {
            "inventory_path": self.root / "runtime-inventory.json",
            "runtime_root": self.root,
            "version": "1.0.0",
            "assets_version": "1.0.0",
            "revision": 1,
            "output": self.out,
            "receipt_path": None,
        }
        arguments.update(overrides)
        return generator.generate(**arguments)

    def test_revision_must_match_versioned_capability_source(self):
        with self.assertRaises(inspector.Rejected):
            self.run_generator(revision=2)
        self.assertFalse(self.out.exists())

    def test_source_claim_never_becomes_a_candidate(self):
        report = self.run_generator()
        self.assertEqual(report["qualification"], "source-claim")
        self.assertFalse(report["packageCandidate"])
        self.assertFalse(report["runtimeAvailability"])
        self.assertFalse(report["releaseQualified"])
        self.assertFalse(report["executionEvidence"])
        written = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        self.assertNotIn("releaseQualified", written)

    def test_manifest_and_capabilities_are_consistent(self):
        report = self.run_generator()
        capabilities_bytes = (self.out / "capabilities.json").read_bytes()
        manifest_bytes = (self.out / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes)
        capabilities = json.loads(capabilities_bytes)
        self.assertEqual(manifest["capabilities"], capabilities)
        self.assertEqual(inspector.canonical_json(manifest["capabilities"]), capabilities_bytes)
        self.assertEqual(inspector.canonical_json(manifest), manifest_bytes)
        self.assertEqual(report["capabilities"]["sha256"], sha256(capabilities_bytes))
        self.assertEqual(report["manifest"]["sha256"], sha256(manifest_bytes))

    def test_worker_layout_is_order_independent(self):
        inventory = json.loads(json.dumps(self.inventory))
        inventory["worker"]["files"].reverse()
        inventory["manifestAssets"]["files"].reverse()
        (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
        report = self.run_generator()
        self.assertEqual(report["qualification"], "source-claim")
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        workers = [row for row in manifest["assets"]["files"] if row["path"] in WORKER_ROWS]
        self.assertEqual([row["path"] for row in workers], sorted(WORKER_ROWS))
        for row in workers:
            self.assertEqual(row["abi"], "common")
            self.assertEqual(row["source"], {"assetPath": "qfli-toolchain/" + row["path"]})

    def test_worker_inventory_rejects_missing_duplicate_or_unexpected_paths(self):
        for mutation in ("missing", "duplicate", "unexpected"):
            with self.subTest(mutation=mutation):
                inventory = json.loads(json.dumps(self.inventory))
                rows = inventory["worker"]["files"]
                if mutation == "missing":
                    rows.pop()
                elif mutation == "duplicate":
                    rows.append(dict(rows[0]))
                else:
                    rows[0]["path"] = "worker/unexpected.dart"
                (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
                with self.assertRaisesRegex(inspector.Rejected, "the worker layout differs from the frozen relative layout"):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_worker_size_must_match_staged_bytes(self):
        inventory = json.loads(json.dumps(self.inventory))
        inventory["worker"]["files"][0]["size"] += 1
        (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
        with self.assertRaisesRegex(inspector.Rejected, "the worker member .* size differs from its record"):
            self.run_generator()
        self.assertFalse(self.out.exists())

    def test_manifest_worker_records_require_full_schema(self):
        for field in ("abi", "source"):
            with self.subTest(field=field):
                inventory = json.loads(json.dumps(self.inventory))
                row = next(row for row in inventory["manifestAssets"]["files"] if row["path"] in WORKER_ROWS)
                del row[field]
                (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
                with self.assertRaisesRegex(inspector.Rejected, "runtime manifest asset record"):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_manifest_worker_records_must_match_worker_facts(self):
        for field in ("size", "sha256"):
            with self.subTest(field=field):
                inventory = json.loads(json.dumps(self.inventory))
                row = next(row for row in inventory["manifestAssets"]["files"] if row["path"] in WORKER_ROWS)
                row[field] = row["size"] + 1 if field == "size" else "0" * 64
                (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
                reason = "size" if field == "size" else "digest"
                with self.assertRaisesRegex(inspector.Rejected, f"worker asset .* {reason} differs from worker facts"):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_manifest_worker_inventory_must_be_complete(self):
        inventory = json.loads(json.dumps(self.inventory))
        inventory["manifestAssets"]["files"] = [
            row for row in inventory["manifestAssets"]["files"] if row["path"] != WORKER_ROWS[0]
        ]
        (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
        with self.assertRaisesRegex(inspector.Rejected, "the runtime manifest asset inventory omits or adds worker files"):
            self.run_generator()
        self.assertFalse(self.out.exists())

    def test_both_dependency_notices_are_required(self):
        for path in generator.REQUIRED_NOTICE_PATHS:
            with self.subTest(path=path):
                inventory = json.loads(json.dumps(self.inventory))
                inventory["manifestAssets"]["files"] = [
                    row for row in inventory["manifestAssets"]["files"] if row["path"] != path
                ]
                (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
                with self.assertRaisesRegex(inspector.Rejected, "the runtime manifest asset inventory omits or adds dependency notices"):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_dependency_notice_records_must_match_staged_bytes(self):
        for path in generator.REQUIRED_NOTICE_PATHS:
            for field in ("size", "sha256"):
                with self.subTest(path=path, field=field):
                    inventory = json.loads(json.dumps(self.inventory))
                    row = next(row for row in inventory["manifestAssets"]["files"] if row["path"] == path)
                    row[field] = row["size"] + 1 if field == "size" else "0" * 64
                    (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
                    reason = "size differs from its record" if field == "size" else "differs from its digest"
                    with self.assertRaisesRegex(inspector.Rejected, f"dependency notice .* {reason}"):
                        self.run_generator()
                    self.assertFalse(self.out.exists())

    def test_limits_use_the_frozen_host_ceilings(self):
        self.run_generator()
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["limits"], {name: high for name, (_low, high) in inspector.LIMIT_BOUNDS.items()})
        self.assertEqual(manifest["limits"]["artifactBytes"], 33554432)

    def test_two_abi_native_inventory_is_complete(self):
        report = self.run_generator()
        self.assertEqual(sorted(report["manifest"]["nativeByAbi"]), ["arm64-v8a", "x86_64"])
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        for abi in ("arm64-v8a", "x86_64"):
            rows = [row for row in manifest["nativeFiles"] if row["abi"] == abi]
            self.assertIn(generator.DRIVER_FILE, [row["file"] for row in rows])
            self.assertIn(generator.VM_FILE, [row["file"] for row in rows])
            for row in rows:
                self.assertIn(row["kind"], ("pie", "shared"))

    def test_extra_native_member_must_be_inventoried(self):
        # The inventory is the authority: a file the inventory does not name
        # makes the staged tree disagree with it.
        extra = self.root / "jniLibs" / "x86_64" / "libqfli_dart_surprise.so"
        extra.write_bytes(elf(machine=62, kind="shared"))
        with self.assertRaises(inspector.Rejected):
            self.run_generator()

    def test_missing_abi_rejects(self):
        inventory = json.loads((self.root / "runtime-inventory.json").read_text(encoding="utf-8"))
        inventory["abis"] = inventory["abis"][:1]
        (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
        with self.assertRaises(inspector.Rejected):
            self.run_generator()

    def test_native_digest_mismatch_rejects(self):
        target = self.root / "jniLibs" / "arm64-v8a" / generator.VM_FILE
        target.write_bytes(target.read_bytes().replace(b"native-text-payload", b"native-text-drifted"))
        with self.assertRaisesRegex(inspector.Rejected, "bytes differ from the recorded digest"):
            self.run_generator()

    def test_native_size_mismatch_rejects(self):
        inventory = json.loads(json.dumps(self.inventory))
        inventory["abis"][0]["native"][0]["size"] += 1
        (self.root / "runtime-inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
        with self.assertRaisesRegex(inspector.Rejected, "size differs from the recorded size"):
            self.run_generator()
        self.assertFalse(self.out.exists())

    def test_worker_package_import_is_rejected_by_asset_digest(self):
        inventory = stage_root(self.root, broken_worker=True)
        self.assertEqual(
            sorted(row["path"] for row in inventory["manifestAssets"]["files"] if row["path"] in WORKER_ROWS),
            sorted(WORKER_ROWS),
        )
        # A payload edit after staging invalidates the recorded digest.
        target = self.root / "assets" / "qfli-toolchain" / WORKER_ROWS[0]
        target.write_bytes(b"!" + target.read_bytes()[1:])
        with self.assertRaisesRegex(inspector.Rejected, "the worker member .* differs from its digest"):
            self.run_generator()

    def test_unqualified_receipt_stays_source_claim(self):
        receipt = Path(self.temporary.name) / "staging-receipt.json"
        receipt.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "runId": "1",
                    "runAttempt": "1",
                    "commit": "0" * 40,
                    "qualification": {
                        "vmCompiledThisRun": False,
                        "producerNullSatisfied": False,
                        "availability": "not-advertised",
                    },
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(inspector.Rejected):
            self.run_generator(receipt_path=receipt)
        self.assertFalse(self.out.exists())

    def test_qualified_receipt_marks_candidate_without_availability(self):
        receipt = Path(self.temporary.name) / "staging-receipt.json"
        receipt.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "runId": "1",
                    "runAttempt": "2",
                    "commit": "a" * 40,
                    "qualification": {
                        "vmCompiledThisRun": True,
                        "producerNullSatisfied": True,
                        "availability": "qualified",
                    },
                }
            ),
            encoding="utf-8",
        )
        report = self.run_generator(receipt_path=receipt)
        self.assertEqual(report["qualification"], "package-candidate")
        self.assertTrue(report["packageCandidate"])
        self.assertFalse(report["runtimeAvailability"])
        self.assertFalse(report["releaseQualified"])
        self.assertEqual(report["stagingRunAttempt"], "2")
        self.assertEqual(report["stagingReceiptSha256"], sha256(receipt.read_bytes()))

    def test_version_token_is_required(self):
        with self.assertRaises(inspector.Rejected):
            self.run_generator(version="v1.0.0")

    def test_generated_documents_pass_the_inspector(self):
        self.run_generator()
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        staged = inspector.validate_manifest(
            manifest,
            {"version": "1.0.0", "longVersionCode": "1", "abis": list(generator.ABIS), "runtimeRoot": Path(".")},
        )
        self.assertEqual(staged["actions"], ["validate", "format"])
        self.assertEqual(staged["commands"], {})
        self.assertEqual(
            inspector.canonical_json(staged["capabilities"]),
            (self.out / "capabilities.json").read_bytes(),
        )


class PackageGateTests(unittest.TestCase):
    """Check manifest gates and synthetic package fixtures, not APK acceptance."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "runtime"
        self.root.mkdir()
        stage_root(self.root)
        self.out = self.root / "assets" / "qfli-toolchain"
        generator.generate(
            self.root / "runtime-inventory.json",
            self.root,
            "1.0.0",
            "1.0.0",
            1,
            self.out,
            None,
        )
        self.manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))

    def tearDown(self):
        self.temporary.cleanup()

    def build_apk(self, manifest: dict | None = None, drop: str | None = None) -> Path:
        manifest = manifest or self.manifest
        members: list[tuple[str, bytes]] = []
        members.append(("AndroidManifest.xml", b"\x03\x00\x08\x00" + bytes(4)))
        members.append(("assets/" + inspector.MANIFEST_ASSET, inspector.canonical_json(manifest)))
        members.append(("assets/" + inspector.CAPABILITIES_ASSET, inspector.canonical_json(manifest["capabilities"])))
        for row in manifest["nativeFiles"]:
            payload = (self.root / "jniLibs" / row["abi"] / row["file"]).read_bytes()
            members.append((f"lib/{row['abi']}/{row['file']}", payload))
        for row in manifest["assets"]["files"]:
            member = "assets/" + row["source"]["assetPath"]
            payload = (self.root / member).read_bytes()
            members.append((member, payload))
        apk = Path(self.temporary.name) / f"qfli-toolchain-json-1.0.0-android-arm64-x64.apk"
        buffer = io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
                for name, payload in members:
                    if name == drop:
                        continue
                    info = zipfile.ZipInfo(name)
                    info.compress_type = zipfile.ZIP_STORED
                    bundle.writestr(info, payload)
        apk.write_bytes(buffer.getvalue())
        return apk

    def test_capability_bytes_match_the_packaged_documents(self):
        capabilities = (self.out / "capabilities.json").read_bytes()
        self.assertEqual(inspector.canonical_json(json.loads(capabilities)), capabilities)
        self.assertEqual(
            inspector.canonical_json(self.manifest["capabilities"]),
            capabilities,
        )

    def test_native_inventory_covers_both_abis(self):
        rows = inspector.validate_native_files(self.manifest["nativeFiles"], list(generator.ABIS))
        for abi in generator.ABIS:
            files = sorted(row["file"] for row in rows if row["abi"] == abi)
            self.assertEqual(files, [generator.DRIVER_FILE, generator.VM_FILE])

    def test_staged_assets_and_documents_match_packaged_bytes(self):
        with zipfile.ZipFile(self.build_apk()) as bundle:
            for row in self.manifest["assets"]["files"]:
                member = "assets/" + row["source"]["assetPath"]
                payload = bundle.read(member)
                self.assertEqual(payload, (self.root / member).read_bytes())
                self.assertEqual(len(payload), row["size"])
                self.assertEqual(sha256(payload), row["sha256"])
            for path in generator.REQUIRED_NOTICE_PATHS:
                self.assertIn("assets/qfli-toolchain/" + path, bundle.namelist())
            for asset in (inspector.MANIFEST_ASSET, inspector.CAPABILITIES_ASSET):
                self.assertEqual(bundle.read("assets/" + asset), (self.root / "assets" / asset).read_bytes())

    def test_elf_header_offsets_and_dynamic_layout_are_coherent(self):
        for machine in (183, 62):
            for kind in ("pie", "shared"):
                for needed in ((), (b"libc.so",), (b"libc.so", b"libm.so", b"libdl.so")):
                    for textrel in (False, True):
                        with self.subTest(machine=machine, kind=kind, needed=needed, textrel=textrel):
                            payload = elf(machine=machine, kind=kind, needed=needed, textrel=textrel)
                            program_offset = struct.unpack_from("<Q", payload, 32)[0]
                            program_size, program_count = struct.unpack_from("<HH", payload, 54)
                            self.assertEqual(program_offset, 64)
                            self.assertEqual(program_size, 56)
                            self.assertEqual(program_count, 3 if kind == "pie" else 2)
                            program_end = program_offset + program_size * program_count
                            self.assertLessEqual(program_end, len(payload))
                            for index in range(program_count):
                                header = struct.unpack_from("<IIQQQQQQ", payload, program_offset + index * program_size)
                                p_type, _flags, offset, vaddr, _paddr, size, mem_size, _alignment = header
                                self.assertEqual(vaddr, offset)
                                self.assertEqual(size, mem_size)
                                self.assertLessEqual(offset + size, len(payload))
                                if p_type in (inspector.ELF_PT_INTERP, inspector.ELF_PT_DYNAMIC):
                                    self.assertGreaterEqual(offset, program_end)
                            info = inspector.inspect_elf(payload)
                            self.assertEqual(info.machine, machine)
                            self.assertEqual(info.kind, 3)
                            self.assertEqual(info.interpreter, "/system/bin/linker64" if kind == "pie" else None)
                            self.assertEqual(info.needed, tuple(name.decode() for name in needed))
                            self.assertEqual(info.pie_flag, kind == "pie")
                            self.assertEqual(info.text_relocations, int(textrel))
                            self.assertEqual(info.load_alignments, (16384,))

    def test_elf_classifier_separates_pie_from_shared(self):
        pie = inspector.inspect_elf(elf(machine=183, kind="pie"))
        shared = inspector.inspect_elf(elf(machine=62, kind="shared"))
        self.assertIsNotNone(pie.interpreter)
        self.assertTrue(pie.pie_flag)
        self.assertIsNone(shared.interpreter)
        self.assertFalse(shared.pie_flag)
        self.assertEqual(shared.machine, 62)
        self.assertIn(b"libc.so".decode(), pie.needed)

    def test_textrel_and_alignment_are_visible(self):
        self.assertEqual(inspector.inspect_elf(elf(textrel=True)).text_relocations, 1)
        self.assertEqual(inspector.inspect_elf(elf()).load_alignments, (16384,))

    def test_unknown_native_kind_is_rejected(self):
        rows = [dict(row) for row in self.manifest["nativeFiles"]]
        rows[0]["kind"] = "executable"
        with self.assertRaises(inspector.Rejected):
            inspector.validate_native_files(rows, list(generator.ABIS))

    def test_archive_id_uses_opaque_token_rule(self):
        assets = json.loads(json.dumps(self.manifest["assets"]))
        assets["archives"] = [
            {"id": "a/b", "assetPath": "qfli-toolchain/a.zip", "abi": "common", "size": 1, "sha256": "0" * 64}
        ]
        inspector.validate_assets(assets, self.manifest["nativeFiles"], list(generator.ABIS))
        assets["archives"][0]["id"] = "a b"
        with self.assertRaises(inspector.Rejected):
            inspector.validate_assets(assets, self.manifest["nativeFiles"], list(generator.ABIS))

    def test_asset_path_must_stay_under_the_root(self):
        assets = json.loads(json.dumps(self.manifest["assets"]))
        assets["files"][0]["source"]["assetPath"] = "assets/elsewhere.json"
        with self.assertRaises(inspector.Rejected):
            inspector.validate_assets(assets, self.manifest["nativeFiles"], list(generator.ABIS))

    def test_common_and_abi_layouts_are_independent(self):
        assets = json.loads(json.dumps(self.manifest["assets"]))
        duplicate = dict(assets["files"][0])
        duplicate["abi"] = "x86_64"
        assets["files"].append(duplicate)
        with self.assertRaises(inspector.Rejected):
            inspector.validate_assets(assets, self.manifest["nativeFiles"], list(generator.ABIS))

    def test_limits_outside_the_host_ceiling_are_rejected(self):
        limits = dict(self.manifest["limits"])
        limits["artifactFiles"] = 128
        with self.assertRaises(inspector.Rejected):
            inspector.validate_limits(limits)

    def test_metadata_must_carry_all_seven_keys(self):
        elements = [
            inspector.AxmlElement("manifest", ()),
            inspector.AxmlElement("application", (("hasCode", "false"),)),
        ]
        with self.assertRaises(inspector.Rejected):
            inspector.check_manifest_elements(elements, {"version": "1.0.0"})

    def test_merged_manifest_surface(self):
        actions = json.dumps(self.manifest["actions"], separators=(",", ":"))
        elements = [
            inspector.AxmlElement("manifest", ()),
            inspector.AxmlElement("application", (("hasCode", "false"),)),
        ]
        for key, value in (
            ("protocol", "qfli-toolchain/1"),
            ("language", "json"),
            ("version", "1.0.0"),
            ("actions", actions),
            ("commands", "{}"),
            ("assetsVersion", "1.0.0"),
            ("manifest", "qfli-toolchain/manifest.json"),
        ):
            elements.append(
                inspector.AxmlElement(
                    "meta-data",
                    (("name", "com.azurekiln.qfli.toolchain." + key), ("value", value)),
                )
            )
        merged = inspector.check_manifest_elements(elements, {"version": "1.0.0"})
        self.assertEqual(merged["actions"], self.manifest["actions"])
        self.assertEqual(merged["commands"], {})

    def test_forbidden_component_rejects(self):
        elements = [
            inspector.AxmlElement("manifest", ()),
            inspector.AxmlElement("application", (("hasCode", "false"),)),
            inspector.AxmlElement("uses-permission", ()),
        ]
        with self.assertRaises(inspector.Rejected):
            inspector.check_manifest_elements(elements, {"version": "1.0.0"})


if __name__ == "__main__":
    unittest.main()
