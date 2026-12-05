"""Hosted-only synthetic ZIP and mocked-transport tests for archive evidence.

Synthetic digests are substituted explicitly. They do not authenticate the real
sysroot, validate installed packages or exercise a CIPD acceptance gate.
"""
from __future__ import annotations

from contextlib import nullcontext, redirect_stdout
from email.message import Message
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock
from urllib.error import URLError
from urllib.request import Request
import warnings
import zipfile
import zlib

if (os.environ.get("GITHUB_ACTIONS") != "true" or sys.platform != "linux"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
    raise RuntimeError("cloud-only: archive evidence tests require GitHub-hosted Linux")

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import inspect_cipd_sysroot_archive as inspector  # noqa: E402

MANIFEST = b'{"format_version":"1.1","package_name":"fuchsia/third_party/sysroot/linux"}'
LINK = "usr/lib/aarch64-linux-gnu/libGL.so"
SIGNED_URL = "https://storage.googleapis.com/cipd-test/object.zip?signature=secret"
CONTEXT = {
    "source": {"repository": "azurekiln2333/qflistudio-json", "sha": "a" * 40},
    "run": {"id": "12345", "attempt": "2"},
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def member(name: str, body: bytes, *, kind=stat.S_IFREG, extra=b""):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (kind | 0o755) << 16
    if kind == stat.S_IFDIR:
        info.external_attr |= 0x10
    info.extra = extra
    return info, body


def rows(*, manifest=MANIFEST, target=b"libGL.so.1.2.0"):
    entries = [member(inspector.MANIFEST_NAME, manifest)]
    for architecture in inspector.ARCHITECTURES:
        entries.append(member(f"usr/lib/{architecture}/libGL.so", target, kind=stat.S_IFLNK))
    entries.extend([
        member("usr/lib/aarch64-linux-gnu/libGL.so.1.2.0", b"sibling body is outside the read scope"),
        member("unread/body.dat", b"unread body is not content-qualified"),
    ])
    return entries


class NonseekableBuffer(io.BytesIO):
    def seek(self, *_args):
        raise io.UnsupportedOperation("nonseekable synthetic writer")


def fixture(entries=None, *, compression=zipfile.ZIP_STORED, descriptors=False):
    output = NonseekableBuffer() if descriptors else io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(output, "w", compression=compression) as archive:
            for info, body in entries if entries is not None else rows():
                info.compress_type = compression
                archive.writestr(info, body)
    return output.getvalue()


def offsets(blob: bytes, name: str):
    end = blob.rfind(b"PK\x05\x06")
    count = struct.unpack_from("<H", blob, end + 10)[0]
    position = struct.unpack_from("<I", blob, end + 16)[0]
    for _ in range(count):
        name_size, extra_size, comment_size = struct.unpack_from("<HHH", blob, position + 28)
        actual = blob[position + 46:position + 46 + name_size].decode("utf-8")
        local = struct.unpack_from("<I", blob, position + 42)[0]
        local_name, local_extra = struct.unpack_from("<HH", blob, local + 26)
        if actual == name:
            return position, local, local + 30 + local_name + local_extra, end
        position += 46 + name_size + extra_size + comment_size
    raise AssertionError("synthetic member missing")


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.deadline = time.monotonic() + 1000

    def inspect(self, blob):
        with mock.patch.object(inspector, "EXPECTED_SHA256", sha256(blob)):
            return inspector.inspect_archive(io.BytesIO(blob), self.deadline)

    def rejected(self, blob, code):
        with self.assertRaisesRegex(inspector.EvidenceError, "^" + code + "$") as raised:
            self.inspect(blob)
        self.assertEqual(raised.exception.archive_identity, {"bytes": len(blob), "sha256": sha256(blob)})

    def test_fixed_facts_include_complete_name_count_and_exact_sibling_membership(self):
        blob = fixture()
        observed = self.inspect(blob)
        self.assertEqual(observed["archive"], {"bytes": len(blob), "sha256": sha256(blob)})
        self.assertEqual(observed["central_name_count"], 7)
        self.assertEqual(observed["original_manifest"]["package_name"], inspector.PACKAGE_NAME)
        self.assertEqual(observed["original_manifest"]["sha256"], sha256(MANIFEST))
        self.assertEqual([row["sibling_present"] for row in observed["fixed_entries"]], [True, False, False, False])
        for row, architecture in zip(observed["fixed_entries"], inspector.ARCHITECTURES):
            self.assertEqual(row["name"], f"usr/lib/{architecture}/libGL.so")
            self.assertEqual(row["entry_type"], "symlink")
            self.assertEqual(row["raw_target_hex"], b"libGL.so.1.2.0".hex())
            self.assertEqual(row["raw_target_utf8"], "libGL.so.1.2.0")

    def test_deflate_and_streamed_data_descriptors_are_supported(self):
        observed = self.inspect(fixture(compression=zipfile.ZIP_DEFLATED, descriptors=True))
        self.assertEqual(observed["central_name_count"], 7)
        self.assertEqual(observed["fixed_entries"][0]["raw_target_utf8"], "libGL.so.1.2.0")

    def test_complete_hash_precedes_every_zip_parser(self):
        blob = fixture()
        with mock.patch.object(inspector, "preflight_zip") as preflight:
            with mock.patch.object(inspector.zipfile, "ZipFile") as parser:
                with self.assertRaisesRegex(inspector.EvidenceError, "^archive_sha256_mismatch$") as raised:
                    inspector.inspect_archive(io.BytesIO(blob), self.deadline)
        self.assertEqual(raised.exception.archive_identity["sha256"], sha256(blob))
        preflight.assert_not_called()
        parser.assert_not_called()

    def test_raw_byte_limit_precedes_zip_parsing(self):
        with mock.patch.object(inspector, "MAX_RAW_BYTES", 32):
            with mock.patch.object(inspector.zipfile, "ZipFile") as parser:
                with self.assertRaisesRegex(inspector.EvidenceError, "^archive_byte_limit_exceeded$"):
                    inspector.inspect_archive(io.BytesIO(b"x" * 33), self.deadline)
        parser.assert_not_called()

    def test_original_manifest_requires_exact_package_and_supported_string_version(self):
        for value, code in (
            ({"format_version": "1.1", "package_name": "wrong/package"}, "original_manifest_package_mismatch"),
            ({"format_version": 1, "package_name": inspector.PACKAGE_NAME}, "unsupported_original_manifest_version"),
            ({"format_version": "2", "package_name": inspector.PACKAGE_NAME}, "unsupported_original_manifest_version"),
        ):
            with self.subTest(value=value):
                self.rejected(fixture(rows(manifest=json.dumps(value).encode())), code)
        observed = self.inspect(fixture(rows(manifest=MANIFEST.replace(b'"1.1"', b'"1"'))))
        self.assertEqual(observed["original_manifest"]["format_version"], "1")

    def test_manifest_duplicate_keys_nonfinite_numbers_and_invalid_json_are_rejected(self):
        cases = (
            (b'{"package_name":"a","package_name":"b"}', "duplicate_manifest_key"),
            (b'{"value":NaN}', "invalid_manifest_number"),
            (b"\xff", "invalid_original_manifest_json"),
            (b"[", "invalid_original_manifest_json"),
            (b"[]", "invalid_original_manifest_object"),
        )
        for manifest, code in cases:
            with self.subTest(manifest=manifest):
                self.rejected(fixture(rows(manifest=manifest)), code)

    def test_missing_or_symlink_manifest_is_not_original_package_identity(self):
        self.rejected(fixture(rows()[1:]), "missing_regular_original_manifest")
        changed = rows()
        changed[0] = member(inspector.MANIFEST_NAME, MANIFEST, kind=stat.S_IFLNK)
        self.rejected(fixture(changed), "missing_regular_original_manifest")

    def test_duplicate_names_and_file_directory_aliases_are_rejected(self):
        self.rejected(fixture(rows() + [member(LINK, b"another")]), "duplicate_zip_member_name")
        self.rejected(fixture(rows() + [member("alias", b""), member("alias/", b"", kind=stat.S_IFDIR)]), "duplicate_zip_member_name")

    def test_unsafe_names_and_nondirectory_parents_are_rejected(self):
        for name in ("../escape", "/escape", "a//b", "a/./b", "a/../b", "a\\b", "C:escape", "a/\x1b[31m"):
            with self.subTest(name=name):
                self.rejected(fixture(rows() + [member(name, b"")]), "unsafe_zip_member_name")
        for kind in (stat.S_IFREG, stat.S_IFLNK):
            with self.subTest(kind=kind):
                self.rejected(fixture(rows() + [member("usr", b"parent", kind=kind)]), "zip_nondirectory_parent")

    def test_embedded_nul_name_is_rejected_before_standard_parser_truncation(self):
        blob = bytearray(fixture())
        central, local, _body, _end = offsets(blob, LINK)
        blob[central + 46] = 0
        blob[local + 30] = 0
        self.rejected(blob, "unsafe_zip_member_name")

    def test_central_bounds_are_applied_before_zipfile_allocation(self):
        blob = fixture()
        for setting, value, code in (
            ("MAX_ENTRIES", 2, "zip_entry_limit_exceeded"),
            ("MAX_CENTRAL_BYTES", 64, "zip_metadata_limit_exceeded"),
            ("MAX_NAME_BYTES", 4, "zip_metadata_limit_exceeded"),
            ("MAX_MEMBER_BYTES", 1, "zip_member_limit_exceeded"),
            ("MAX_DECLARED_BYTES", 1, "zip_declared_byte_limit_exceeded"),
        ):
            with self.subTest(setting=setting), mock.patch.object(inspector, setting, value):
                with mock.patch.object(inspector.zipfile, "ZipFile") as parser:
                    self.rejected(blob, code)
                parser.assert_not_called()

    def test_zip64_multidisk_and_inconsistent_central_extent_are_rejected(self):
        for field, value, width, code in (
            (8, 0xFFFF, "H", "zip64_unsupported"),
            (4, 1, "H", "multidisk_zip_unsupported"),
            (16, 1, "I", "zip_central_extent_mismatch"),
        ):
            with self.subTest(field=field):
                blob = bytearray(fixture())
                end = blob.rfind(b"PK\x05\x06")
                struct.pack_into("<" + width, blob, end + field, value)
                if field == 8:
                    struct.pack_into("<H", blob, end + 10, value)
                self.rejected(blob, code)

    def test_central_count_and_terminating_eocd_must_be_unambiguous(self):
        blob = bytearray(fixture())
        end = blob.rfind(b"PK\x05\x06")
        count = struct.unpack_from("<H", blob, end + 10)[0]
        struct.pack_into("<HH", blob, end + 8, count - 1, count - 1)
        self.rejected(blob, "zip_central_count_mismatch")
        self.rejected(fixture() + b"unowned trailer", "ambiguous_or_missing_zip_end")
        blob = bytearray(fixture())
        end = blob.rfind(b"PK\x05\x06")
        second_end = bytes(blob[end:])
        struct.pack_into("<H", blob, end + 20, len(second_end))
        self.rejected(blob + second_end, "ambiguous_or_missing_zip_end")

    def test_local_name_method_size_and_overlapping_offsets_are_rejected(self):
        for mutation, code in (
            ("name", "zip_local_name_mismatch"),
            ("method", "zip_local_central_mismatch"),
            ("size", "zip_local_size_mismatch"),
            ("overlap", "overlapping_zip_members"),
        ):
            with self.subTest(mutation=mutation):
                blob = bytearray(fixture())
                central, local, _body, _end = offsets(blob, LINK)
                if mutation == "name":
                    blob[local + 30] = ord("x")
                elif mutation == "method":
                    struct.pack_into("<H", blob, local + 8, 8)
                elif mutation == "size":
                    struct.pack_into("<I", blob, local + 22, 1)
                else:
                    struct.pack_into("<I", blob, central + 42, 0)
                self.rejected(blob, code)

    def test_unsupported_encryption_compression_and_special_types_are_rejected(self):
        for field, value, width, code in (
            (8, 1, "H", "unsupported_zip_features"),
            (10, 99, "H", "unsupported_zip_compression"),
            (38, (stat.S_IFIFO | 0o644) << 16, "I", "unsupported_zip_entry_type"),
        ):
            with self.subTest(field=field):
                blob = bytearray(fixture())
                central, _local, _body, _end = offsets(blob, LINK)
                struct.pack_into("<" + width, blob, central + field, value)
                self.rejected(blob, code)

    def test_malformed_alternate_path_zip64_and_duplicate_extras_are_rejected(self):
        for extra, code in (
            (b"\x55\x54\x08\x00x", "malformed_zip_extra"),
            (struct.pack("<HH", 0x7075, 0), "unsupported_zip_extra"),
            (struct.pack("<HH", 1, 0), "unsupported_zip_extra"),
            (struct.pack("<HH", 0x5455, 0) * 2, "duplicate_zip_extra"),
        ):
            with self.subTest(extra=extra):
                self.rejected(fixture(rows() + [member("extra", b"", extra=extra)]), code)

    def test_fixed_crc_size_and_decompression_budgets_are_enforced(self):
        blob = bytearray(fixture())
        _central, _local, body, _end = offsets(blob, LINK)
        blob[body] ^= 1
        self.rejected(blob, "fixed_member_crc_mismatch")
        blob = bytearray(fixture())
        central, local, _body, _end = offsets(blob, LINK)
        struct.pack_into("<I", blob, central + 24, 1)
        struct.pack_into("<I", blob, local + 22, 1)
        self.rejected(blob, "zip_stored_size_mismatch")
        self.rejected(fixture(rows(target=b"x" * (inspector.MAX_TARGET_BYTES + 1))), "fixed_member_limit_exceeded")
        self.rejected(fixture(rows(manifest=MANIFEST + b" " * inspector.MAX_MANIFEST_BYTES)), "fixed_member_limit_exceeded")
        with mock.patch.object(inspector, "MAX_FIXED_COMPRESSED_BYTES", 8):
            self.rejected(fixture(), "fixed_member_limit_exceeded")

    def test_deflate_must_end_exactly_with_no_unconsumed_or_trailing_bytes(self):
        payload = b"target"
        compressor = zlib.compressobj(wbits=-15)
        valid = compressor.compress(payload) + compressor.flush()
        for compressed in (valid + b"trailing", valid[:-1], zlib.compress(b"x" * 100_000)[2:-4]):
            with self.subTest(compressed=compressed[:20]):
                entry = inspector.Entry("fixed", b"fixed", "symlink", 20, 0, 8, 0, 0,
                                        zlib.crc32(payload), len(compressed), len(payload), 0, 3 << 8, 0)
                with self.assertRaisesRegex(inspector.EvidenceError, "^incomplete_or_trailing_fixed_deflate_stream$"):
                    inspector.read_fixed(io.BytesIO(compressed), entry, 32, self.deadline)

    def test_descriptor_fields_must_agree_with_central_metadata(self):
        blob = bytearray(fixture(descriptors=True))
        central, _local, body, _end = offsets(blob, LINK)
        compressed = struct.unpack_from("<I", blob, central + 20)[0]
        blob[body + compressed + 4] ^= 1
        self.rejected(blob, "zip_descriptor_mismatch")

    def test_missing_and_regular_fixed_entries_are_reported_without_link_claims(self):
        changed = rows()
        changed[1] = member(LINK, b"regular content")
        del changed[2]
        changed.append(member("other/libGL.so.1.2.0", b"unrelated basename"))
        observed = self.inspect(fixture(changed))["fixed_entries"]
        self.assertEqual(observed[0]["entry_type"], "regular")
        self.assertIsNone(observed[0]["raw_target_hex"])
        self.assertEqual(observed[1]["entry_type"], "absent")
        self.assertFalse(observed[1]["sibling_present"])

    def test_unread_body_is_not_promoted_to_an_all_body_claim(self):
        blob = bytearray(fixture())
        _central, _local, body, _end = offsets(blob, "unread/body.dat")
        blob[body] ^= 1  # Its CRC is deliberately stale; it is not read.
        self.assertEqual(self.inspect(blob)["central_name_count"], 7)

    def test_unsafe_and_non_utf8_targets_remain_exact_escaped_observations(self):
        target = b"../../escape\n::error::injected\x1b[31m\x00"
        observed = self.inspect(fixture(rows(target=target)))
        output = io.StringIO()
        with redirect_stdout(output):
            inspector.emit_report(observed)
        encoded = output.getvalue()
        self.assertEqual(len(encoded.splitlines()), 1)
        self.assertNotIn("\x1b", encoded)
        self.assertNotIn("\x00", encoded)
        self.assertLessEqual(len(encoded), inspector.MAX_REPORT_BYTES + 1)
        recovered = json.loads(encoded)["fixed_entries"][0]
        self.assertEqual(bytes.fromhex(recovered["raw_target_hex"]), target)
        self.assertEqual(recovered["raw_target_utf8"], target.decode())
        invalid = self.inspect(fixture(rows(target=b"\xff\xfe")))["fixed_entries"][0]
        self.assertEqual(invalid["raw_target_hex"], "fffe")
        self.assertIsNone(invalid["raw_target_utf8"])

    def test_report_has_a_hard_output_bound(self):
        output = io.StringIO()
        with mock.patch.object(inspector, "MAX_REPORT_BYTES", 8), redirect_stdout(output):
            with self.assertRaisesRegex(inspector.EvidenceError, "^report_byte_limit_exceeded$"):
                inspector.emit_report({"large": "x" * 32})
        self.assertEqual(output.getvalue(), "")


class FakeResponse:
    def __init__(self, body=b"archive", *, url=SIGNED_URL, status=200, headers=(), after_read=None):
        self.status = status
        self.url = url
        self.headers = Message()
        for key, value in headers:
            self.headers[key] = value
        self.body = io.BytesIO(body)
        self.after_read = after_read
        self.read_count = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.body.close()

    def geturl(self):
        return self.url

    def read(self, size):
        self.read_count += 1
        chunk = self.body.read(size)
        if self.after_read:
            self.after_read()
        return chunk


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.deadline = time.monotonic() + 1000

    def download(self, response):
        opener = mock.Mock()
        opener.open.return_value = response
        output = io.BytesIO()
        inspector.download_archive(output, self.deadline, opener=opener)
        return output.getvalue(), opener

    def test_only_fixed_origin_and_safe_https_storage_urls_are_accepted(self):
        self.assertEqual(inspector.validated_url(inspector.ACQUISITION_URL), inspector.ACQUISITION_URL)
        self.assertEqual(inspector.validated_url(SIGNED_URL), SIGNED_URL)
        for url in (
            "http://storage.googleapis.com/bucket/object",
            "https://storage.googleapis.com.evil.test/object",
            "https://storage.googleapis.com:444/bucket/object",
            "https://user:password@storage.googleapis.com/bucket/object",
            "https://storage.googleapis.com/bucket/object#fragment",
            "https://storage.googleapis.com/\nobject",
            "https://storage.googleapis.com/\\object",
            inspector.ACQUISITION_URL + "?mutable=1",
        ):
            with self.subTest(url=url), self.assertRaises(inspector.EvidenceError):
                inspector.validated_url(url)

    def test_redirects_are_bounded_and_do_not_forward_authorization(self):
        handler = inspector.SafeRedirects(self.deadline)
        request = Request(inspector.ACQUISITION_URL, headers={"Authorization": "secret"})
        for _ in range(inspector.MAX_REDIRECTS):
            redirected = handler.redirect_request(request, None, 302, None, None, SIGNED_URL)
            self.assertEqual(redirected.full_url, SIGNED_URL)
            self.assertIsNone(redirected.get_header("Authorization"))
        with self.assertRaisesRegex(inspector.EvidenceError, "^redirect_limit_exceeded$"):
            handler.redirect_request(request, None, 302, None, None, SIGNED_URL)
        with self.assertRaisesRegex(inspector.EvidenceError, "^unsafe_download_url$"):
            inspector.SafeRedirects(self.deadline).redirect_request(request, None, 302, None, None, "http://storage.googleapis.com/object")

    def test_streaming_acquisition_uses_fixed_url_and_socket_timeout(self):
        body, opener = self.download(FakeResponse(headers=[("Content-Length", "7")]))
        self.assertEqual(body, b"archive")
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, inspector.ACQUISITION_URL)
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(opener.open.call_args.kwargs["timeout"], inspector.SOCKET_TIMEOUT_SECONDS)

    def test_response_limits_invalid_lengths_encoding_status_and_final_host_fail(self):
        cases = (
            (FakeResponse(headers=[("Content-Length", str(inspector.MAX_RAW_BYTES + 1))]), "download_byte_limit_exceeded"),
            (FakeResponse(headers=[("Content-Length", "7"), ("Content-Length", "7")]), "ambiguous_content_length"),
            (FakeResponse(headers=[("Content-Length", "+7")]), "invalid_content_length"),
            (FakeResponse(headers=[("Content-Length", "8")]), "download_length_mismatch"),
            (FakeResponse(headers=[("Content-Encoding", "gzip")]), "encoded_download_response"),
            (FakeResponse(status=403), "unexpected_download_status"),
            (FakeResponse(url="https://evil.test/object"), "unsafe_download_url"),
            (FakeResponse(body=b""), "empty_download"),
        )
        for response, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(inspector.EvidenceError, "^" + code + "$"):
                self.download(response)

    def test_missing_content_length_cannot_bypass_stream_byte_bound(self):
        response = FakeResponse(body=b"x" * 33)
        output = io.BytesIO()
        opener = mock.Mock()
        opener.open.return_value = response
        with mock.patch.object(inspector, "MAX_RAW_BYTES", 32):
            with self.assertRaisesRegex(inspector.EvidenceError, "^download_byte_limit_exceeded$"):
                inspector.download_archive(output, self.deadline, opener=opener)
        self.assertLessEqual(len(output.getvalue()), 32)

    def test_total_deadline_is_checked_after_each_socket_read(self):
        clock = [100.0]
        response = FakeResponse(after_read=lambda: clock.__setitem__(0, 106.0))
        opener = mock.Mock()
        opener.open.return_value = response
        with mock.patch.object(inspector.time, "monotonic", side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(inspector.EvidenceError, "^total_deadline_exceeded$"):
                inspector.download_archive(io.BytesIO(), 105.0, opener=opener)
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 5.0)

    def test_total_timer_interrupts_nonreturning_operations_and_restores_handler(self):
        with mock.patch.object(inspector.signal, "signal", return_value="old-handler") as handler:
            with mock.patch.object(inspector.signal, "setitimer", return_value=(0.0, 0.0)) as timer:
                with inspector.total_deadline():
                    expired = handler.call_args_list[0].args[1]
                    with self.assertRaisesRegex(inspector.EvidenceError, "^total_deadline_exceeded$"):
                        expired(None, None)
        self.assertEqual(timer.call_args_list[0].args, (inspector.signal.ITIMER_REAL, inspector.TOTAL_TIMEOUT_SECONDS))
        self.assertEqual(timer.call_args_list[-1].args, (inspector.signal.ITIMER_REAL, 0.0, 0.0))
        self.assertEqual(handler.call_args_list[-1].args, (inspector.signal.SIGALRM, "old-handler"))


class HostedBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cipd-inspector-test-", dir=os.environ["RUNNER_TEMP"])
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)
        self.source = self.root / "source"
        self.source.mkdir()
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.environment = {
            "GITHUB_ACTIONS": "true", "RUNNER_OS": "Linux",
            "RUNNER_ENVIRONMENT": "github-hosted",
            "GITHUB_REPOSITORY": inspector.EXPECTED_REPOSITORY,
            "GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "12345", "GITHUB_RUN_ATTEMPT": "2",
            "GITHUB_WORKSPACE": str(self.source), "RUNNER_TEMP": str(self.scratch),
        }
        self.source_patch = mock.patch.object(inspector, "REPOSITORY", self.source)
        self.source_patch.start()
        self.addCleanup(self.source_patch.stop)

    def test_host_guard_requires_linux_github_hosted_and_bound_source_run_attempt(self):
        context, scratch = inspector.hosted_context(self.environment)
        self.assertEqual(context, CONTEXT)
        self.assertEqual(scratch, self.scratch)
        for key, value, code in (
            ("GITHUB_ACTIONS", "false", "github_hosted_linux_required"),
            ("RUNNER_OS", "Windows", "github_hosted_linux_required"),
            ("RUNNER_ENVIRONMENT", "self-hosted", "github_hosted_linux_required"),
            ("GITHUB_SHA", "\n::error::bad", "invalid_source_revision"),
            ("GITHUB_RUN_ID", "0", "invalid_run_id"),
            ("GITHUB_RUN_ATTEMPT", "x", "invalid_run_attempt"),
            ("GITHUB_REPOSITORY", "other/project", "unexpected_repository"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(inspector.EvidenceError, "^" + code + "$"):
                inspector.hosted_context({**self.environment, key: value})

    def test_source_workspace_and_linked_scratch_are_rejected(self):
        inside = self.source / "temp"
        inside.mkdir()
        with self.assertRaisesRegex(inspector.EvidenceError, "^scratch_inside_source$"):
            inspector.hosted_context({**self.environment, "RUNNER_TEMP": str(inside)})
        linked = self.root / "linked"
        linked.symlink_to(self.scratch, target_is_directory=True)
        with self.assertRaisesRegex(inspector.EvidenceError, "^linked_scratch_path$"):
            inspector.hosted_context({**self.environment, "RUNNER_TEMP": str(linked)})
        with self.assertRaisesRegex(inspector.EvidenceError, "^unsafe_scratch_path$"):
            inspector.hosted_context({**self.environment, "RUNNER_TEMP": "relative/path"})
        with self.assertRaisesRegex(inspector.EvidenceError, "^unexpected_source_checkout$"):
            inspector.hosted_context({**self.environment, "GITHUB_WORKSPACE": str(self.scratch)})

    def test_private_archive_is_confined_owner_only_and_cleaned_on_failure(self):
        with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
            with inspector.private_archive(self.scratch) as archive:
                opened = Path(os.readlink(f"/proc/self/fd/{archive.fileno()}"))
                self.assertEqual(opened.parent.parent, self.scratch)
                self.assertFalse(opened.is_relative_to(self.source))
                self.assertEqual(stat.S_IMODE(opened.parent.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(opened.stat().st_mode), 0o600)
                archive.write(b"synthetic archive")
                raise RuntimeError("synthetic failure")
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.source.iterdir()), [])

    def run_main(self, *, body=None, download_error=None, argv=None):
        def acquire(output, _deadline):
            if download_error:
                raise download_error
            output.write(body)
            output.flush()

        output = io.StringIO()
        with mock.patch.dict(os.environ, self.environment, clear=True):
            with mock.patch.object(inspector.sys, "argv", ["inspector"] if argv is None else argv):
                with mock.patch.object(inspector, "download_archive", side_effect=acquire):
                    with mock.patch.object(inspector, "total_deadline", return_value=nullcontext(time.monotonic() + 1000)):
                        with redirect_stdout(output):
                            code = inspector.main()
        return code, output.getvalue()

    def test_main_success_binds_context_and_keeps_evidence_qualifications_false(self):
        blob = fixture()
        with mock.patch.object(inspector, "EXPECTED_SHA256", sha256(blob)):
            code, output = self.run_main(body=blob)
        report = json.loads(output)
        self.assertEqual(code, 0)
        self.assertEqual(report["status"], "archive_evidence_recorded")
        self.assertEqual(report["source"], CONTEXT["source"])
        self.assertEqual(report["run"], CONTEXT["run"])
        self.assertEqual(report["archive"]["sha256"], sha256(blob))
        self.assertFalse(any(value for key, value in report["qualification"].items() if key != "scope"))
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_main_network_failure_never_prints_signed_urls_or_exception_text(self):
        code, output = self.run_main(download_error=URLError(SIGNED_URL + "\n::error::injected"))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output)["error"], "acquisition_or_inspection_failed")
        self.assertNotIn("secret", output)
        self.assertNotIn("injected", output)
        self.assertEqual(len(output.splitlines()), 1)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_main_hash_failure_retains_observed_whole_bytes_and_digest(self):
        blob = fixture()
        code, output = self.run_main(body=blob)
        self.assertEqual(code, 1)
        report = json.loads(output)
        self.assertEqual(report["error"], "archive_sha256_mismatch")
        self.assertEqual(report["archive"], {"bytes": len(blob), "sha256": sha256(blob)})
        self.assertNotIn("original_manifest", report)

    def test_main_accepts_no_cli_override(self):
        with mock.patch.object(inspector, "hosted_context") as guard:
            code, output = self.run_main(argv=["inspector", "--url=https://evil.test/archive"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output)["error"], "arguments_not_supported")
        guard.assert_not_called()


if __name__ == "__main__":
    unittest.main()
