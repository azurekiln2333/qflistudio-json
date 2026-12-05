"""Cloud-only regressions for the JSON generator and real package inspector.

Synthetic staged roots, ZIP32 containers and binary manifests exercise the
production readers without mocking them. Capability fixtures are captured
lazily from the real accepted Core CLI with the app's resolved package config;
negative cases mutate those captured outputs. ``zipfile`` only writes fixtures.
Synthetic packages prove parser/gate behavior, not execution or signing.
"""
from __future__ import annotations

from contextlib import redirect_stderr
from functools import lru_cache
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote, urljoin, urlparse
import warnings
import zipfile
import zlib

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("cloud-only: manifest regressions run in GitHub Actions")

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import generate_json_toolchain_manifest as generator  # noqa: E402
import package_json_toolchain as inspector  # noqa: E402

SOURCE = Path(__file__).resolve().parents[2]
VECTORS_BLOB = "e08296014837f5095f462db3e62af126d8a6bb85"
ACCEPTED_CORE = "97cad7ed134f6f9f3f1dae00a1a4a51586b4a524"
WORKER_ROWS = (
    "worker/toolchain/json_worker.dart",
    "worker/lib/json/json_toolchain_adapter.dart",
    "worker/lib/json/json_workbench.dart",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=1)
def core_producer_configuration():
    """Resolve hosted inputs only when a test requests the real Core producer."""
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("Core capability fixtures require a GitHub-hosted runner")
    if os.environ.get("QFLI_CORE_COMMIT") != ACCEPTED_CORE:
        raise RuntimeError("Core capability fixtures require the accepted QFLI_CORE_COMMIT")
    core = Path(os.environ.get("QFLI_CAPABILITIES_CORE_ROOT", str(SOURCE.parent / "qflistudio-core")))
    config = Path(os.environ.get(
        "QFLI_CAPABILITIES_PACKAGE_CONFIG", str(SOURCE / ".dart_tool/package_config.json"),
    ))
    dart_value = os.environ.get("QFLI_CAPABILITIES_DART")
    if dart_value is None:
        flutter = os.environ.get("QFLI_FLUTTER_ROOT")
        if not flutter:
            raise RuntimeError("Core capability fixtures require a prepared pinned Dart SDK")
        dart_value = str(Path(flutter) / "bin/cache/dart-sdk/bin/dart")
    dart = Path(dart_value)
    if not all(path.is_absolute() for path in (core, config, dart)):
        raise RuntimeError("Core capability fixture paths must be absolute")
    core, config, dart = (path.resolve(strict=True) for path in (core, config, dart))
    if not core.is_dir() or not config.is_file() or not dart.is_file():
        raise RuntimeError("Core capability fixture setup is incomplete")
    script = core / "tool/interop/canonicalize_capabilities.dart"
    if not script.is_file():
        raise RuntimeError("the accepted Core capability producer is missing")
    packages = json.loads(config.read_text(encoding="utf-8"))["packages"]
    matches = [row for row in packages if row.get("name") == "qfli_studio_core"]
    if len(matches) != 1:
        raise RuntimeError("the app package config must resolve exactly one qfli_studio_core")
    uri = urlparse(urljoin(config.as_uri(), matches[0]["rootUri"]))
    if uri.scheme != "file" or uri.netloc not in ("", "localhost"):
        raise RuntimeError("the app must resolve Core to a local sibling checkout")
    resolved_root = unquote(uri.path)
    if os.name == "nt" and len(resolved_root) >= 3 and resolved_root[0] == "/" and resolved_root[2] == ":":
        resolved_root = resolved_root[1:]
    if Path(resolved_root).resolve(strict=True) != core:
        raise RuntimeError("the app package config does not resolve the accepted Core root")
    return dart, core, config


def run_core_producer(output: Path, digest: Path, *, check=False):
    dart, core, config = core_producer_configuration()
    arguments = [
        str(dart), "--packages=" + str(config),
        str(core / "tool/interop/canonicalize_capabilities.dart"),
        "--input", str(SOURCE / "toolchain/capabilities.json"),
        "--output", str(output), "--digest-output", str(digest),
    ]
    if check:
        arguments.append("--check")
    return subprocess.run(
        arguments, cwd=core, capture_output=True, text=True, encoding="utf-8",
        timeout=120, check=False,
    )


@lru_cache(maxsize=1)
def captured_core_outputs():
    """Capture production bytes once; never synthesize a successful pair in Python."""
    with tempfile.TemporaryDirectory(prefix="json-core-capability-fixture-") as temporary:
        output = Path(temporary) / "capabilities.json"
        digest = Path(temporary) / "capabilities.sha256"
        for check in (False, True):
            result = run_core_producer(output, digest, check=check)
            if result.returncode != 0:
                raise RuntimeError(
                    f"accepted Core capability producer failed ({result.returncode}): "
                    + result.stderr[-4000:],
                )
        return output.read_bytes(), digest.read_bytes()


def write_core_outputs(directory: Path) -> tuple[Path, Path]:
    raw, digest_bytes = captured_core_outputs()
    directory.mkdir(parents=True, exist_ok=True)
    output, digest = directory / "capabilities.json", directory / "capabilities.sha256"
    output.write_bytes(raw)
    digest.write_bytes(digest_bytes)
    return output, digest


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


