"""GitHub-only SDK tar transfer regressions using the real producer exporter."""
from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import unittest
from unittest import mock

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("cloud-only: SDK transport regressions run in GitHub Actions")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_json_android_sdk as producer
import prepare_json_runtime as runtime
import test_json_runtime as runtime_tests
import unpack_json_source_sdk as transport


def tar_bytes(entries: list[tuple[tarfile.TarInfo, bytes]]) -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for info, payload in entries:
            archive.addfile(info, io.BytesIO(payload))
    return output.getvalue()


def regular(name: str, payload: bytes = b"data") -> tuple[tarfile.TarInfo, bytes]:
    info = tarfile.TarInfo(name)
    info.mode, info.size = 0o644, len(payload)
    return info, payload


def pax_field(key: str, value: str) -> bytes:
    field = f" {key}={value}\n".encode("utf-8")
    size = len(field) + 1
    while len(str(size)) + len(field) != size:
        size = len(str(size)) + len(field)
    return str(size).encode("ascii") + field


class SourceTransportTests(unittest.TestCase):
    def setUp(self) -> None:
        # Compose the shared synthetic facts without re-exporting its TestCase.
        self.fixture = runtime_tests.RuntimePreparationTests(
            "test_compiled_tree_retains_full_precleaner_bytes_and_run_bound_records")
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.tmp, self.lock = self.fixture.tmp, self.fixture.lock
        self.sdk_root, self.records = self.fixture.compiled_inputs()
        self.input = self.tmp / "transport-input"
        self.output = self.tmp / "transport-output"
        self.env = dict(runtime_tests.COMPILED_ENVIRONMENT)
        self.record_bytes = {}
        for abi in runtime.ABIS:
            directory = self.input / abi
            directory.mkdir(parents=True)
            sdk = self.sdk_root / abi / "dart-sdk"
            (sdk / "bin/pre-cleaner.sym").write_bytes(b"unstripped-symbol-bytes\x00\xff")
            long_file = sdk / ("unicode-" + "x" * 110) / "\u5b8c\u6574.txt"
            long_file.parent.mkdir()
            long_file.write_bytes(b"full-original-data\r\n")
            self.records[abi].update(producer.archive_sdk(sdk, directory / "dart-sdk.tar"))
            self.write_record(abi)
            self.record_bytes[abi] = (directory / "producer-record.json").read_bytes()

    def write_record(self, abi="arm64-v8a") -> None:
        (self.input / abi / "producer-record.json").write_text(
            json.dumps(self.records[abi], indent=2) + "\n", encoding="utf-8")

    def replace_tar(self, payload: bytes, abi="arm64-v8a") -> None:
        (self.input / abi / "dart-sdk.tar").write_bytes(payload)
        self.records[abi]["archive"].update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        self.write_record(abi)

    def unpack(self, output=None, **kwargs):
        return transport.unpack_sources(
            self.input, self.output if output is None else output, lock=self.lock,
            input_lock=self.fixture.source_build_lock, environ=self.env, **kwargs)

    def assert_rejected(self, message: str) -> None:
        with self.assertRaisesRegex(runtime.Blocked, message):
            self.unpack()
        self.assertFalse(self.output.exists())

    def test_real_producer_tar_import_preserves_both_complete_trees_and_records(self):
        result = self.unpack()
        self.assertEqual(set(result), {"arm64-v8a", "x86_64"})
        for abi in runtime.ABIS:
            original = self.sdk_root / abi / "dart-sdk"
            output = self.output / abi / "dart-sdk"
            before = {path.relative_to(original).as_posix(): path.read_bytes() for path in original.rglob("*") if path.is_file()}
            after = {path.relative_to(output).as_posix(): path.read_bytes() for path in output.rglob("*") if path.is_file()}
            self.assertEqual(after, before)
            self.assertEqual((self.output / abi / "producer-record.json").read_bytes(), self.record_bytes[abi])
            self.assertEqual(set(path.name for path in (self.output / abi).iterdir()), {"dart-sdk", "producer-record.json"})
            self.assertEqual(result[abi]["treeSha256"], self.records[abi]["treeSha256"])
            self.assertEqual(after["bin/pre-cleaner.sym"], b"unstripped-symbol-bytes\x00\xff")

    def test_unpacked_output_feeds_compiled_ingress_without_a_deb_or_rewritten_facts(self):
        self.unpack()
        with mock.patch.dict(os.environ, self.env):
            inventory = runtime.prepare_compiled(
                self.output, self.fixture.app, self.tmp / "staged", self.lock,
                input_lock=self.fixture.source_build_lock)
        self.assertTrue(inventory["runtime"]["vmCompiledThisRun"])
        self.assertEqual(inventory["runtime"]["sourceBuild"], self.records)
        self.assertFalse(inventory["runtime"]["provenance"]["releaseQualified"])
        self.assertTrue(all("package" not in abi for abi in inventory["abis"]))

    def test_archive_size_and_exact_bytes_must_match_the_record(self):
        path = self.input / "arm64-v8a/dart-sdk.tar"
        original = path.read_bytes()
        for changed in (original[:-512], original + bytes(512), bytes([original[0] ^ 1]) + original[1:]):
            with self.subTest(size=len(changed)):
                path.write_bytes(changed)
                self.assert_rejected("archive (size|bytes) differs?")
        path.write_bytes(original)

    def test_record_requires_same_repository_source_workflow_attempt_job_and_abi(self):
        record = self.records["arm64-v8a"]
        for key, bad in (("repository", "other/repository"), ("sourceSha", "f" * 40),
                         ("workflowRef", record["workflowRef"].replace("json-toolchain-runtime", "app-installers")),
                         ("runId", "101"), ("runAttempt", "2"), ("job", "stage-runtime"),
                         ("abi", "x86_64"), ("sdkRevision", "0" * 40)):
            original = record[key]
            with self.subTest(field=key):
                record[key] = bad
                self.write_record()
                self.assert_rejected("compiled SDK")
            record[key] = original
        self.write_record()

    def test_record_closed_json_duplicate_keys_and_utf8_are_checked_before_output(self):
        path = self.input / "arm64-v8a/producer-record.json"
        original = path.read_bytes()
        for payload in (b"\xff", b"[]", original.replace(b'{', b'{\n\"schemaVersion\": 1,', 1),
                        original[:-2] + b', \"extra\": true}\n'):
            with self.subTest(payload=payload[:20]):
                path.write_bytes(payload)
                self.assert_rejected("(malformed|repeats|field set)")
        path.write_bytes(original)

    def test_actual_tree_digest_count_and_byte_sum_must_match(self):
        record = self.records["arm64-v8a"]
        for key, bad in (("treeSha256", "0" * 64), ("fileCount", record["fileCount"] + 1),
                         ("totalBytes", record["totalBytes"] + 1)):
            original = record[key]
            with self.subTest(field=key):
                record[key] = bad
                self.write_record()
                self.assert_rejected("tree differs")
            record[key] = original
        self.write_record()

    def test_regular_only_archive_rejects_links_directories_devices_and_sparse(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE, tarfile.FIFOTYPE,
                     tarfile.CHRTYPE, tarfile.BLKTYPE, tarfile.GNUTYPE_SPARSE, tarfile.XGLTYPE):
            info = tarfile.TarInfo("dart-sdk/bad")
            info.type, info.mode = kind, 0o644
            if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                info.linkname = "version"
            with self.subTest(kind=kind):
                self.replace_tar(tar_bytes([(info, b"")]))
                self.assert_rejected("(not a regular file|link metadata)")

    def test_unsafe_noncanonical_and_overlong_member_names_are_rejected(self):
        names = ("/dart-sdk/version", "./dart-sdk/version", "other/version", "dart-sdk/../escape",
                 "dart-sdk//version", "dart-sdk/./version", "dart-sdk/C:drive", "dart-sdk/a\\b",
                 "dart-sdk/control\nname", "dart-sdk/" + "x" * 256,
                 "dart-sdk/" + "a/" * 64 + "end", "dart-sdk/" + ("z" * 240 + "/") * 5 + "end")
        for name in names:
            with self.subTest(name=name[:40]):
                self.replace_tar(tar_bytes([regular(name)]))
                self.assert_rejected("(outside dart-sdk|unsafe|PAX metadata)")

    def test_duplicate_and_file_directory_prefix_conflicts_are_rejected(self):
        for names in (("dart-sdk/a", "dart-sdk/a"), ("dart-sdk/a", "dart-sdk/a/b"),
                      ("dart-sdk/a/b", "dart-sdk/a")):
            with self.subTest(names=names):
                self.replace_tar(tar_bytes([regular(name) for name in names]))
                self.assert_rejected("duplicate or conflicting")

    def test_pax_accepts_only_one_bounded_path_without_overrides(self):
        payloads = (pax_field("size", "1"), pax_field("GNU.sparse.map", "0,1"),
                    pax_field("path", "dart-sdk/a") + pax_field("path", "dart-sdk/b"),
                    b"9999 path=dart-sdk/a\n", b"x" * 4097, pax_field("path", "dart-sdk/../bad"))
        for payload in payloads:
            info = tarfile.TarInfo("././@PaxHeader")
            info.type, info.size = tarfile.XHDTYPE, len(payload)
            with self.subTest(payload=payload[:25]):
                self.replace_tar(tar_bytes([(info, payload), regular("dart-sdk/a")]))
                self.assert_rejected("(PAX|unsafe)")

    def test_repeated_or_dangling_local_pax_header_is_rejected(self):
        payload = pax_field("path", "dart-sdk/a")
        info = tarfile.TarInfo("././@PaxHeader")
        info.type, info.size = tarfile.XHDTYPE, len(payload)
        for rows in ([(info, payload)], [(info, payload), (info, payload), regular("dart-sdk/a")]):
            self.replace_tar(tar_bytes(rows))
            self.assert_rejected("PAX")

    def test_truncated_payload_end_markers_and_nonzero_padding_are_rejected(self):
        original = tar_bytes([regular("dart-sdk/version", b"x" * 800)])
        bad_padding = bytearray(original)
        bad_padding[512 + 800] = 1
        bad_end = bytearray(original)
        bad_end[1536 + 512] = 1
        for payload in (original[:20], original[:900], original[:1536], original[:2048],
                        bytes(bad_padding), bytes(bad_end), original + b"nonzero", original + bytes(20480)):
            with self.subTest(size=len(payload)):
                self.replace_tar(payload)
                self.assert_rejected("(truncated|zero|padding|trailing)")

    def test_header_checksum_and_compressed_tar_are_not_accepted(self):
        original = (self.input / "arm64-v8a/dart-sdk.tar").read_bytes()
        changed = bytearray(original)
        changed[0] ^= 1
        import gzip
        for payload in (bytes(changed), gzip.compress(original)):
            self.replace_tar(payload)
            self.assert_rejected("(malformed|POSIX|truncated)")

    def test_member_total_count_and_archive_limits_are_enforced_before_output(self):
        for name, maximum in (("MAX_MEMBER_BYTES", 1), ("MAX_TOTAL_BYTES", 1),
                              ("MAX_MEMBERS", 1), ("MAX_ARCHIVE_BYTES", 1)):
            with self.subTest(limit=name), mock.patch.object(transport, name, maximum):
                self.assert_rejected("(bound|size differs)")

    def test_second_abi_failure_creates_neither_output_tree_nor_record(self):
        self.records["x86_64"]["treeSha256"] = "0" * 64
        self.write_record("x86_64")
        self.assert_rejected("tree differs")

    def test_missing_or_extra_transport_members_are_rejected(self):
        extra = self.input / "arm64-v8a/unrelated"
        extra.write_text("not a producer member", encoding="utf-8")
        self.assert_rejected("member set differs")
        extra.rename(self.tmp / "extra-member")
        (self.input / "x86_64/producer-record.json").rename(self.tmp / "missing-record.json")
        self.assert_rejected("member set differs")

    @unittest.skipUnless(os.name == "posix", "POSIX hosted filesystem link cases")
    def test_linked_transport_roots_archives_records_and_hardlinks_are_rejected(self):
        alias = self.tmp / "linked-root"
        alias.symlink_to(self.input, target_is_directory=True)
        with self.assertRaisesRegex(runtime.Blocked, "link"):
            transport.unpack_sources(alias, self.output, lock=self.lock, input_lock=self.fixture.source_build_lock, environ=self.env)
        for name in ("dart-sdk.tar", "producer-record.json"):
            path = self.input / "arm64-v8a" / name
            saved = self.tmp / ("saved-" + name)
            path.rename(saved)
            path.symlink_to(saved)
            self.assert_rejected("link")
            path.unlink()
            saved.rename(path)
        os.link(self.input / "arm64-v8a/dart-sdk.tar", self.tmp / "hardlinked.tar")
        self.assert_rejected("single-link")

    def test_output_must_be_empty_disjoint_and_outside_repository(self):
        for output in (self.input, self.input / "new-output", self.tmp,
                       transport.REPOSITORY_ROOT / "forbidden-test-output"):
            with self.subTest(output=output), self.assertRaisesRegex(runtime.Blocked, "(disjoint|outside the repository)"):
                self.unpack(output)
        self.output.mkdir()
        sentinel = self.output / "existing"
        sentinel.write_bytes(b"keep-me")
        with self.assertRaisesRegex(runtime.Blocked, "absent or empty"):
            self.unpack()
        self.assertEqual(sentinel.read_bytes(), b"keep-me")

    def test_existing_empty_output_is_accepted(self):
        self.output.mkdir()
        self.unpack()
        self.assertEqual(set(path.name for path in self.output.iterdir()), set(runtime.ABIS))

    @unittest.skipUnless(os.name == "posix", "POSIX hosted filesystem link cases")
    def test_output_link_and_linked_ancestor_are_rejected(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        alias = self.tmp / "output-link"
        alias.symlink_to(outside, target_is_directory=True)
        for output in (alias, alias / "child"):
            with self.subTest(output=output), self.assertRaisesRegex(runtime.Blocked, "link"):
                self.unpack(output)
        self.assertEqual(list(outside.iterdir()), [])

    def test_changed_archive_after_admission_prevents_record_publication(self):
        original_copy = transport._copy_member
        changed = False
        def mutate(stream, member, target):
            nonlocal changed
            original_copy(stream, member, target)
            if not changed:
                changed = True
                path = self.input / "x86_64/dart-sdk.tar"
                with path.open("r+b") as archive:
                    archive.seek(-1, os.SEEK_END)
                    archive.write(b"x")
        with mock.patch.object(transport, "_copy_member", side_effect=mutate):
            with self.assertRaisesRegex(runtime.Blocked, "archive (bytes differ|changed)"):
                self.unpack()
        self.assertFalse(any(self.output.rglob("producer-record.json")))

    def test_changed_producer_record_after_admission_prevents_publication(self):
        original_copy = transport._copy_member
        changed = False
        def mutate(stream, member, target):
            nonlocal changed
            original_copy(stream, member, target)
            if not changed:
                changed = True
                self.records["x86_64"]["runAttempt"] = "2"
                self.write_record("x86_64")
        with mock.patch.object(transport, "_copy_member", side_effect=mutate):
            with self.assertRaisesRegex(runtime.Blocked, "record changed"):
                self.unpack()
        self.assertFalse(any(self.output.rglob("producer-record.json")))

    def test_cli_uses_exact_input_output_flags_and_requires_hosted_actions(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}), self.assertRaisesRegex(SystemExit, "GitHub-hosted"):
            transport.main(["--input-root", str(self.input), "--output-root", str(self.output)])
        actual = transport.unpack_sources
        def invoke(input_root, output_root):
            return actual(input_root, output_root, lock=self.lock, input_lock=self.fixture.source_build_lock, environ=self.env)
        with mock.patch.object(transport, "unpack_sources", side_effect=invoke), redirect_stdout(io.StringIO()):
            self.assertEqual(transport.main(["--input-root", str(self.input), "--output-root", str(self.output)]), 0)
        self.assertTrue((self.output / "x86_64/producer-record.json").is_file())


if __name__ == "__main__":
    unittest.main()
