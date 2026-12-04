"""Hosted-only literal ZIP mutation fixtures for three-way payload comparison.

These synthetic containers prove comparator rejection/equality behavior only.
They are not APK installation, real ELF/runtime or release evidence. Fixtures
use no producer/generator to construct their expected payloads.
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest import mock
import warnings
import zipfile
import zlib

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("cloud-only: payload comparator regressions run in GitHub Actions")

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import compare_json_toolchain_payloads as comparator  # noqa: E402

SHA = "1234567890abcdef1234567890abcdef12345678"
RUN = "123456789"
ATTEMPT = "2"
ASSETS = "assets/qfli-toolchain/"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def native_header(machine: int, label: bytes) -> bytes:
    # Literal ELF64 header sufficient for this comparator's ABI check. No load
    # segments are supplied: the real package inspector owns full ELF proof.
    header = bytearray(64)
    header[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHI", header, 16, 3, machine, 1)
    struct.pack_into("<H", header, 52, 64)
    return bytes(header) + label


def fixture_payloads() -> dict[str, bytes]:
    rows = {
        ASSETS + "manifest.json": b'{"platforms":{"android":{"profile":"literal"}}}',
        ASSETS + "capabilities.json": b'{"revision":1,"actions":["validate","format"]}',
        ASSETS + "profiles/android.json": b'{"commands":{},"actions":["validate","format"]}',
        ASSETS + "worker/toolchain/json_worker.dart": b"void main() {}\n",
        ASSETS + "worker/lib/json/json_toolchain_adapter.dart": b"// adapter\n",
        ASSETS + "worker/lib/json/json_workbench.dart": b"// editor parser\n",
        ASSETS + "notices/PicoSHA2-LICENSE": b"literal pico notice\n",
        ASSETS + "notices/nlohmann-json-LICENSE.MIT": b"literal json notice\n",
        ASSETS + "notices/extra-notice": b"all staged controlled files count\n",
        ASSETS + "worker/empty.dat": b"",
    }
    for abi, machine in (("arm64-v8a", 183), ("x86_64", 62)):
        for name in ("libqfli_toolchain.so", "libqfli_dartvm.so", "libqfli_dart_sdk.so", "libdependency.so"):
            rows[f"lib/{abi}/{name}"] = native_header(machine, (abi + name).encode("ascii"))
        for relative, content in (
            ("lib/core/core.dart", b"// core\n"),
            ("lib/_internal/vm_platform.dill", b"literal dill bytes"),
            ("LICENSE", b"SDK license\n"),
            ("version", b"3.13.5\n"),
        ):
            rows[f"{ASSETS}data/{abi}/dart-sdk/{relative}"] = content + abi.encode("ascii")
    return rows


def member(name: str, payload: bytes, *, mode: int = stat.S_IFREG | 0o644, compression: int = zipfile.ZIP_STORED, extra: bytes = b"") -> tuple[zipfile.ZipInfo, bytes]:
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = mode << 16
    info.compress_type = compression
    info.extra = extra
    return info, payload


def write_zip(path: Path, payloads: dict[str, bytes], *, extra=(), compression=zipfile.ZIP_STORED) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(path, "w") as archive:
            for name, payload in payloads.items():
                archive.writestr(*member(name, payload, compression=compression))
            for info, payload in extra:
                archive.writestr(info, payload)


def central_entry(blob: bytes, name: str) -> tuple[int, int, int]:
    # EOCD first: never accidentally mutate a header signature inside a payload.
    end = blob.rfind(b"PK\x05\x06")
    if end < 0:
        raise AssertionError("fixture EOCD missing")
    count = struct.unpack_from("<H", blob, end + 10)[0]
    offset = struct.unpack_from("<I", blob, end + 16)[0]
    for _ in range(count):
        if blob[offset:offset + 4] != b"PK\x01\x02":
            raise AssertionError("fixture central header missing")
        length, extra, comment = struct.unpack_from("<HHH", blob, offset + 28)
        local = struct.unpack_from("<I", blob, offset + 42)[0]
        actual = blob[offset + 46:offset + 46 + length].decode("utf-8")
        if actual == name:
            return offset, local, end
        offset += 46 + length + extra + comment
    raise AssertionError("fixture member missing")


class PayloadComparisonTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="json-payload-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.product = self.root / "product.apk"
        self.extension = self.root / "extension.apk"
        self.payloads = fixture_payloads()
        for name, payload in self.payloads.items():
            path = self.stage_path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        # Stage metadata is intentionally not authority for controlled bytes.
        (self.stage / "runtime-inventory.json").write_text('{"not":"trusted"}', encoding="utf-8")
        self.environ = mock.patch.dict(os.environ, {
            "GITHUB_ACTIONS": "true", "GITHUB_SHA": SHA,
            "GITHUB_RUN_ID": RUN, "GITHUB_RUN_ATTEMPT": ATTEMPT,
        })
        self.environ.start()
        self.addCleanup(self.environ.stop)
        self.pack()

    def stage_path(self, member_name: str) -> Path:
        if member_name.startswith("lib/"):
            return self.stage / ("jniLibs/" + member_name[4:])
        return self.stage / member_name

    def pack(self, *, product=None, extension=None, product_extra=(), extension_extra=(), compression=zipfile.ZIP_STORED):
        product_rows = dict(self.payloads if product is None else product)
        product_rows.update({
            "AndroidManifest.xml": b"literal product manifest",
            "classes.dex": b"literal product dex",
            "lib/armeabi-v7a/libflutter.so": b"unrelated product library",
            "lib/arm64-v8a/libapp.so": b"unrelated app code",
            "assets/flutter_assets/AssetManifest.bin": b"unrelated Flutter asset",
        })
        extension_rows = dict(self.payloads if extension is None else extension)
        extension_rows["AndroidManifest.xml"] = b"literal extension manifest"
        write_zip(self.product, product_rows, extra=product_extra, compression=compression)
        write_zip(self.extension, extension_rows, extra=extension_extra, compression=compression)

    def compare(self, **identity):
        values = {"source_sha": SHA, "run_id": RUN, "run_attempt": ATTEMPT}
        values.update(identity)
        return comparator.compare_payloads(self.product, self.extension, self.stage, **values)

    def blocked(self, pattern=None):
        return self.assertRaisesRegex(comparator.ComparisonError, pattern or ".+")

    def product_parts(self, abi):
        # Android puts common assets in the base. Native files can move to an
        # ABI config; each APK has its own unrelated manifest and resource IDs.
        base = {"AndroidManifest.xml": b"base manifest", "resources.arsc": b"base resources"}
        config = {"AndroidManifest.xml": b"config manifest", "resources.arsc": b"config resources"}
        for path, payload in self.payloads.items():
            if path.startswith(f"lib/{abi}/"):
                config[path] = payload
            elif path.startswith(ASSETS):
                if not path.startswith(ASSETS + "data/") or path.startswith(f"{ASSETS}data/{abi}/"):
                    base[path] = payload
        config[f"lib/{abi}/libqfli_git.so"] = b"separately verified product plugin"
        config[f"lib/{abi}/libapp.so"] = b"Flutter code"
        return base, config

    def selected(self, paths, abi):
        return comparator.compare_payloads(
            paths, self.extension, self.stage, source_sha=SHA, run_id=RUN,
            run_attempt=ATTEMPT, product_abi=abi,
        )

    def test_selected_normal_split_and_targeted_set_bind_actual_apks_and_member_suppliers(self):
        universal = self.compare()
        config_apk = self.root / "config.apk"
        for abi in ("arm64-v8a", "x86_64"):
            base, config = self.product_parts(abi)
            for paths in ([self.product], [self.product, config_apk]):
                with self.subTest(abi=abi, count=len(paths)):
                    if len(paths) == 1:
                        write_zip(self.product, {**base, **config})
                    else:
                        write_zip(self.product, base)
                        write_zip(config_apk, config, compression=zipfile.ZIP_DEFLATED)
                    result = self.selected(paths, abi)
                    self.assertEqual(result["productAbi"], abi)
                    self.assertNotIn("productApk", result)
                    self.assertEqual(result["productApks"], [{
                        "file": path.name, "size": path.stat().st_size, "sha256": sha256(path.read_bytes()),
                    } for path in paths])
                    self.assertEqual(result["extensionApk"], universal["extensionApk"])
                    self.assertEqual(result["stagedControlledTreeSha256"], universal["stagedControlledTreeSha256"])
                    self.assertEqual(result["claims"], universal["claims"])
                    self.assertEqual(result["controlledFileCount"], len(self.payloads))
                    self.assertEqual({row["path"] for row in result["files"]}, set(self.payloads))
                    for row in result["files"]:
                        name = row["path"]
                        self.assertEqual(row["sha256"], sha256(self.payloads[name]))
                        if name in config:
                            expected = len(paths) - 1
                        elif name in base:
                            expected = 0
                        else:
                            expected = None
                        self.assertEqual(row["productApkIndex"], expected)

    def test_selected_set_requires_common_worker_sdk_and_native_members(self):
        abi = "arm64-v8a"
        base, config = self.product_parts(abi)
        for name in (
            ASSETS + "manifest.json", ASSETS + "profiles/android.json", ASSETS + "worker/empty.dat",
            ASSETS + "worker/toolchain/json_worker.dart", ASSETS + "data/arm64-v8a/dart-sdk/lib/core/core.dart",
            "lib/arm64-v8a/libqfli_dartvm.so", "lib/arm64-v8a/libdependency.so",
        ):
            with self.subTest(name=name):
                rows = {**base, **config}
                del rows[name]
                write_zip(self.product, rows)
                with self.blocked("product controlled payload set differs"):
                    self.selected(self.product, abi)

    def test_selected_set_rejects_cross_apk_duplicates_and_file_directory_shadowing(self):
        base, config = self.product_parts("x86_64")
        config_apk = self.root / "config.apk"
        name = ASSETS + "manifest.json"
        write_zip(self.product, base)
        for extra, message in (
            ([member(name, base[name])], "duplicate controlled member"),
            ([member(name, b"different bytes")], "duplicate controlled member"),
            ([member("assets", b"file masks base assets")], "shadows a controlled directory"),
            ([member(name + "/", b"", mode=stat.S_IFDIR | 0o755)], "shadows a controlled file"),
            ([member(name + "/nested", b"file masks base manifest")], "shadows a controlled file"),
        ):
            with self.subTest(message=message):
                write_zip(config_apk, config, extra=extra)
                with self.blocked(message):
                    self.selected([self.product, config_apk], "x86_64")

    def test_selected_set_forbids_foreign_native_libs_and_compares_all_packaged_assets(self):
        base, config = self.product_parts("arm64-v8a")
        data = ASSETS + "data/x86_64/dart-sdk/version"
        rows = {**base, **config, data: self.payloads[data]}
        write_zip(self.product, rows)
        evidence = self.selected(self.product, "arm64-v8a")
        self.assertEqual(next(row for row in evidence["files"] if row["path"] == data)["productApkIndex"], 0)
        for name in ("lib/x86_64/libqfli_dartvm.so", "lib/armeabi-v7a/libqfli_git.so", "lib/x86_64/libflutter.so"):
            with self.subTest(name=name):
                write_zip(self.product, {**rows, name: b"foreign"})
                with self.blocked("foreign ABI"):
                    self.selected(self.product, "arm64-v8a")
        for name in (data, ASSETS + "worker/toolchain/json_worker.dart", "lib/arm64-v8a/libdependency.so"):
            with self.subTest(name=name):
                write_zip(self.product, {**rows, name: rows[name][:-1] + b"!"})
                with self.blocked("controlled payload bytes differ"):
                    self.selected(self.product, "arm64-v8a")
        write_zip(self.product, {**rows, ASSETS + "data/x86_64/dart-sdk/injected": b"extra data"})
        with self.blocked("product controlled payload set differs"):
            self.selected(self.product, "arm64-v8a")

    def test_selected_arm64_comparison_still_refuses_broken_universal_x64_extension(self):
        base, config = self.product_parts("arm64-v8a")
        write_zip(self.product, {**base, **config})
        for name in ("lib/x86_64/libqfli_toolchain.so", ASSETS + "data/x86_64/dart-sdk/version"):
            for operation in ("missing", "changed"):
                with self.subTest(name=name, operation=operation):
                    rows = dict(self.payloads)
                    if operation == "missing":
                        del rows[name]
                    else:
                        rows[name] = rows[name][:-1] + b"!"
                    write_zip(self.extension, rows)
                    with self.blocked("extension controlled payload set differs|controlled payload bytes differ"):
                        self.selected(self.product, "arm64-v8a")

    def test_selected_set_rejects_aliases_even_when_no_controlled_member_is_repeated(self):
        base, config = self.product_parts("x86_64")
        write_zip(self.product, {**base, **config})
        extra = self.root / "language.apk"
        copy = self.root / "other-language.apk"
        write_zip(extra, {"resources.arsc": b"localization"})
        copy.write_bytes(extra.read_bytes())
        for other in (extra, copy):
            with self.subTest(other=other):
                with self.blocked("duplicate"):
                    self.selected([self.product, extra, other], "x86_64")
        with self.blocked("multiple product APKs require"):
            self.selected([self.product, extra], None)
        with self.blocked("unsupported selected"):
            self.selected(self.product, "armeabi-v7a")

    def test_selected_set_shares_count_zip_size_directory_and_expansion_bounds(self):
        base, config = self.product_parts("arm64-v8a")
        # Fillers put the combined product above the universal extension in
        # every dimension, so an aggregate-only failure can be distinguished.
        for i in range(40):
            base[f"assets/base-{i}.bin"] = b"B" * 64
            config[f"assets/config-{i}.bin"] = b"C" * 64
        config_apk = self.root / "config.apk"
        write_zip(self.product, base)
        write_zip(config_apk, config)
        paths = [self.product, config_apk]
        zip_sizes = [path.stat().st_size for path in paths]
        entries = [len(rows) for rows in (base, config)]
        expanded = [sum(map(len, rows.values())) for rows in (base, config)]
        directories = []
        for path in paths:
            blob = path.read_bytes()
            directories.append(struct.unpack_from("<I", blob, blob.rindex(b"PK\x05\x06") + 12)[0])
        for constant, limit, error in (
            ("MAX_PRODUCT_APKS", 1, "product APK count"),
            ("MAX_APK_BYTES", sum(zip_sizes) - 1, "bound for the set"),
            ("MAX_ENTRIES", sum(entries) - 1, "set ZIP directory"),
            ("MAX_DIRECTORY_BYTES", sum(directories) - 1, "set ZIP directory"),
            ("MAX_APK_UNCOMPRESSED_BYTES", sum(expanded) - 1, "set expanded byte"),
        ):
            with self.subTest(constant=constant), mock.patch.object(comparator, constant, limit):
                with self.blocked(error):
                    self.selected(paths, "arm64-v8a")

    def test_cli_selected_set_accepts_repeated_product_apk_only_with_abi(self):
        base, config = self.product_parts("x86_64")
        config_apk = self.root / "split_config.x86_64.apk"
        output = self.root / "selected.json"
        write_zip(self.product, base)
        write_zip(config_apk, config)
        args = [
            "--product-apk", str(self.product), "--product-apk", str(config_apk),
            "--extension-apk", str(self.extension), "--runtime-root", str(self.stage),
            "--source-sha", SHA, "--run-id", RUN, "--run-attempt", ATTEMPT, "--output", str(output),
        ]
        with redirect_stderr(io.StringIO()):
            self.assertEqual(comparator.main(args), 2)
        self.assertFalse(output.exists())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(comparator.main([*args, "--product-abi", "x86_64"]), 0)
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), self.selected([self.product, config_apk], "x86_64"))

    def test_exact_three_way_bytes_and_internal_run_binding(self):
        evidence = self.compare()
        self.assertEqual(evidence["sourceSha"], SHA)
        self.assertEqual(evidence["runId"], RUN)
        self.assertEqual(evidence["runAttempt"], ATTEMPT)
        self.assertEqual(evidence["abis"], ["arm64-v8a", "x86_64"])
        self.assertEqual(evidence["productApk"]["sha256"], sha256(self.product.read_bytes()))
        self.assertEqual(evidence["extensionApk"]["sha256"], sha256(self.extension.read_bytes()))
        self.assertEqual(evidence["controlledFileCount"], len(self.payloads))
        self.assertEqual(evidence["controlledBytes"], sum(map(len, self.payloads.values())))
        for row in evidence["files"]:
            self.assertEqual(row["size"], len(self.payloads[row["path"]]))
            self.assertEqual(row["sha256"], sha256(self.payloads[row["path"]]))
            self.assertEqual((self.stage / row["stagePath"]).read_bytes(), self.payloads[row["path"]])
        self.assertEqual(evidence["claims"], {
            "runtimeBuildReceipt": False, "releaseQualification": False,
            "availability": False, "publicSchema": False,
        })
        self.assertNotIn("schema", evidence)
        self.assertNotIn("producer", evidence)
        self.assertNotIn(str(self.root), json.dumps(evidence))
        self.assertEqual(self.compare(), evidence)

    def test_approved_api_and_internal_evidence_keys_are_closed(self):
        evidence = self.compare()
        self.assertEqual(set(evidence), {
            "kind", "sourceSha", "runId", "runAttempt", "abis", "productApk",
            "extensionApk", "stagedControlledTreeSha256", "controlledFileCount",
            "controlledBytes", "files", "comparison", "claims", "limits",
        })
        self.assertEqual(evidence["kind"], "internal-json-toolchain-payload-comparison")
        self.assertEqual(evidence["comparison"], "byte-identical-in-stage-product-and-extension")
        self.assertEqual([row["path"] for row in evidence["files"]], sorted(self.payloads))
        for label, path in (("productApk", self.product), ("extensionApk", self.extension)):
            self.assertEqual(evidence[label], {
                "file": path.name, "size": path.stat().st_size,
                "sha256": sha256(path.read_bytes()),
            })
        for row in evidence["files"]:
            self.assertEqual(set(row), {"path", "stagePath", "size", "sha256"})
        inventory = json.dumps(evidence["files"], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        self.assertEqual(evidence["stagedControlledTreeSha256"], sha256(inventory))

    def test_stored_and_deflated_bytes_compare_despite_zip_metadata_differences(self):
        self.pack(compression=zipfile.ZIP_DEFLATED)
        self.assertEqual(self.compare()["controlledFileCount"], len(self.payloads))
        self.pack(product_extra=[member("assets/", b"", mode=stat.S_IFDIR | 0o755)])
        self.assertEqual(self.compare()["controlledFileCount"], len(self.payloads))

    def test_every_controlled_member_missing_or_changed_in_either_apk_fails(self):
        for target in ("product", "extension"):
            for name in self.payloads:
                for operation in ("missing", "changed"):
                    with self.subTest(target=target, name=name, operation=operation):
                        rows = dict(self.payloads)
                        if operation == "missing":
                            del rows[name]
                        else:
                            rows[name] = rows[name] + b"mutation"
                        self.pack(**{target: rows})
                        with self.blocked("controlled (payload set|member size|payload bytes)"):
                            self.compare()

    def test_equal_both_apks_cannot_override_staged_bytes(self):
        for name in (ASSETS + "profiles/android.json", "lib/x86_64/libqfli_dartvm.so", ASSETS + "worker/lib/json/json_workbench.dart"):
            with self.subTest(name=name):
                rows = dict(self.payloads)
                rows[name] = rows[name][:-1] + bytes([rows[name][-1] ^ 1])
                self.pack(product=rows, extension=rows)
                with self.blocked("controlled payload bytes differ"):
                    self.compare()

    def test_stage_mutation_is_not_hidden_by_stale_inventory(self):
        name = ASSETS + "data/arm64-v8a/dart-sdk/lib/core/core.dart"
        self.stage_path(name).write_bytes(b"changed source")
        with self.blocked("controlled member size differs"):
            self.compare()

    def test_extra_controlled_assets_and_native_payloads_fail(self):
        for target in ("product", "extension"):
            for name in (
                ASSETS + "extra.txt", ASSETS + "profiles/other.json",
                ASSETS + "data/armeabi-v7a/dart-sdk/version",
                "lib/arm64-v8a/libqfli_extra.so",
                "lib/armeabi-v7a/libqfli_dartvm.so",
                "lib/wrong/libdependency.so",
                "lib/arm64-v8a/nested/libdependency.so",
            ):
                with self.subTest(target=target, name=name):
                    rows = {**self.payloads, name: b"unexpected"}
                    self.pack(**{target: rows})
                    with self.blocked("controlled payload set differs"):
                        self.compare()
        self.pack(extension={**self.payloads, "lib/arm64-v8a/libforeign.so": b"foreign"})
        with self.blocked("extension controlled payload set differs"):
            self.compare()

    def test_product_preserves_exact_git_plugin_paths_outside_shared_payloads(self):
        baseline = self.compare()
        git = {
            f"lib/{abi}/libqfli_git.so": f"unrelated product Git plugin: {abi}".encode("ascii")
            for abi in ("armeabi-v7a", "arm64-v8a", "x86_64")
        }
        self.pack(product={**self.payloads, **git})
        evidence = self.compare()
        self.assertEqual([row["path"] for row in evidence["files"]], sorted(self.payloads))
        self.assertEqual(evidence["controlledFileCount"], baseline["controlledFileCount"])
        self.assertEqual(evidence["stagedControlledTreeSha256"], baseline["stagedControlledTreeSha256"])
        self.assertEqual(evidence["extensionApk"], baseline["extensionApk"])
        self.assertEqual(evidence["productApk"]["sha256"], sha256(self.product.read_bytes()))
        with zipfile.ZipFile(self.product) as archive:
            for name, payload in git.items():
                self.assertEqual(archive.read(name), payload)

    def test_product_git_exemption_never_opens_extension_native_set(self):
        for abi in ("armeabi-v7a", "arm64-v8a", "x86_64"):
            with self.subTest(abi=abi):
                name = f"lib/{abi}/libqfli_git.so"
                self.pack(extension={**self.payloads, name: b"not an extension runtime library"})
                with self.blocked("extension controlled payload set differs"):
                    self.compare()

    def test_product_git_exemption_is_not_a_basename_prefix_or_abi_wildcard(self):
        for name in (
            "lib/wrong/libqfli_git.so", "lib/arm64-v8a-extra/libqfli_git.so",
            "lib/arm64-v8a/nested/libqfli_git.so", "lib/libqfli_git.so",
            "lib/arm64-v8a/libqfli_git_extra.so", "lib/arm64-v8a/libqfli_git.so.1",
            "lib/arm64-v8a/libqfli_unknown_runtime.so",
            "lib/armeabi-v7a/libqfli_dart_sdk.so", "lib/wrong/libdependency.so",
        ):
            with self.subTest(name=name):
                self.pack(product={**self.payloads, name: b"unexpected alias"})
                with self.blocked("product controlled payload set differs"):
                    self.compare()

    def test_staged_git_basename_takes_precedence_over_product_exemption(self):
        name = "lib/arm64-v8a/libqfli_git.so"
        payload = native_header(183, b"staged collision must remain controlled")
        self.stage_path(name).write_bytes(payload)
        rows = {**self.payloads, name: payload}
        self.pack(product=rows, extension=rows)
        self.assertIn(name, [row["path"] for row in self.compare()["files"]])
        self.pack(product=self.payloads, extension=rows)
        with self.blocked("product controlled payload set differs"):
            self.compare()
        changed = {**rows, name: payload[:-1] + bytes([payload[-1] ^ 1])}
        self.pack(product=changed, extension=changed)
        with self.blocked("controlled payload bytes differ"):
            self.compare()
        # Even another normally exempt Git path becomes an extra staged alias.
        self.pack(product={**rows, "lib/armeabi-v7a/libqfli_git.so": payload}, extension=rows)
        with self.blocked("product controlled payload set differs"):
            self.compare()
        wrong = {**rows, name: native_header(62, b"wrong ABI at the exempt product path")}
        self.stage_path(name).write_bytes(wrong[name])
        self.pack(product=wrong, extension=wrong)
        with self.blocked("wrong ABI or layout"):
            self.compare()

    def test_required_stage_files_and_abis_cannot_be_missing(self):
        name = "lib/arm64-v8a/libqfli_toolchain.so"
        path = self.stage_path(name)
        path.unlink()
        with self.blocked("staged runtime lacks"):
            self.compare()
        path.write_bytes(self.payloads[name])
        (self.stage / "jniLibs" / "armeabi-v7a").mkdir()
        with self.blocked("staged ABI directory set differs"):
            self.compare()

    def test_required_worker_data_and_documents_missing_from_all_three_still_fail(self):
        for name in (
            ASSETS + "manifest.json", ASSETS + "capabilities.json",
            ASSETS + "worker/toolchain/json_worker.dart",
            ASSETS + "notices/PicoSHA2-LICENSE",
            ASSETS + "data/x86_64/dart-sdk/lib/core/core.dart",
        ):
            with self.subTest(name=name):
                path = self.stage_path(name)
                path.unlink()
                rows = {key: value for key, value in self.payloads.items() if key != name}
                self.pack(product=rows, extension=rows)
                with self.blocked("staged runtime lacks"):
                    self.compare()
                path.write_bytes(self.payloads[name])

    def test_wrong_abi_even_when_all_three_copies_agree_is_rejected(self):
        name = "lib/arm64-v8a/libqfli_dartvm.so"
        rows = dict(self.payloads)
        rows[name] = native_header(62, b"x64 incorrectly under arm64")
        self.stage_path(name).write_bytes(rows[name])
        self.pack(product=rows, extension=rows)
        with self.blocked("wrong ABI or layout"):
            self.compare()

    def test_elf_cannot_hide_in_data_even_when_all_three_copies_agree(self):
        name = ASSETS + "data/x86_64/dart-sdk/version"
        rows = {**self.payloads, name: native_header(62, b"not data")}
        self.stage_path(name).write_bytes(rows[name])
        self.pack(product=rows, extension=rows)
        with self.blocked("ELF payload is hidden"):
            self.compare()

    def test_duplicate_and_file_directory_collisions_fail_globally(self):
        for name in (ASSETS + "manifest.json", "classes.dex"):
            with self.subTest(name=name):
                self.pack(product_extra=[member(name, b"duplicate")])
                with self.blocked("duplicate ZIP path"):
                    self.compare()
        for extra in (
            [member("assets", b"file masks parent")],
            [member("classes.dex/", b"", mode=stat.S_IFDIR | 0o755)],
        ):
            self.pack(product_extra=extra)
            with self.blocked("duplicate ZIP path|traverses a file member"):
                self.compare()

    def test_unsafe_paths_rejected_even_outside_controlled_namespace(self):
        for name in (
            "../evil", "/absolute", "a/../b", "a/./b", "a//b", "C:/evil",
            "a\\b", "a\x01b", "a/", "a" * 256, "a/" * 65 + "b",
        ):
            with self.subTest(name=name):
                # a/ is a valid directory spelling, but this one carries data.
                self.pack(product_extra=[member(name, b"bad")])
                with self.blocked():
                    self.compare()

    def test_central_nul_truncation_and_local_name_mismatch_rejected(self):
        for raw_name in (b"AndroidManifest.xm\x00", b"AndroidManifest.xmZ"):
            self.pack()
            blob = bytearray(self.product.read_bytes())
            central, _, _ = central_entry(blob, "AndroidManifest.xml")
            self.assertEqual(len(raw_name), len(b"AndroidManifest.xml"))
            blob[central + 46:central + 46 + len(raw_name)] = raw_name
            self.product.write_bytes(blob)
            with self.blocked("NUL path|local and central paths differ"):
                self.compare()

    def test_zip_symlinks_special_files_and_link_extra_fields_fail(self):
        for mode in (stat.S_IFLNK | 0o777, stat.S_IFIFO | 0o644, stat.S_IFCHR | 0o644):
            with self.subTest(mode=mode):
                self.pack(product_extra=[member("unrelated-link", b"target", mode=mode)])
                with self.blocked("link, special file"):
                    self.compare()
        name = "unrelated-extra"
        link = b"target"
        asi = struct.pack("<HIHH", stat.S_IFLNK | 0o777, len(link), 0, 0) + link
        # Complete TLVs let ZipFile decode the archive, so this tests our
        # forbidden-kind policy rather than Python's malformed-extra wording.
        records = (
            (0x000D, struct.pack("<IIHH", 0, 0, 0, 0) + link),
            (0x756E, struct.pack("<I", zlib.crc32(asi)) + asi),
            # A matching CRC makes ZipInfo adopt this UTF-8 filename. Keep it
            # identical so fixture reads reach our strict forbidden-kind check.
            (0x7075, struct.pack("<BI", 1, zlib.crc32(name.encode("ascii"))) + name.encode("utf-8")),
            (0x0001, struct.pack("<QQ", 4, 4)),
        )
        for target in ("product", "extension"):
            for kind, data in records:
                with self.subTest(target=target, kind=kind):
                    extra = struct.pack("<HH", kind, len(data)) + data
                    self.pack(**{target + "_extra": [member(name, b"data", extra=extra)]})
                    with zipfile.ZipFile(getattr(self, target)) as archive:
                        self.assertEqual(archive.getinfo(name).extra, extra)
                        self.assertEqual(archive.read(name), b"data")
                    with self.blocked("^ZIP64, link or alternate-path extra field is not permitted$"):
                        self.compare()

    def test_malformed_zip_extras_fail_closed_without_python_message_matching(self):
        for target in ("product", "extension"):
            with self.subTest(target=target):
                valid = struct.pack("<HH", 0xCAFE, 1) + b"x"
                malformed = struct.pack("<HH", 0xCAFE, 3) + b"x"
                self.pack(**{target + "_extra": [member("unrelated-extra", b"data", extra=valid)]})
                self.assertEqual(self.compare()["controlledFileCount"], len(self.payloads))
                self.pack(**{target + "_extra": [member("unrelated-extra", b"data", extra=malformed)]})
                # Either parser may detect malformed bytes first. Both must
                # yield ComparisonError, independent of BadZipFile text.
                with self.assertRaises(comparator.ComparisonError):
                    self.compare()

    def test_zip_extra_fields_allow_alignment_but_reject_malformed_records(self):
        for extra in (
            b"\x00" * 3,
            struct.pack("<HH", 0xCAFE, 1) + b"x" + b"\x00" * 3,
            struct.pack("<HH", 0xCAFE, 0) * 4096,
        ):
            with self.subTest(extra_size=len(extra)):
                self.pack(product_extra=[member("unrelated-aligned", b"data", extra=extra)])
                self.assertEqual(self.compare()["controlledFileCount"], len(self.payloads))
        for extra in (b"\x01", struct.pack("<HH", 0xCAFE, 3) + b"x"):
            with self.subTest(malformed=extra):
                with self.blocked("malformed ZIP extra field|truncated ZIP extra field"):
                    comparator._extras(extra)

    @unittest.skipUnless(os.name == "posix", "hosted Linux link fixtures")
    def test_stage_symlinks_parent_links_hardlinks_and_apk_links_fail(self):
        name = ASSETS + "worker/toolchain/json_worker.dart"
        path = self.stage_path(name)
        path.unlink()
        target = self.root / "outside-worker"
        target.write_bytes(self.payloads[name])
        path.symlink_to(target)
        with self.blocked("link"):
            self.compare()
        path.unlink()
        os.link(target, path)
        with self.blocked("single-link"):
            self.compare()
        path.unlink()
        path.write_bytes(self.payloads[name])
        parent = self.stage / "assets"
        real_parent = self.stage / "assets-original"
        parent.rename(real_parent)
        parent.symlink_to(real_parent, target_is_directory=True)
        with self.blocked("link"):
            self.compare()
        parent.unlink()
        real_parent.rename(parent)
        alias = self.root / "alias.apk"
        alias.symlink_to(self.product)
        with self.blocked("link"):
            comparator.compare_payloads(alias, self.extension, self.stage, source_sha=SHA, run_id=RUN, run_attempt=ATTEMPT)

    @unittest.skipUnless(os.name == "posix", "hosted Linux link fixtures")
    def test_cancelled_symlink_components_are_rejected_before_normalization(self):
        container = self.root / "container"
        container.mkdir()
        target = container / "target"
        target.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(target, target_is_directory=True)
        # These paths resolve to different parents if alias is collapsed
        # lexically. Both parents contain otherwise admissible inputs.
        staged_alias = self.root / "alias" / ".." / "stage"
        product_alias = self.root / "alias" / ".." / "product.apk"
        (container / "stage").symlink_to(self.stage, target_is_directory=True)
        (container / "product.apk").write_bytes(self.product.read_bytes())
        for product, stage in ((product_alias, self.stage), (self.product, staged_alias)):
            with self.subTest(product=product, stage=stage):
                with self.blocked("link"):
                    comparator.compare_payloads(product, self.extension, stage, source_sha=SHA, run_id=RUN, run_attempt=ATTEMPT)
        with self.blocked("link"):
            comparator._output_path(self.root / "alias" / ".." / "evidence.json")

    @unittest.skipUnless(os.name == "posix", "hosted Linux link fixtures")
    def test_apk_parent_replaced_by_symlink_during_comparison_fails(self):
        parent = self.root / "apk-input"
        parent.mkdir()
        self.product = self.product.rename(parent / "product.apk")
        moved = self.root / "apk-input-original"
        original = comparator._digest
        calls = 0

        def replace_parent(stream):
            nonlocal calls
            digest = original(stream)
            calls += 1
            if calls == 3:
                parent.rename(moved)
                parent.symlink_to(moved, target_is_directory=True)
            return digest

        with mock.patch.object(comparator, "_digest", side_effect=replace_parent):
            with self.blocked("link"):
                self.compare()

    def test_encrypted_and_unsupported_compression_members_fail(self):
        for mutation in ("encrypted", "compression"):
            self.pack()
            blob = bytearray(self.product.read_bytes())
            central, local, _ = central_entry(blob, "classes.dex")
            if mutation == "encrypted":
                struct.pack_into("<H", blob, central + 8, 1)
                struct.pack_into("<H", blob, local + 6, 1)
            else:
                struct.pack_into("<H", blob, central + 10, 12)
                struct.pack_into("<H", blob, local + 8, 12)
            self.product.write_bytes(blob)
            with self.blocked("encrypted|unsupported ZIP compression"):
                self.compare()

    def test_corrupt_crc_and_local_central_size_disagreement_fail(self):
        name = ASSETS + "manifest.json"
        for mutation in ("payload", "size", "overlap"):
            self.pack()
            blob = bytearray(self.product.read_bytes())
            central, local, _ = central_entry(blob, name)
            if mutation == "payload":
                name_size, extra_size = struct.unpack_from("<HH", blob, local + 26)
                blob[local + 30 + name_size + extra_size] ^= 1
            elif mutation == "size":
                struct.pack_into("<I", blob, local + 22, 1)
            else:
                _, other_local, _ = central_entry(blob, ASSETS + "capabilities.json")
                struct.pack_into("<I", blob, central + 42, other_local)
            self.product.write_bytes(blob)
            with self.blocked():
                self.compare()

    def test_input_mutation_during_comparison_is_detected(self):
        original = comparator._digest
        calls = 0

        def mutate_stage(stream):
            nonlocal calls
            digest = original(stream)
            calls += 1
            if calls == 2:
                name = ASSETS + "worker/toolchain/json_worker.dart"
                self.stage_path(name).write_bytes(b"changed while comparing")
            return digest

        with mock.patch.object(comparator, "_digest", side_effect=mutate_stage):
            with self.blocked("size differs|changed"):
                self.compare()
        self.stage_path(ASSETS + "worker/toolchain/json_worker.dart").write_bytes(
            self.payloads[ASSETS + "worker/toolchain/json_worker.dart"]
        )
        calls = 0

        def mutate_product(stream):
            nonlocal calls
            digest = original(stream)
            calls += 1
            if calls == 3:
                with self.product.open("ab") as output:
                    output.write(b"changed after hashing")
            return digest

        with mock.patch.object(comparator, "_digest", side_effect=mutate_product):
            with self.blocked("input changed during comparison"):
                self.compare()

    def test_zip_budgets_and_zip64_or_multidisk_are_rejected_before_payload_read(self):
        for constant, value in (
            ("MAX_APK_BYTES", 1), ("MAX_MEMBER_BYTES", 1),
            ("MAX_APK_UNCOMPRESSED_BYTES", 1), ("MAX_ENTRIES", 1),
            ("MAX_DIRECTORY_BYTES", 1), ("MAX_STAGE_BYTES", 1),
            ("MAX_PATH_BYTES", 10),
        ):
            with self.subTest(constant=constant):
                with mock.patch.object(comparator, constant, value):
                    with self.blocked():
                        self.compare()
        for mutation in ("zip64", "multidisk", "count", "directory-size"):
            self.pack()
            blob = bytearray(self.product.read_bytes())
            end = blob.rfind(b"PK\x05\x06")
            if mutation == "zip64":
                struct.pack_into("<H", blob, end + 10, 0xFFFF)
            elif mutation == "multidisk":
                struct.pack_into("<H", blob, end + 4, 1)
            elif mutation == "count":
                struct.pack_into("<HH", blob, end + 8, 1, 1)
            else:
                struct.pack_into("<I", blob, end + 12, 1)
            self.product.write_bytes(blob)
            with self.blocked():
                self.compare()

    def test_hosted_identity_is_exact_and_closed_before_comparison(self):
        for values in (
            {"source_sha": "A" * 40}, {"source_sha": "a" * 40},
            {"source_sha": "a" * 39}, {"run_id": "0"},
            {"run_id": "001"}, {"run_id": "999"},
            {"run_attempt": "0"}, {"run_attempt": "3"},
        ):
            with self.subTest(values=values):
                with self.blocked("SHA|run ID|run attempt|identity differs"):
                    self.compare(**values)
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}):
            with self.blocked("only on GitHub Actions"):
                self.compare()

    def test_same_input_file_and_truncated_zip_are_rejected(self):
        with self.blocked():
            comparator.compare_payloads(self.product, self.product, self.stage, source_sha=SHA, run_id=RUN, run_attempt=ATTEMPT)
        self.product.write_bytes(b"not a zip")
        with self.blocked("ZIP end record"):
            self.compare()

    def test_cli_writes_only_new_external_internal_evidence_and_no_output_on_failure(self):
        output = self.root / "comparison.json"
        arguments = [
            "--product-apk", str(self.product), "--extension-apk", str(self.extension),
            "--runtime-root", str(self.stage), "--source-sha", SHA,
            "--run-id", RUN, "--run-attempt", ATTEMPT, "--output", str(output),
        ]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(comparator.main(arguments), 0)
        evidence = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(evidence["sourceSha"], SHA)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(comparator.main(arguments), 2)
        failed = self.root / "failed.json"
        self.pack(extension={})
        with redirect_stderr(io.StringIO()):
            self.assertEqual(comparator.main([*arguments[:-1], str(failed)]), 2)
        self.assertFalse(failed.exists())
        staged_output = self.stage / "must-not-write-evidence.json"
        with redirect_stderr(io.StringIO()):
            self.assertEqual(comparator.main([*arguments[:-1], str(staged_output)]), 2)
        self.assertFalse(staged_output.exists())
        with self.blocked("outside the repository"):
            comparator._output_path(comparator.REPOSITORY / "must-not-write-evidence.json")


if __name__ == "__main__":
    unittest.main()