def manifest_elements(manifest, *, has_code="false", label="QFLI JSON toolchain"):
    attributes = []
    if has_code is not None:
        attributes.append(("hasCode", has_code))
    if label is not None:
        attributes.append(("label", label))
    elements = [
        inspector.AxmlElement("manifest", (("package", generator.APPLICATION_ID),)),
        inspector.AxmlElement("application", tuple(attributes)),
    ]
    for key, value in (
        ("protocol", "qfli-toolchain/1"),
        ("language", "json"),
        ("version", manifest["toolchainVersion"]),
        ("actions", json.dumps(manifest["actions"], separators=(",", ":"))),
        ("commands", json.dumps(manifest["commands"], separators=(",", ":"))),
        ("assetsVersion", manifest["assets"]["version"]),
        ("manifest", "qfli-toolchain/manifest.json"),
    ):
        elements.append(inspector.AxmlElement(
            "meta-data", (("name", "com.azurekiln.qfli.toolchain." + key), ("value", value)),
        ))
    return elements


def binary_manifest(elements, *, include_raw=False):
    """Encode a real string pool and typed AXML nodes, with optional raw text."""
    namespace = "http://schemas.android.com/apk/res/android"
    strings = ["android", namespace]
    for element in elements:
        for text in (element.tag, *(item for pair in element.attributes for item in pair)):
            if text not in strings:
                strings.append(text)
    indices = {text: index for index, text in enumerate(strings)}

    def length(value):
        return bytes((value,)) if value < 128 else bytes((0x80 | (value >> 8), value & 0xFF))

    offsets = []
    pool_data = bytearray()
    for text in strings:
        offsets.append(len(pool_data))
        raw = text.encode("utf-8")
        pool_data.extend(length(len(text.encode("utf-16-le")) // 2) + length(len(raw)) + raw + b"\0")
    pool_data.extend(bytes(-len(pool_data) % 4))
    strings_start = 28 + 4 * len(strings)
    pool = struct.pack("<HHI5I", 1, 28, strings_start + len(pool_data), len(strings), 0, 0x100, strings_start, 0)
    pool += b"".join(struct.pack("<I", offset) for offset in offsets) + pool_data

    def node(kind, body):
        return struct.pack("<HHIII", kind, 16, 16 + len(body), 1, 0xFFFFFFFF) + body

    chunks = [pool, node(0x0100, struct.pack("<II", indices["android"], indices[namespace]))]
    for element in elements:
        attributes = bytearray()
        for key, value in element.attributes:
            value_type, value_data = 3, indices[value]
            if key == "hasCode":
                value_type, value_data = 0x12, 0xFFFFFFFF if value == "true" else 0
            attributes.extend(struct.pack(
                "<IIIHBBI", 0xFFFFFFFF if key == "package" else indices[namespace],
                indices[key], indices[value] if include_raw else 0xFFFFFFFF, 8, 0, value_type, value_data,
            ))
        body = struct.pack("<II6H", 0xFFFFFFFF, indices[element.tag], 20, 20, len(element.attributes), 0, 0, 0)
        chunks.append(node(0x0102, body + attributes))
        if element.tag not in ("manifest", "application"):
            chunks.append(node(0x0103, struct.pack("<II", 0xFFFFFFFF, indices[element.tag])))
    for tag in ("application", "manifest"):
        chunks.append(node(0x0103, struct.pack("<II", 0xFFFFFFFF, indices[tag])))
    chunks.append(node(0x0101, struct.pack("<II", indices["android"], indices[namespace])))
    body = b"".join(chunks)
    return struct.pack("<HHI", 3, 8, 8 + len(body)) + body


def zip_bytes(members, *, compression=zipfile.ZIP_STORED, aligned=False, descriptor=False):
    """Use zipfile only as the fixture writer, never as the inspector."""
    class NonSeekingBuffer(io.BytesIO):
        def seek(self, *args):
            raise OSError("synthetic descriptor output does not seek")

    buffer = NonSeekingBuffer() if descriptor else io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(buffer, "w") as bundle:
            bundle.comment = b"synthetic archive comment"
            for name, payload in members:
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                info.compress_type = compression
                info.comment = b"synthetic central comment"
                padding = 3
                if aligned:
                    alignment = 16384 if name.startswith("lib/") else 4
                    padding = -(buffer.tell() + 30 + len(name.encode("utf-8")) + 4) % alignment
                info.extra = struct.pack("<HH", 0xCAFE, padding) + bytes(padding)
                bundle.writestr(info, payload)
    return buffer.getvalue()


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
        self.core_capabilities, self.core_digest = write_core_outputs(Path(self.temporary.name) / "core")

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
            "core_capabilities": self.core_capabilities,
            "core_capabilities_sha256": self.core_digest,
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
        self.assertEqual(capabilities_bytes, self.core_capabilities.read_bytes())
        self.assertEqual(capabilities_bytes, captured_core_outputs()[0])
        self.assertFalse(capabilities_bytes.endswith(b"\n"))
        self.assertEqual(self.core_digest.read_bytes(), captured_core_outputs()[1])
        self.assertRegex(self.core_digest.read_bytes(), rb"\A[0-9a-f]{64}\Z")
        self.assertEqual(report["capabilities"]["sha256"], self.core_digest.read_bytes().decode("ascii"))
        self.assertEqual(report["capabilities"]["sha256"], sha256(capabilities_bytes))
        self.assertEqual(report["manifest"]["sha256"], sha256(manifest_bytes))

    def test_cli_requires_both_core_output_paths(self):
        base = [
            "--runtime-inventory", str(self.root / "runtime-inventory.json"),
            "--runtime-root", str(self.root), "--version", "1.0.0",
            "--assets-version", "1.0.0", "--revision", "1", "--output", str(self.out),
        ]
        for present in ([], ["--core-capabilities", str(self.core_capabilities)],
                        ["--core-capabilities-sha256", str(self.core_digest)]):
            with self.subTest(present=present), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as failure:
                    generator.main(base + present)
                self.assertEqual(failure.exception.code, 2)
                self.assertFalse(self.out.exists())

    def test_cli_copies_the_real_core_pair_without_changing_the_report_schema(self):
        report_path = Path(self.temporary.name) / "manifest-report.json"
        with redirect_stderr(io.StringIO()):
            result = generator.main([
                "--runtime-inventory", str(self.root / "runtime-inventory.json"),
                "--runtime-root", str(self.root), "--version", "1.0.0",
                "--assets-version", "1.0.0", "--revision", "1", "--output", str(self.out),
                "--core-capabilities", str(self.core_capabilities),
                "--core-capabilities-sha256", str(self.core_digest),
                "--report", str(report_path),
            ])
        self.assertEqual(result, 0)
        report = json.loads(report_path.read_bytes())
        self.assertEqual(set(report["capabilities"]), {
            "sha256", "bytes", "revision", "androidActions", "ohosActions", "ohosDelivery",
        })
        self.assertEqual(report["capabilities"]["sha256"].encode("ascii"), self.core_digest.read_bytes())
        self.assertEqual((self.out / "capabilities.json").read_bytes(), captured_core_outputs()[0])
        self.assertEqual(set(path.name for path in self.out.iterdir()), {"manifest.json", "capabilities.json"})
        manifest = json.loads((self.out / "manifest.json").read_bytes())
        self.assertEqual(set(manifest), inspector.MANIFEST_KEYS)
        self.assertEqual(inspector.canonical_json(manifest["capabilities"]), captured_core_outputs()[0])

    def test_missing_core_output_never_falls_back_to_python(self):
        for field in ("core_capabilities", "core_capabilities_sha256"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(inspector.Rejected, "the Core capability .* is missing"):
                    self.run_generator(**{field: Path(self.temporary.name) / ("absent-" + field)})
                self.assertFalse(self.out.exists())

    def test_core_inputs_must_be_regular_non_symlink_files(self):
        for field, target in (("core_capabilities", self.core_capabilities),
                              ("core_capabilities_sha256", self.core_digest)):
            directory = Path(self.temporary.name) / (field + "-directory")
            directory.mkdir()
            link = Path(self.temporary.name) / (field + "-link")
            link.symlink_to(target)
            for path in (directory, link):
                with self.subTest(field=field, path=path.name):
                    with self.assertRaisesRegex(inspector.Rejected, "Core capability .* is not a regular file"):
                        self.run_generator(**{field: path})
                    self.assertFalse(self.out.exists())

    def test_core_outputs_are_bounded_before_parsing(self):
        original, original_digest = captured_core_outputs()
        oversized = original + b" " * (inspector.CANONICAL_LIMIT + 1 - len(original))
        for field, path, payload in (
            ("core_capabilities", self.core_capabilities, oversized),
            ("core_capabilities_sha256", self.core_digest, original_digest + b"0"),
        ):
            with self.subTest(field=field):
                raw, digest = captured_core_outputs()
                self.core_capabilities.write_bytes(raw)
                self.core_digest.write_bytes(digest)
                path.write_bytes(payload)
                with self.assertRaisesRegex(inspector.Rejected, "Core capability .* exceeds its byte limit"):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_core_digest_rejects_casing_whitespace_and_wrong_length(self):
        original = captured_core_outputs()[1]
        for payload in (
            b"", original[:-1], original + b"0", original.upper(), original + b"\n",
            original + b"\r\n", b" " + original, b"\xef\xbb\xbf" + original,
            b"g" + original[1:], b"\xff" + original[1:], original + b"  capabilities.json",
        ):
            with self.subTest(digest=payload):
                self.core_digest.write_bytes(payload)
                with self.assertRaisesRegex(inspector.Rejected, "Core capability digest"):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_core_digest_must_hash_the_exact_output_bytes(self):
        original = captured_core_outputs()[1]
        self.core_digest.write_bytes((b"1" if original[:1] == b"0" else b"0") + original[1:])
        with self.assertRaisesRegex(inspector.Rejected, "Core capability digest differs from its bytes"):
            self.run_generator()
        self.assertFalse(self.out.exists())

    def test_noncanonical_or_invalid_core_bytes_with_matching_digest_reject(self):
        original = captured_core_outputs()[0]
        mutations = (
            ("empty", original[:0]),
            ("LF", original + b"\n"), ("CRLF", original + b"\r\n"),
            ("space", b" " + original), ("BOM", b"\xef\xbb\xbf" + original),
            ("invalid UTF-8", original.replace(b'"json"', b'"\xff"', 1)),
            ("duplicate", original.replace(b'{"language":"json"', b'{"language":"json","language":"json"', 1)),
            ("schema", original.replace(b'"schema":1', b'"schema":2', 1)),
        )
        for name, payload in mutations:
            with self.subTest(mutation=name):
                self.assertNotEqual(payload, original)
                self.core_capabilities.write_bytes(payload)
                # Negative fixtures mutate captured Core bytes, then bind that mutation.
                self.core_digest.write_bytes(sha256(payload).encode("ascii"))
                with self.assertRaises(inspector.Rejected):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_self_consistent_core_outputs_must_match_the_versioned_source(self):
        original = captured_core_outputs()[0]
        for before, after in ((b'"revision":1', b'"revision":2'),
                              (b'"engine":"dart-3.13.5"', b'"engine":"dart-3.13.6"')):
            with self.subTest(change=after):
                payload = original.replace(before, after, 1)
                self.assertNotEqual(payload, original)
                self.core_capabilities.write_bytes(payload)
                self.core_digest.write_bytes(sha256(payload).encode("ascii"))
                with self.assertRaisesRegex(inspector.Rejected, "Core capability output differs from the versioned capability source"):
                    self.run_generator()
                self.assertFalse(self.out.exists())

    def test_rejected_core_pair_leaves_existing_outputs_untouched(self):
        self.run_generator()
        before = {path.name: path.read_bytes() for path in self.out.iterdir()}
        self.core_capabilities.write_bytes(captured_core_outputs()[0] + b"\n")
        with self.assertRaisesRegex(inspector.Rejected, "Core capability digest differs from its bytes"):
            self.run_generator()
        self.assertEqual({path.name: path.read_bytes() for path in self.out.iterdir()}, before)

    def test_real_core_check_verifies_staged_bytes_and_never_repairs_drift(self):
        self.run_generator()
        output = self.out / "capabilities.json"
        result = run_core_producer(output, self.core_digest, check=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        drifted = output.read_bytes() + b"\n"
        output.write_bytes(drifted)
        digest = self.core_digest.read_bytes()
        result = run_core_producer(output, self.core_digest, check=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("modified: canonical output", result.stderr)
        self.assertEqual(output.read_bytes(), drifted)
        self.assertEqual(self.core_digest.read_bytes(), digest)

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


def crc32_payload(target, prefix=b""):
    """Solve a four-byte suffix over GF(2), so signature CRC fixtures are real."""
    baseline = zlib.crc32(prefix + bytes(4))
    basis = {}
    for bit in range(32):
        mask = 1 << bit
        delta = zlib.crc32(prefix + mask.to_bytes(4, "little")) ^ baseline
        while delta:
            pivot = delta.bit_length() - 1
            if pivot not in basis:
                basis[pivot] = (delta, mask)
                break
            row, choice = basis[pivot]
            delta ^= row
            mask ^= choice
    delta, suffix = target ^ baseline, 0
    while delta:
        row, choice = basis[delta.bit_length() - 1]
        delta ^= row
        suffix ^= choice
    return prefix + suffix.to_bytes(4, "little")


class ZipReaderTests(unittest.TestCase):
    MEMBERS = (
        ("assets/qfli-toolchain/first.txt", b"first\0payload" * 30),
        ("assets/qfli-toolchain/second-é.txt", b"second\xffpayload" * 40),
    )

    def positions(self, blob):
        eocd = blob.rfind(b"PK\x05\x06")
        self.assertGreaterEqual(eocd, 0)
        central = struct.unpack_from("<I", blob, eocd + 16)[0]
        self.assertEqual(blob[central:central + 4], b"PK\x01\x02")
        local = struct.unpack_from("<I", blob, central + 42)[0]
        self.assertEqual(blob[local:local + 4], b"PK\x03\x04")
        return central, local

    def descriptor_fixture(self, *, signed, compression=zipfile.ZIP_STORED, payload=None):
        name, default = self.MEMBERS[0]
        blob = bytearray(zip_bytes(((name, default if payload is None else payload),), compression=compression, descriptor=True))
        central, local = self.positions(blob)
        name_size, extra_size = struct.unpack_from("<HH", blob, local + 26)
        descriptor = local + 30 + name_size + extra_size + struct.unpack_from("<I", blob, central + 20)[0]
        self.assertEqual(blob[descriptor:descriptor + 4], b"PK\x07\x08")
        self.assertEqual(descriptor + 16, central)
        if not signed:
            blob = self.replace_descriptor(blob, descriptor, blob[descriptor + 4:central])
        return blob, descriptor

    def replace_descriptor(self, original, descriptor, replacement):
        """Replace a single-member trailer, preserving its real central record."""
        blob = bytearray(original)
        central, _local = self.positions(blob)
        blob[descriptor:central] = replacement
        eocd = blob.rfind(b"PK\x05\x06")
        struct.pack_into("<I", blob, eocd + 16, descriptor + len(replacement))
        return blob

    def test_signed_and_unsigned_descriptors_match_real_payloads(self):
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            for signed in (False, True):
                with self.subTest(compression=compression, signed=signed):
                    blob, descriptor = self.descriptor_fixture(signed=signed, compression=compression)
                    entry = inspector.read_zip(blob)[self.MEMBERS[0][0]]
                    self.assertEqual(entry.end, descriptor + (16 if signed else 12))
                    self.assertEqual(inspector.extract_member(blob, entry), self.MEMBERS[0][1])

    def test_descriptor_crc_equal_to_signature_is_not_an_implicit_prefix(self):
        payload = crc32_payload(0x08074B50)
        self.assertEqual(zlib.crc32(payload), 0x08074B50)
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            for signed in (False, True):
                with self.subTest(compression=compression, signed=signed):
                    blob, descriptor = self.descriptor_fixture(signed=signed, compression=compression, payload=payload)
                    self.assertEqual(blob[descriptor:descriptor + 4], b"PK\x07\x08")
                    entry = inspector.read_zip(blob)[self.MEMBERS[0][0]]
                    self.assertEqual(entry.end, descriptor + (16 if signed else 12))
                    self.assertEqual(inspector.extract_member(blob, entry), payload)

    def test_ambiguous_descriptor_signature_is_rejected(self):
        signature = 0x08074B50
        blob = struct.pack("<4I", signature, signature, signature, signature)
        with self.assertRaisesRegex(inspector.Rejected, "a ZIP data descriptor has an ambiguous signature"):
            inspector._zip32_descriptor_end(blob, 0, len(blob), (signature, signature, signature))

    def test_missing_and_truncated_descriptors_are_rejected(self):
        for signed in (False, True):
            original, descriptor = self.descriptor_fixture(signed=signed)
            central, _local = self.positions(original)
            trailer = original[descriptor:central]
            for kept in range(len(trailer)):
                with self.subTest(signed=signed, descriptor_bytes=kept):
                    blob = self.replace_descriptor(original, descriptor, trailer[:kept])
                    with self.assertRaisesRegex(inspector.Rejected, "a ZIP data descriptor is missing, truncated or conflicts with the central record"):
                        inspector.read_zip(blob)

    def test_descriptor_crc_and_both_sizes_must_equal_the_directory(self):
        for signed in (False, True):
            original, descriptor = self.descriptor_fixture(signed=signed)
            for field in range(3):
                with self.subTest(signed=signed, field=field):
                    blob = bytearray(original)
                    blob[descriptor + (4 if signed else 0) + 4 * field] ^= 1
                    with self.assertRaisesRegex(inspector.Rejected, "a ZIP data descriptor is missing, truncated or conflicts with the central record"):
                        inspector.read_zip(blob)

    def test_descriptor_cannot_overlap_another_real_local_header(self):
        # The next local header's first 12 bytes are also a valid unsigned
        # descriptor: CRC = PK0304, compressed size = 20, expanded size = 8.
        first = crc32_payload(0x04034B50, prefix=bytes(4))
        self.assertEqual(len(first), 8)
        self.assertEqual(zlib.crc32(first), 0x04034B50)
        compressed_first = b"\0" + struct.pack("<HH", 8, 0xFFF7) + first + b"\0\0\0\xff\xff\x03\0"
        self.assertEqual(len(compressed_first), 20)
        self.assertEqual(zlib.decompress(compressed_first, -15), first)
        second = b"second real payload"
        compressor = zlib.compressobj(wbits=-15)
        compressed_second = compressor.compress(second) + compressor.flush()
        first_name, second_name = b"first.txt", b"second.txt"

        def local(name, flags, payload, compressed):
            facts = (0, 0, 0) if flags & 8 else (zlib.crc32(payload), len(compressed), len(payload))
            return struct.pack("<4s5H3I2H", b"PK\x03\x04", 20, flags, 8, 0, 33, *facts, len(name), 0) + name

        def central(name, flags, payload, compressed, offset):
            return struct.pack(
                "<4s6H3I5H2I", b"PK\x01\x02", 0x0314, 20, flags, 8, 0, 33,
                zlib.crc32(payload), len(compressed), len(payload), len(name), 0, 0, 0, 0,
                (stat.S_IFREG | 0o644) << 16, offset,
            ) + name

        first_local = local(first_name, 8, first, compressed_first) + compressed_first
        second_local = local(second_name, 0, second, compressed_second) + compressed_second
        self.assertEqual(second_local[:12], struct.pack("<III", 0x04034B50, 20, 8))
        for signed in (False, True):
            with self.subTest(signed=signed):
                prefix = b"PK\x07\x08" if signed else b""
                valid_descriptor = prefix + struct.pack("<III", zlib.crc32(first), len(compressed_first), len(first))
                valid_area = first_local + valid_descriptor + second_local
                valid_directory = central(first_name, 8, first, compressed_first, 0)
                valid_directory += central(second_name, 0, second, compressed_second, len(first_local) + len(valid_descriptor))
                valid_eocd = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 2, 2, len(valid_directory), len(valid_area), 0)
                valid_blob = valid_area + valid_directory + valid_eocd
                valid_entries = inspector.read_zip(valid_blob)
                self.assertEqual(inspector.extract_member(valid_blob, valid_entries["first.txt"]), first)
                self.assertEqual(inspector.extract_member(valid_blob, valid_entries["second.txt"]), second)

                second_offset = len(first_local) + len(prefix)
                area = first_local + prefix + second_local
                directory = central(first_name, 8, first, compressed_first, 0)
                directory += central(second_name, 0, second, compressed_second, second_offset)
                eocd = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 2, 2, len(directory), len(area), 0)
                with self.assertRaisesRegex(inspector.Rejected, "two ZIP members overlap"):
                    inspector.read_zip(area + directory + eocd)

    def test_zip32_offsets_read_stored_deflated_and_descriptor_members(self):
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            for descriptor in (False, True):
                with self.subTest(compression=compression, descriptor=descriptor):
                    blob = zip_bytes(self.MEMBERS, compression=compression, descriptor=descriptor)
                    entries = inspector.read_zip(blob)
                    self.assertEqual(list(entries), [name for name, _payload in self.MEMBERS])
                    central, _local = self.positions(blob)
                    for name, payload in self.MEMBERS:
                        entry = entries[name]
                        local = struct.unpack_from("<I", blob, central + 42)[0]
                        name_size, extra_size = struct.unpack_from("<HH", blob, local + 26)
                        self.assertEqual(entry.header, local)
                        self.assertEqual(entry.data, local + 30 + name_size + extra_size)
                        self.assertEqual(entry.method, compression)
                        self.assertEqual(entry.size, len(payload))
                        self.assertEqual(entry.compressed_size, struct.unpack_from("<I", blob, central + 20)[0])
                        self.assertEqual(entry.crc32, zlib.crc32(payload))
                        self.assertEqual(inspector.extract_member(blob, entry), payload)
                        name_size, extra_size, comment_size = struct.unpack_from("<HHH", blob, central + 28)
                        central += 46 + name_size + extra_size + comment_size
                    self.assertGreater(entries[self.MEMBERS[1][0]].header, 0)

    def test_payload_crc_is_verified_by_the_actual_reader(self):
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            with self.subTest(compression=compression):
                blob = bytearray(zip_bytes(self.MEMBERS, compression=compression))
                central, local = self.positions(blob)
                wrong_crc = zlib.crc32(self.MEMBERS[0][1]) ^ 1
                struct.pack_into("<I", blob, central + 16, wrong_crc)
                struct.pack_into("<I", blob, local + 14, wrong_crc)
                entry = inspector.read_zip(blob)[self.MEMBERS[0][0]]
                with self.assertRaisesRegex(inspector.Rejected, "a ZIP member CRC differs from its payload"):
                    inspector.extract_member(blob, entry)

    def test_deflated_stream_must_finish_within_its_declared_bytes(self):
        original = zip_bytes(self.MEMBERS[:1], compression=zipfile.ZIP_DEFLATED)
        central, local = self.positions(original)
        entry = inspector.read_zip(original)[self.MEMBERS[0][0]]
        for delta in (-1, 1):
            with self.subTest(compressed_size_delta=delta):
                blob = bytearray(original)
                central_position = central
                if delta > 0:
                    # Keep trailing stream bytes outside all other ZIP records.
                    blob[central:central] = b"x"
                    central_position += 1
                    eocd = blob.rfind(b"PK\x05\x06")
                    struct.pack_into("<I", blob, eocd + 16, central_position)
                size = entry.compressed_size + delta
                struct.pack_into("<I", blob, central_position + 20, size)
                struct.pack_into("<I", blob, local + 18, size)
                entries = inspector.read_zip(blob)
                with self.assertRaisesRegex(inspector.Rejected, "a deflated ZIP member has an"):
                    inspector.extract_member(blob, entries[entry.name])

    def test_deflated_output_cannot_exceed_the_declared_size(self):
        blob = bytearray(zip_bytes(self.MEMBERS, compression=zipfile.ZIP_DEFLATED))
        central, local = self.positions(blob)
        struct.pack_into("<I", blob, central + 24, 1)
        struct.pack_into("<I", blob, local + 22, 1)
        entry = inspector.read_zip(blob)[self.MEMBERS[0][0]]
        with self.assertRaisesRegex(inspector.Rejected, "a deflated ZIP member has an inconsistent size"):
            inspector.extract_member(blob, entry)

    def test_local_header_duplicates_cannot_override_the_directory(self):
        original = zip_bytes(self.MEMBERS)
        _central, local = self.positions(original)
        for relative, pattern in (
            (6, "flags or method differ"), (8, "flags or method differ"),
            (14, "size or CRC differ"), (18, "size or CRC differ"),
            (22, "size or CRC differ"), (30, "member name differ"),
        ):
            with self.subTest(local_offset=relative):
                blob = bytearray(original)
                blob[local + relative] ^= 1
                with self.assertRaisesRegex(inspector.Rejected, pattern):
                    inspector.read_zip(blob)

    def test_encryption_links_duplicates_and_member_bounds_remain_rejected(self):
        original = zip_bytes(self.MEMBERS)
        central, local = self.positions(original)
        for flag in (1, 0x40, 0x2000):
            with self.subTest(flag=flag):
                blob = bytearray(original)
                struct.pack_into("<H", blob, central + 8, flag)
                struct.pack_into("<H", blob, local + 6, flag)
                with self.assertRaisesRegex(inspector.Rejected, "encrypted ZIP member"):
                    inspector.read_zip(blob)
        for mode in (stat.S_IFLNK | 0o777, stat.S_IFIFO | 0o644):
            with self.subTest(mode=mode):
                blob = bytearray(original)
                struct.pack_into("<I", blob, central + 38, mode << 16)
                with self.assertRaisesRegex(inspector.Rejected, "link or special file"):
                    inspector.read_zip(blob)
        with self.assertRaisesRegex(inspector.Rejected, "repeats a ZIP member name"):
            inspector.read_zip(zip_bytes((self.MEMBERS[0], self.MEMBERS[0])))
        with self.assertRaisesRegex(inspector.Rejected, "too many ZIP members"):
            inspector.read_zip(original, limit_members=1)
        blob = bytearray(original)
        struct.pack_into("<I", blob, central + 24, inspector.MAX_ZIP_MEMBER_BYTES + 1)
        with self.assertRaisesRegex(inspector.Rejected, "ZIP member exceeds its byte limit"):
            inspector.read_zip(blob)


class AxmlTypedValueTests(unittest.TestCase):
    def application_attribute(self, *, name="label", value="raw label", include_raw=False):
        elements = [
            inspector.AxmlElement("manifest", ()),
            inspector.AxmlElement("application", ((name, value),)),
        ]
        blob = bytearray(binary_manifest(elements, include_raw=include_raw))
        position, start_elements = 8, 0
        while position < len(blob):
            kind, header, size = struct.unpack_from("<HHI", blob, position)
            if kind == 0x0102:
                start_elements += 1
                if start_elements == 2:
                    body = position + header
                    attribute_start = struct.unpack_from("<H", blob, body + 8)[0]
                    return blob, body + attribute_start
            position += size
        self.fail("the binary fixture has no application attribute")

    def test_typed_value_requires_size_eight_and_zero_reserved_byte(self):
        for include_raw in (False, True):
            for size, reserved in ((0, 0), (7, 0), (9, 0), (0xFFFF, 0), (8, 1), (8, 0xFF)):
                with self.subTest(include_raw=include_raw, size=size, reserved=reserved):
                    blob, attribute = self.application_attribute(include_raw=include_raw)
                    struct.pack_into("<HB", blob, attribute + 12, size, reserved)
                    with self.assertRaisesRegex(inspector.Rejected, "a manifest typed value is malformed"):
                        inspector.parse_axml(blob)

    def test_typed_string_overrides_conflicting_raw_text(self):
        blob, attribute = self.application_attribute(include_raw=True)
        # String-pool index zero is the fixture's literal namespace prefix.
        struct.pack_into("<I", blob, attribute + 16, 0)
        application = inspector.parse_axml(blob)[1]
        self.assertEqual(application.get("label"), "android")
        struct.pack_into("<I", blob, attribute + 16, 0xFFFFFFFF)
        with self.assertRaisesRegex(inspector.Rejected, "an attribute value points outside the string pool"):
            inspector.parse_axml(blob)

    def test_typed_boolean_true_cannot_hide_behind_raw_false(self):
        blob, attribute = self.application_attribute(name="hasCode", value="false", include_raw=True)
        struct.pack_into("<I", blob, attribute + 16, 0xFFFFFFFF)
        elements = inspector.parse_axml(blob)
        self.assertEqual(elements[1].get("hasCode"), "true")
        with self.assertRaisesRegex(inspector.Rejected, "must explicitly declare hasCode=false"):
            inspector.check_manifest_elements(elements, {})

    def test_decimal_and_hex_integer_types_decode_without_trusting_raw_text(self):
        for include_raw in (False, True):
            for value_type in (0x10, 0x11):
                for value in (0, 42, 0x7FFFFFFF):
                    with self.subTest(include_raw=include_raw, value_type=value_type, value=value):
                        blob, attribute = self.application_attribute(include_raw=include_raw)
                        struct.pack_into("<BI", blob, attribute + 15, value_type, value)
                        self.assertEqual(inspector.parse_axml(blob)[1].get("label"), str(value))


class PackageGateTests(unittest.TestCase):
    """Exercise the real inspector with synthetic packages, not APK acceptance."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "runtime"
        self.root.mkdir()
        stage_root(self.root)
        self.out = self.root / "assets" / "qfli-toolchain"
        core_capabilities, core_digest = write_core_outputs(Path(self.temporary.name) / "core")
        generator.generate(
            self.root / "runtime-inventory.json",
            self.root,
            "1.0.0",
            "1.0.0",
            1,
            self.out,
            None,
            core_capabilities=core_capabilities,
            core_capabilities_sha256=core_digest,
        )
        self.manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))

    def tearDown(self):
        self.temporary.cleanup()

    def build_apk(self, manifest: dict | None = None, drop: str | None = None, *, extra=()) -> Path:
        manifest = manifest or self.manifest
        members: list[tuple[str, bytes]] = []
        members.append(("AndroidManifest.xml", binary_manifest(manifest_elements(manifest))))
        members.append(("assets/" + inspector.MANIFEST_ASSET, inspector.canonical_json(manifest)))
        members.append(("assets/" + inspector.CAPABILITIES_ASSET, inspector.canonical_json(manifest["capabilities"])))
        for row in manifest["nativeFiles"]:
            payload = (self.root / "jniLibs" / row["abi"] / row["file"]).read_bytes()
            members.append((f"lib/{row['abi']}/{row['file']}", payload))
        for row in manifest["assets"]["files"]:
            member = "assets/" + row["source"]["assetPath"]
            payload = (self.root / member).read_bytes()
            members.append((member, payload))
        members.extend(extra)
        apk = Path(self.temporary.name) / "qfli-toolchain-json-1.0.0-android-arm64-x64.apk"
        apk.write_bytes(zip_bytes([(name, payload) for name, payload in members if name != drop], aligned=True))
        return apk

    def inspect_apk(self, apk):
        return inspector.inspect_package(apk, self.root, "1.0.0", "1", "unsigned")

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
            self.assertEqual(files, sorted([generator.DRIVER_FILE, generator.VM_FILE]))

    def test_staged_assets_and_documents_match_packaged_bytes(self):
        data = self.build_apk().read_bytes()
        entries = inspector.read_zip(data)
        for row in self.manifest["assets"]["files"]:
            member = "assets/" + row["source"]["assetPath"]
            payload = inspector.extract_member(data, entries[member])
            self.assertEqual(payload, (self.root / member).read_bytes())
            self.assertEqual(len(payload), row["size"])
            self.assertEqual(sha256(payload), row["sha256"])
        for path in generator.REQUIRED_NOTICE_PATHS:
            self.assertIn("assets/qfli-toolchain/" + path, entries)
        for asset in (inspector.MANIFEST_ASSET, inspector.CAPABILITIES_ASSET):
            payload = inspector.extract_member(data, entries["assets/" + asset])
            self.assertEqual(payload, (self.root / "assets" / asset).read_bytes())

    def test_synthetic_labelled_apk_passes_the_actual_package_inspector(self):
        report = self.inspect_apk(self.build_apk())
        self.assertEqual(report["status"], "package-gate-passed")
        self.assertEqual(report["application"], {"label": "QFLI JSON toolchain", "hasCode": "false"})
        self.assertEqual(report["nativeByAbi"], {"arm64-v8a": 2, "x86_64": 2})
        self.assertEqual(report["assets"]["members"], len(self.manifest["assets"]["files"]))
        self.assertTrue(report["alignment"]["zipAlign4"])
        self.assertTrue(report["alignment"]["zipAlign16k"])
        self.assertFalse(report["acceptance"]["releaseSigning"])
        self.assertEqual(report["signing"]["state"], "unsigned")

    def test_missing_asset_is_rejected_through_the_actual_package_inspector(self):
        member = "assets/qfli-toolchain/" + WORKER_ROWS[0]
        apk = self.build_apk(drop=member)
        with self.assertRaisesRegex(inspector.Rejected, "the APK lacks a declared asset member " + member):
            self.inspect_apk(apk)

    def test_extra_asset_is_rejected_through_the_actual_package_inspector(self):
        apk = self.build_apk(extra=(("assets/qfli-toolchain/undeclared.txt", b"extra"),))
        with self.assertRaisesRegex(inspector.Rejected, "the APK carries an undeclared asset member or lacks a declared one"):
            self.inspect_apk(apk)

    def test_native_inventory_gate_is_preserved_through_the_actual_inspector(self):
        member = "lib/arm64-v8a/libunexpected.so"
        apk = self.build_apk(extra=((member, elf(kind="shared")),))
        with self.assertRaisesRegex(inspector.Rejected, "undeclared or missing native member for arm64-v8a"):
            self.inspect_apk(apk)
        member = "lib/x86_64/" + generator.DRIVER_FILE
        apk = self.build_apk(drop=member)
        with self.assertRaisesRegex(inspector.Rejected, "the APK lacks an inventoried native member " + member):
            self.inspect_apk(apk)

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

    def test_merged_manifest_surface_accepts_the_existing_application_label(self):
        elements = manifest_elements(self.manifest)
        merged = inspector.check_manifest_elements(elements, {"version": "1.0.0"})
        self.assertEqual(merged["actions"], self.manifest["actions"])
        self.assertEqual(merged["commands"], {})
        self.assertEqual(merged["application"], {"label": "QFLI JSON toolchain", "hasCode": "false"})

    def test_binary_manifest_decodes_compiled_strings_and_booleans(self):
        for has_code in ("false", "true"):
            for include_raw in (False, True):
                with self.subTest(has_code=has_code, include_raw=include_raw):
                    elements = manifest_elements(self.manifest, has_code=has_code)
                    self.assertEqual(inspector.parse_axml(binary_manifest(elements, include_raw=include_raw)), elements)
                    if has_code == "true":
                        with self.assertRaisesRegex(inspector.Rejected, "must explicitly declare hasCode=false"):
                            inspector.check_manifest_elements(inspector.parse_axml(binary_manifest(elements)), {})

    def test_manifest_requires_explicit_has_code_false(self):
        for has_code in (None, "true", "0"):
            with self.subTest(has_code=has_code):
                elements = manifest_elements(self.manifest, has_code=has_code)
                with self.assertRaisesRegex(inspector.Rejected, "must explicitly declare hasCode=false"):
                    inspector.check_manifest_elements(elements, {"version": "1.0.0"})
        elements = manifest_elements(self.manifest, label=None)
        merged = inspector.check_manifest_elements(elements, {"version": "1.0.0"})
        self.assertEqual(merged["application"], {"label": None, "hasCode": "false"})

    def test_forbidden_component_rejects(self):
        for tag in (
            "uses-permission", "uses-permission-sdk-23", "uses-permission-sdk-m",
            "activity", "activity-alias", "service", "receiver", "provider", "uses-library",
        ):
            with self.subTest(tag=tag):
                elements = manifest_elements(self.manifest)
                forbidden = inspector.AxmlElement(tag, ())
                if tag.startswith("uses-permission"):
                    elements.insert(1, forbidden)
                else:
                    elements.append(forbidden)
                with self.assertRaisesRegex(inspector.Rejected, "a forbidden " + tag + " element"):
                    inspector.check_manifest_elements(inspector.parse_axml(binary_manifest(elements)), {"version": "1.0.0"})


if __name__ == "__main__":
    unittest.main()
