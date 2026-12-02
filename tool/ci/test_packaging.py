"""Cloud-only byte-level regressions for the JSON unsigned package handoff."""
from __future__ import annotations

import copy
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("cloud-only: packaging regressions run in GitHub Actions")

import all_six_gate
import build_ohos
import finish_platform
import native_dependencies as native
import ohos_packages as ohos
import publish_release
import stage_artifact

SOURCE = Path(__file__).resolve().parents[2]
COMMIT, RUN, ATTEMPT = "a" * 40, "123", "1"
IDENTITY = (COMMIT, RUN, ATTEMPT)
FLUTTER_COMMIT = "adaf911c35c9136a7d18fc424d714c9ec7724e60"
FLUTTER_EXECUTABLE = str(SOURCE / "fixture-flutter/bin/flutter")
CA = b"test CA bytes; not a credential"
EXPORTS = ["qfli_test_export"]
ENV = {"GITHUB_ACTIONS": "true", "GITHUB_SHA": COMMIT, "GITHUB_RUN_ID": RUN,
       "GITHUB_RUN_ATTEMPT": ATTEMPT, "QFLI_CORE_COMMIT": native.CORE,
       "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "azurekiln2333/qflistudio-json"}


def elf(machine=183, payload=b"native-text", alignment=16384):
    """Make real ELF headers/sections/dynamic exports; no compiler or parser mock."""
    names = b"\0.shstrtab\0.text\0.dynstr\0.dynsym\0.dynamic\0"
    strings = b"\0qfli_test_export\0libc.so\0"
    symbols = bytes(24) + struct.pack("<IBBHQQ", 1, 0x12, 0, 2, 0x1000, len(payload))
    dynamic = struct.pack("<qQ", 1, strings.index(b"libc.so")) + bytes(16)
    body = bytearray(120)
    sections = [bytes(64)]
    for name, kind, flags, value, link, stride in (
            (".shstrtab", 3, 0, names, 0, 0), (".text", 1, 6, payload, 0, 0),
            (".dynstr", 3, 2, strings, 0, 0), (".dynsym", 11, 2, symbols, 3, 24),
            (".dynamic", 6, 2, dynamic, 3, 16)):
        offset = len(body)
        body.extend(value)
        sections.append(struct.pack("<IIQQQQIIQQ", names.index(name.encode()), kind, flags,
                                    0x1000 + offset if flags & 2 else 0,
                                    offset, len(value), link, 0, 8, stride))
    section_offset = len(body)
    body.extend(b"".join(sections))
    body[:16] = b"\x7fELF\x02\x01\x01" + bytes(9)
    struct.pack_into("<HHIQQQIHHHHHH", body, 16, 3, machine, 1, 0, 64,
                     section_offset, 0, 64, 56, 1, 64, len(sections), 1)
    struct.pack_into("<IIQQQQQQ", body, 64, 1, 5, 0, 0, 0, len(body), len(body), alignment)
    return bytes(body)


def archive(entries):
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
            for name, value in entries:
                info = name if isinstance(name, zipfile.ZipInfo) else zipfile.ZipInfo(name)
                bundle.writestr(info, value)
    return buffer.getvalue()


def pack_info(bundle=ohos.BUNDLE_NAME, code=1000000, version="1.0.0"):
    return json.dumps({"summary": {"app": {"bundleName": bundle,
                      "version": {"code": code, "name": version}}}}).encode()


def hap_bytes(bundle=ohos.BUNDLE_NAME, code=1000000, version="1.0.0", ca=CA,
              library=None, machine=183, extras=()):
    binary = elf(machine=machine) if library is None else library
    module = {"app": {"bundleName": bundle, "versionCode": code, "versionName": version,
                      "targetAPIVersion": 26}, "module": {"name": "entry"}}
    return archive([("module.json", json.dumps(module).encode()),
                    ("pack.info", pack_info(bundle, code, version)),
                    ("libs/arm64-v8a/libqfli_git.so", binary),
                    ("libs/arm64-v8a/libapp.so", elf()),
                    ("libs/arm64-v8a/libflutter.so", elf()),
                    ("resources/rawfile/flutter_assets/packages/qfli_git/assets/cacert.pem", ca),
                    *extras])


def app_bytes(hap, pack=None, name="entry-default.hap", extras=()):
    return archive([("pack.info", pack_info() if pack is None else pack), (name, hap), *extras])


def signed_bytes(data, magic=b"<hap sign block>"):
    """Insert the actual signing footer position used by OpenHarmony HapUtils."""
    eocd = data.rfind(b"PK\x05\x06")
    offset = struct.unpack_from("<I", data, eocd + 16)[0]
    footer = struct.pack("<IQ", 1, 32) + magic + struct.pack("<I", 3)
    result = bytearray(data[:offset] + footer + data[offset:])
    struct.pack_into("<I", result, eocd + len(footer) + 16, offset + len(footer))
    return bytes(result)


def native_records():
    binary = elf()
    return [{"platform": "ohos", "abi": "arm64-v8a", "path": "ohos/arm64-v8a/libqfli_git.so",
             "sha256": hashlib.sha256(binary).hexdigest(),
             "binary": native.native_info(binary, "ohos", EXPORTS)}]


def producer_facts(pair):
    return {"packageBuilt": True, "appCommit": COMMIT, "runId": RUN, "runAttempt": ATTEMPT,
            "ohosPackages": pair, "appBuildExitCode": 0, "buildExitCode": 0,
            "flutterExecutable": FLUTTER_EXECUTABLE, "flutterCommit": FLUTTER_COMMIT,
            "command": [FLUTTER_EXECUTABLE, "build", "hap", "--release", "--target-platform",
                        "ohos-arm64", "--no-pub", "--no-codesign"],
            "appCommand": [FLUTTER_EXECUTABLE, "build", "app", "--release", "--target-platform",
                           "ohos-arm64", "--no-pub", "--no-codesign"],
            "flutterHapAnchor": {"path": "build/ohos/hap/entry-default-unsigned.hap",
                                 "bytes": pair["hap"]["bytes"], "sha256": pair["hap"]["sha256"]},
            "profileSha256": "b" * 64,
            "profileSha256Before": {"ohos/build-profile.json5": "b" * 64,
                                    "ohos/entry/build-profile.json5": "c" * 64},
            "profileSha256After": {"ohos/build-profile.json5": "b" * 64,
                                   "ohos/entry/build-profile.json5": "c" * 64}}


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="qfli-package-regression-", dir=os.environ["RUNNER_TEMP"])
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.env = patch.dict(os.environ, ENV)
        self.env.start()
        self.addCleanup(self.env.stop)

    def pair(self, hap=None, app=None):
        hap = hap_bytes() if hap is None else hap
        hap_path = self.root / "qflistudio-json-ohos-arm64-unsigned.hap"
        app_path = self.root / "qflistudio-json-ohos-arm64-unsigned.app"
        hap_path.write_bytes(hap)
        app_path.write_bytes(app_bytes(hap) if app is None else app)
        return [hap_path, app_path]

    def inspect_native(self, path):
        return native.inspect_package(path, "ohos", native_records(), CA, EXPORTS, ["arm64-v8a"])

    def test_pair_and_native_nested_payload_are_byte_identical(self):
        paths = self.pair()
        pair = ohos.inspect_pair(paths)
        hap, app = [self.inspect_native(path) for path in paths]
        self.assertEqual(pair["nestedHap"]["sha256"], hap["sha256"])
        self.assertEqual(app["nestedPackage"]["sha256"], hap["sha256"])
        for key in ("architectures", "qfliGit", "caMembers", "nativeInventory"):
            self.assertEqual(app["nestedPackage"][key], hap[key])
        self.assertEqual(hap["architectures"], ["arm64-v8a"])

    def test_candidates_allow_mirrors_but_reject_distinct_app_bytes(self):
        first, mirror = self.root / "one", self.root / "two"
        first.mkdir()
        mirror.mkdir()
        data = app_bytes(hap_bytes())
        (first / "default.app").write_bytes(data)
        (mirror / "default.app").write_bytes(data)
        self.assertEqual(ohos.select_unsigned([first, mirror], ".app").read_bytes(), data)
        (mirror / "default.app").write_bytes(data + b"different")
        with self.assertRaisesRegex(ohos.PackageError, "ambiguous-unsigned-app"):
            ohos.select_unsigned([first, mirror], ".app")

    def hap_outputs(self):
        roots = [self.root / "build/ohos", self.root / "ohos/entry/build", self.root / "ohos/build"]
        canonical = roots[0] / "hap/entry-default-unsigned.hap"
        canonical.parent.mkdir(parents=True)
        canonical.write_bytes(hap_bytes())
        selected = ohos.select_unsigned(roots, ".hap", source_root=self.root)
        anchor = (selected, ohos.file_sha(selected))
        # Representative APP assembly alias layout; the failed cloud log did
        # not print its actual extra HAP names. Never trust the fixture name.
        alias = roots[2] / "outputs/default/entry-default.hap"
        alias.parent.mkdir(parents=True)
        return roots, canonical, alias, anchor

    def test_post_assemble_hap_alias_keeps_original_path_and_exact_bytes(self):
        roots, canonical, alias, anchor = self.hap_outputs()
        alias.write_bytes(canonical.read_bytes())
        selected = ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)
        self.assertEqual(selected, canonical)
        self.assertEqual(ohos.file_sha(selected), anchor[1])
        app = self.root / "default.app"
        app.write_bytes(app_bytes(alias.read_bytes()))
        self.assertEqual(ohos.inspect_pair([selected, app])["nestedHap"]["sha256"], anchor[1])

    def test_pre_assemble_hap_alias_name_still_rejected(self):
        roots, canonical, alias, _ = self.hap_outputs()
        alias.write_bytes(canonical.read_bytes())
        with self.assertRaisesRegex(ohos.PackageError, "unexpected-hap-output-name"):
            ohos.select_unsigned(roots, ".hap", source_root=self.root)

    def test_post_assemble_hap_alias_conflicting_bytes_rejected(self):
        roots, canonical, alias, anchor = self.hap_outputs()
        alias.write_bytes(hap_bytes(extras=[("different.txt", b"rebuilt HAP")]))
        with self.assertRaisesRegex(ohos.PackageError, "ambiguous-unsigned-hap"):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)

    def test_post_assemble_signed_hap_alias_name_rejected(self):
        roots, canonical, alias, anchor = self.hap_outputs()
        alias = alias.with_name("entry-default-signed.hap")
        alias.write_bytes(canonical.read_bytes())
        with self.assertRaisesRegex(ohos.PackageError, "unexpected-signed-ohos-output"):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)

    def test_post_assemble_alias_cannot_replace_missing_or_changed_anchor(self):
        roots, canonical, alias, anchor = self.hap_outputs()
        alias.write_bytes(canonical.read_bytes())
        original = canonical.read_bytes()
        canonical.unlink()
        with self.assertRaisesRegex(ohos.PackageError, "missing-flutter-hap-anchor"):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)
        # Even if every output now agrees, the captured pre-assemble SHA wins.
        changed = hap_bytes(extras=[("different.txt", b"changed anchor and alias")])
        canonical.write_bytes(changed)
        alias.write_bytes(changed)
        with self.assertRaisesRegex(ohos.PackageError, "flutter-hap-anchor-drift"):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)
        self.assertNotEqual(hashlib.sha256(original).hexdigest(), ohos.file_sha(canonical))

    def test_post_assemble_linked_hap_alias_rejected(self):
        roots, canonical, alias, anchor = self.hap_outputs()
        alias.symlink_to(canonical)
        with self.assertRaisesRegex(ohos.PackageError, "linked-ohos-output"):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)

    def test_post_assemble_signed_content_never_passes_alias_hash_equality(self):
        roots, canonical, alias, _ = self.hap_outputs()
        data = signed_bytes(canonical.read_bytes())
        canonical.write_bytes(data)
        alias.write_bytes(data)
        anchor = (canonical, ohos.file_sha(canonical))
        with self.assertRaisesRegex(ohos.PackageError, "signed-ohos-container"):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)

    def test_hap_candidate_diagnostics_bind_relative_path_size_and_hash(self):
        roots, canonical, alias, anchor = self.hap_outputs()
        alias.write_bytes(canonical.read_bytes())
        output = io.StringIO()
        with redirect_stdout(output):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)
        rows = [json.loads(line.removeprefix("OHOS output candidate "))
                for line in output.getvalue().splitlines()]
        self.assertEqual({row["path"] for row in rows},
                         {canonical.relative_to(self.root).as_posix(), alias.relative_to(self.root).as_posix()})
        self.assertTrue(all(row["sha256"] == anchor[1] and
                            row["bytes"] == canonical.stat().st_size and not row["linked"] for row in rows))
        for index in range(31):
            (alias.parent / f"mirror-{index}.hap").write_bytes(canonical.read_bytes())
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(ohos.PackageError, "oversized-ohos-output-inventory"):
            ohos.select_unsigned(roots, ".hap", hap_anchor=anchor, source_root=self.root)
        self.assertEqual(len(output.getvalue().splitlines()), 32)

    def test_missing_and_signed_app_candidates_rejected(self):
        with self.assertRaisesRegex(ohos.PackageError, "missing-unsigned-app"):
            ohos.select_unsigned([self.root], ".app")
        (self.root / "default-signed.app").write_bytes(app_bytes(hap_bytes()))
        with self.assertRaisesRegex(ohos.PackageError, "unexpected-signed"):
            ohos.select_unsigned([self.root], ".app")

    def test_pair_requires_exactly_one_hap_and_one_app(self):
        paths = self.pair()
        for invalid in ([], paths[:1], [paths[1]], [*paths, paths[1]]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ohos.PackageError, "exactly-one-hap-and-app"):
                ohos.inspect_pair(invalid)

    def test_outer_and_nested_signing_blocks_are_rejected(self):
        good = hap_bytes()
        for magic in ohos.SIGNING_MAGICS:
            for layer in ("hap", "app", "nested"):
                with self.subTest(magic=magic, layer=layer):
                    hap = signed_bytes(good, magic) if layer == "hap" else good
                    app = app_bytes(signed_bytes(good, magic)) if layer == "nested" else app_bytes(hap)
                    if layer == "app":
                        app = signed_bytes(app, magic)
                    with self.assertRaisesRegex(ohos.PackageError, "signed-ohos-container"):
                        ohos.inspect_pair(self.pair(hap, app))

    def test_nested_signing_material_is_rejected(self):
        for name in ("profile.p7b", "META-INF/CERT.SF", "local.p12"):
            with self.subTest(name=name), self.assertRaisesRegex(ohos.PackageError, "signing-material"):
                ohos.inspect_pair(self.pair(app=app_bytes(hap_bytes(extras=[(name, b"not a secret")]))))

    def test_nested_identity_and_version_mismatch_are_rejected(self):
        for arguments, pack in (({"bundle": "com.other.app"}, None),
                                ({"code": 1000001}, pack_info(code=1000001)),
                                ({"version": "2.0.0"}, pack_info(version="2.0.0"))):
            with self.subTest(arguments=arguments), self.assertRaises(ohos.PackageError):
                ohos.inspect_pair(self.pair(app=app_bytes(hap_bytes(**arguments), pack=pack)))
        with self.assertRaisesRegex(ohos.PackageError, "app-pack-identity-mismatch"):
            ohos.inspect_pair(self.pair(app=app_bytes(hap_bytes(), pack=pack_info(code=1000001))))

    def test_nested_hap_exact_bytes_required_not_only_identity(self):
        different = hap_bytes(extras=[("different.txt", b"same identity, different bytes")])
        with self.assertRaisesRegex(ohos.PackageError, "nested-hap-bytes-mismatch"):
            ohos.inspect_pair(self.pair(app=app_bytes(different)))

    def test_nested_ambiguity_and_signed_name_are_rejected(self):
        good = hap_bytes()
        for app in (app_bytes(good, extras=[("other.hap", good)]),
                    app_bytes(good, extras=[("other.hsp", b"extra")]),
                    app_bytes(good, name="nested/entry.hap"),
                    app_bytes(good, name="entry-signed.hap")):
            with self.subTest(app_hash=hashlib.sha256(app).hexdigest()), self.assertRaises(ohos.PackageError):
                ohos.inspect_pair(self.pair(app=app))

    def test_unsafe_duplicate_encrypted_and_linked_members_rejected(self):
        good = hap_bytes()
        linked = zipfile.ZipInfo("link")
        linked.create_system = 3
        linked.external_attr = 0o120777 << 16
        for extra in (("../escape", b"x"), ("pack.info", b"{}"), (linked, b"target")):
            with self.subTest(extra=str(extra[0])), self.assertRaises(ohos.PackageError):
                ohos.inspect_pair(self.pair(app=app_bytes(good, extras=[extra])))
        encrypted = bytearray(app_bytes(good))
        # Nested HAP bytes also contain ZIP headers. Find the outer APP central
        # directory through its own EOCD instead of matching an embedded HAP.
        eocd = encrypted.rfind(b"PK\x05\x06")
        directory = struct.unpack_from("<I", encrypted, eocd + 16)[0]
        self.assertEqual(encrypted[directory:directory + 4], b"PK\x01\x02")
        flags = struct.unpack_from("<H", encrypted, directory + 8)[0]
        struct.pack_into("<H", encrypted, directory + 8, flags | 1)
        with self.assertRaisesRegex(ohos.PackageError, "encrypted-ohos-member"):
            ohos.inspect_pair(self.pair(app=bytes(encrypted)))

    def test_native_fingerprint_and_ca_fail_for_hap_and_nested_app(self):
        for hap, message in ((hap_bytes(library=elf(payload=b"changed-text")), "code-or-dependency-drift"),
                             (hap_bytes(ca=b"wrong CA"), "native-ca-mismatch"),
                             (hap_bytes(library=elf(alignment=4096)), "page-alignment-below-16k"),
                             (hap_bytes(machine=62), "native-location-mismatch")):
            paths = self.pair(hap)
            for path in paths:
                with self.subTest(path=path.suffix, message=message), self.assertRaisesRegex(native.Blocked, message):
                    self.inspect_native(path)

    def test_arm64_only_for_flutter_libraries_in_hap_and_nested_app(self):
        bad = hap_bytes(extras=[("libs/x86_64/libapp.so", elf(machine=62))])
        for path in self.pair(bad):
            with self.subTest(path=path.suffix), self.assertRaisesRegex(native.Blocked, "unexpected-ohos-flutter"):
                self.inspect_native(path)

    def test_profile_rejects_signing_and_preserves_reviewed_api(self):
        profile = {"signingConfigs": [], "products": [{"name": "default", "targetSdkVersion": "26.0.0"}]}
        build_ohos.validate_profile(profile)
        invalid = []
        for value in ([{"name": "release"}], None):
            changed = copy.deepcopy(profile)
            changed["signingConfigs"] = value
            invalid.append(changed)
        changed = copy.deepcopy(profile)
        del changed["signingConfigs"]
        invalid.append(changed)
        changed = copy.deepcopy(profile)
        changed["products"][0]["signingConfig"] = "release"
        invalid.append(changed)
        changed = copy.deepcopy(profile)
        changed["products"][0]["targetSdkVersion"] = "25.0.0"
        invalid.append(changed)
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(SystemExit):
                build_ohos.validate_profile(value)
        actual = build_ohos.load_profile(SOURCE / "ohos/build-profile.json5")["app"]
        build_ohos.validate_profile(actual)

    def test_flutter_build_commands_share_the_pinned_driver_and_supported_options(self):
        self.assertEqual(build_ohos.PINNED_FLUTTER, FLUTTER_COMMIT)
        self.assertEqual(ohos.PINNED_FLUTTER_COMMIT, FLUTTER_COMMIT)
        hap_command, app_command = ohos.flutter_build_commands(FLUTTER_EXECUTABLE)
        self.assertEqual(hap_command, [FLUTTER_EXECUTABLE, "build", "hap", "--release",
                                      "--target-platform", "ohos-arm64", "--no-pub", "--no-codesign"])
        self.assertEqual(app_command, [FLUTTER_EXECUTABLE, "build", "app", "--release",
                                      "--target-platform", "ohos-arm64", "--no-pub", "--no-codesign"])
        self.assertEqual(hap_command[0], app_command[0])
        self.assertEqual(hap_command[3:], app_command[3:])

    def test_build_facts_bind_flutter_profiles_current_pair_and_run(self):
        pair = ohos.inspect_pair(self.pair())
        facts = producer_facts(pair)
        ohos.validate_build_facts(facts, pair, *IDENTITY)
        for key, value in (("packageBuilt", False), ("appCommit", "d" * 40),
                           ("runId", "456"), ("runAttempt", "2"), ("ohosPackages", {}),
                           ("flutterCommit", "d" * 40), ("flutterCommit", None),
                           ("profileSha256After", {}), ("profileSha256", "d" * 64)):
            bad = copy.deepcopy(facts)
            bad[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ohos.PackageError):
                ohos.validate_build_facts(bad, pair, *IDENTITY)
        for profiles in ({"ohos/build-profile.json5": "b" * 64},
                         {"ohos/build-profile.json5": "b" * 64, "ohos/entry/build-profile.json5": "invalid"}):
            bad = copy.deepcopy(facts)
            bad["profileSha256Before"] = bad["profileSha256After"] = profiles
            with self.subTest(profiles=profiles), self.assertRaisesRegex(ohos.PackageError, "provenance-missing"):
                ohos.validate_build_facts(bad, pair, *IDENTITY)

    def test_build_facts_reject_mismatched_hap_anchor_bytes_or_hash(self):
        pair = ohos.inspect_pair(self.pair())
        facts = producer_facts(pair)
        ohos.validate_build_facts(facts, pair, *IDENTITY)
        original_hash = pair["hap"]["sha256"]
        changed_hash = ("0" if original_hash[0] != "0" else "1") + original_hash[1:]
        for key, value in (("bytes", pair["hap"]["bytes"] + 1), ("sha256", changed_hash)):
            bad = copy.deepcopy(facts)
            bad["flutterHapAnchor"][key] = value
            with self.subTest(anchor_field=key), self.assertRaisesRegex(
                    ohos.PackageError, "^ohos-assemble-app-provenance-missing$"):
                ohos.validate_build_facts(bad, pair, *IDENTITY)

    def test_build_facts_reject_failed_missing_or_noninteger_exit_codes(self):
        pair = ohos.inspect_pair(self.pair())
        facts = producer_facts(pair)
        for key in ("buildExitCode", "appBuildExitCode"):
            for value in (1, -1, False, True, "0", 0.0, None):
                bad = copy.deepcopy(facts)
                bad[key] = value
                with self.subTest(key=key, value=value), self.assertRaisesRegex(
                        ohos.PackageError, "build-facts-mismatch"):
                    ohos.validate_build_facts(bad, pair, *IDENTITY)
            bad = copy.deepcopy(facts)
            del bad[key]
            with self.subTest(missing=key), self.assertRaisesRegex(ohos.PackageError, "build-facts-mismatch"):
                ohos.validate_build_facts(bad, pair, *IDENTITY)

    def test_build_facts_require_one_absolute_flutter_executable_and_pin(self):
        pair = ohos.inspect_pair(self.pair())
        facts = producer_facts(pair)
        for key in ("flutterExecutable", "flutterCommit", "command", "appCommand"):
            bad = copy.deepcopy(facts)
            del bad[key]
            with self.subTest(missing=key), self.assertRaisesRegex(ohos.PackageError, "provenance-missing"):
                ohos.validate_build_facts(bad, pair, *IDENTITY)
        for value in (None, "", "flutter", "relative/bin/flutter"):
            bad = copy.deepcopy(facts)
            bad["flutterExecutable"] = value
            bad["command"][0] = bad["appCommand"][0] = value
            with self.subTest(executable=value), self.assertRaisesRegex(ohos.PackageError, "provenance-missing"):
                ohos.validate_build_facts(bad, pair, *IDENTITY)
        other_executable = str(self.root / "other-flutter/bin/flutter")
        for keys in (("command",), ("appCommand",), ("command", "appCommand")):
            bad = copy.deepcopy(facts)
            for key in keys:
                bad[key][0] = other_executable
            with self.subTest(different_executable=keys), self.assertRaisesRegex(
                    ohos.PackageError, "provenance-missing"):
                ohos.validate_build_facts(bad, pair, *IDENTITY)

    def test_build_facts_reject_changed_or_missing_flutter_build_options(self):
        pair = ohos.inspect_pair(self.pair())
        facts = producer_facts(pair)
        for key, target in (("command", "hap"), ("appCommand", "app")):
            original = facts[key]
            wrong_target = "app" if target == "hap" else "hap"
            commands = [None, [], ["zip"],
                        [FLUTTER_EXECUTABLE, "build", wrong_target, *original[3:]],
                        [*original, "--verbose"],
                        [value.replace("--release", "--debug") for value in original],
                        [value.replace("ohos-arm64", "ohos-x64") for value in original],
                        [*original[:3], "--no-pub", *original[3:]],
                        [*original[:3], *reversed(original[3:])],
                        [str(self.root / "hvigorw"), "--mode", "project", "-p",
                         "product=default", "-p", "buildMode=release", "assembleApp", "--no-daemon"]]
            commands.extend([value for value in original if value != option]
                            for option in ("--release", "--target-platform", "ohos-arm64",
                                           "--no-pub", "--no-codesign"))
            for command in commands:
                bad = copy.deepcopy(facts)
                bad[key] = command
                with self.subTest(stage=key, command=command), self.assertRaisesRegex(
                        ohos.PackageError, "provenance-missing"):
                    ohos.validate_build_facts(bad, pair, *IDENTITY)

    def test_finalizer_rejects_missing_app_before_calling_any_build_tool(self):
        hap = self.pair()[0]
        args = ["finish_platform.py", "--platform", "ohos", "--target", "ohos-arm64",
                "--signing", "unsigned", "--package", str(hap)]
        with patch.object(sys, "argv", args), self.assertRaisesRegex(ohos.PackageError, "exactly-one-hap-and-app"):
            finish_platform.main()

    def test_staging_checksums_and_all_six_bind_producer_and_native_pair(self):
        paths = self.pair()
        pair = ohos.inspect_pair(paths)
        facts = self.root / "build-facts.json"
        facts.write_text(json.dumps(producer_facts(pair)), encoding="utf-8")
        evidence = {"repository": ENV["GITHUB_REPOSITORY"], "target": "ohos", "phase": "verify",
                    "status": "verified-packaging", "appCommit": COMMIT, "runId": RUN,
                    "runAttempt": ATTEMPT, "ohosPackages": pair,
                    "packages": [self.inspect_native(path) for path in paths]}
        verifier = self.root / "native-verify.json"
        argv = ["stage_artifact.py", "ohos-arm64", "--signing", "unsigned"]
        for path in [*paths, facts, verifier]:
            argv += ["--source", str(path)]
        previous = Path.cwd()
        try:
            os.chdir(self.root)
            with patch.object(sys, "argv", argv):
                for key, value in (("repository", "other/repository"), ("target", "android"),
                                   ("phase", "prepare"), ("status", "prepared"),
                                   ("appCommit", "d" * 40), ("runId", "456"), ("runAttempt", "2"),
                                   ("ohosPackages", {})):
                    bad = copy.deepcopy(evidence)
                    bad[key] = value
                    verifier.write_text(json.dumps(bad), encoding="utf-8")
                    with self.subTest(stale=key), self.assertRaisesRegex(ohos.PackageError, "native-provenance-mismatch"):
                        stage_artifact.main()
                    self.assertFalse(Path("build/ci-artifacts/ohos-arm64").exists())
                verifier.write_text(json.dumps(evidence), encoding="utf-8")
                stage_artifact.main()
        finally:
            os.chdir(previous)
        release = self.root / "release-inputs"
        release.mkdir()
        directory = self.root / "build/ci-artifacts/ohos-arm64"
        directory.rename(release / "installer-ohos-arm64")
        directory = release / "installer-ohos-arm64"
        rows = publish_release.staged_files(release, "installer-ohos-arm64", *IDENTITY)
        self.assertEqual(all_six_gate.verify_ohos(release, rows, evidence, IDENTITY), pair)
        with self.assertRaisesRegex(ohos.PackageError, "exactly-one-hap-and-app"):
            all_six_gate.verify_ohos(release, [row for row in rows if not row["path"].endswith(".app")], evidence, IDENTITY)
        for key, value in (("appCommit", "d" * 40), ("runId", "456"), ("runAttempt", "2")):
            wrong = copy.deepcopy(evidence)
            wrong[key] = value
            with self.subTest(stale=key), self.assertRaisesRegex(ohos.PackageError, "native-provenance-mismatch"):
                all_six_gate.verify_ohos(release, rows, wrong, IDENTITY)
        wrong = copy.deepcopy(evidence)
        wrong["packages"][1]["nestedPackage"]["sha256"] = "f" * 64
        with self.assertRaisesRegex(ohos.PackageError, "native-nested-payload-mismatch"):
            all_six_gate.verify_ohos(release, rows, wrong, IDENTITY)
        wrong = copy.deepcopy(evidence)
        wrong["packages"][1]["nestedPackage"]["qfliGit"][0]["sourceSha256"] = "f" * 64
        with self.assertRaisesRegex(ohos.PackageError, "native-nested-payload-mismatch"):
            all_six_gate.verify_ohos(release, rows, wrong, IDENTITY)
        wrong = copy.deepcopy(evidence)
        wrong["packages"] = wrong["packages"][:1]
        with self.assertRaisesRegex(ohos.PackageError, "native-package-coverage-mismatch"):
            all_six_gate.verify_ohos(release, rows, wrong, IDENTITY)
        wrong = copy.deepcopy(evidence)
        wrong["deviceValidation"] = "claimed-without-device-test"
        with self.assertRaisesRegex(SystemExit, "installer/native verification evidence differs"):
            all_six_gate.verify_ohos(release, rows, wrong, IDENTITY)
        (directory / paths[1].name).write_bytes(b"tampered")
        with self.assertRaisesRegex(SystemExit, "checksum mismatch"):
            publish_release.staged_files(release, "installer-ohos-arm64", *IDENTITY)

    def test_manifest_exact_fixed_schema_and_actual_source_identities(self):
        manifest = json.loads((SOURCE / ".github/release-artifacts.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest, {"schema": 1, "branch": "main", "android": {
            "workflow": "app-installers.yml", "artifact": "installer-android-multiabi",
            "files": ["*.apk"], "applicationId": ohos.BUNDLE_NAME}, "ohos": {
            "workflow": "app-installers.yml", "artifact": "installer-ohos-arm64",
            "bundleName": ohos.BUNDLE_NAME, "hap": ["*.hap"], "app": ["*.app"]}})
        gradle = (SOURCE / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'applicationId\s*=\s*"([^"]+)"', gradle)[1], ohos.BUNDLE_NAME)
        self.assertIn('signingConfigs.getByName("debug")', gradle)
        self.assertEqual(build_ohos.load_profile(SOURCE / "ohos/AppScope/app.json5")["app"]["bundleName"], ohos.BUNDLE_NAME)
        workflow = (SOURCE / ".github/workflows/app-installers.yml").read_text(encoding="utf-8")
        self.assertEqual(re.search(r"^\s*OHOS_FLUTTER_COMMIT:\s*([0-9a-f]{40})\s*$",
                                   workflow, re.MULTILINE)[1], FLUTTER_COMMIT)
        self.assertIn("  pull_request:", workflow)
        self.assertIn("platform: android", workflow)
        self.assertIn("target: android-multiabi", workflow)
        self.assertIn("name: installer-${{ matrix.target }}", workflow)
        self.assertIn("name: installer-ohos-arm64", workflow)
        self.assertIn("qflistudio/build/ci-artifacts/ohos-arm64/", workflow)
        self.assertIn("qflistudio/build/ci-artifacts/${{ matrix.target }}/", workflow)
        self.assertIn("python -m unittest discover -s tool/ci", workflow)
        self.assertIn('--package "$HAP_PATH" --package "$APP_PATH"', workflow)
        self.assertEqual(all_six_gate.REQUIRED["ohos-arm64"],
                         ("-ohos-arm64-unsigned.hap", "-ohos-arm64-unsigned.app"))


if __name__ == "__main__":
    unittest.main()
