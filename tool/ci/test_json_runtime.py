"""Cloud-only regressions for the shared JSON Android runtime producer."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("cloud-only: runtime preparation regressions run in GitHub Actions")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_json_android_sdk as sdk_builder
import prepare_json_runtime as runtime
import record_runtime_staging as receipt_writer

SOURCE = Path(__file__).resolve().parents[2]
TERMUX_USR = "data/data/com.termux/files/usr"
RECEIPT_ENVIRONMENT = {
    "GITHUB_REPOSITORY": "azurekiln2333/qflistudio-json",
    "GITHUB_SHA": "0" * 40,
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_RUN_ID": "100",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_SERVER_URL": "https://github.com",
}
COMPILED_ENVIRONMENT = {
    **RECEIPT_ENVIRONMENT,
    "GITHUB_ACTIONS": "true",
    "RUNNER_ENVIRONMENT": "github-hosted",
    "GITHUB_WORKFLOW_REF": "azurekiln2333/qflistudio-json/.github/workflows/json-toolchain-runtime.yml@refs/pull/9/merge",
}


def elf_object(
    machine: int,
    *,
    pie: bool,
    needs=("libc.so",),
    align: int = 16384,
    e_type: int = 3,
    dynamic_tags: tuple[tuple[int, int], ...] = (),
) -> bytes:
    """Build a real ELF64 with PT_LOAD/PT_DYNAMIC/PT_INTERP and DT_NEEDED."""
    interp = b"/system/bin/linker64\x00"
    strings = [b"dart_shared_symbol"]
    offsets = {}
    for name in needs:
        place = len(b"\x00".join(strings)) + 1
        strings.append(name.encode())
        offsets[name] = place
    table = b"\x00".join(strings) + b"\x00"

    dyn_off = 0x2000
    dynamic_length = (len(needs) + 3 + len(dynamic_tags)) * 16
    strtab = dyn_off + dynamic_length
    dyn_entries = [(1, offsets[name]) for name in needs]  # DT_NEEDED
    dyn_entries.append((5, strtab))  # DT_STRTAB
    dyn_entries.append((0x6FFFFFFB, 0x08000000 if pie else 0))  # DT_FLAGS_1
    dyn_entries.extend(dynamic_tags)
    dyn_entries.append((0, 0))
    dynamic = b"".join(struct.pack("<qQ", tag, value) for tag, value in dyn_entries)
    assert len(dynamic) == dynamic_length
    text = b"\x90" * 256
    phnum = 4
    phoff = 64
    headers_size = phoff + phnum * 56
    text_off = 0x1000
    segment = dynamic + table
    size = strtab + len(table)

    ident = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\x00" * 8
    # Both fixtures stay ET_DYN; DF_1_PIE and the interpreter decide the kind.
    header = ident + struct.pack(
        "<HHIQQQIHHHHHH", e_type, machine, 1, 0, phoff, 0, 0, 64, 56, phnum, 64, 0, 0
    )
    phdrs = b""
    phdrs += struct.pack("<IIQQQQQQ", 1, 5, 0, 0, 0, headers_size, headers_size, align)
    phdrs += struct.pack("<IIQQQQQQ", 1, 6, dyn_off, dyn_off, dyn_off, len(segment),
                         len(segment), align)
    phdrs += struct.pack("<IIQQQQQQ", 2, 6, dyn_off, dyn_off, dyn_off, len(dynamic),
                         len(dynamic), 8)
    if pie:
        phdrs += struct.pack("<IIQQQQQQ", 3, 4, text_off, text_off, text_off,
                             len(interp), len(interp), 1)
    else:
        phdrs += struct.pack("<IIQQQQQQ", 1, 4, text_off, text_off, text_off, len(text),
                             len(text), align)
    out = bytearray(size)
    out[0:len(header)] = header
    out[phoff:phoff + len(phdrs)] = phdrs
    out[text_off:text_off + len(text)] = text
    if pie:
        out[text_off:text_off + len(interp)] = interp
    out[dyn_off:dyn_off + len(segment)] = segment
    return bytes(out)


def tar_bytes(entries: dict[str, bytes], links: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        seen_dirs: set[str] = set()
        for name in sorted(entries):
            parts = name.split("/")[:-1]
            for index in range(1, len(parts) + 1):
                directory = "/".join(parts[:index])
                if directory and directory not in seen_dirs:
                    seen_dirs.add(directory)
                    info = tarfile.TarInfo(directory)
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    archive.addfile(info)
            info = tarfile.TarInfo(name)
            payload = entries[name]
            info.size = len(payload)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(payload))
        for name, target in sorted((links or {}).items()):
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            info.mode = 0o777
            archive.addfile(info)
    return buffer.getvalue()


def ar_bytes(data: bytes) -> bytes:
    member = "data.tar"
    header = f"{member:<16}{0:<12}{0:<6}{0:<6}{100664:<8}{len(data):<10}`\n".encode()
    padding = b"\n" if len(data) % 2 else b""
    return b"!<arch>\n" + header + data + padding


def sdk_entries(machine: int) -> dict[str, bytes]:
    root = f"{TERMUX_USR}/lib/dart-sdk"
    return {
        f"{root}/bin/dartvm": elf_object(machine, pie=True),
        f"{root}/bin/dart": elf_object(machine, pie=True),
        f"{root}/bin/dartaotruntime": elf_object(machine, pie=True),
        f"{root}/lib/core/core.dart": b"class Object {}\n",
        f"{root}/lib/_internal/vm_platform.dill": b"not-an-elf-kernel-image",
        f"{root}/LICENSE": b"BSD 3-Clause\n",
        f"{root}/version": b"3.13.5\n",
        f"{root}/bin/dartvm.sym": b"symbol data",
    }


def deb_for(machine: int, size: int = 0, sha: str = "") -> bytes:
    return ar_bytes(tar_bytes(sdk_entries(machine)))


def contract_manifest_rows(inventory: dict) -> list[dict]:
    """Return only the manifest ``assets.files`` rows, as §4.1 shapes them."""
    return inventory["manifestAssets"]["files"]


class SdkCipdInventoryTests(unittest.TestCase):
    # Exact raw directory spellings and instances from the pinned SDK DEPS.
    BENCHMARKS = (
        ("sdk/benchmarks/FfiBoringssl/native/out/", "dart/benchmarks/ffiboringssl",
         "5J1bcB2JwkaympN71im8tGidV0jMgzJFRVedjnvGlOIC"),
        ("sdk/benchmarks/FfiCall/native/out/", "dart/benchmarks/fficall",
         "ebF5aRXKDananlaN4Y8b0bbCNHT1MnkGbWqfpCpiND4C"),
        ("sdk/benchmarks/NativeCall/native/out/", "dart/benchmarks/nativecall",
         "w1JKzCIHSfDNIjqnioMUPq0moCXKwX67aUfhyrvw4E0C"),
    )
    PREFIX = "https://chrome-infra-packages.appspot.com/"
    INVALID_DIRECTORIES = (
        "", "/", ".", "..", "sdk", "sdk/", "sdk/.", "sdk/..",
        "/sdk/benchmarks/out", "//sdk/benchmarks/out", "C:/sdk/benchmarks/out",
        "sdk//benchmarks/out/", "sdk/benchmarks/./out/", "sdk/benchmarks/../out/",
        "sdk/benchmarks/out//", "sdk/benchmarks/out///", "sdk\\benchmarks\\out",
        "sdk/benchmarks/out ", "sdk/benchmarks/out\t", "sdk/benchmarks/out\x00",
        "sdk/benchmarks/out?", "sdk/benchmarks/\u00e9",
    )

    def setUp(self):
        self.workspace = Path("hosted-sdk-checkout")
        self.client = self.workspace / "depot_tools/.cipd_client"
        patcher = mock.patch.object(sdk_builder, "command", return_value="")
        self.commands = patcher.start()
        self.addCleanup(patcher.stop)
        integrity_patcher = mock.patch.object(sdk_builder, "verify_cipd_integrity")
        self.integrity_check = integrity_patcher.start()
        self.addCleanup(integrity_patcher.stop)
        self.events = mock.Mock()
        self.events.attach_mock(self.commands, "command")
        self.events.attach_mock(self.integrity_check, "integrity")

    def inventories(self):
        resolved = {
            directory + ":" + package: {"url": self.PREFIX + package, "rev": instance}
            for directory, package, instance in self.BENCHMARKS
        }
        installed = {
            directory.removesuffix("/"): [{"package": package, "instanceId": instance}]
            for directory, package, instance in self.BENCHMARKS
        }
        return resolved, installed

    def query_installed(self, resolved, installed):
        self.events.reset_mock()
        response = {"result": {
            directory: [{"package": row["package"], "pin": {
                "package": row["package"], "instance_id": row["instanceId"],
            }} for row in rows]
            for directory, rows in installed.items()
        }}
        with mock.patch.object(sdk_builder, "read_json", return_value=response):
            return sdk_builder.installed_dependencies(
                self.client, self.workspace, resolved, "installed-before.json")

    def consumer_record(self, resolved, installed):
        pins = {
            "schemaVersion": 1,
            "depotTools": {
                "repository": sdk_builder.DEPOT_REPOSITORY,
                "revision": "1" * 40, "cipdClientVersion": "2" * 40,
                "cipdClientSha256": "3" * 64,
            },
            "pythonBootstrap": copy.deepcopy(runtime.PYTHON_BOOTSTRAP),
            "cipd": {package: instance for _, package, instance in self.BENCHMARKS},
        }
        record = {
            "inputs": copy.deepcopy(pins), "sdkRevision": sdk_builder.SDK_REVISION,
            "resolvedDependencies": {
                "sdk": {"url": "https://dart.googlesource.com/sdk.git", "rev": sdk_builder.SDK_REVISION},
                **copy.deepcopy(resolved),
            },
            "installedCipd": copy.deepcopy(installed),
            "toolFiles": {name: {"bytes": 32, "sha256": "4" * 64} for name in runtime.BUILD_TOOL_PATHS},
            "hostTools": {
                "python": {"path": "/usr/bin/python3", "version": "Python 3.14.4", "bytes": 32, "sha256": "5" * 64},
                "git": {"path": "/usr/bin/git", "version": "git version 2.53.0", "bytes": 32, "sha256": "6" * 64},
                "pythonModules": {"schema": {
                    "path": "depot_tools/third_party/schema/schema.py", "bytes": 32, "sha256": "7" * 64,
                }},
            },
        }
        return record, pins

    def assert_only_installed_query(self):
        self.assertEqual(self.commands.call_args_list, [mock.call(
            [str(self.client), "installed", "-root", str(self.workspace),
             "-json-output", str(self.workspace / "installed-before.json")], self.workspace)])
        self.integrity_check.assert_not_called()

    def test_real_benchmark_keys_allow_one_terminal_slash_without_rewriting_evidence(self):
        for terminal_slash in (True, False):
            with self.subTest(terminal_slash=terminal_slash):
                resolved, installed = self.inventories()
                if not terminal_slash:
                    resolved = {
                        directory.removesuffix("/") + ":" + package: {"url": self.PREFIX + package, "rev": instance}
                        for directory, package, instance in self.BENCHMARKS
                    }
                raw = json.dumps(resolved).encode("utf-8")
                self.commands.reset_mock()
                self.assertEqual(self.query_installed(resolved, installed), installed)
                self.assertEqual(json.dumps(resolved).encode("utf-8"), raw)
                self.assertEqual(self.events.mock_calls, [
                    mock.call.command([str(self.client), "installed", "-root", str(self.workspace),
                                       "-json-output", str(self.workspace / "installed-before.json")], self.workspace),
                    mock.call.integrity(self.client, self.workspace, installed),
                ])
                record, pins = self.consumer_record(resolved, installed)
                original = json.dumps(record).encode("utf-8")
                runtime.verify_compiled_inputs(record, pins)
                self.assertEqual(json.dumps(record).encode("utf-8"), original)
                for directory, package, instance in self.BENCHMARKS:
                    raw_directory = directory if terminal_slash else directory.removesuffix("/")
                    self.assertEqual(record["resolvedDependencies"][raw_directory + ":" + package]["rev"], instance)
                    self.assertEqual(record["installedCipd"][directory.removesuffix("/")],
                                     [{"package": package, "instanceId": instance}])

    def test_revinfo_url_conversion_keeps_all_three_raw_dependency_keys(self):
        resolved, installed = self.inventories()
        record, pins = self.consumer_record(resolved, installed)
        raw = {"sdk": copy.deepcopy(record["resolvedDependencies"]["sdk"])}
        for key, item in resolved.items():
            raw[key] = {"url": self.PREFIX + "p/" + item["url"].removeprefix(self.PREFIX)
                        + "/+/" + item["rev"], "rev": None}
        original_keys = [key.encode("utf-8") for key in raw]
        with mock.patch.object(sdk_builder, "read_json", return_value=raw):
            result = sdk_builder.resolved_dependencies(
                [], self.workspace, pins, "resolved-before.json")
        self.assertEqual([key.encode("utf-8") for key in result], original_keys)
        self.assertEqual(result, record["resolvedDependencies"])
        self.assertEqual(self.commands.call_args_list, [mock.call(
            ["revinfo", "--actual", "--output-json", str(self.workspace / "resolved-before.json")],
            self.workspace)])

    def test_noncanonical_resolved_directories_are_rejected_by_both_sides(self):
        for directory in self.INVALID_DIRECTORIES:
            with self.subTest(directory=directory):
                resolved, installed = self.inventories()
                original_key = next(iter(resolved))
                item = resolved.pop(original_key)
                resolved[directory + ":" + self.BENCHMARKS[0][1]] = item
                self.commands.reset_mock()
                with self.assertRaisesRegex(sdk_builder.BuildError, "resolved CIPD directory is invalid"):
                    self.query_installed(resolved, installed)
                self.assert_only_installed_query()
                record, pins = self.consumer_record(resolved, installed)
                with self.assertRaisesRegex(runtime.Blocked, "installed CIPD directory is invalid"):
                    runtime.verify_compiled_inputs(record, pins)

    def test_installed_directories_must_already_be_canonical(self):
        for directory in (*self.INVALID_DIRECTORIES, self.BENCHMARKS[0][0]):
            with self.subTest(directory=directory):
                resolved, installed = self.inventories()
                installed[directory] = installed.pop(self.BENCHMARKS[0][0].removesuffix("/"))
                self.commands.reset_mock()
                with self.assertRaisesRegex(sdk_builder.BuildError, "installed CIPD destination"):
                    self.query_installed(resolved, installed)
                self.assert_only_installed_query()
                record, pins = self.consumer_record(resolved, installed)
                with self.assertRaisesRegex(runtime.Blocked, "installed CIPD inventory differs"):
                    runtime.verify_compiled_inputs(record, pins)

    def test_destination_pin_extras_missing_and_duplicate_gates_stay_exact(self):
        for change in ("wrong-destination", "extra-pin", "missing-pin", "wrong-instance",
                       "duplicate-pin", "conflicting-installed-pin"):
            with self.subTest(change=change):
                resolved, installed = self.inventories()
                directory = self.BENCHMARKS[0][0].removesuffix("/")
                if change == "wrong-destination":
                    installed[directory + "-wrong"] = installed.pop(directory)
                elif change == "extra-pin":
                    installed[directory].append({"package": "fixture/extra", "instanceId": "8" * 40})
                elif change == "missing-pin":
                    del installed[directory]
                elif change == "wrong-instance":
                    installed[directory][0]["instanceId"] = "8" * 40
                else:
                    duplicate = copy.deepcopy(installed[directory][0])
                    if change == "conflicting-installed-pin":
                        duplicate["instanceId"] = "8" * 40
                    installed[directory].append(duplicate)
                self.commands.reset_mock()
                with redirect_stdout(io.StringIO()), self.assertRaises(sdk_builder.BuildError):
                    self.query_installed(resolved, installed)
                self.assert_only_installed_query()
                record, pins = self.consumer_record(resolved, installed)
                with self.assertRaisesRegex(runtime.Blocked, "installed CIPD inventory differs"):
                    runtime.verify_compiled_inputs(record, pins)

    def test_aliases_cannot_duplicate_a_canonical_directory_package(self):
        for conflicting in (False, True):
            with self.subTest(conflicting=conflicting):
                resolved, installed = self.inventories()
                directory, package, instance = self.BENCHMARKS[0]
                resolved[directory.removesuffix("/") + ":" + package] = {
                    "url": self.PREFIX + package, "rev": "8" * 40 if conflicting else instance,
                }
                self.commands.reset_mock()
                with self.assertRaisesRegex(sdk_builder.BuildError, "package repeats in a canonical directory"):
                    self.query_installed(resolved, installed)
                self.assert_only_installed_query()
                record, pins = self.consumer_record(resolved, installed)
                with self.assertRaisesRegex(runtime.Blocked, "instance conflicts|package repeats"):
                    runtime.verify_compiled_inputs(record, pins)

    def test_distinct_packages_can_share_one_canonical_directory(self):
        resolved, installed = self.inventories()
        first_directory = self.BENCHMARKS[0][0].removesuffix("/")
        second_directory, package, instance = self.BENCHMARKS[1]
        item = resolved.pop(second_directory + ":" + package)
        resolved[first_directory + ":" + package] = item
        installed[first_directory].extend(installed.pop(second_directory.removesuffix("/")))
        installed[first_directory].sort(key=lambda row: row["package"])
        self.assertEqual(self.query_installed(resolved, installed), installed)
        record, pins = self.consumer_record(resolved, installed)
        runtime.verify_compiled_inputs(record, pins)
        self.assertIn({"package": package, "instanceId": instance}, record["installedCipd"][first_directory])

    def test_resolved_package_lock_still_rejects_missing_extra_or_changed_pins(self):
        for change in ("missing", "extra", "changed"):
            with self.subTest(change=change):
                resolved, installed = self.inventories()
                if change == "missing":
                    del resolved[next(iter(resolved))]
                elif change == "extra":
                    resolved["sdk/extra:fixture/extra"] = {"url": self.PREFIX + "fixture/extra", "rev": "8" * 40}
                else:
                    resolved[next(iter(resolved))]["rev"] = "8" * 40
                record, pins = self.consumer_record(resolved, installed)
                with self.assertRaisesRegex(runtime.Blocked, "resolved CIPD closure differs"):
                    runtime.verify_compiled_inputs(record, pins)
                with mock.patch.object(sdk_builder, "read_json", return_value=record["resolvedDependencies"]):
                    with self.assertRaisesRegex(sdk_builder.BuildError, "actual CIPD closure differs"):
                        sdk_builder.resolved_dependencies([], self.workspace, pins, "resolved-before.json")

    def test_matching_pins_do_not_bypass_deployment_integrity_failure(self):
        resolved, installed = self.inventories()
        self.integrity_check.side_effect = sdk_builder.BuildError("CIPD integrity check reports actions")
        with self.assertRaisesRegex(sdk_builder.BuildError, "integrity check reports actions"):
            self.query_installed(resolved, installed)
        self.integrity_check.assert_called_once_with(self.client, self.workspace, installed)
        self.assertEqual(len(self.commands.call_args_list), 1)

    def test_difference_diagnostic_counts_both_triple_sets_and_shows_only_first_16(self):
        resolved = {
            f"sdk/expected/{index:02}/:fixture/pkg/{index:02}": {
                "url": self.PREFIX + f"fixture/pkg/{index:02}", "rev": "1" * 40,
            } for index in range(20)
        }
        installed = {
            f"sdk/actual/{index:02}": [{"package": f"fixture/pkg/{index:02}", "instanceId": "1" * 40}]
            for index in range(20)
        }
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(sdk_builder.BuildError, "installed CIPD pins differ"):
            self.query_installed(resolved, installed)
        payload = output.getvalue().strip().removeprefix("sdk-build: installed CIPD differences ")
        self.assertLessEqual(len(payload), 4096)
        self.assertEqual(json.loads(payload), {
            "missingCount": 20,
            "missing": [[f"sdk/expected/{index:02}", f"fixture/pkg/{index:02}", "1" * 40] for index in range(16)],
            "extraCount": 20,
            "extra": [[f"sdk/actual/{index:02}", f"fixture/pkg/{index:02}", "1" * 40] for index in range(16)],
        })
        self.assert_only_installed_query()

    def test_difference_diagnostic_includes_changed_instances_in_both_directions(self):
        resolved, installed = self.inventories()
        directory, package, instance = self.BENCHMARKS[0]
        directory = directory.removesuffix("/")
        installed[directory][0]["instanceId"] = "8" * 40
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(sdk_builder.BuildError, "installed CIPD pins differ"):
            self.query_installed(resolved, installed)
        payload = output.getvalue().strip().removeprefix("sdk-build: installed CIPD differences ")
        self.assertEqual(json.loads(payload), {
            "missingCount": 1, "missing": [[directory, package, instance]],
            "extraCount": 1, "extra": [[directory, package, "8" * 40]],
        })
        self.assert_only_installed_query()

    def test_difference_diagnostic_text_keeps_its_existing_bound(self):
        resolved, installed = self.inventories()
        installed = {"sdk/" + "x" * 3000 + f"/{index:02}": rows
                     for index, rows in enumerate(installed.values())}
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(sdk_builder.BuildError, "installed CIPD pins differ"):
            self.query_installed(resolved, installed)
        payload = output.getvalue().strip().removeprefix("sdk-build: installed CIPD differences ")
        self.assertLessEqual(len(payload), 4096)
        diagnostic = json.loads(payload)
        self.assertEqual((diagnostic["missingCount"], diagnostic["extraCount"]), (3, 3))
        expected = sorted([[directory.removesuffix("/"), package, instance]
                           for directory, package, instance in self.BENCHMARKS])
        actual = sorted([[directory, row["package"], row["instanceId"]]
                         for directory, rows in installed.items() for row in rows])
        self.assertEqual(diagnostic["missing"], expected[:len(diagnostic["missing"])])
        self.assertEqual(diagnostic["extra"], actual[:len(diagnostic["extra"])])
        self.assertLessEqual(len(diagnostic["missing"]), 16)
        self.assertLessEqual(len(diagnostic["extra"]), 16)
        self.assert_only_installed_query()


class SdkCipdIntegrityTests(unittest.TestCase):
    """Exercise the real mode-aware checker; only the external process is fake."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="qfli-sdk-integrity-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.workspace = self.root / "checkout"
        self.workspace.mkdir()
        self.client = self.root / "depot_tools/.cipd_client"
        self.expected = {
            directory.removesuffix("/"): [{"package": package, "instanceId": instance}]
            for directory, package, instance in reversed(SdkCipdInventoryTests.BENCHMARKS)
        }
        process_patcher = mock.patch.object(sdk_builder.subprocess, "run")
        self.subprocess = process_patcher.start()
        self.addCleanup(process_patcher.stop)
        self.started = 1_700_000_000_000_000_000
        clock = mock.patch.object(sdk_builder.time, "time_ns", return_value=self.started)
        clock.start()
        self.addCleanup(clock.stop)
        self.output_directories = []

    def checker_output(self, *, returncode=5, payload=b'{"result":null}', kind="regular"):
        def finish(argv, **kwargs):
            result_file = Path(argv[argv.index("-json-output") + 1])
            self.output_directories.append(result_file.parent)
            if kind == "directory":
                result_file.mkdir()
            elif kind == "symlink":
                target = result_file.parent / "target.json"
                target.write_bytes(payload)
                result_file.symlink_to(target)
            elif kind == "dangling-symlink":
                result_file.symlink_to(result_file.parent / "missing.json")
            elif kind == "fifo":
                os.mkfifo(result_file)
            elif kind == "hardlink":
                target = result_file.parent / "target.json"
                target.write_bytes(payload)
                os.link(target, result_file)
            elif kind != "missing":
                result_file.write_bytes(payload)
                stamp = self.started - 1 if kind == "stale" else self.started + 1_000_000_000
                os.utime(result_file, ns=(stamp, stamp))
            return sdk_builder.subprocess.CompletedProcess(argv, returncode)
        self.subprocess.side_effect = finish
        return finish

    def check(self, expected=None):
        with redirect_stdout(io.StringIO()):
            sdk_builder.verify_cipd_integrity(
                self.client, self.workspace, self.expected if expected is None else expected)

    def assert_scratch_removed(self):
        self.assertTrue(self.output_directories)
        for directory in self.output_directories:
            self.assertFalse(directory.exists())

    def test_exact_argv_sorted_ensure_and_private_sibling_paths(self):
        directory = SdkCipdInventoryTests.BENCHMARKS[0][0].removesuffix("/")
        self.expected[directory].insert(0, {"package": "fixture/zz", "instanceId": "9" * 40})
        original = copy.deepcopy(self.expected)
        finish = self.checker_output()

        def inspect(argv, **kwargs):
            self.assertEqual(argv[0:4], [str(self.client), "puppet-check-updates", "-root", str(self.workspace)])
            ensure_file = Path(argv[5])
            result_file = Path(argv[7])
            self.assertEqual(argv, [str(self.client), "puppet-check-updates", "-root", str(self.workspace),
                                    "-ensure-file", str(ensure_file), "-json-output", str(result_file),
                                    "-disable-network"])
            self.assertEqual(kwargs, {"cwd": self.workspace, "check": False, "text": True,
                                      "stdin": sdk_builder.subprocess.DEVNULL})
            self.assertEqual(ensure_file.name, "packages.ensure")
            self.assertEqual(result_file.name, "check.json")
            self.assertEqual(ensure_file.parent, result_file.parent)
            self.assertEqual(ensure_file.parent.parent, self.workspace.parent)
            self.assertTrue(ensure_file.parent.name.startswith("json-cipd-integrity-"))
            if os.name == "posix":
                self.assertEqual(sdk_builder.stat.S_IMODE(ensure_file.parent.stat().st_mode) & 0o077, 0)
            self.assertFalse(ensure_file.parent.is_relative_to(self.workspace))
            self.assertFalse(ensure_file.parent.is_relative_to(SOURCE))
            self.assertFalse(result_file.exists())
            self.assertFalse(result_file.is_symlink())
            lines = ["$ParanoidMode CheckIntegrity", "$OverrideInstallMode copy", ""]
            for subdir, rows in sorted(self.expected.items()):
                lines.append("@Subdir " + subdir)
                lines.extend(f'{row["package"]} {row["instanceId"]}'
                             for row in sorted(rows, key=lambda row: row["package"]))
                lines.append("")
            self.assertEqual(ensure_file.read_bytes(), "\n".join(lines).encode("ascii"))
            return finish(argv, **kwargs)

        self.subprocess.side_effect = inspect
        self.check()
        self.subprocess.assert_called_once()
        self.assertEqual(self.expected, original)
        self.assert_scratch_removed()
        self.assertEqual(list(self.workspace.iterdir()), [])

    def test_healthy_exit_5_requires_fresh_empty_strict_json(self):
        base = b'{"result":null}'
        at_limit = base + b' ' * (sdk_builder.MAX_INTEGRITY_JSON_BYTES - len(base))
        for payload in (b'{}', base, b'{"result":{}}', at_limit):
            with self.subTest(payload=payload):
                self.checker_output(payload=payload)
                with redirect_stdout(io.StringIO()) as output:
                    sdk_builder.verify_cipd_integrity(self.client, self.workspace, self.expected)
                self.assertNotIn(" diagnostic ", output.getvalue())
        self.assert_scratch_removed()

    def test_exit_zero_actions_fatal_and_other_codes_never_pass(self):
        actions = b'{"result":{"sdk/buildtools/sysroot/linux":{"to_repair":[{"pin":{},"repair_plan":{"to_relink":["usr/lib/x86_64-linux-gnu/libGL.so"]}}]}}}'
        for returncode, payload in (
            (0, b'{"result":null}'), (0, actions), (0, b'{"error":"fatal"}'),
            (1, b'{}'), (2, b'{}'), (4, b'{}'), (6, b'{}'), (-9, b'{}'),
            (True, b'{}'), (5.0, b'{}'), ("5", b'{}'),
        ):
            with self.subTest(returncode=returncode, payload=payload):
                self.checker_output(returncode=returncode, payload=payload)
                with self.assertRaisesRegex(sdk_builder.BuildError, "healthy exit 5"):
                    self.check()
        self.assert_scratch_removed()

    def test_exit_5_cannot_mask_missing_output_or_stale_timestamp(self):
        for kind, diagnostic in (("missing", "output is missing"), ("stale", "output is stale")):
            with self.subTest(kind=kind):
                self.checker_output(kind=kind)
                with self.assertRaisesRegex(sdk_builder.BuildError, diagnostic):
                    self.check()
        self.assert_scratch_removed()

    def test_preexisting_regular_or_dangling_output_rejected_before_process(self):
        for kind in ("regular", "dangling-symlink"):
            with self.subTest(kind=kind):
                scratch = self.root / ("preexisting-" + kind)
                scratch.mkdir()
                result_file = scratch / "check.json"
                if kind == "regular":
                    result_file.write_text('{"result":null}', encoding="ascii")
                else:
                    result_file.symlink_to(scratch / "missing.json")
                context = mock.MagicMock()
                context.__enter__.return_value = str(scratch)
                self.subprocess.reset_mock()
                with mock.patch.object(sdk_builder.tempfile, "TemporaryDirectory", return_value=context):
                    with self.assertRaisesRegex(sdk_builder.BuildError, "output already exists"):
                        self.check()
                self.subprocess.assert_not_called()
                self.assertFalse((scratch / "packages.ensure").exists())

    def test_symlink_nonregular_and_multiple_link_outputs_are_rejected(self):
        for kind in ("symlink", "dangling-symlink", "directory", "hardlink", "fifo"):
            with self.subTest(kind=kind):
                self.checker_output(kind=kind)
                with self.assertRaisesRegex(sdk_builder.BuildError, "regular file"):
                    self.check()
        self.assert_scratch_removed()

    def test_malformed_duplicate_and_nonstandard_json_are_rejected(self):
        for payload in (
            b'not-json', b'{', b'{"result":null}{}', b'{"result":null,"result":null}',
            b'\xef\xbb\xbf{}', b'\xff', b'{"result":NaN}', b'{"result":Infinity}',
            b'{"result":-Infinity}',
        ):
            with self.subTest(payload=payload):
                self.checker_output(payload=payload)
                with self.assertRaises(sdk_builder.BuildError):
                    self.check()
        self.assert_scratch_removed()

    def test_unknown_error_or_nonempty_result_json_is_rejected_even_with_exit_5(self):
        for payload in (
            b'null', b'[]', b'false', b'{"error":"fatal"}', b'{"error":""}',
            b'{"error_code":"STALE"}', b'{"error_details":{}}', b'{"unknown":null}',
            b'{"result":false}', b'{"result":0}', b'{"result":[]}', b'{"result":""}',
            b'{"result":{"sdk/third_party/openjdk":{"to_repair":[{"reinstall_reason":"symlink-mode"}]}}}',
            b'{"result":{"sdk/buildtools/sysroot/linux":{"to_repair":[{"to_relink":["libGL.so"]}]}}}',
            b'{"result":{"sdk/empty":{}}}',
        ):
            with self.subTest(payload=payload):
                self.checker_output(payload=payload)
                with self.assertRaises(sdk_builder.BuildError):
                    self.check()
        self.assert_scratch_removed()

    def test_json_size_bound_is_enforced_on_real_read(self):
        self.checker_output(payload=b'{"result":null}' + b' ' * sdk_builder.MAX_INTEGRITY_JSON_BYTES)
        with self.assertRaisesRegex(sdk_builder.BuildError, "strict bounded JSON"):
            self.check()
        self.assert_scratch_removed()

    def test_output_mutation_during_read_is_rejected(self):
        self.checker_output()
        original_fdopen = sdk_builder.os.fdopen

        def replace_after_read(descriptor, mode):
            stream = original_fdopen(descriptor, mode)
            original_read = stream.read

            def read(size):
                data = original_read(size)
                (self.output_directories[-1] / "check.json").write_bytes(b'{"result":{}} ')
                return data

            stream.read = read
            return stream

        with mock.patch.object(sdk_builder.os, "fdopen", side_effect=replace_after_read):
            with self.assertRaisesRegex(sdk_builder.BuildError, "changed while reading"):
                self.check()
        self.assert_scratch_removed()

    def diagnostics(self, *, returncode=0, payload=b'{"result":null}', kind="regular"):
        self.checker_output(returncode=returncode, payload=payload, kind=kind)
        output = io.StringIO()
        message = "healthy exit 5" if type(returncode) is not int or returncode != 5 else "CIPD integrity"
        with redirect_stdout(output), self.assertRaisesRegex(sdk_builder.BuildError, message):
            sdk_builder.verify_cipd_integrity(self.client, self.workspace, self.expected)
        text = output.getvalue()
        rows = []
        for line in text.splitlines():
            if " diagnostic " in line:
                label, payload = line.split(" diagnostic ", 1)
                rows.append((label.removeprefix("sdk-build: CIPD "), json.loads(payload)))
        return text, rows

    def test_failed_exit_captures_json_hash_actions_and_links_before_cleanup(self):
        sysroot = self.workspace.joinpath(*sdk_builder.CIPD_SYSROOT)
        for relative in sdk_builder.CIPD_GL_PATHS:
            link = sysroot / relative
            link.parent.mkdir(parents=True)
            link.symlink_to("libGL.so.1")
            (link.parent / "libGL.so.1").symlink_to("libGL.so.1.2")
            (link.parent / "libGL.so.1.2").write_bytes(b"not read by diagnostics")
        payload = json.dumps({"result": {"sdk/buildtools/sysroot/linux": {"to_repair": [{
            "repair_plan": {"to_relink": list(sdk_builder.CIPD_GL_PATHS)},
        }]}}}).encode("utf-8")
        text, rows = self.diagnostics(payload=payload)
        integrity = rows[0][1]
        self.assertEqual(integrity["returncode"], 0)
        self.assertEqual(integrity["checkJson"], {"bytes": len(payload),
                                                  "sha256": hashlib.sha256(payload).hexdigest()})
        self.assertEqual(json.loads(integrity["actions"]["json"]), json.loads(payload))
        links = [row for label, row in rows if label == "sysroot"]
        self.assertEqual([row["path"] for row in links], list(sdk_builder.CIPD_GL_PATHS))
        for row in links:
            self.assertEqual([item.get("readlink") for item in row["chain"]],
                             ["libGL.so.1", "libGL.so.1.2", None])
        self.assertLess(len(text), 32768)
        self.assertEqual((sysroot / sdk_builder.CIPD_GL_PATHS[0]).readlink(), Path("libGL.so.1"))
        self.assert_scratch_removed()

    def test_unhealthy_rc_and_unsafe_json_log_explicit_unavailable(self):
        cases = [(kind, b'{"result":null}') for kind in (
            "missing", "stale", "symlink", "dangling-symlink", "hardlink", "directory",
        )]
        cases.extend(("regular", payload) for payload in (
            b'{"result":null,"result":{}}', b'{"result":NaN}', b'{"result":Infinity}',
            b'{"result":-Infinity}', b'\xff', b'{"result":null}' + b' ' * 65536,
        ))
        for kind, payload in cases:
            with self.subTest(kind=kind, payload=payload[:40]):
                text, rows = self.diagnostics(returncode=-9, payload=payload, kind=kind)
                self.assertEqual(rows[0][1]["returncode"], -9)
                self.assertIn("unavailable", rows[0][1]["checkJson"])
                self.assertNotIn("sha256", rows[0][1]["checkJson"])
                self.assertLess(len(text), 32768)
        self.assert_scratch_removed()

    def test_diagnostic_exceptions_and_broken_log_sink_preserve_primary_failure(self):
        for returncode, diagnostic in ((0, "healthy exit 5"), (5, "reports actions")):
            for broken_sink in (False, True):
                with self.subTest(returncode=returncode, broken_sink=broken_sink):
                    self.checker_output(returncode=returncode, payload=b'{"result":{"sdk/test":{}}}')
                    failure = sdk_builder.BuildError(diagnostic)
                    original_require = sdk_builder.require

                    def require(value, message):
                        if diagnostic in message and not value:
                            raise failure
                        original_require(value, message)

                    def diagnostic_capture(*args):
                        self.assertTrue(self.output_directories[-1].is_dir())
                        if broken_sink:
                            sink.side_effect = OSError("log sink unavailable")
                        raise RuntimeError("diagnostic unavailable")

                    with mock.patch.object(sdk_builder, "require", side_effect=require), \
                            mock.patch.object(sdk_builder, "_cipd_integrity_diagnostics",
                                              side_effect=diagnostic_capture), \
                            mock.patch("builtins.print") as sink:
                        with self.assertRaises(sdk_builder.BuildError) as caught:
                            sdk_builder.verify_cipd_integrity(self.client, self.workspace, self.expected)
                    self.assertIs(caught.exception, failure)
        self.assert_scratch_removed()

    def test_diagnostic_reader_failure_cannot_mask_nonhealthy_exit(self):
        self.checker_output(returncode=0)
        with mock.patch.object(sdk_builder, "_cipd_check_json", side_effect=RuntimeError("reader broke")):
            with redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(sdk_builder.BuildError, "healthy exit 5"):
                    sdk_builder.verify_cipd_integrity(self.client, self.workspace, self.expected)
        self.assert_scratch_removed()

    def test_diagnostic_uses_only_fixed_paths_not_action_names(self):
        outside = self.root / "untrusted-diagnostic-target"
        outside.write_bytes(b"must not read or alter")
        payload = json.dumps({"result": {str(outside): {"to_repair": [{
            "package": "../../untrusted-diagnostic-target",
            "repair_plan": {"to_relink": [str(outside), "../untrusted-diagnostic-target"]},
        }]}}}).encode("utf-8")
        original_open = sdk_builder.os.open

        def open_fixed(path, *args, **kwargs):
            self.assertNotIn("untrusted-diagnostic-target", str(path))
            return original_open(path, *args, **kwargs)

        with mock.patch.object(sdk_builder.os, "open", side_effect=open_fixed):
            _, rows = self.diagnostics(payload=payload)
        self.assertEqual(outside.read_bytes(), b"must not read or alter")
        self.assertEqual([row["path"] for label, row in rows if label == "sysroot"],
                         list(sdk_builder.CIPD_GL_PATHS))
        self.assert_scratch_removed()

    def test_diagnostic_json_escapes_controls_and_has_total_output_bound(self):
        marker = "\n\r\x1b[31m\u202e::error::untrusted"
        payload = json.dumps({"result": {marker + "x" * 32000: marker * 600}}).encode("utf-8")
        text, rows = self.diagnostics(payload=payload)
        self.assertLess(len(text), 32768)
        self.assertTrue(rows)
        self.assertNotIn("\r", text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\u202e", text)
        self.assertTrue(all(line.startswith("sdk-build: ") for line in text.splitlines()))
        self.assertLess(max(map(len, text.splitlines())), 4096)
        self.assert_scratch_removed()

    def test_fixed_probes_never_traverse_parent_or_sysroot_symlinks(self):
        outside = self.root / "outside"
        outside.mkdir()
        sysroot = self.workspace.joinpath(*sdk_builder.CIPD_SYSROOT)
        sysroot.parent.mkdir(parents=True)
        sysroot.symlink_to(outside, target_is_directory=True)
        _, rows = self.diagnostics()
        self.assertTrue(all("unavailable" in row for label, row in rows if label == "sysroot"))
        sysroot.unlink()
        sysroot.mkdir()
        (sysroot / "usr").symlink_to(outside, target_is_directory=True)
        original_open = sdk_builder.os.open

        def guarded_open(path, *args, **kwargs):
            self.assertNotEqual(path, outside)
            self.assertNotIn("libGL.so", str(path))
            return original_open(path, *args, **kwargs)

        with mock.patch.object(sdk_builder.os, "open", side_effect=guarded_open):
            _, rows = self.diagnostics()
        self.assertTrue(all("unavailable" in row for label, row in rows if label == "sysroot"))
        self.assertEqual(list(outside.iterdir()), [])
        self.assert_scratch_removed()

    def test_link_chains_stop_on_escape_cycle_absolute_and_depth_without_opening_targets(self):
        sysroot = self.workspace.joinpath(*sdk_builder.CIPD_SYSROOT)
        original_open = sdk_builder.os.open
        targets = ("/etc/passwd", "../../../../escape", "libGL.so", "hop0")
        for relative, target in zip(sdk_builder.CIPD_GL_PATHS, targets):
            link = sysroot / relative
            link.parent.mkdir(parents=True)
            link.symlink_to(target)
            if target == "hop0":
                for hop in range(10):
                    (link.parent / f"hop{hop}").symlink_to(f"hop{hop + 1}")

        def guarded_open(path, *args, **kwargs):
            self.assertNotIn("libGL.so", str(path))
            self.assertFalse(str(path).startswith("hop"))
            self.assertNotEqual(str(path), "/etc/passwd")
            return original_open(path, *args, **kwargs)

        with mock.patch.object(sdk_builder.os, "open", side_effect=guarded_open), \
                mock.patch.object(Path, "iterdir", side_effect=AssertionError("no directory enumeration")), \
                mock.patch.object(Path, "rglob", side_effect=AssertionError("no recursive walk")):
            text, rows = self.diagnostics()
        probes = [row for label, row in rows if label == "sysroot"]
        self.assertEqual(len(probes), 4)
        for row, reason in zip(probes, ("absolute", "escapes sysroot", "cycle", "8 hops")):
            self.assertIn(reason, row["unavailable"])
            self.assertLessEqual(len(row["chain"]), 8)
        self.assertLess(len(text), 32768)
        self.assert_scratch_removed()

    def test_link_chain_rejects_cancelled_untrusted_parent_before_normalizing(self):
        sysroot = self.workspace.joinpath(*sdk_builder.CIPD_SYSROOT)
        link = sysroot / sdk_builder.CIPD_GL_PATHS[0]
        link.parent.mkdir(parents=True)
        link.symlink_to("untrusted/../libGL.so.1")
        (link.parent / "untrusted").symlink_to(self.root, target_is_directory=True)
        (link.parent / "libGL.so.1").write_bytes(b"not the kernel's target")
        _, rows = self.diagnostics()
        probe = next(row for label, row in rows if label == "sysroot")
        self.assertIn("unresolved dot-dot", probe["unavailable"])
        self.assertEqual(len(probe["chain"]), 1)
        self.assert_scratch_removed()

    def test_link_targets_requiring_directory_semantics_are_not_normalized_to_files(self):
        sysroot = self.workspace.joinpath(*sdk_builder.CIPD_SYSROOT)
        for relative, target in zip(sdk_builder.CIPD_GL_PATHS,
                                    ("libGL.so.1/", "libGL.so.1/.", "libGL.so.1/..", ".")):
            link = sysroot / relative
            link.parent.mkdir(parents=True)
            link.symlink_to(target)
            (link.parent / "libGL.so.1").write_bytes(b"regular file")
        _, rows = self.diagnostics()
        for label, row in rows:
            if label == "sysroot":
                self.assertIn("directory-required", row["unavailable"])
                self.assertEqual(len(row["chain"]), 1)
        self.assert_scratch_removed()

    def test_link_targets_with_controls_or_excessive_path_bounds_are_not_traversed(self):
        sysroot = self.workspace.joinpath(*sdk_builder.CIPD_SYSROOT)
        targets = ("\n\r\x1b\u202e::error::link", "x" * 1025, "a/" * 65 + "a", "/absolute")
        for relative, target in zip(sdk_builder.CIPD_GL_PATHS, targets):
            link = sysroot / relative
            link.parent.mkdir(parents=True)
            link.symlink_to(target)
        text, rows = self.diagnostics()
        self.assertEqual(len([row for label, row in rows if label == "sysroot"]), 4)
        self.assertTrue(all("unavailable" in row for label, row in rows if label == "sysroot"))
        self.assertNotIn("\r", text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\u202e", text)
        self.assertLess(len(text), 32768)
        self.assert_scratch_removed()

    def manifest_fixture(self, *, slot="7", files=None):
        directory = self.workspace / ".cipd" / "pkgs" / slot
        directory.mkdir(parents=True)
        (directory / "description.json").write_text(json.dumps({
            "subdir": "/".join(sdk_builder.CIPD_SYSROOT),
            "package_name": sdk_builder.CIPD_SYSROOT_PACKAGE,
        }), encoding="utf-8")
        (directory / "_current").symlink_to(sdk_builder.CIPD_SYSROOT_INSTANCE)
        manifest = directory / sdk_builder.CIPD_SYSROOT_INSTANCE / ".cipdpkg" / "manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({
            "format_version": "1.1", "package_name": sdk_builder.CIPD_SYSROOT_PACKAGE,
            "files": files if files is not None else [
                {"name": name, "size": 0, "symlink": "libGL.so.1", "hash": ""}
                for name in sdk_builder.CIPD_GL_PATHS
            ],
        }), encoding="utf-8")
        return directory, manifest

    def test_deployed_manifest_hash_and_fixed_rows_are_diagnostic_only(self):
        slot, manifest = self.manifest_fixture()
        data = manifest.read_bytes()
        text, rows = self.diagnostics()
        evidence = next(row for label, row in rows if label == "manifest")
        self.assertEqual(evidence["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(evidence["bytes"], len(data))
        self.assertEqual([row["name"] for row in evidence["rows"]], list(sdk_builder.CIPD_GL_PATHS))
        self.assertTrue(all(row["symlink"] == "libGL.so.1" for row in evidence["rows"]))
        self.assertIn("local deployed metadata only", evidence["qualification"])
        self.assertIn("unavailable", next(row for label, row in rows if label == "archive"))
        self.assertEqual(manifest.read_bytes(), data)
        self.assertEqual((slot / "_current").readlink(), Path(sdk_builder.CIPD_SYSROOT_INSTANCE))
        self.assertLess(len(text), 32768)
        self.assert_scratch_removed()

    def test_deployed_manifest_rejects_unsafe_metadata_and_keeps_failure(self):
        for index, kind in enumerate((
            "missing", "description-link", "description-hardlink", "description-oversize",
            "description-identity", "current-target", "current-regular", "instance-link",
            "metadata-parent-link", "manifest-link", "manifest-hardlink", "manifest-oversize",
            "manifest-fifo", "manifest-duplicate", "manifest-constant", "manifest-package",
            "duplicate-probe", "ambiguous",
        )):
            with self.subTest(kind=kind):
                self.workspace = self.root / f"manifest-{index}"
                self.workspace.mkdir()
                slot, manifest = self.manifest_fixture()
                description = slot / "description.json"
                if kind == "missing":
                    manifest.unlink()
                elif kind in ("description-link", "description-hardlink"):
                    saved = slot / "saved-description"
                    description.rename(saved)
                    if kind == "description-link":
                        description.symlink_to(saved)
                    else:
                        os.link(saved, description)
                elif kind == "description-oversize":
                    description.write_bytes(b" " * 4097)
                elif kind == "description-identity":
                    description.write_text('{"subdir":"../escape","package_name":"wrong"}', encoding="ascii")
                elif kind == "current-target":
                    (slot / "_current").unlink()
                    (slot / "_current").symlink_to("../../escape")
                elif kind == "current-regular":
                    (slot / "_current").unlink()
                    (slot / "_current").write_text(sdk_builder.CIPD_SYSROOT_INSTANCE, encoding="ascii")
                elif kind in ("instance-link", "metadata-parent-link"):
                    parent = manifest.parent.parent if kind == "instance-link" else manifest.parent
                    saved = parent.with_name(parent.name + "-saved")
                    parent.rename(saved)
                    parent.symlink_to(saved, target_is_directory=True)
                elif kind in ("manifest-link", "manifest-hardlink"):
                    saved = manifest.with_name("saved-manifest")
                    manifest.rename(saved)
                    if kind == "manifest-link":
                        manifest.symlink_to(saved)
                    else:
                        os.link(saved, manifest)
                elif kind == "manifest-oversize":
                    with manifest.open("wb") as stream:
                        stream.truncate(sdk_builder.MAX_CIPD_MANIFEST_BYTES + 1)
                elif kind == "manifest-fifo":
                    manifest.unlink()
                    os.mkfifo(manifest)
                elif kind == "manifest-duplicate":
                    manifest.write_bytes(b'{"files":[],"files":[]}')
                elif kind == "manifest-constant":
                    manifest.write_bytes(b'{"files":NaN}')
                elif kind == "manifest-package":
                    value = json.loads(manifest.read_bytes())
                    value["package_name"] = "foreign/package"
                    manifest.write_text(json.dumps(value), encoding="ascii")
                elif kind == "duplicate-probe":
                    value = json.loads(manifest.read_bytes())
                    value["files"].append(value["files"][0])
                    manifest.write_text(json.dumps(value), encoding="ascii")
                elif kind == "ambiguous":
                    self.manifest_fixture(slot="8")
                _, rows = self.diagnostics()
                evidence = next(row for label, row in rows if label == "manifest")
                self.assertIn("unavailable", evidence)
                self.assertNotIn("sha256", evidence)
        self.assert_scratch_removed()

    def test_manifest_slot_parent_symlinks_and_large_directory_are_not_walked(self):
        slot, _ = self.manifest_fixture()
        outside = self.root / "outside-slots"
        outside.mkdir()
        packages = slot.parent
        packages.rename(outside / "pkgs")
        packages.symlink_to(outside / "pkgs", target_is_directory=True)
        _, rows = self.diagnostics()
        self.assertIn("unavailable", next(row for label, row in rows if label == "manifest"))
        packages.unlink()
        packages.mkdir()
        for index in range(sdk_builder.MAX_CIPD_SLOTS + 1):
            (packages / f"ignored-{index}").mkdir()
        with mock.patch.object(Path, "rglob", side_effect=AssertionError("no recursive walk")):
            text, rows = self.diagnostics()
        evidence = next(row for label, row in rows if label == "manifest")
        self.assertIn("slot count exceeds bound", evidence["unavailable"])
        self.assertLess(len(text), 32768)
        self.assert_scratch_removed()

    def test_manifest_control_text_is_clipped_escaped_and_never_used_as_path(self):
        marker = "\n\r\x1b\u202e::error::manifest"
        _, manifest = self.manifest_fixture(files=[
            {"name": name, "size": 0, "symlink": marker * 500, "hash": marker * 500}
            for name in sdk_builder.CIPD_GL_PATHS
        ])
        original_open = sdk_builder.os.open

        def open_fixed(path, *args, **kwargs):
            self.assertNotIn(marker, str(path))
            return original_open(path, *args, **kwargs)

        with mock.patch.object(sdk_builder.os, "open", side_effect=open_fixed):
            text, rows = self.diagnostics()
        self.assertTrue(any(label == "manifest" for label, row in rows))
        self.assertNotIn("\r", text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\u202e", text)
        self.assertLess(max(map(len, text.splitlines())), 4096)
        self.assertLess(len(text), 32768)
        self.assertTrue(manifest.is_file())
        self.assert_scratch_removed()

    def test_checkout_inside_source_is_rejected_before_scratch_or_subprocess(self):
        diagnostic = "CIPD integrity checkout must be outside the source checkout"
        for checkout in (SOURCE, SOURCE / "tool/ci"):
            with self.subTest(checkout=checkout):
                with mock.patch.object(sdk_builder.tempfile, "TemporaryDirectory") as scratch:
                    with redirect_stdout(io.StringIO()), self.assertRaises(sdk_builder.BuildError) as rejected:
                        sdk_builder.verify_cipd_integrity(self.client, checkout, self.expected)
                    self.assertEqual(str(rejected.exception), diagnostic)
                    scratch.assert_not_called()
                    self.subprocess.assert_not_called()

    def test_scratch_cannot_be_under_source_or_sdk_checkout(self):
        original_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            return SOURCE / "sdk" if path == self.workspace else original_resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", autospec=True, side_effect=resolve):
            with self.assertRaisesRegex(sdk_builder.BuildError, "outside the source checkout"):
                self.check()
        self.subprocess.assert_not_called()
        for scratch in (self.workspace, SOURCE):
            with self.subTest(scratch=scratch):
                context = mock.MagicMock()
                context.__enter__.return_value = str(scratch)
                with mock.patch.object(sdk_builder.tempfile, "TemporaryDirectory", return_value=context):
                    with self.assertRaisesRegex(sdk_builder.BuildError, "overlaps source or SDK checkout"):
                        self.check()
                self.subprocess.assert_not_called()

    def test_unsafe_mutable_duplicate_or_empty_ensure_entries_never_reach_process(self):
        cases = [{}, {None: [{"package": "fixture/pkg", "instanceId": "1" * 40}]}]
        for directory in (*SdkCipdInventoryTests.INVALID_DIRECTORIES, "sdk/test/"):
            cases.append({directory: [{"package": "fixture/pkg", "instanceId": "1" * 40}]})
        for rows in (
            [], [{"package": "fixture/pkg", "instanceId": "latest"}],
            [{"package": "fixture/pkg\n@Subdir sdk/evil", "instanceId": "1" * 40}],
            [{"package": "fixture/../pkg", "instanceId": "1" * 40}],
            [{"package": "fixture/pkg", "instanceId": "1" * 40, "extra": True}],
            [{"package": "fixture/pkg", "instanceId": "1" * 40}] * 2,
            [{"package": "fixture/pkg", "instanceId": "1" * 40},
             {"package": "fixture/pkg", "instanceId": "2" * 40}],
        ):
            cases.append({"sdk/test": rows})
        for expected in cases:
            with self.subTest(expected=expected):
                with self.assertRaises(sdk_builder.BuildError):
                    self.check(expected)
                self.subprocess.assert_not_called()

    def test_real_checker_runs_after_exact_inventory_and_rejects_actions(self):
        resolved = {
            directory + ":" + package: {"url": SdkCipdInventoryTests.PREFIX + package, "rev": instance}
            for directory, package, instance in SdkCipdInventoryTests.BENCHMARKS
        }
        installed = {directory: [{"package": row["package"], "pin": {
            "package": row["package"], "instance_id": row["instanceId"],
        }} for row in rows] for directory, rows in self.expected.items()}
        original_read = sdk_builder.read_json
        events = []

        def read(path, *args, **kwargs):
            if path.name == "installed-before.json":
                events.append("installed")
                return {"result": installed}
            return original_read(path, *args, **kwargs)

        finish = self.checker_output(returncode=0, payload=b'{"result":{"sdk/test":{"to_repair":[{}]}}}')

        def process(argv, **kwargs):
            self.assertEqual(events, ["installed"])
            events.append("integrity")
            return finish(argv, **kwargs)

        self.subprocess.side_effect = process
        with mock.patch.object(sdk_builder, "command") as command, \
                mock.patch.object(sdk_builder, "read_json", side_effect=read):
            with self.assertRaisesRegex(sdk_builder.BuildError, "healthy exit 5"), redirect_stdout(io.StringIO()):
                sdk_builder.installed_dependencies(self.client, self.workspace, resolved, "installed-before.json")
            self.assertEqual(command.call_args_list, [mock.call(
                [str(self.client), "installed", "-root", str(self.workspace), "-json-output",
                 str(self.workspace / "installed-before.json")], self.workspace)])
        self.assertEqual(events, ["installed", "integrity"])
        self.assert_scratch_removed()

    def test_container_never_runs_hooks_until_real_mode_aware_check_passes(self):
        resolved = {
            directory + ":" + package: {"url": SdkCipdInventoryTests.PREFIX + package, "rev": instance}
            for directory, package, instance in SdkCipdInventoryTests.BENCHMARKS
        }
        installed = {directory: [{"package": row["package"], "pin": {
            "package": row["package"], "instance_id": row["instanceId"],
        }} for row in rows] for directory, rows in self.expected.items()}
        original_read = sdk_builder.read_json
        scenarios = ((5, b'{"result":null}', "healthy"),
                     (0, b'{"result":null}', "bad-rc"),
                     (5, b'{"result":{"sdk/test":{}}}', "actions"),
                     (0, b'{"result":{"../untrusted":{}}}', "diagnostic-error"))
        for returncode, payload, scenario in scenarios:
            with self.subTest(scenario=scenario):
                container_root = self.root / f"container-{scenario}"
                container_root.mkdir()
                args = sdk_builder.argparse.Namespace(
                    work_dir=container_root, output_dir=self.root / "output", abi="arm64-v8a")
                events = []
                finish = self.checker_output(returncode=returncode, payload=payload)

                def command(argv, cwd, *, capture=False):
                    if argv == ["git", "rev-parse", "HEAD:DEPS"]:
                        return sdk_builder.SDK_DEPS_BLOB
                    if "sync" in argv:
                        events.append("sync")
                    elif "installed" in argv:
                        events.append("installed")
                    elif "runhooks" in argv:
                        events.append("hooks")
                        raise RuntimeError("stop-at-hooks")
                    else:
                        self.fail(f"unexpected command: {argv}")
                    return ""

                def read(path, *args, **kwargs):
                    if path.name == "installed-before.json":
                        return {"result": installed}
                    return original_read(path, *args, **kwargs)

                def process(argv, **kwargs):
                    self.assertEqual(events, ["sync", "installed"])
                    events.append("integrity")
                    return finish(argv, **kwargs)

                self.subprocess.side_effect = process
                lock = {"depotTools": {"revision": "1" * 40, "cipdClientVersion": "2" * 40}}
                with mock.patch.dict(os.environ, {"QFLI_SOURCE_BUILD_CONTAINER": "1"}), \
                        mock.patch.object(sdk_builder, "checkout"), \
                        mock.patch.object(sdk_builder, "host_tool_facts", return_value={}), \
                        mock.patch.object(sdk_builder, "bootstrap_client"), \
                        mock.patch.object(sdk_builder, "resolved_dependencies", return_value=resolved), \
                        mock.patch.object(sdk_builder, "verify_declared_git_dependencies"), \
                        mock.patch.object(sdk_builder, "read_json", side_effect=read), \
                        mock.patch.object(sdk_builder, "command", side_effect=command), \
                        mock.patch.object(sdk_builder, "_cipd_manifest_diagnostics",
                                          side_effect=RuntimeError("diagnostic capture broke")
                                          if scenario == "diagnostic-error" else None,
                                          return_value={"unavailable": "fixture"}), \
                        redirect_stdout(io.StringIO()):
                    error = RuntimeError if scenario == "healthy" else sdk_builder.BuildError
                    diagnostic = ("stop-at-hooks" if scenario == "healthy" else
                                  "reports actions" if scenario == "actions" else "healthy exit 5")
                    with self.assertRaisesRegex(error, diagnostic):
                        sdk_builder.inside_container(args, lock, {})
                self.assertEqual(events, ["sync", "installed", "integrity", "hooks"]
                                 if scenario == "healthy" else ["sync", "installed", "integrity"])
        self.assert_scratch_removed()


class RuntimePreparationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="qfli-json-runtime-test-"))
        self.app = self.tmp / "app"
        (self.app / "toolchain").mkdir(parents=True)
        (self.app / "lib/json").mkdir(parents=True)
        (self.app / "toolchain/json_worker.dart").write_text(
            "import '../lib/json/json_toolchain_adapter.dart';\nvoid main() {}\n",
            encoding="utf-8",
        )
        (self.app / "lib/json/json_toolchain_adapter.dart").write_text(
            "import 'json_workbench.dart';\n", encoding="utf-8"
        )
        (self.app / "lib/json/json_workbench.dart").write_text(
            "class JsonWorkbench {}\n", encoding="utf-8"
        )
        self.lock = runtime.load_lock()

    def tearDown(self) -> None:
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_locks(self, arm: bytes, x64: bytes) -> Path:
        lock = json.loads(json.dumps(self.lock))
        for abi, payload in (("arm64-v8a", arm), ("x86_64", x64)):
            package = lock["runtime"]["acquisition"]["packages"][abi]
            package["size"] = len(payload)
            package["sha256"] = hashlib.sha256(payload).hexdigest()
        path = self.tmp / "lock.json"
        path.write_text(json.dumps(lock), encoding="utf-8")
        return path

    def prepare(self, lock_path: Path, *, driver_root: Path | None = None):
        lock = runtime.load_lock(lock_path)
        return runtime.prepare(
            self.tmp / "arm.deb",
            self.tmp / "x64.deb",
            self.app,
            self.tmp / "out",
            self.tmp / "stage",
            lock,
            driver_root=driver_root,
        )

    def run_prepare(
        self,
        entries_arm: dict[str, bytes],
        entries_x64: dict[str, bytes],
        *,
        arm_links: dict[str, str] | None = None,
        x64_links: dict[str, str] | None = None,
        driver_root: Path | None = None,
    ):
        arm = ar_bytes(tar_bytes(entries_arm, arm_links))
        x64 = ar_bytes(tar_bytes(entries_x64, x64_links))
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        return self.prepare(self.write_locks(arm, x64), driver_root=driver_root)

    def write_driver_install(
        self,
        *,
        arm: bytes | None = None,
        x64: bytes | None = None,
        missing: tuple[str, ...] = (),
    ) -> Path:
        root = self.tmp / "driver-install"
        for abi, machine, payload in (("arm64-v8a", 183, arm), ("x86_64", 62, x64)):
            directory = root / abi
            (directory / "notices").mkdir(parents=True)
            files = {
                runtime.DRIVER_FILE: payload if payload is not None else elf_object(machine, pie=True),
                "notices/PicoSHA2-LICENSE": b"PicoSHA2 notice fixture\r\n",
                "notices/nlohmann-json-LICENSE.MIT": b"nlohmann-json notice fixture\n",
            }
            for relative, content in files.items():
                if f"{abi}/{relative}" not in missing:
                    (directory / relative).write_bytes(content)
        return root

    def test_stages_both_abis_and_claims_no_compile(self) -> None:
        arm, x64 = deb_for(183), deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        inventory = self.prepare(self.write_locks(arm, x64))

        self.assertEqual([item["abi"] for item in inventory["abis"]], ["arm64-v8a", "x86_64"])
        out = self.tmp / "out"
        for abi in ("arm64-v8a", "x86_64"):
            self.assertTrue((out / "jniLibs" / abi / "libqfli_dartvm.so").is_file())
            self.assertTrue((out / "assets/qfli-toolchain/data" / abi / "dart-sdk/version").is_file())
            self.assertTrue(
                (out / "assets/qfli-toolchain/worker/toolchain/json_worker.dart").is_file()
            )
        self.assertTrue(
            (out / "assets/qfli-toolchain/worker/lib/json/json_workbench.dart").is_file()
        )
        record = next(item for item in inventory["abis"][0]["native"] if item["file"] == "libqfli_dartvm.so")
        self.assertEqual(record["kind"], "pie")
        evidence = next(
            item for item in inventory["abis"][0]["nativeEvidence"]
            if item["file"] == record["file"]
        )
        self.assertTrue(evidence["evidence"]["df1Pie"])
        self.assertFalse(inventory["runtime"]["vmCompiledThisRun"])
        self.assertIn("acquisition of preserved binaries", inventory["runtime"]["provenance"]["statement"])
        self.assertIs(inventory["runtime"]["provenance"]["releaseQualified"], False)
        self.assertEqual(inventory["links"], [])
        self.assertTrue((out / "SHA256SUMS").is_file())
        # The producer itself refused a second dart-sdk layer and a declared row
        # without a staged file, so a passing run proves both.
        for abi in ("arm64-v8a", "x86_64"):
            self.assertFalse((out / "assets/qfli-toolchain/data" / abi / "dart-sdk" / "dart-sdk").exists())

    def compiled_inputs(self):
        root = self.tmp / "compiled-inputs"
        records = {}
        pins = {
            "schemaVersion": 1,
            "depotTools": {
                "repository": "https://chromium.googlesource.com/chromium/tools/depot_tools.git",
                "revision": "1" * 40, "cipdClientVersion": "3" * 40,
                "cipdClientSha256": "2" * 64,
            },
            "cipd": {"fixture/package/linux-amd64": "4" * 40},
            "pythonBootstrap": {
                "kind": "container-system-python", "python": "/usr/bin/python3",
                "vpythonBypass": "manually managed python not supported by chrome operations",
                "allowPackageInstall": False,
            },
        }
        self.source_build_lock = self.tmp / "source-build.lock.json"
        runtime.write_json(self.source_build_lock, pins)
        for abi, machine, arch in (("arm64-v8a", 183, "arm64"), ("x86_64", 62, "x64")):
            sdk = root / abi / "dart-sdk"
            prefix = runtime.TERMUX_SDK_SUFFIX + "/"
            rows = {name.removeprefix(prefix): payload for name, payload in sdk_entries(machine).items()}
            for relative, payload in rows.items():
                path = sdk / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
            listing = "".join(f"{hashlib.sha256(payload).hexdigest()}  {name}\n" for name, payload in sorted(rows.items()))
            record = {
                "schemaVersion": 1, "repository": RECEIPT_ENVIRONMENT["GITHUB_REPOSITORY"],
                "sourceSha": RECEIPT_ENVIRONMENT["GITHUB_SHA"], "workflowRef": COMPILED_ENVIRONMENT["GITHUB_WORKFLOW_REF"],
                "runId": "100", "runAttempt": "1", "job": "build-android-sdk", "abi": abi,
                "sdkRepository": "dart-lang/sdk", "sdkRevision": "04bcd1036cdc799ac6564988f159ee454d42c822", "sdkVersion": "3.13.5",
                "treeSha256": hashlib.sha256(listing.encode("utf-8")).hexdigest(),
                "fileCount": len(rows), "totalBytes": sum(map(len, rows.values())),
                "archive": {"path": "dart-sdk.tar", "bytes": 12345, "sha256": "a" * 64},
                "builderImage": "ghcr.io/termux/package-builder@sha256:191d41075f60f79c287735433777c94d38a869d652690fef3db7eae20a20c6d2",
                "builderConfig": "sha256:4e7fdf76aa062f9593f77c382eff9a81f7840e3f8c6dacebc187e5c30cdddf37",
                "inputs": pins,
                "resolvedDependencies": {
                    "sdk": {"url": "https://dart.googlesource.com/sdk.git", "rev": "04bcd1036cdc799ac6564988f159ee454d42c822"},
                    "sdk/test-fixture": {"url": "https://chrome-infra-packages.appspot.com/fixture/package/linux-amd64", "rev": "4" * 40},
                    "sdk/optional": {"url": None, "rev": None},
                },
                "installedCipd": {"sdk/test-fixture": [{"package": "fixture/package/linux-amd64", "instanceId": "4" * 40}]},
                "hostTools": {
                    "python": {"path": "/usr/bin/python3", "version": "Python 3.12.3", "bytes": 64000, "sha256": "6" * 64},
                    "git": {"path": "/usr/bin/git", "version": "git version 2.43.0", "bytes": 64000, "sha256": "7" * 64},
                    "pythonModules": {
                        "httplib2": {"path": "depot_tools/third_party/httplib2/__init__.py", "bytes": 1024, "sha256": "8" * 64},
                        "requests": {"path": "/usr/lib/python3/dist-packages/requests/__init__.py", "bytes": 2048, "sha256": "9" * 64},
                    },
                },
                "toolFiles": {name: {"bytes": 32, "sha256": "5" * 64} for name in (
                    "DEPS", "tools/build.py", "tools/gn.py", "tools/sdks/dart-sdk/bin/dart",
                    "buildtools/gn", "buildtools/ninja/ninja", "buildtools/linux-x64/clang/bin/clang",
                    "buildtools/linux-x64/clang/bin/ld.lld", "buildtools/linux-x64/clang/bin/llvm-strip",
                    "third_party/android_tools/ndk/source.properties",
                    "third_party/android_tools/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/clang",
                    "third_party/android_tools/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/clang++",
                    "third_party/android_tools/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip",
                )},
                "buildCommand": ["./tools/build.py", "--no-rbe", "--arch", arch, "--mode", "release", "--os", "android", "create_sdk"],
                "gnArgs": 'target_os = "android"\nis_debug = false\n',
                "gnArgsSha256": hashlib.sha256(b'target_os = "android"\nis_debug = false\n').hexdigest(),
                "buildSeconds": 1.25, "sourceMethod": "git-exact-commit", "postprocessing": "none",
                "qualification": "internal-source-build-only",
            }
            runtime.write_json(root / abi / "producer-record.json", record)
            records[abi] = record
        return root, records

    def compiled_prepare(self, root, **kwargs):
        with mock.patch.dict(os.environ, COMPILED_ENVIRONMENT):
            return runtime.prepare_compiled(root, self.app, self.tmp / "out", self.lock, input_lock=self.source_build_lock, **kwargs)

    def test_compiled_tree_retains_full_precleaner_bytes_and_run_bound_records(self):
        root, records = self.compiled_inputs()
        inventory = self.compiled_prepare(root, driver_root=self.write_driver_install())
        facts = inventory["runtime"]
        self.assertTrue(facts["vmCompiledThisRun"])
        self.assertNotIn("acquisition", facts)
        self.assertEqual(facts["sourceBuild"], records)
        self.assertEqual(facts["provenance"]["classification"], "same-attempt-source-build")
        self.assertIs(facts["provenance"]["releaseQualified"], False)
        self.assertIs(facts["provenance"]["emitsProducerNull"], False)
        self.assertNotIn("producer", facts)
        for entry in inventory["abis"]:
            abi = entry["abi"]
            self.assertNotIn("package", entry)
            native = {item["sdkPath"]: item for item in entry["nativeEvidence"] if "sdkPath" in item}
            data = {item["path"].removeprefix("dart-sdk/"): item for item in entry["data"]}
            self.assertIn("bin/dartvm.sym", data)
            for name, item in {**native, **data}.items():
                expected = (root / abi / "dart-sdk" / name).read_bytes()
                self.assertEqual(item["sha256"], hashlib.sha256(expected).hexdigest())
                if name in native:
                    actual = self.tmp / "out/jniLibs" / abi / item["file"]
                else:
                    actual = self.tmp / "out/assets/qfli-toolchain/data" / abi / item["path"]
                self.assertEqual(actual.read_bytes(), expected)
        self.assertTrue((self.tmp / "out/SHA256SUMS").is_file())

    def test_compiled_record_refuses_cross_run_attempt_repo_source_workflow_and_abi(self):
        root, records = self.compiled_inputs()
        path = root / "x86_64/producer-record.json"
        for key, value in (
            ("repository", "foreign/repository"), ("sourceSha", "1" * 40), ("sourceSha", "A" * 40),
            ("runId", "101"), ("runAttempt", "2"), ("runAttempt", 1), ("job", "stage-runtime"),
            ("workflowRef", COMPILED_ENVIRONMENT["GITHUB_WORKFLOW_REF"].replace("json-toolchain-runtime", "app-installers")),
            ("abi", "arm64-v8a"), ("sdkRepository", "foreign/sdk"), ("sdkRevision", "2" * 40),
            ("sdkVersion", "3.14.0"), ("builderImage", "ghcr.io/termux/package-builder:latest"),
            ("buildCommand", ["download", "dart.deb"]), ("gnArgs", ""), ("inputs", {}),
            ("fileCount", True), ("totalBytes", False), ("schemaVersion", True),
            ("builderConfig", "sha256:" + "0" * 64), ("sourceMethod", "release-archive"),
            ("postprocessing", "elf-cleaner"), ("qualification", "release-qualified"),
            ("buildSeconds", 0), ("buildSeconds", True), ("buildSeconds", float("inf")),
            ("gnArgsSha256", "0" * 64), ("toolFiles", {}), ("resolvedDependencies", {}),
            ("installedCipd", {}), ("hostTools", {}),
        ):
            with self.subTest(key=key, value=value):
                record = {**records["x86_64"], key: value}
                runtime.write_json(path, record)
                with self.assertRaises(runtime.Blocked):
                    self.compiled_prepare(root)
                self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())

    def test_compiled_input_measurements_match_frozen_dependency_and_tool_inventory(self):
        root, records = self.compiled_inputs()
        path = root / "x86_64/producer-record.json"
        original = records["x86_64"]
        mutated = []
        record = json.loads(json.dumps(original))
        record["inputs"]["cipd"]["fixture/package/linux-amd64"] = "6" * 40
        mutated.append(record)
        record = json.loads(json.dumps(original))
        record["inputs"]["schemaVersion"] = True
        mutated.append(record)
        record = json.loads(json.dumps(original))
        record["resolvedDependencies"]["sdk/test-fixture"]["rev"] = "6" * 40
        mutated.append(record)
        record = json.loads(json.dumps(original))
        record["resolvedDependencies"]["sdk/unpinned"] = {"url": "https://example.com/source.git", "rev": "main"}
        mutated.append(record)
        record = json.loads(json.dumps(original))
        del record["resolvedDependencies"]["sdk/test-fixture"]
        mutated.append(record)
        record = json.loads(json.dumps(original))
        record["toolFiles"]["buildtools/gn"]["bytes"] = True
        mutated.append(record)
        record = json.loads(json.dumps(original))
        record["toolFiles"]["buildtools/gn"]["sha256"] = "X" * 64
        mutated.append(record)
        record = json.loads(json.dumps(original))
        del record["toolFiles"]["buildtools/linux-x64/clang/bin/llvm-strip"]
        mutated.append(record)
        for index, record in enumerate(mutated):
            with self.subTest(index=index):
                runtime.write_json(path, record)
                with self.assertRaises(runtime.Blocked):
                    self.compiled_prepare(root)
        self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())

    def test_compiled_record_requires_actual_installed_pins_and_fixed_python_bootstrap(self):
        root, records = self.compiled_inputs()
        path = root / "arm64-v8a/producer-record.json"
        original = records["arm64-v8a"]
        mutations = (
            (("inputs", "pythonBootstrap", "allowPackageInstall"), True),
            (("inputs", "pythonBootstrap", "allowPackageInstall"), 0),
            (("inputs", "pythonBootstrap", "python"), "/opt/python3"),
            (("inputs", "pythonBootstrap", "vpythonBypass"), ""),
            (("installedCipd", "sdk/test-fixture"), [{"package": "fixture/package/linux-amd64", "instanceId": "0" * 40}]),
            (("installedCipd", "sdk/test-fixture"), [{"package": "fixture/package/linux-amd64", "instanceId": "4" * 40}] * 2),
            (("installedCipd", "sdk/foreign"), [{"package": "fixture/package/linux-amd64", "instanceId": "4" * 40}]),
            (("hostTools", "python", "path"), "/work/venv/bin/python3"),
            (("hostTools", "git", "bytes"), True),
            (("hostTools", "python", "version"), "Python unknown\n"),
            (("hostTools", "pythonModules"), {}),
            (("hostTools", "pythonModules", "httplib2", "path"), "/work/pip/httplib2/__init__.py"),
            (("hostTools", "pythonModules", "httplib2", "path"), "/usr/../work/untrusted.py"),
            (("hostTools", "pythonModules", "httplib2", "sha256"), "not-a-hash"),
        )
        for keys, value in mutations:
            with self.subTest(keys=keys, value=value):
                record = json.loads(json.dumps(original))
                container = record
                for key in keys[:-1]:
                    container = container[key]
                container[keys[-1]] = value
                runtime.write_json(path, record)
                with self.assertRaises(runtime.Blocked):
                    self.compiled_prepare(root)
        self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())

    def test_compiled_record_changes_after_staging_prevent_inventory_publication(self):
        root, records = self.compiled_inputs()
        original = runtime.stage_worker

        def replace_record(*args):
            result = original(*args)
            record = {**records["arm64-v8a"], "buildSeconds": 99.5}
            runtime.write_json(root / "arm64-v8a/producer-record.json", record)
            return result

        with mock.patch.object(runtime, "stage_worker", side_effect=replace_record):
            with self.assertRaisesRegex(runtime.Blocked, "changed during staging"):
                self.compiled_prepare(root)
        self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())

    def test_compiled_record_requires_closed_strict_json_and_complete_tree(self):
        root, records = self.compiled_inputs()
        path = root / "arm64-v8a/producer-record.json"
        original = json.dumps(records["arm64-v8a"])
        for raw in (
            original[:-1] + ', "runId":"100"}',
            original[:-1] + ', "producer":null}',
            original.replace('"treeSha256"', '"unexpectedTree"'),
            original.replace('"schemaVersion": 1', '"schemaVersion": 1.0'),
            '[1,2,3]', '\ufeff' + original,
        ):
            with self.subTest(raw=raw[:60]):
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(runtime.Blocked):
                    self.compiled_prepare(root)
        runtime.write_json(path, records["arm64-v8a"])
        sdk = root / "arm64-v8a/dart-sdk"
        for relative in ("bin/dartvm", "bin/dartvm.sym", "lib/core/core.dart", "version"):
            with self.subTest(relative=relative):
                target = sdk / relative
                original_bytes = target.read_bytes()
                target.write_bytes(original_bytes + b"mutation")
                with self.assertRaisesRegex(runtime.Blocked, "tree differs"):
                    self.compiled_prepare(root)
                target.write_bytes(original_bytes)
        (sdk / "new-data").write_bytes(b"unrecorded")
        with self.assertRaisesRegex(runtime.Blocked, "tree differs"):
            self.compiled_prepare(root)

    def test_compiled_ingress_rejects_unsafe_native_even_under_symbol_suffix(self):
        root, _records = self.compiled_inputs()
        for filename in ("bin/dart", "bin/dartvm.sym"):
            target = root / "arm64-v8a/dart-sdk" / filename
            original = target.read_bytes()
            with self.subTest(filename=filename):
                target.write_bytes(elf_object(183, pie=True, dynamic_tags=((runtime.DT_FLAGS_1, 1),)))
                with self.assertRaisesRegex(runtime.Blocked, "neither a PIE nor a shared object"):
                    self.compiled_prepare(root)
                target.write_bytes(original)
        target = root / "x86_64/dart-sdk/bin/dartvm"
        target.write_bytes(elf_object(183, pie=True))
        with self.assertRaisesRegex(runtime.Blocked, "not the selected ABI"):
            self.compiled_prepare(root)

    @unittest.skipUnless(os.name == "posix", "hosted Linux filesystem fixture")
    def test_compiled_ingress_rejects_linked_roots_members_and_hardlinks(self):
        root, _records = self.compiled_inputs()
        target = root / "arm64-v8a/dart-sdk/version"
        original = target.read_bytes()
        other = self.tmp / "alias-target"
        other.write_bytes(original)
        target.unlink()
        target.symlink_to(other)
        with self.assertRaisesRegex(runtime.Blocked, "link"):
            self.compiled_prepare(root)
        target.unlink()
        os.link(other, target)
        with self.assertRaisesRegex(runtime.Blocked, "single-link"):
            self.compiled_prepare(root)
        target.unlink()
        target.write_bytes(original)
        alias = self.tmp / "linked-inputs"
        alias.symlink_to(root, target_is_directory=True)
        with self.assertRaisesRegex(runtime.Blocked, "link"):
            self.compiled_prepare(alias)

    def test_compiled_tree_hash_is_checked_again_after_materialized_preflight(self):
        root, _records = self.compiled_inputs()
        original = runtime.preflight_materialized

        def change_same_size(*args):
            result = original(*args)
            target = root / "x86_64/dart-sdk/lib/core/core.dart"
            payload = target.read_bytes()
            target.write_bytes(payload[:-1] + b"!")
            return result

        with mock.patch.object(runtime, "preflight_materialized", side_effect=change_same_size):
            with self.assertRaisesRegex(runtime.Blocked, "changed before staging"):
                self.compiled_prepare(root)
        self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())

    def test_compiled_ingress_enforces_budgets_and_distinct_empty_output(self):
        root, _records = self.compiled_inputs()
        for name in ("MAX_TOTAL_BYTES", "MAX_MEMBER_BYTES", "MAX_MEMBERS", "MAX_BUILD_RECORD_BYTES"):
            with self.subTest(name=name), mock.patch.object(runtime, name, 1):
                with self.assertRaises(runtime.Blocked):
                    self.compiled_prepare(root)
        with mock.patch.dict(os.environ, COMPILED_ENVIRONMENT):
            with self.assertRaisesRegex(runtime.Blocked, "must not overlap"):
                runtime.prepare_compiled(root, self.app, root / "output", self.lock)
        output = self.tmp / "out"
        output.mkdir()
        (output / "existing").write_bytes(b"keep")
        with self.assertRaisesRegex(runtime.Blocked, "absent or empty"):
            self.compiled_prepare(root)
        self.assertEqual((output / "existing").read_bytes(), b"keep")

    def test_compiled_cli_has_exclusive_inputs_without_acquisition_fallback(self):
        root, _records = self.compiled_inputs()
        args = ["--compiled-sdk-root", str(root), "--app-dir", str(self.app), "--output-dir", str(self.tmp / "out")]
        with mock.patch.dict(os.environ, COMPILED_ENVIRONMENT):
            for extra in (["--arm64-deb", "old.deb"], ["--x64-deb", "old.deb"], ["--stage-dir", "scratch"]):
                with self.subTest(extra=extra), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        runtime.main([*args, *extra])
            original = runtime.prepare_compiled
            def with_fixture_lock(*call_args, **kwargs):
                return original(*call_args, **kwargs, input_lock=self.source_build_lock)
            with mock.patch.object(runtime, "prepare_compiled", side_effect=with_fixture_lock), redirect_stdout(io.StringIO()):
                self.assertEqual(runtime.main(args), 0)
        inventory = json.loads((self.tmp / "out/runtime-inventory.json").read_text(encoding="utf-8"))
        self.assertTrue(inventory["runtime"]["vmCompiledThisRun"])

    def test_rejects_wrong_package_hash(self) -> None:
        arm, x64 = deb_for(183), deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64 + b"tampered")
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_rejects_wrong_machine(self) -> None:
        arm, x64 = deb_for(62), deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_rejects_shared_vm(self) -> None:
        entries = sdk_entries(183)
        entries[f"{TERMUX_USR}/lib/dart-sdk/bin/dartvm"] = elf_object(183, pie=False)
        arm = ar_bytes(tar_bytes(entries))
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        lock_path = self.write_locks(arm, x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(lock_path)

    def test_rejects_16k_misaligned_load(self) -> None:
        entries = sdk_entries(183)
        entries[f"{TERMUX_USR}/lib/dart-sdk/bin/dartvm"] = elf_object(183, pie=True, align=4096)
        arm = ar_bytes(tar_bytes(entries))
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_rejects_a_fixed_address_executable(self) -> None:
        # An ET_EXEC classifies as `data`. It must not be staged as a native or
        # as an asset row, so the accept gate is {pie, shared}.
        executable = elf_object(183, pie=True, e_type=2)
        kind, _evidence = runtime.Elf(executable).kind(executable)
        self.assertEqual(kind, "data")
        with self.assertRaises(runtime.Blocked):
            runtime.inspect_native(executable, "arm64-v8a")
        entries = sdk_entries(183)
        entries[f"{TERMUX_USR}/lib/dart-sdk/bin/dartvm"] = executable
        arm = ar_bytes(tar_bytes(entries))
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_staged_kinds_allow_only_pie_and_shared(self) -> None:
        self.assertEqual(set(runtime.STAGED_KINDS), {"pie", "shared"})
        self.assertNotIn("data", runtime.STAGED_KINDS)
        self.assertNotIn("other", runtime.STAGED_KINDS)

    def test_sdk_missing_pie_flag_reports_relative_member_and_keeps_rejection(self) -> None:
        entries = sdk_entries(183)
        payload = bytearray(elf_object(183, pie=True))
        # Keep ET_DYN and PT_INTERP, but clear the literal DT_FLAGS_1 value.
        struct.pack_into("<Q", payload, 0x2000 + 2 * 16 + 8, 0)
        entries[f"{TERMUX_USR}/lib/dart-sdk/bin/dart"] = bytes(payload)
        with self.assertRaises(runtime.Blocked) as rejected:
            self.run_prepare(entries, sdk_entries(62))
        self.assertEqual(
            str(rejected.exception),
            'arm64-v8a: ELF is neither a PIE nor a shared object '
            '(eType=3, interp="/system/bin/linker64", df1Pie=false); sdkPath="bin/dart"',
        )
        self.assertNotIn(str(self.tmp), str(rejected.exception))
        self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())
        self.assertFalse((self.tmp / "out/SHA256SUMS").exists())
        self.assertEqual(list((self.tmp / "out/jniLibs/arm64-v8a").iterdir()), [])

    def test_rejected_sdk_diagnostic_escapes_and_bounds_member_and_interpreter(self) -> None:
        entries = sdk_entries(183)
        payload = bytearray(elf_object(183, pie=True, e_type=2))
        interp = b"/system/bin/\n" + b"i" * 240 + b"\x00"
        payload[0x1000:0x1000 + len(interp)] = interp
        # The fixture's fourth program header is PT_INTERP.
        struct.pack_into("<QQ", payload, 64 + 3 * 56 + 32, len(interp), len(interp))
        relative = "bin/" + "/".join(["\n" + "m" * 80] * 3)
        entries[f"{TERMUX_USR}/lib/dart-sdk/{relative}"] = bytes(payload)
        with self.assertRaises(runtime.Blocked) as rejected:
            self.run_prepare(entries, sdk_entries(62))
        message = str(rejected.exception)
        self.assertIn("ELF is neither a PIE nor a shared object (eType=2,", message)
        self.assertIn('interp="/system/bin/\\n', message)
        self.assertIn('df1Pie=true); sdkPath="bin/\\n', message)
        self.assertNotIn("\n", message)
        self.assertNotIn(str(self.tmp), message)
        self.assertLessEqual(len(message.encode("ascii")), 512)
        self.assertNotIn("i" * 200, message)
        self.assertNotIn("m" * 80 + "/\\n" + "m" * 80, message)
        self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())
        self.assertFalse((self.tmp / "out/SHA256SUMS").exists())

    def test_rejects_unknown_dependency(self) -> None:
        entries = sdk_entries(183)
        entries[f"{TERMUX_USR}/lib/dart-sdk/bin/dartvm"] = elf_object(
            183, pie=True, needs=("libmystery.so",)
        )
        arm = ar_bytes(tar_bytes(entries))
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_rejects_dependency_absent_from_the_sdk(self) -> None:
        entries = sdk_entries(183)
        entries[f"{TERMUX_USR}/lib/dart-sdk/bin/dartvm"] = elf_object(
            183, pie=True, needs=("libqfli_sibling.so",)
        )
        arm = ar_bytes(tar_bytes(entries))
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_dangling_alias_is_rejected(self) -> None:
        # extract_sdk admits only a link whose chain ends at a regular file, so a
        # dangling alias blocks the run instead of being skipped.
        entries = sdk_entries(183)
        arm = ar_bytes(
            tar_bytes(
                entries,
                {f"{TERMUX_USR}/lib/dart-sdk/lib/_internal/dangling.dill":
                    f"/{TERMUX_USR}/lib/dart-sdk/lib/_internal/absent.dill"},
            )
        )
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_alias_outside_the_sdk_floor_is_rejected(self) -> None:
        entries = sdk_entries(183)
        arm = ar_bytes(
            tar_bytes(
                entries,
                {f"{TERMUX_USR}/lib/dart-sdk/lib/escape.dill": "../../etc/passwd"},
            )
        )
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_rejects_worker_needing_pub(self) -> None:
        (self.app / "lib/json/json_toolchain_adapter.dart").write_text(
            "import 'package:collection/collection.dart';\n", encoding="utf-8"
        )
        arm, x64 = deb_for(183), deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_rejects_nonempty_output(self) -> None:
        arm, x64 = deb_for(183), deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        out = self.tmp / "out"
        out.mkdir()
        (out / "stale").write_text("x", encoding="utf-8")
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_elf_with_only_a_magic_number_is_rejected(self) -> None:
        entries = sdk_entries(183)
        entries[f"{TERMUX_USR}/lib/dart-sdk/lib/evil.so"] = b"\x7fELF" + b"\x00" * 60
        arm = ar_bytes(tar_bytes(entries))
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_scan_rejects_elf_under_data(self) -> None:
        output = self.tmp / "output"
        nested = output / "assets/qfli-toolchain/data/arm64-v8a/dart-sdk/lib"
        nested.mkdir(parents=True)
        (nested / "evil.so").write_bytes(b"\x7fELF" + b"\x00" * 60)
        with self.assertRaises(runtime.Blocked):
            runtime.verify_no_elf_in_data(output)

    def test_lock_is_immutable_and_needs_no_links(self) -> None:
        lock = runtime.load_lock()
        self.assertEqual(lock["runtime"]["layoutLinks"], [])
        self.assertEqual(lock["runtime"]["sdkVersion"], "3.13.5")
        self.assertEqual(lock["runtime"]["source"]["tag"], "3.13.5")
        self.assertEqual(lock["provenance"]["classification"], "acquired-preserved-binary")
        self.assertIs(lock["provenance"]["releaseQualified"], False)
        self.assertIs(lock["provenance"]["emitsProducerNull"], False)
        self.assertNotIn("producer", lock["provenance"])
        self.assertEqual(lock["worker"]["packageResolution"], "none")

    def test_rejects_elf_worker_source(self) -> None:
        (self.app / "lib/json/json_workbench.dart").write_bytes(
            elf_object(183, pie=True)
        )
        arm, x64 = deb_for(183), deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        with self.assertRaises(runtime.Blocked):
            self.prepare(self.write_locks(arm, x64))

    def test_manifest_rows_are_materializable_and_inventory_covered(self) -> None:
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62))
        rows = contract_manifest_rows(inventory)
        self.assertTrue(rows)
        for row in rows:
            # §4.1 File: destination under the leased root, member under the asset root.
            self.assertTrue(row["path"].startswith(("dart-sdk/", "worker/")))
            self.assertFalse(row["path"].startswith("jniLibs/"))
            asset_path = row["source"]["assetPath"]
            self.assertTrue(asset_path.startswith("qfli-toolchain/"))
            member = "assets/" + asset_path
            staged = self.tmp / "out" / member
            self.assertTrue(staged.is_file(), member)
            self.assertEqual(staged.stat().st_size, row["size"])
            self.assertEqual(hashlib.sha256(staged.read_bytes()).hexdigest(), row["sha256"])
        # The VM stays a native file with its jniLibs label, never an asset row.
        self.assertFalse(any("dartvm" in row["path"] for row in rows))
        for abi in ("arm64-v8a", "x86_64"):
            vm = [
                item
                for abi_row in inventory["abis"]
                if abi_row["abi"] == abi
                for item in abi_row["native"]
                if item["file"] == "libqfli_dartvm.so"
            ]
            self.assertEqual(len(vm), 1)
            self.assertEqual(vm[0]["kind"], "pie")
        sums = (self.tmp / "out" / "SHA256SUMS").read_text(encoding="utf-8")
        self.assertIn("  runtime-inventory.json\n", sums)

    def test_checksums_fail_when_inventory_is_uncovered(self) -> None:
        output = self.tmp / "checksums"
        output.mkdir()
        (output / "other.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(runtime.Blocked):
            runtime.write_checksums(output)

    def test_checksums_can_exclude_a_later_written_file(self) -> None:
        output = self.tmp / "checksums-excluded"
        output.mkdir()
        for name in ("runtime-inventory.json", "staging-receipt.json"):
            (output / name).write_text("{}\n", encoding="utf-8")
        runtime.write_checksums(output, ("staging-receipt.json",))
        sums = (output / "SHA256SUMS").read_text(encoding="utf-8")
        self.assertIn("  runtime-inventory.json\n", sums)
        self.assertNotIn("staging-receipt.json", sums)
        self.assertNotIn("SHA256SUMS\n", sums)

    def test_staged_data_path_carries_one_dart_sdk_layer(self) -> None:
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62))
        root = self.tmp / "out" / "assets" / "qfli-toolchain" / "data"
        for abi in ("arm64-v8a", "x86_64"):
            # The ABI root holds one dart-sdk child, never a nested dart-sdk tree.
            self.assertTrue((root / abi / "dart-sdk").is_dir())
            self.assertFalse((root / abi / "dart-sdk" / "dart-sdk").exists())
        rows = contract_manifest_rows(inventory)
        data_rows = [row for row in rows if row["path"].startswith("dart-sdk/")]
        self.assertTrue(data_rows)
        for row in data_rows:
            self.assertNotIn("dart-sdk/dart-sdk/", row["path"])
            self.assertEqual(
                row["source"]["assetPath"],
                "qfli-toolchain/data/" + row["abi"] + "/" + row["path"],
            )
            # The declared path and the on-disk path agree exactly.
            self.assertTrue((root / row["abi"] / row["path"]).is_file(), row["path"])

    def test_data_row_path_keeps_the_original_sdk_spelling(self) -> None:
        self.assertEqual(runtime.data_row_path("lib/core/core.dart"), "dart-sdk/lib/core/core.dart")
        self.assertEqual(runtime.data_row_path("lib/_internal/x.dill"), "dart-sdk/lib/_internal/x.dill")
        self.assertEqual(runtime.data_row_path("lib/_internal/y.dill"), "dart-sdk/lib/_internal/y.dill")

    def test_each_alias_spelling_is_its_own_materialized_path(self) -> None:
        entries = sdk_entries(183)
        alias = f"{TERMUX_USR}/lib/dart-sdk/lib/_internal/vm_platform.dill"
        target = f"{TERMUX_USR}/lib/dart-sdk/lib/_internal/vm_platform_3_13.dill"
        del entries[alias]
        entries[target] = b"kernel image"
        arm = ar_bytes(
            tar_bytes(
                entries,
                {alias: f"/{TERMUX_USR}/lib/dart-sdk/lib/_internal/vm_platform_3_13.dill"},
            )
        )
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        inventory = self.prepare(self.write_locks(arm, x64))
        rows = {
            (row["path"], row["abi"]): row
            for row in contract_manifest_rows(inventory)
        }
        data_root = self.tmp / "out" / "assets" / "qfli-toolchain" / "data"
        abi = next(item for item in inventory["abis"] if item["abi"] == "arm64-v8a")
        self.assertEqual(len(abi["aliases"]), 1)
        record = abi["aliases"][0]
        self.assertEqual(record["path"], "dart-sdk/lib/_internal/vm_platform.dill")
        self.assertEqual(record["target"], "dart-sdk/lib/_internal/vm_platform_3_13.dill")
        # Both spellings carry a row and a staged file at their own path.
        for path in (
            "dart-sdk/lib/_internal/vm_platform.dill",
            "dart-sdk/lib/_internal/vm_platform_3_13.dill",
        ):
            self.assertIn((path, "arm64-v8a"), rows)
            staged = data_root / "arm64-v8a" / path
            self.assertTrue(staged.is_file(), path)
            self.assertFalse(staged.is_symlink())
            self.assertEqual(staged.read_bytes(), b"kernel image")
            self.assertEqual(rows[(path, "arm64-v8a")]["size"], len(b"kernel image"))
            self.assertEqual(
                rows[(path, "arm64-v8a")]["sha256"], runtime.sha256_bytes(b"kernel image")
            )
        all_rows = contract_manifest_rows(inventory)
        self.assertEqual(len(all_rows), len({(row["path"], row["abi"]) for row in all_rows}))

    def test_a_needed_elf_keeps_its_safe_basename(self) -> None:
        self.assertIn("libqfli_dartvm.so", runtime.PRESERVED_NATIVE_NAMES)
        self.assertEqual(
            runtime.staged_native_name("bin/dartvm", "3.13.5", set()), "libqfli_dartvm.so"
        )
        self.assertEqual(
            runtime.staged_native_name("lib/libfoo.so", "3.13.5", {"libfoo.so"}), "libfoo.so"
        )

    def test_unsafe_or_incompatible_needed_basenames_are_rejected(self) -> None:
        for relative, needed in (
            ("lib/libbad name.so", {"libbad name.so"}),
            ("lib/foo.so", {"foo.so"}),
            ("lib/libfoo.so.1", {"libfoo.so.1"}),
            ("lib/libc.so", {"libc.so"}),
            ("lib/libqfli_toolchain.so", {"libqfli_toolchain.so"}),
            ("lib/libqfli_dartvm.so", {"libqfli_dartvm.so"}),
            ("bin/dartvm", {"dartvm"}),
        ):
            with self.subTest(relative=relative):
                with self.assertRaises(runtime.Blocked):
                    runtime.staged_native_name(relative, "3.13.5", needed)

    def test_stages_needed_shared_siblings_under_actual_loader_names(self) -> None:
        arm = sdk_entries(183)
        sdk_root = f"{TERMUX_USR}/lib/dart-sdk"
        arm[f"{sdk_root}/bin/dartvm"] = elf_object(183, pie=True, needs=("libfoo.so",))
        arm[f"{sdk_root}/lib/libfoo.so"] = elf_object(183, pie=False, needs=("libbar.so",))
        arm[f"{sdk_root}/lib/libbar.so"] = elf_object(183, pie=False)
        inventory = self.run_prepare(arm, sdk_entries(62))
        rows = {row["file"]: row for row in inventory["abis"][0]["native"]}
        for name in ("libfoo.so", "libbar.so"):
            self.assertEqual(rows[name]["kind"], "shared")
            self.assertEqual(
                (self.tmp / "out/jniLibs/arm64-v8a" / name).read_bytes(),
                arm[f"{sdk_root}/lib/{name}"],
            )
        self.assertNotIn(runtime.library_name("lib/libfoo.so", "3.13.5"), rows)

    def test_needed_member_must_be_shared_not_an_executable(self) -> None:
        arm = sdk_entries(183)
        root = f"{TERMUX_USR}/lib/dart-sdk"
        arm[f"{root}/bin/dartvm"] = elf_object(183, pie=True, needs=("libfoo.so",))
        arm[f"{root}/lib/libfoo.so"] = elf_object(183, pie=True)
        with self.assertRaisesRegex(runtime.Blocked, "non-shared member libfoo.so"):
            self.run_prepare(arm, sdk_entries(62))

    def test_two_needed_siblings_cannot_share_a_staged_basename(self) -> None:
        arm = sdk_entries(183)
        root = f"{TERMUX_USR}/lib/dart-sdk"
        arm[f"{root}/bin/dartvm"] = elf_object(183, pie=True, needs=("libfoo.so",))
        arm[f"{root}/lib/a/libfoo.so"] = elf_object(183, pie=False)
        arm[f"{root}/lib/b/libfoo.so"] = elf_object(183, pie=False)
        with self.assertRaisesRegex(runtime.Blocked, "duplicate staged file name libfoo.so"):
            self.run_prepare(arm, sdk_entries(62))

    def test_renaming_an_unneeded_elf_name_is_allowed(self) -> None:
        self.assertEqual(
            runtime.staged_native_name("lib/libfoo.so", "3.13.5", set()),
            "libqfli_dart_3.13.5_lib_libfoo_so.so",
        )
        self.assertEqual(
            runtime.staged_native_name("lib/libfoo.so", "3.13.5", {"libbar.so"}),
            "libqfli_dart_3.13.5_lib_libfoo_so.so",
        )

    def test_a_data_member_cannot_impersonate_a_native_file(self) -> None:
        # A non-ELF with a native-looking name stays data. It cannot replace
        # the ELF in jniLibs under the basename the driver opens.
        self.assertIn("libqfli_dartvm.so", runtime.PRESERVED_NATIVE_NAMES)
        entries = sdk_entries(183)
        entries[f"{TERMUX_USR}/lib/dart-sdk/lib/libqfli_dartvm.so"] = b"not an elf"
        arm = ar_bytes(tar_bytes(entries))
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        inventory = self.prepare(self.write_locks(arm, x64))
        rows = [row["path"] for row in contract_manifest_rows(inventory)]
        self.assertIn("dart-sdk/lib/libqfli_dartvm.so", rows)
        # The staged native VM is untouched and stays the only jniLibs entry
        # under that name.
        natives = [
            item["file"]
            for abi in inventory["abis"]
            if abi["abi"] == "arm64-v8a"
            for item in abi["native"]
        ]
        self.assertEqual(natives.count("libqfli_dartvm.so"), 1)

    def test_receipt_regenerates_checksums_covering_itself(self) -> None:
        self.run_prepare(sdk_entries(183), sdk_entries(62))
        output = self.tmp / "out"
        receipt = receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
        target = output / receipt_writer.RECEIPT_NAME
        target.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        lines = receipt_writer.write_checksums(output)
        listed = {line.split("  ", 1)[1] for line in lines}
        self.assertIn(receipt_writer.RECEIPT_NAME, listed)
        self.assertIn("runtime-inventory.json", listed)
        self.assertNotIn(receipt_writer.SUMS_NAME, listed)
        # Every staged file except SHA256SUMS appears exactly once.
        present = {
            path.relative_to(output).as_posix()
            for path in output.rglob("*")
            if path.is_file() and path.name != receipt_writer.SUMS_NAME
        }
        self.assertEqual(present, listed)
        # The recorded digest is the post-write digest, so the check passes.
        recorded = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in lines}
        self.assertEqual(
            recorded[receipt_writer.RECEIPT_NAME],
            receipt_writer.sha256_file(target),
        )

    def test_receipt_fails_when_it_cannot_be_covered(self) -> None:
        output = self.tmp / "empty"
        output.mkdir()
        with self.assertRaises(SystemExit):
            receipt_writer.write_checksums(output)

    def test_alias_metadata_keeps_its_distinct_materialized_destination(self) -> None:
        entries = sdk_entries(183)
        alias = f"{TERMUX_USR}/lib/dart-sdk/lib/_internal/vm_platform.dill"
        real = f"{TERMUX_USR}/lib/dart-sdk/lib/_internal/vm_platform_3_13.dill"
        del entries[alias]
        entries[real] = b"kernel image"
        arm = ar_bytes(
            tar_bytes(
                entries,
                {alias: f"/{TERMUX_USR}/lib/dart-sdk/lib/_internal/vm_platform_3_13.dill"},
            )
        )
        x64 = deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        inventory = self.prepare(self.write_locks(arm, x64))
        staged = {
            record["path"]
            for abi in inventory["abis"]
            if abi["abi"] == "arm64-v8a"
            for record in abi["data"]
        }
        # Both spellings exist as their own row and their own staged file; the
        # alias is not folded into the target and is not skipped.
        self.assertIn("dart-sdk/lib/_internal/vm_platform.dill", staged)
        self.assertIn("dart-sdk/lib/_internal/vm_platform_3_13.dill", staged)
        aliases = {
            item["path"]: item["target"]
            for abi in inventory["abis"]
            if abi["abi"] == "arm64-v8a"
            for item in abi["aliases"]
        }
        self.assertEqual(
            aliases["dart-sdk/lib/_internal/vm_platform.dill"],
            "dart-sdk/lib/_internal/vm_platform_3_13.dill",
        )
        self.assertFalse(any(".dill.dill" in path for path in staged))

    def test_worker_row_must_materialize_under_the_worker_root(self) -> None:
        lock = json.loads(json.dumps(self.lock))
        lock["worker"]["sources"] = {
            "toolchain/json_worker.dart": "toolchain/json_worker.dart",
        }
        lock["worker"]["relativeLayout"] = ["toolchain/json_worker.dart"]
        path = self.tmp / "worker-lock.json"
        path.write_text(json.dumps(lock), encoding="utf-8")
        with self.assertRaises(runtime.Blocked):
            runtime.load_lock(path)

    def test_lock_rejects_a_jni_libs_asset_row(self) -> None:
        lock = json.loads(json.dumps(self.lock))
        lock["runtime"]["assetRows"] = [{"path": "jniLibs/arm64-v8a/libqfli_dartvm.so"}]
        path = self.tmp / "row-lock.json"
        path.write_text(json.dumps(lock), encoding="utf-8")
        with self.assertRaises(runtime.Blocked):
            runtime.load_lock(path)

    def test_lock_emits_no_producer_null_or_release_record(self) -> None:
        provenance = runtime.load_lock()["provenance"]
        self.assertEqual(provenance["classification"], "acquired-preserved-binary")
        self.assertIs(provenance["releaseQualified"], False)
        self.assertIs(provenance["emitsProducerNull"], False)
        self.assertIs(provenance["emitsReleaseRecord"], False)
        self.assertNotIn("producer", provenance)
        self.assertNotIn("claim", provenance)
        joined = " ".join(provenance["forbiddenClaims"]).lower()
        self.assertIn("satisfies producer:null", joined)

        lock = json.loads(json.dumps(self.lock))
        lock["provenance"]["producer"] = "null"
        path = self.tmp / "producer-lock.json"
        path.write_text(json.dumps(lock), encoding="utf-8")
        with self.assertRaises(runtime.Blocked):
            runtime.load_lock(path)

    def test_lock_rejects_a_release_qualified_runtime(self) -> None:
        lock = json.loads(json.dumps(self.lock))
        lock["provenance"]["releaseQualified"] = True
        path = self.tmp / "qualified-lock.json"
        path.write_text(json.dumps(lock), encoding="utf-8")
        with self.assertRaises(runtime.Blocked):
            runtime.load_lock(path)

    def test_lock_accepts_the_frozen_provenance_source(self) -> None:
        # The real lock must load. Its three prose keys are required data, so no
        # key-substring or sentence rule may reject them.
        lock = runtime.load_lock(runtime.LOCK_PATH)
        provenance = lock["provenance"]
        self.assertEqual(set(provenance), runtime.PROVENANCE_KEYS)
        self.assertEqual(
            set(provenance),
            {
                "classification",
                "releaseQualified",
                "emitsProducerNull",
                "emitsReleaseRecord",
                "statement",
                "notAComplianceClaim",
                "forbiddenClaims",
            },
        )
        self.assertIsInstance(provenance["statement"], str)
        self.assertTrue(provenance["notAComplianceClaim"])
        self.assertTrue(provenance["forbiddenClaims"])
        self.assertNotIn("producer", provenance)

    def test_lock_rejects_any_extra_public_producer_or_release_key(self) -> None:
        # Each of these would publish a public producer or release state.
        for key in (
            "producer",
            "producerNull",
            "producerNullSatisfied",
            "producerIdentity",
            "runtimeBuildReceipt",
            "releaseRecord",
            "availability",
            "qualified",
            "claim",
            "qualificationClaim",
            "ProducerNullNote",
        ):
            with self.subTest(key=key):
                lock = json.loads(json.dumps(self.lock))
                lock["provenance"][key] = "satisfied"
                path = self.tmp / "extra-lock.json"
                path.write_text(json.dumps(lock), encoding="utf-8")
                with self.assertRaises(runtime.Blocked):
                    runtime.load_lock(path)

    def test_lock_rejects_a_removed_required_provenance_key(self) -> None:
        for key in ("notAComplianceClaim", "forbiddenClaims", "statement", "emitsReleaseRecord"):
            with self.subTest(key=key):
                lock = json.loads(json.dumps(self.lock))
                del lock["provenance"][key]
                path = self.tmp / "missing-lock.json"
                path.write_text(json.dumps(lock), encoding="utf-8")
                with self.assertRaises(runtime.Blocked):
                    runtime.load_lock(path)

    def test_lock_rejects_a_non_boolean_provenance_flag(self) -> None:
        for key in ("releaseQualified", "emitsProducerNull", "emitsReleaseRecord"):
            for value in (0, "false", None, [False]):
                with self.subTest(key=key, value=value):
                    lock = json.loads(json.dumps(self.lock))
                    lock["provenance"][key] = value
                    path = self.tmp / "flag-lock.json"
                    path.write_text(json.dumps(lock), encoding="utf-8")
                    with self.assertRaises(runtime.Blocked):
                        runtime.load_lock(path)

    def test_lock_rejects_a_non_object_provenance_block(self) -> None:
        for value in ([], "acquired-preserved-binary", None, 1):
            with self.subTest(value=value):
                lock = json.loads(json.dumps(self.lock))
                lock["provenance"] = value
                path = self.tmp / "block-lock.json"
                path.write_text(json.dumps(lock), encoding="utf-8")
                with self.assertRaises(runtime.Blocked):
                    runtime.load_lock(path)

    def test_lock_records_the_acquired_preserved_binary_state(self) -> None:
        lock = runtime.load_lock()
        acquisition = lock["runtime"]["acquisition"]
        self.assertIs(acquisition["upstreamBuildsRunInThisRepository"], False)
        steps = acquisition["performedInThisRun"].lower()
        for step in ("download", "sha-256", "staging"):
            self.assertIn(step, steps)
        self.assertNotIn("compile", steps)
        self.assertNotIn("build", steps)
        self.assertTrue(
            any(
                "preserved-binary acquisition proposal is unadopted" in note
                for note in lock["provenance"]["notAComplianceClaim"]
            )
        )

    def test_lock_rejects_a_recorded_build_of_the_upstream_inputs(self) -> None:
        for recorded in (
            "download, verify and build the SDK",
            "compiled from source in this run",
        ):
            with self.subTest(recorded=recorded):
                lock = json.loads(json.dumps(self.lock))
                lock["runtime"]["acquisition"]["performedInThisRun"] = recorded
                path = self.tmp / "build-lock.json"
                path.write_text(json.dumps(lock), encoding="utf-8")
                with self.assertRaises(runtime.Blocked):
                    runtime.load_lock(path)

    def test_lock_records_the_amendment4_artifact_id(self) -> None:
        lock = runtime.load_lock()
        identifier = lock["runtime"]["layout"]["artifactId"]
        self.assertEqual(identifier, "formatted-document")
        self.assertTrue(runtime.opaque_token(identifier))
        for rejected in ("", " ", "a b", "a\x00b", "\x7f", "é", "a" * 65, "../x/ y"):
            with self.subTest(rejected=rejected):
                self.assertFalse(runtime.opaque_token(rejected))
        for accepted in ("!", "~", "/", "\\", ":", '"', "a" * 64, "../x"):
            with self.subTest(accepted=accepted):
                self.assertTrue(runtime.opaque_token(accepted))
        for value in (None, 1, True, ["a"], {"id": "a"}):
            with self.subTest(value=value):
                self.assertFalse(runtime.opaque_token(value))

        lock = json.loads(json.dumps(self.lock))
        lock["runtime"]["layout"]["artifactId"] = "formatted document"
        path = self.tmp / "artifact-lock.json"
        path.write_text(json.dumps(lock), encoding="utf-8")
        with self.assertRaises(runtime.Blocked):
            runtime.load_lock(path)

    def test_inventory_carries_an_opaque_artifact_id(self) -> None:
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62))
        identifier = inventory["runtime"]["artifactId"]
        self.assertEqual(identifier, runtime.load_lock()["runtime"]["layout"]["artifactId"])
        self.assertTrue(runtime.opaque_token(identifier))
        self.assertNotIn("/", identifier)
        self.assertIs(inventory["runtime"]["vmCompiledThisRun"], False)
        provenance = inventory["runtime"]["provenance"]
        self.assertEqual(provenance["classification"], "acquired-preserved-binary")
        self.assertIs(provenance["releaseQualified"], False)
        self.assertIs(provenance["emitsProducerNull"], False)
        self.assertNotIn("producer", provenance)

    def test_receipt_records_availability_false(self) -> None:
        self.run_prepare(sdk_entries(183), sdk_entries(62))
        receipt = receipt_writer.build_receipt(self.tmp / "out", dict(RECEIPT_ENVIRONMENT))
        for key in (
            "vmCompiledThisRun",
            "releaseQualified",
            "producerNullSatisfied",
            "emitsProducerNull",
        ):
            with self.subTest(key=key):
                self.assertIs(receipt["qualification"][key], False)
        self.assertEqual(receipt["qualification"]["classification"], "acquired-preserved-binary")
        self.assertEqual(receipt["qualification"]["availability"], "not-advertised")
        self.assertTrue(receipt["qualification"]["availabilityReason"])
        self.assertEqual(receipt["runtime"]["artifactId"], "formatted-document")
        self.assertNotIn("producer", receipt["runtime"]["provenance"])
        self.assertNotIn("producer", receipt["qualification"])

    def test_receipt_refuses_a_qualified_inventory(self) -> None:
        self.run_prepare(sdk_entries(183), sdk_entries(62))
        inventory_path = self.tmp / "out" / "runtime-inventory.json"
        inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
        inventory["runtime"]["provenance"]["releaseQualified"] = True
        inventory_path.write_text(json.dumps(inventory), encoding="utf-8")
        with self.assertRaises(SystemExit):
            receipt_writer.build_receipt(self.tmp / "out", dict(RECEIPT_ENVIRONMENT))

    def test_staged_sibling_names_carry_the_sdk_version(self) -> None:
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62))
        names = [
            item["file"]
            for abi in inventory["abis"]
            for item in abi["native"]
        ]
        self.assertIn("libqfli_dartvm.so", names)
        for name in names:
            if name != "libqfli_dartvm.so":
                self.assertTrue(name.startswith("libqfli_dart_3.13.5_"), name)
        identities = [
            (abi["abi"], item["file"])
            for abi in inventory["abis"]
            for item in abi["native"]
        ]
        self.assertEqual(len(identities), len(set(identities)))

    def test_inventory_serializes_exact_native_evidence_without_payloads(self) -> None:
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62))
        serialized = json.dumps(inventory)
        self.assertEqual(json.loads(serialized), inventory)
        written = json.loads((self.tmp / "out/runtime-inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(written, inventory)
        for entry in written["abis"]:
            rows = {row["file"]: row for row in entry["native"]}
            for record in entry["nativeEvidence"]:
                self.assertNotIn("payload", record)
                staged = self.tmp / "out/jniLibs" / entry["abi"] / record["file"]
                payload = staged.read_bytes()
                self.assertEqual(record["size"], len(payload))
                self.assertEqual(record["sha256"], runtime.sha256_bytes(payload))
                self.assertEqual(record["size"], rows[record["file"]]["size"])
                _elf, kind, evidence = runtime.inspect_native(payload, entry["abi"])
                self.assertEqual(record["kind"], kind)
                self.assertEqual(record["evidence"], evidence)

    def test_alias_chain_materializes_every_original_path_without_links(self) -> None:
        root = f"{TERMUX_USR}/lib/dart-sdk"
        inventory = self.run_prepare(
            sdk_entries(183), sdk_entries(62),
            arm_links={
                f"{root}/lib/_internal/a.dill": "b.dill",
                f"{root}/lib/_internal/b.dill": "vm_platform.dill",
            },
        )
        entry = inventory["abis"][0]
        rows = {row["path"]: row for row in entry["data"]}
        data_root = self.tmp / "out/assets/qfli-toolchain/data/arm64-v8a"
        for name in ("a.dill", "b.dill", "vm_platform.dill"):
            relative = "dart-sdk/lib/_internal/" + name
            self.assertIn(relative, rows)
            path = data_root / relative
            self.assertFalse(path.is_symlink())
            self.assertEqual(path.read_bytes(), b"not-an-elf-kernel-image")
        self.assertEqual(len(entry["data"]), len(rows))
        self.assertEqual(entry["links"], [])

    def test_dot_prefixed_archive_alias_keeps_its_original_sdk_path(self) -> None:
        root = f"{TERMUX_USR}/lib/dart-sdk"
        arm = {"./" + name: payload for name, payload in sdk_entries(183).items()}
        inventory = self.run_prepare(
            arm, sdk_entries(62),
            arm_links={f"./{root}/lib/_internal/alias.dill": "vm_platform.dill"},
        )
        entry = inventory["abis"][0]
        relative = "dart-sdk/lib/_internal/alias.dill"
        rows = [row for row in entry["data"] if row["path"] == relative]
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            (self.tmp / "out/assets/qfli-toolchain/data/arm64-v8a" / relative).read_bytes(),
            b"not-an-elf-kernel-image",
        )
        self.assertIn({
            "path": relative, "target": "dart-sdk/lib/_internal/vm_platform.dill",
        }, entry["aliases"])

    def test_alias_cycle_is_rejected(self) -> None:
        root = f"{TERMUX_USR}/lib/dart-sdk/lib/_internal"
        with self.assertRaisesRegex(runtime.Blocked, "archive link chain loops"):
            self.run_prepare(
                sdk_entries(183), sdk_entries(62),
                arm_links={f"{root}/a.dill": "b.dill", f"{root}/b.dill": "a.dill"},
            )

    def test_alias_to_an_existing_file_outside_the_sdk_is_rejected(self) -> None:
        arm = sdk_entries(183)
        arm[f"{TERMUX_USR}/etc/outside"] = b"outside SDK"
        with self.assertRaisesRegex(runtime.Blocked, "outside the SDK root"):
            self.run_prepare(
                arm, sdk_entries(62),
                arm_links={f"{TERMUX_USR}/lib/dart-sdk/lib/outside": "../../../etc/outside"},
            )

    def test_driver_root_stages_exact_two_abi_drivers_and_common_notices(self) -> None:
        driver_root = self.write_driver_install(
            arm=elf_object(183, pie=True) + b"arm driver bytes",
            x64=elf_object(62, pie=True) + b"x64 driver bytes",
        )
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)
        output = self.tmp / "out"
        for entry in inventory["abis"]:
            abi = entry["abi"]
            native = {row["file"]: row for row in entry["native"]}
            payload = (driver_root / abi / runtime.DRIVER_FILE).read_bytes()
            row = native[runtime.DRIVER_FILE]
            self.assertEqual(row, {
                "file": runtime.DRIVER_FILE, "abi": abi, "kind": "pie",
                "size": len(payload), "sha256": runtime.sha256_bytes(payload),
            })
            staged = output / "jniLibs" / abi / runtime.DRIVER_FILE
            self.assertFalse(staged.is_symlink())
            self.assertEqual(staged.read_bytes(), payload)
            self.assertEqual(
                {path.name for path in staged.parent.iterdir() if path.is_file()}, set(native)
            )
            evidence = next(row for row in entry["nativeEvidence"] if row["file"] == runtime.DRIVER_FILE)
            self.assertEqual(evidence["sourcePath"], f"{abi}/{runtime.DRIVER_FILE}")
            self.assertEqual(evidence["sha256"], row["sha256"])
            self.assertEqual(evidence["size"], row["size"])
            self.assertTrue(evidence["evidence"]["df1Pie"])
            self.assertNotIn("payload", evidence)
        notices = [row for row in contract_manifest_rows(inventory) if row["path"].startswith("notices/")]
        self.assertEqual(len(notices), 2)
        for row in notices:
            self.assertEqual(row["abi"], "common")
            self.assertEqual(row["source"], {"assetPath": "qfli-toolchain/" + row["path"]})
            payload = (driver_root / "arm64-v8a" / row["path"]).read_bytes()
            self.assertEqual((output / "assets/qfli-toolchain" / row["path"]).read_bytes(), payload)
            self.assertEqual(row["size"], len(payload))
            self.assertEqual(row["sha256"], runtime.sha256_bytes(payload))
        self.assertEqual(json.loads((output / "runtime-inventory.json").read_text(encoding="utf-8")), inventory)
        sums = (output / "SHA256SUMS").read_text(encoding="utf-8")
        for abi in runtime.ABIS:
            self.assertIn(f"  jniLibs/{abi}/{runtime.DRIVER_FILE}\n", sums)
        for name in runtime.DRIVER_NOTICES:
            self.assertIn(f"  assets/qfli-toolchain/notices/{name}\n", sums)

    def test_no_driver_prepares_only_source_inventory_and_generator_rejects(self) -> None:
        import generate_json_toolchain_manifest as generator

        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62))
        for entry in inventory["abis"]:
            self.assertFalse(any(row["file"] == runtime.DRIVER_FILE for row in entry["native"]))
        self.assertFalse(any(row["path"].startswith("notices/") for row in contract_manifest_rows(inventory)))
        with self.assertRaisesRegex(generator.inspector.Rejected, "lacks the pie driver"):
            generator.runtime_native_rows(inventory, self.tmp / "out")

    def test_driver_root_requires_both_abi_files(self) -> None:
        driver_root = self.write_driver_install(missing=(f"x86_64/{runtime.DRIVER_FILE}",))
        with self.assertRaisesRegex(runtime.Blocked, "driver input libqfli_toolchain.so is missing"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)
        self.assertFalse((self.tmp / "out/runtime-inventory.json").exists())

    def test_missing_driver_root_is_rejected(self) -> None:
        with self.assertRaisesRegex(runtime.Blocked, "driver root must be a regular directory"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=self.tmp / "absent")

    def test_driver_root_rejects_wrong_abi(self) -> None:
        driver_root = self.write_driver_install(x64=elf_object(183, pie=True))
        with self.assertRaisesRegex(runtime.Blocked, "ELF machine 183 is not the selected ABI"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_root_rejects_non_pie(self) -> None:
        driver_root = self.write_driver_install(arm=elf_object(183, pie=False))
        with self.assertRaisesRegex(runtime.Blocked, "driver is not a proven PIE"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_root_rejects_an_elf_without_df1_pie(self) -> None:
        driver = bytearray(elf_object(183, pie=True))
        # libc need + DT_STRTAB + DT_FLAGS_1: retain PT_INTERP, clear the flag.
        struct.pack_into("<Q", driver, 0x2000 + 2 * 16 + 8, 0)
        driver_root = self.write_driver_install(arm=bytes(driver))
        with self.assertRaisesRegex(runtime.Blocked, "ELF is neither a PIE nor a shared object"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_root_rejects_fixed_address_executable(self) -> None:
        driver_root = self.write_driver_install(arm=elf_object(183, pie=True, e_type=2))
        with self.assertRaisesRegex(runtime.Blocked, "ELF is neither a PIE nor a shared object"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_root_rejects_non_16k_alignment(self) -> None:
        driver_root = self.write_driver_install(arm=elf_object(183, pie=True, align=4096))
        with self.assertRaisesRegex(runtime.Blocked, "ELF lacks 16 KiB load alignment"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_root_rejects_unknown_dependency(self) -> None:
        driver_root = self.write_driver_install(arm=elf_object(183, pie=True, needs=("libmissing.so",)))
        with self.assertRaisesRegex(runtime.Blocked, "depends on unknown library libmissing.so"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_dependency_preserves_a_shared_sdk_basename(self) -> None:
        driver_root = self.write_driver_install(arm=elf_object(183, pie=True, needs=("libfoo.so",)))
        arm = sdk_entries(183)
        payload = elf_object(183, pie=False)
        arm[f"{TERMUX_USR}/lib/dart-sdk/lib/libfoo.so"] = payload
        inventory = self.run_prepare(arm, sdk_entries(62), driver_root=driver_root)
        native = {row["file"]: row for row in inventory["abis"][0]["native"]}
        self.assertIn(runtime.DRIVER_FILE, native)
        self.assertEqual(native["libfoo.so"]["kind"], "shared")
        self.assertEqual((self.tmp / "out/jniLibs/arm64-v8a/libfoo.so").read_bytes(), payload)

    def test_driver_root_requires_both_notices_for_each_abi(self) -> None:
        driver_root = self.write_driver_install(missing=("x86_64/notices/PicoSHA2-LICENSE",))
        with self.assertRaisesRegex(runtime.Blocked, "driver input notices/PicoSHA2-LICENSE is missing"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_root_rejects_notice_byte_conflicts(self) -> None:
        driver_root = self.write_driver_install()
        # Even newline-only differences conflict: no decode/re-encode is allowed.
        (driver_root / "x86_64/notices/PicoSHA2-LICENSE").write_bytes(b"PicoSHA2 notice fixture\n")
        with self.assertRaisesRegex(runtime.Blocked, "driver notices differ between ABIs"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_root_rejects_elf_notice_bytes(self) -> None:
        driver_root = self.write_driver_install()
        (driver_root / "arm64-v8a/notices/PicoSHA2-LICENSE").write_bytes(elf_object(183, pie=True))
        with self.assertRaisesRegex(runtime.Blocked, "driver notice PicoSHA2-LICENSE is an ELF object"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_driver_is_not_recovered_from_previous_output(self) -> None:
        driver_root = self.write_driver_install()
        old_driver = self.tmp / "out/jniLibs/arm64-v8a" / runtime.DRIVER_FILE
        old_driver.parent.mkdir(parents=True)
        old_driver.write_bytes(elf_object(183, pie=True))
        with self.assertRaisesRegex(runtime.Blocked, "output directory must be absent or empty"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_receipt_and_final_sums_cover_driver_notices_and_generated_bytes(self) -> None:
        driver_root = self.write_driver_install()
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)
        output = self.tmp / "out"
        for name in ("manifest.json", "capabilities.json"):
            # Synthetic generated documents test finalization ordering only.
            (output / "assets/qfli-toolchain" / name).write_bytes(b"{}\n")
        receipt = receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
        self.assertEqual(receipt["driver"], inventory["driver"])
        self.assertEqual(receipt["manifestAssets"], inventory["manifestAssets"])
        for entry, original in zip(receipt["abis"], inventory["abis"]):
            self.assertEqual(entry["nativeEvidence"], original["nativeEvidence"])
        target = output / receipt_writer.RECEIPT_NAME
        runtime.write_json(target, receipt)
        # Re-reading must not inventory an old receipt inside its replacement.
        repeated = receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
        self.assertEqual(repeated["files"], receipt["files"])
        runtime.write_json(target, repeated)
        lines = receipt_writer.write_checksums(output)
        listed = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in lines}
        receipt_files = {row["path"]: row for row in receipt["files"]}
        self.assertNotIn(receipt_writer.RECEIPT_NAME, receipt_files)
        self.assertNotIn(receipt_writer.SUMS_NAME, receipt_files)
        present = {
            path.relative_to(output).as_posix()
            for path in output.rglob("*") if path.is_file()
        }
        self.assertEqual(set(listed), present - {receipt_writer.SUMS_NAME})
        self.assertEqual(set(receipt_files), set(listed) - {receipt_writer.RECEIPT_NAME})
        for relative, digest in listed.items():
            payload = (output / relative).read_bytes()
            self.assertEqual(digest, runtime.sha256_bytes(payload))
            if relative in receipt_files:
                self.assertEqual(receipt_files[relative]["sha256"], digest)
                self.assertEqual(receipt_files[relative]["size"], len(payload))

    def test_preflight_scratch_cannot_overlap_the_output_tree(self) -> None:
        arm, x64 = deb_for(183), deb_for(62)
        (self.tmp / "arm.deb").write_bytes(arm)
        (self.tmp / "x64.deb").write_bytes(x64)
        lock = runtime.load_lock(self.write_locks(arm, x64))
        output = self.tmp / "out"
        for scratch in (output, output / "scratch", self.tmp):
            with self.subTest(scratch=scratch):
                with self.assertRaisesRegex(runtime.Blocked, "scratch and output directories must not overlap"):
                    runtime.prepare(
                        self.tmp / "arm.deb", self.tmp / "x64.deb", self.app,
                        output, scratch, lock,
                    )
                self.assertFalse(output.exists())

    def test_materialized_budget_counts_every_alias_before_either_abi_is_written(self) -> None:
        arm, x64 = sdk_entries(183), sdk_entries(62)
        root = f"{TERMUX_USR}/lib/dart-sdk/lib/_internal"
        payload = b"kernel" * 4096
        x64[f"{root}/large.dill"] = payload
        # All regular archive bytes fit. The five materialized alias copies do
        # not; keep the budget small instead of allocating multi-GiB fixtures.
        cap = sum(map(len, x64.values())) + 2 * len(payload)
        links = {f"{root}/alias-{index}.dill": "large.dill" for index in range(5)}
        with mock.patch.object(runtime, "MAX_TOTAL_BYTES", cap):
            with self.assertRaisesRegex(runtime.Blocked, "x86_64: materialized bytes exceed"):
                self.run_prepare(arm, x64, x64_links=links)
        # The x64 preflight happens before arm64/native/common output too.
        self.assertFalse((self.tmp / "out").exists())

    def test_materialized_budget_includes_native_driver_worker_and_notices(self) -> None:
        driver_root = self.write_driver_install()
        arm, x64 = sdk_entries(183), sdk_entries(62)
        selected = sum(len(payload) for path, payload in arm.items() if not path.endswith(".sym"))
        common = sum(
            (self.app / source).stat().st_size
            for source in self.lock["worker"]["sources"].values()
        ) + sum((driver_root / "arm64-v8a/notices" / name).stat().st_size for name in runtime.DRIVER_NOTICES)
        cap = selected + (driver_root / "arm64-v8a" / runtime.DRIVER_FILE).stat().st_size + common - 1
        self.assertLess(sum(map(len, arm.values())), cap)
        with mock.patch.object(runtime, "MAX_TOTAL_BYTES", cap):
            with self.assertRaisesRegex(runtime.Blocked, "arm64-v8a: materialized bytes exceed"):
                self.run_prepare(arm, x64, driver_root=driver_root)
        self.assertFalse((self.tmp / "out").exists())

    def test_materialized_budget_is_per_selected_abi_and_accepts_exact_limit(self) -> None:
        driver_root = self.write_driver_install()
        arm, x64 = sdk_entries(183), sdk_entries(62)
        selected = sum(len(payload) for path, payload in arm.items() if not path.endswith(".sym"))
        common = sum(
            (self.app / source).stat().st_size
            for source in self.lock["worker"]["sources"].values()
        ) + sum((driver_root / "arm64-v8a/notices" / name).stat().st_size for name in runtime.DRIVER_NOTICES)
        cap = selected + (driver_root / "arm64-v8a" / runtime.DRIVER_FILE).stat().st_size + common
        with mock.patch.object(runtime, "MAX_TOTAL_BYTES", cap):
            inventory = self.run_prepare(arm, x64, driver_root=driver_root)
        for entry in inventory["abis"]:
            total = sum(row["size"] for row in entry["native"]) + sum(
                row["size"] for row in contract_manifest_rows(inventory)
                if row["abi"] in (entry["abi"], "common")
            )
            self.assertEqual(total, cap)

    def test_materialized_file_budget_includes_aliases_and_common_files(self) -> None:
        payload = self.tmp / "materialized-input"
        payload.write_bytes(b"x")
        inputs = {
            abi: ("3.13.5", [("target", payload), ("alias", payload)], {"alias": "target"})
            for abi in runtime.ABIS
        }
        with mock.patch.object(runtime, "MAX_MEMBERS", 3):
            with self.assertRaisesRegex(runtime.Blocked, "materialized files exceed"):
                runtime.preflight_materialized(
                    inputs, {"worker/entry": b"w"}, {}, {"notice": b"n"}
                )
        self.assertFalse((self.tmp / "out").exists())

    def test_rejects_text_relocations_in_either_dynamic_encoding(self) -> None:
        for tags in (((22, 0),), ((30, 0x4),), ((30, 0x4), (30, 0)), ((22, 0), (30, 0))):
            with self.subTest(tags=tags):
                payload = elf_object(183, pie=True, dynamic_tags=tags)
                self.assertTrue(runtime.Elf(payload).dynamic(payload)[1])
                with self.assertRaisesRegex(runtime.Blocked, "ELF carries a text relocation"):
                    runtime.inspect_native(payload, "arm64-v8a")

    def test_dynamic_flags_without_textrel_keep_the_elf_accepted(self) -> None:
        payload = elf_object(183, pie=True, dynamic_tags=((30, 0x8),))
        _elf, kind, evidence = runtime.inspect_native(payload, "arm64-v8a")
        self.assertEqual(kind, "pie")
        self.assertFalse(evidence["textRelocations"])

    def test_sdk_df_textrel_is_rejected(self) -> None:
        arm = sdk_entries(183)
        arm[f"{TERMUX_USR}/lib/dart-sdk/bin/dartvm"] = elf_object(
            183, pie=True, dynamic_tags=((30, 0x4),)
        )
        with self.assertRaisesRegex(runtime.Blocked, "ELF carries a text relocation"):
            self.run_prepare(arm, sdk_entries(62))

    def test_driver_df_textrel_is_rejected(self) -> None:
        driver_root = self.write_driver_install(arm=elf_object(183, pie=True, dynamic_tags=((30, 0x4),)))
        with self.assertRaisesRegex(runtime.Blocked, "ELF carries a text relocation"):
            self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)

    def test_receipt_rejects_changed_native_worker_data_and_common_notice_bytes(self) -> None:
        driver_root = self.write_driver_install()
        self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)
        output = self.tmp / "out"
        receipt = receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
        target = output / receipt_writer.RECEIPT_NAME
        runtime.write_json(target, receipt)
        receipt_writer.write_checksums(output)
        frozen_receipt, frozen_sums = target.read_bytes(), (output / "SHA256SUMS").read_bytes()
        for relative in (
            "jniLibs/arm64-v8a/libqfli_dartvm.so",
            "jniLibs/x86_64/libqfli_toolchain.so",
            "assets/qfli-toolchain/worker/toolchain/json_worker.dart",
            "assets/qfli-toolchain/data/arm64-v8a/dart-sdk/lib/core/core.dart",
            "assets/qfli-toolchain/notices/PicoSHA2-LICENSE",
            "assets/qfli-toolchain/notices/nlohmann-json-LICENSE.MIT",
        ):
            with self.subTest(relative=relative):
                path = output / relative
                original = path.read_bytes()
                # Preserve size so SHA-256, not just length, must detect it.
                path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
                try:
                    with self.assertRaisesRegex(SystemExit, "inventoried file bytes differ"):
                        receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
                    with self.assertRaisesRegex(SystemExit, "inventoried file bytes differ"):
                        receipt_writer.write_checksums(output)
                    self.assertEqual(target.read_bytes(), frozen_receipt)
                    self.assertEqual((output / "SHA256SUMS").read_bytes(), frozen_sums)
                finally:
                    path.write_bytes(original)

    def test_receipt_rejects_missing_native_worker_data_and_common_notices(self) -> None:
        driver_root = self.write_driver_install()
        self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)
        output = self.tmp / "out"
        runtime.write_json(
            output / receipt_writer.RECEIPT_NAME,
            receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT)),
        )
        for index, relative in enumerate((
            "jniLibs/arm64-v8a/libqfli_dartvm.so",
            "jniLibs/x86_64/libqfli_toolchain.so",
            "assets/qfli-toolchain/worker/toolchain/json_worker.dart",
            "assets/qfli-toolchain/data/x86_64/dart-sdk/version",
            "assets/qfli-toolchain/notices/PicoSHA2-LICENSE",
            "assets/qfli-toolchain/notices/nlohmann-json-LICENSE.MIT",
        )):
            with self.subTest(relative=relative):
                path = output / relative
                hidden = self.tmp / f"missing-{index}"
                path.rename(hidden)
                try:
                    with self.assertRaisesRegex(SystemExit, "staging-receipt-blocked"):
                        receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
                    with self.assertRaisesRegex(SystemExit, "staging-receipt-blocked"):
                        receipt_writer.write_checksums(output)
                finally:
                    hidden.rename(path)

    def test_receipt_rejects_stale_native_evidence_asset_and_worker_rows(self) -> None:
        driver_root = self.write_driver_install()
        inventory = self.run_prepare(sdk_entries(183), sdk_entries(62), driver_root=driver_root)
        output = self.tmp / "out"
        target = output / "runtime-inventory.json"
        for section in ("native", "nativeEvidence", "manifestAssets", "worker", "data", "elfEvidence"):
            with self.subTest(section=section):
                stale = json.loads(json.dumps(inventory))
                if section == "native":
                    stale["abis"][0]["native"][0]["size"] += 1
                elif section == "nativeEvidence":
                    stale["abis"][0]["nativeEvidence"][0]["sha256"] = "0" * 64
                elif section == "manifestAssets":
                    row = next(row for row in stale["manifestAssets"]["files"] if row["path"].startswith("notices/"))
                    row["sha256"] = "0" * 64
                elif section == "worker":
                    stale["worker"]["files"][0]["sha256"] = "0" * 64
                elif section == "data":
                    stale["abis"][0]["data"][0]["size"] += 1
                else:
                    stale["abis"][0]["nativeEvidence"][0]["evidence"]["needed"] = ["libmissing.so"]
                runtime.write_json(target, stale)
                with self.assertRaisesRegex(SystemExit, "staging-receipt-blocked"):
                    receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
        runtime.write_json(target, inventory)

    def test_final_sums_reject_a_stale_receipt_row_even_when_inventory_is_current(self) -> None:
        self.run_prepare(sdk_entries(183), sdk_entries(62))
        output = self.tmp / "out"
        receipt = receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT))
        receipt["worker"]["files"][0]["sha256"] = "0" * 64
        runtime.write_json(output / receipt_writer.RECEIPT_NAME, receipt)
        with self.assertRaisesRegex(SystemExit, "inventoried file bytes differ"):
            receipt_writer.write_checksums(output)

    def test_final_sums_reject_changes_to_generated_bytes_after_receipt(self) -> None:
        self.run_prepare(sdk_entries(183), sdk_entries(62))
        output = self.tmp / "out"
        generated = output / "assets/qfli-toolchain/manifest.json"
        generated.write_bytes(b"{}\n")
        runtime.write_json(
            output / receipt_writer.RECEIPT_NAME,
            receipt_writer.build_receipt(output, dict(RECEIPT_ENVIRONMENT)),
        )
        generated.write_bytes(b"[]\n")
        with self.assertRaisesRegex(SystemExit, "inventoried file bytes differ"):
            receipt_writer.write_checksums(output)

    def test_cli_requires_cloud(self) -> None:
        original = os.environ.pop("GITHUB_ACTIONS", None)
        try:
            with self.assertRaises(SystemExit):
                runtime.main(["--arm64-deb", "a", "--x64-deb", "b", "--app-dir", "c",
                              "--output-dir", "d"])
        finally:
            if original is not None:
                os.environ["GITHUB_ACTIONS"] = original


if __name__ == "__main__":
    unittest.main()
