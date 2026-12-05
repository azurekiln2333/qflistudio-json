"""Cloud-only Linux subprocess coverage of the real JSON native driver.

The only fake is a fixed fixture placed at the mandatory sibling VM basename.
These tests do not establish Android ELF/runtime, parser parity, signing or
foreign-package execution acceptance. No build or test runs at module import.

The hosted binary is a Linux build of the same source. The driver admits a
lease whose ABI equals its own true compiled architecture, so this x86_64
build admits `x86_64` leases and refuses `arm64-v8a` before correlation
(design section 6.3, amendment 3). Pre-accept rows and every admitted x86_64
row therefore run end to end here: lease admission, cleanup, cancellation and
artifact delivery. An arm64-v8a host admits only its own architecture. Actual
Android packaging, a foreign UID launch and device behavior stay separate
evidence this suite does not produce.

The fixture mirrors the frozen worker: one complete private JSON object on
child stdout without LF. The driver validates it before writing exact bytes to
a declared diagnostics artifact; no semantic bytes become program-text events.
Child stderr is independently drained, bounded and never treated as semantics.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLOUD_LINUX = os.environ.get("GITHUB_ACTIONS") == "true" and sys.platform == "linux"
# The driver's compiled ABI and the Android ABI name agree for the same
# architecture. Hosted runners are x86_64 today; an arm64 runner admits
# arm64-v8a without any test-side override.
COMPILED_ABI = {"aarch64": "arm64-v8a", "ARM64": "arm64-v8a",
                "x86_64": "x86_64", "AMD64": "x86_64"}.get(platform.machine())
PROTOCOL = "qfli-toolchain/1"
REJECTION = b"JSON driver rejected an untrusted request.\n"
SESSION = "0123456789abcdef0123456789abcdef"
IDENTIFIER = re.compile(r"[\x21-\x7e]{1,64}")
# Fixture only: this fixed Python program is never built into the driver/APK.
# It interprets a finite test selector, never executes source or a shell.
# Ordinary replies use the frozen worker's actual stdout/no-LF contract.
FAKE_VM = r'''
import json
import os
from pathlib import Path
import signal
import sys
import time

assert len(sys.argv) == 7
assert sys.argv[1] == "--disable-dart-dev"
assert sys.argv[2].endswith("/worker/toolchain/json_worker.dart")
assert sys.argv[3] == "--action"
assert sys.argv[5] == "--output-dir"
action = sys.argv[4]
output = Path(sys.argv[6])
assert output.is_dir() and not list(output.iterdir())
assert output.stat().st_mode & 0o777 == 0o700
assets = Path(sys.argv[2]).parents[2]
assert os.environ["DART_SDK"] == str(assets / "dart-sdk")
assert os.environ["QFLI_DART_SDK"] == str(assets / "dart-sdk")
assert os.environ["LD_LIBRARY_PATH"] == str(Path(sys.argv[0]).parent)
assert "LD_PRELOAD" not in os.environ
assert "QFLI_UNTRUSTED_OVERRIDE" not in os.environ
home = Path(os.environ["HOME"])
source = sys.stdin.buffer.read()
mode = source.decode("ascii", errors="ignore")

def record(name, payload):
    staged = home / (name + ".pending")
    staged.write_bytes(payload)
    staged.replace(home / name)

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

def emit(payload, code):
    record("fixture-metadata.json", payload)
    remaining = memoryview(payload)
    while remaining:
        remaining = remaining[os.write(1, remaining):]
    raise SystemExit(code)

record("fixture-pid", str(os.getpid()).encode("ascii"))
code = 0
reply = {"valid": True, "failure": None, "message": None, "problems": []}
if mode == "!wait":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    while True:
        time.sleep(0.05)
if mode == "!term":
    while True:
        time.sleep(0.05)
if mode == "!cancel-metadata":
    payload = encode(reply)
    os.write(1, payload)
    record("fixture-metadata.json", payload)
    while True:
        time.sleep(0.05)
if mode == "!pipe-holder":
    pid = os.fork()
    if pid == 0:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        record("fixture-pipe-pid", str(os.getpid()).encode("ascii"))
        while True:
            time.sleep(0.05)
if mode == "!overflow":
    emit(b"x" * 100000, 0)
if mode == "!stderr":
    os.write(2, b"x" * 300000)
    raise SystemExit(0)
if mode == "!stderr-only":
    os.write(2, encode(reply))
    raise SystemExit(0)
if mode == "!stderr-noise":
    os.write(2, b"private VM diagnostic: \xff\x00\n")
if mode == "!raw-invalid":
    emit(b"\xff", 0)
if mode == "!duplicate":
    emit(b'{"valid":true,"valid":false,"failure":null,"message":null,"problems":[]}', 0)
if mode == "!trailing":
    emit(encode(reply) + b"{}", 0)
if mode == "!escaped-duplicate":
    emit(b'{"valid":true,"\\u0076alid":true,"failure":null,"message":null,"problems":[]}', 0)
if mode == "!deep-metadata":
    emit(b'{"valid":false,"failure":"invalidJson","message":"bad","problems":' +
         b"[" * 40 + b"0" + b"]" * 40 + b"}", 1)
if mode == "!unknown":
    reply["extra"] = 1
if mode == "!mismatch":
    code = 2
if mode == "!unknown-status":
    code = 5
if mode == "!signal":
    os.kill(os.getpid(), signal.SIGKILL)
if mode == "!no-response":
    raise SystemExit(0)
if mode in ("!bad-problem", "!fraction-problem", "!extra-problem", "!huge-offset"):
    code = 1
    reply = {"valid": False, "failure": "invalidJson", "message": "bad", "problems": [
        {"message": "bad", "startOffset": 0, "endOffset": 1, "line": 1, "column": 1}]}
    problem = reply["problems"][0]
    if mode == "!bad-problem":
        problem["line"] = True
    elif mode == "!fraction-problem":
        problem["column"] = 1.0
    elif mode == "!extra-problem":
        problem["extra"] = 1
    else:
        problem["endOffset"] = 2097153
if mode == "!bad-range":
    code = 1
    reply = {"valid": False, "failure": "invalidJson", "message": "bad", "problems": [
        {"message": "bad", "startOffset": 1, "endOffset": 0, "line": 1, "column": 1}]}
if mode == "!nul-diagnostic":
    code = 1
    reply = {"valid": False, "failure": "invalidJson", "message": "duplicate key: \0", "problems": [
        {"message": "duplicate key: \0", "startOffset": 0, "endOffset": 1, "line": 1, "column": 1}]}
if mode == "!invalid":
    code = 1
    reply = {"valid": False, "failure": "invalidJson", "message": "expected value", "problems": [
        {"message": "expected value", "startOffset": 0, "endOffset": 1, "line": 1, "column": 1}]}
if mode == "!unicode":
    code = 1
    message = "问题😀" * 1500
    reply = {"valid": False, "failure": "invalidJson", "message": message, "problems": [
        {"message": message, "startOffset": 0, "endOffset": 1, "line": 1, "column": 1}]}
if mode in ("!utf8", "!input", "!output", "!internal"):
    failures = {"!utf8": (2, "invalidUtf8", None), "!input": (3, "inputTooLarge", None),
                "!output": (4, "outputTooLarge", True), "!internal": (70, "internal", None)}
    code, failure, valid = failures[mode]
    reply = {"valid": valid, "failure": failure, "message": "fixed refusal", "problems": []}
if mode in ("!boundary-metadata", "!boundary-plus-one"):
    code = 70
    reply = {"valid": None, "failure": "internal", "message": "", "problems": []}
    size = 65536 if mode == "!boundary-metadata" else 65537
    reply["message"] = "x" * (size - len(encode(reply)))
payload = encode(reply)
if mode == "!whitespace-order":
    payload = b' { "problems" : [], "message" : null, "failure" : null, "valid" : true } '
if action == "format" and code == 0:
    target = output / "formatted-document.json"
    if mode == "!symlink":
        target.symlink_to(home / "fixture-pid")
    elif mode == "!hardlink":
        os.link(home / "fixture-pid", target)
    elif mode == "!directory":
        target.mkdir()
    elif mode == "!fifo":
        os.mkfifo(target, 0o600)
    elif mode == "!missing":
        pass
    else:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        with os.fdopen(fd, "wb") as stream:
            assert os.fstat(stream.fileno()).st_mode & 0o777 == 0o600
            if mode in ("!oversized-artifact", "!aggregate-limit"):
                stream.truncate(33554433 if mode == "!oversized-artifact" else 33554432)
            elif mode == "!aggregate-exact":
                stream.write(b'"' + b"x" * (33554432 - len(payload) - 2) + b'"')
            elif mode == "!invalid-artifact":
                stream.write(b"\xff")
            elif mode == "!empty-artifact":
                pass
            else:
                stream.write(b'{\n  "value": 1\n}')
        if mode == "!permissive-artifact":
            target.chmod(0o644)
    if mode == "!extra-artifact":
        (output / "extra.json").write_text("{}")
if action == "validate" and mode == "!unexpected-artifact":
    (output / "formatted-document.json").write_text("{}")
if mode == "!inject-diagnostics":
    (output / "json-diagnostics.json").write_bytes(b"do not overwrite")
if mode == "!diagnostics-symlink":
    (output / "json-diagnostics.json").symlink_to(home / "victim")
if mode == "!replace-private":
    output.rename(output.with_name(output.name + ".moved"))
    output.mkdir(mode=0o700)
if mode == "!replace-root":
    output.parent.rename(output.parent.with_name(output.parent.name + ".moved"))
    output.parent.mkdir(mode=0o700)
    output.mkdir(mode=0o700)
emit(payload, code)
'''


@unittest.skipUnless(CLOUD_LINUX, "Native driver execution is GitHub-hosted Linux only")
class JsonDriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # This branch is never entered locally. Keep all build/dependency/test
        # outputs under RUNNER_TEMP rather than in the source workspace.
        cls.build_temp = tempfile.TemporaryDirectory(
            prefix="qfli-json-driver-build-", dir=os.environ.get("RUNNER_TEMP")
        )
        cls.addClassCleanup(cls.build_temp.cleanup)
        build = Path(cls.build_temp.name)
        source = ROOT / "toolchain/android-runtime"
        for command in (
            ["cmake", "-S", str(source), "-B", str(build), "-DCMAKE_BUILD_TYPE=Release"],
            ["cmake", "--build", str(build), "--parallel", "2"],
            ["cmake", "--install", str(build), "--prefix", str(build / "installed")],
        ):
            result = subprocess.run(command, capture_output=True, text=True, timeout=900, check=False)
            if result.returncode:
                raise AssertionError(
                    f"Hosted driver build failed ({result.returncode}):\n"
                    f"{result.stdout[-12000:]}\n{result.stderr[-12000:]}"
                )
        cls.binary = build / "libqfli_toolchain.so"
        if not cls.binary.is_file():
            raise AssertionError("CMake did not produce the real native driver executable")
        # The installed member must be the built file itself, not a copy.
        installed = build / "installed" / "libqfli_toolchain.so"
        if not installed.is_file() or installed.read_bytes() != cls.binary.read_bytes():
            raise AssertionError("the installed driver is not the byte-identical built PIE")
        cls.assert_notice(build / "notices/PicoSHA2-LICENSE", build / "_deps/picosha2-src/LICENSE",
                          build / "installed/notices/PicoSHA2-LICENSE")
        cls.assert_notice(build / "notices/nlohmann-json-LICENSE.MIT", build / "_deps/nlohmann_json-src/LICENSE.MIT",
                          build / "installed/notices/nlohmann-json-LICENSE.MIT")

    @classmethod
    def assert_notice(cls, path: Path, upstream: Path, installed: Path) -> None:
        # Compare full bytes to the immutable fetched input and installed notice;
        # do not guess either upstream license from a sample/header's wording.
        payload = path.read_bytes()
        if len(payload) < 256 or b"copyright" not in payload.lower():
            raise AssertionError(f"Missing dependency notice: {path.name}")
        if payload != upstream.read_bytes() or payload != installed.read_bytes():
            raise AssertionError(f"Dependency notice differs from its pinned source: {path.name}")

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="qfli-json-driver-case-", dir=os.environ.get("RUNNER_TEMP"))
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.native = self.base / "native"
        self.project = self.base / "project"
        self.assets = self.base / "assets"
        self.session = self.base / "session"
        self.output = self.session / "output"
        for directory in (self.native, self.project, self.assets, self.session, self.output):
            directory.mkdir(mode=0o700)
        self.driver = self.native / "libqfli_toolchain.so"
        shutil.copyfile(self.binary, self.driver)
        self.driver.chmod(0o700)
        self.vm = self.native / "libqfli_dartvm.so"
        self.vm.write_text(f"#!{sys.executable}\n" + textwrap.dedent(FAKE_VM), encoding="utf-8")
        self.vm.chmod(0o700)
        for name in ("worker/toolchain/json_worker.dart", "worker/lib/json/json_toolchain_adapter.dart",
                     "worker/lib/json/json_workbench.dart"):
            path = self.assets / name
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.write_text("// fixed hosted fixture only\n", encoding="utf-8")
            path.chmod(0o600)
        (self.assets / "dart-sdk").mkdir(mode=0o700)
        self.source = self.project / "source.json"
        self.source.write_bytes(b'{"value":1}')
        self.source.chmod(0o600)
        self.request = {
            "protocol": PROTOCOL, "sessionId": SESSION, "action": "validate", "language": "json",
            "projectRoot": str(self.project), "entry": "source.json", "outputDir": str(self.output),
            "assetsRoot": str(self.assets), "timeoutMs": 1000, "stdinPresent": False,
            "argv": [], "options": {},
            "lease": {"packageName": "com.azurekiln.qfli.json.toolchain", "longVersionCode": "1",
                      "abi": COMPILED_ABI or "x86_64", "manifestSha256": "1" * 64},
        }
        self.request_path = self.session / "request.json"
        self.write_request()
        # The fixture's own metadata log; the driver never reads it.
        self.metadata_log = self.session / "fixture-metadata.json"
        self.metadata_log.write_bytes(b"")
        self.metadata_log.chmod(0o600)
        self.env = {"PATH": os.defpath, "HOME": str(self.session), "TMPDIR": str(self.session),
                    "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "QFLI_UNTRUSTED_OVERRIDE": "/bad"}

    def write_request(self, raw: bytes | None = None) -> None:
        self.request_path.write_bytes(raw if raw is not None else json.dumps(self.request).encode())
        self.request_path.chmod(0o600)

    def require_admitted(self) -> None:
        """Admitted-path rows need a host architecture the driver compiles."""
        if COMPILED_ABI is None:
            self.skipTest(f"no driver ABI maps the host architecture {platform.machine()}")

    def launch(self, *, stdin: bytes = b"", path: Path | None = None, timeout: float = 8) -> subprocess.CompletedProcess:
        """Run the real executable. Its compiled ABI decides admission."""
        return subprocess.run(
            [str(self.driver), "--qfli-request", str(path or self.request_path)], input=stdin,
            cwd=self.project, env=self.env, capture_output=True, timeout=timeout, check=False,
        )

    def events(self, result: subprocess.CompletedProcess, *, terminal: bool = True) -> list[dict]:
        self.assertEqual(result.stderr, b"")
        self.assertTrue(result.stdout.endswith(b"\n"), result.stdout[-200:])
        frames = result.stdout.splitlines(keepends=True)
        self.assertTrue(all(len(frame) <= 65536 for frame in frames))
        values = [json.loads(frame.decode("utf-8", errors="strict")) for frame in frames]
        self.assertEqual(values[0]["event"], "accepted")
        self.assertEqual(values[0]["lease"], self.request["lease"])
        self.assertLessEqual(len(frames), 8192)
        self.assertLessEqual(len(result.stdout), 1048576)
        for index, value in enumerate(values, 1):
            self.assertEqual(value["protocol"], PROTOCOL)
            self.assertEqual(value["sessionId"], SESSION)
            self.assertEqual(value["seq"], index)
            self.assertIn(value["event"], {"accepted", "stdout", "stderr", "artifact", "done", "error"})
            extra = {"accepted": {"lease"}, "stdout": {"text"}, "stderr": {"text"},
                     "artifact": {"artifact"}, "done": {"exitCode", "outputTruncated"},
                     "error": {"code", "text", "exitCode", "outputTruncated"}}[value["event"]]
            self.assertEqual(set(value), {"protocol", "sessionId", "seq", "event"} | extra)
            if value["event"] in {"stdout", "stderr"}:
                self.assertLessEqual(len(value["text"].encode("utf-8")), 4096)
        # A document action evaluates no user code: section 6.3's stdout/stderr
        # events carry program output and the driver publishes none of it.
        self.assertFalse(any(value["event"] in {"stdout", "stderr"} for value in values))
        ends = [value for value in values if value["event"] in {"done", "error"}]
        if terminal:
            self.assertEqual(len(ends), 1)
            self.assertIs(values[-1], ends[0])
            self.assertEqual(ends[0]["exitCode"], result.returncode)
            self.assertFalse(ends[0]["outputTruncated"])
        return values

    def assert_success(self, result: subprocess.CompletedProcess) -> None:
        """A correlated run ends with a zero `done` terminal."""
        values = self.events(result)
        self.assertEqual(values[-1]["event"], "done")
        self.assertEqual(result.returncode, 0)

    def rejected(self, result: subprocess.CompletedProcess) -> None:
        """The fixed pre-accept tuple: exit 2, no stdout, one diagnostic, nothing written."""
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr, REJECTION)
        self.assertLessEqual(len(result.stderr), 4096)
        self.assertEqual(list(self.output.iterdir()), [])

    def correlated(self, result: subprocess.CompletedProcess, code: str) -> list[dict]:
        values = self.events(result)
        self.assertEqual(values[-1]["event"], "error")
        self.assertEqual(values[-1]["code"], code)
        return values

    def reset_output(self) -> None:
        """Reset fixture-owned case state only, never the source snapshot."""
        shutil.rmtree(self.output)
        self.output.mkdir(mode=0o700)
        self.metadata_log.write_bytes(b"")

    def artifact_bytes(self, values: list[dict], identifier: str) -> bytes:
        artifacts = [value["artifact"] for value in values if value["event"] == "artifact"]
        self.assertLessEqual(len(artifacts), 64)
        self.assertLessEqual(sum(artifact["size"] for artifact in artifacts), 33554432)
        matches = [artifact for artifact in artifacts if artifact["id"] == identifier]
        self.assertEqual(len(matches), 1, artifacts)
        artifact = matches[0]
        self.assertEqual(set(artifact), {"id", "path", "type", "size", "sha256", "abi", "runMode"})
        self.assertIsNotNone(IDENTIFIER.fullmatch(artifact["id"]))
        expected_type = "diagnostics" if identifier == "json-diagnostics" else "formatted-document"
        self.assertEqual(artifact["type"], expected_type)
        self.assertEqual((artifact["abi"], artifact["runMode"]), ("none", "none"))
        self.assertIsNotNone(re.fullmatch(r"json-[0-9a-f]{32}/" + re.escape(identifier) + r"\.json", artifact["path"]))
        path = self.output / artifact["path"]
        self.assertTrue(path.resolve().is_relative_to(self.output))
        self.assertTrue(path.is_file())
        self.assertFalse(path.is_symlink())
        self.assertEqual(path.stat().st_uid, os.geteuid())
        self.assertEqual(path.stat().st_nlink, 1)
        self.assertEqual(path.stat().st_mode & 0o7777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o7777, 0o700)
        data = path.read_bytes()
        self.assertEqual(artifact["size"], len(data))
        self.assertEqual(artifact["sha256"], hashlib.sha256(data).hexdigest())
        return data

    def metadata(self, values: list[dict]) -> dict:
        """Read delivered semantic bytes, not a test-only side channel."""
        data = self.artifact_bytes(values, "json-diagnostics")
        self.assertLessEqual(len(data), 65536)
        self.assertEqual(data, self.metadata_log.read_bytes())
        self.assertFalse(data.endswith(b"\n"))
        value = json.loads(data.decode("utf-8", errors="strict"))
        self.assertEqual(set(value), {"valid", "failure", "message", "problems"})
        return value

    # Pre-accept rows hold on every build. Admitted rows follow them.
    def test_preaccept_malformed_closed_envelopes(self) -> None:
        original = copy.deepcopy(self.request)
        cases = [b"{", b"\xff", b"[]", b"null", b"{} " + b"x", b"x" * 65537, b"\xef\xbb\xbf{}"]
        for field in ("protocol", "sessionId", "lease"):
            value = copy.deepcopy(original)
            del value[field]
            cases.append(json.dumps(value).encode())
        for field, bad in (("protocol", "wrong"), ("sessionId", "a" * 31),
                           ("sessionId", "A" * 32), ("sessionId", "g" * 32),
                           ("lease", {}), ("extra", 1)):
            value = copy.deepcopy(original)
            value[field] = bad
            cases.append(json.dumps(value).encode())
        base = json.dumps(original, separators=(",", ":"))
        cases.append((base[:-1] + ',"sessionId":"' + SESSION + '"}').encode())
        cases.append((base[:-1] + ',"session\\u0049d":"' + SESSION + '"}').encode())
        cases.append(base.replace('"sessionId":"' + SESSION + '"', '"sessionId":"\\ud800"').encode())
        cases.append(base.replace('"options":{}', '"options":' + '[' * 40 + '0' + ']' * 40).encode())
        for raw in cases:
            with self.subTest(raw=raw[:80]):
                self.write_request(raw)
                self.rejected(self.launch())

    def test_preaccept_closed_lease_and_scalar_types(self) -> None:
        good = copy.deepcopy(self.request["lease"])
        for field, bad in (("packageName", "bad/name"), ("packageName", ".bad"),
                           ("packageName", "com..azurekiln"), ("packageName", 1),
                           ("longVersionCode", 1), ("longVersionCode", "01"),
                           ("longVersionCode", "0"), ("longVersionCode", "+1"),
                           ("longVersionCode", "-1"), ("longVersionCode", " 1"),
                           ("longVersionCode", "1 "), ("longVersionCode", "1.0"),
                           ("longVersionCode", "1e3"), ("longVersionCode", ""),
                           ("longVersionCode", "9223372036854775808"), ("abi", "armeabi-v7a"),
                           ("abi", "ARM64-V8A"), ("abi", "none"),
                           ("manifestSha256", "A" * 64), ("extra", "bad")):
            with self.subTest(field=field, bad=bad):
                self.request["lease"] = dict(good, **{field: bad})
                self.write_request()
                self.rejected(self.launch())
        # The same closed fields admit the exact compiled ABI and a positive
        # decimal version, so the rows above fail on their own token.
        self.assertTrue(COMPILED_ABI is not None)
        self.request["lease"] = dict(good, abi=COMPILED_ABI, longVersionCode="9223372036854775807")
        self.write_request()
        self.assert_success(self.launch())

    def test_a46_decoded_package_name_boundaries_and_exact_echo(self) -> None:
        self.require_admitted()
        # A 221-byte first segment is deliberate: there is no DNS-label or
        # Java-identifier keyword rule and no separate per-segment ceiling.
        accepted = ("a.b", "A.B", "A_0.B_9", "class.int", "A" * 221 + ".b",
                    "com.other.Valid_toolchain", "com.azurekiln.qflistudio")
        for name in accepted:
            with self.subTest(name=name):
                self.reset_output()
                self.request["lease"]["packageName"] = name
                self.write_request()
                result = self.launch()
                values = self.events(result)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(values[0]["lease"]["packageName"], name)
                self.assertTrue(self.metadata(values)["valid"])
        self.assertEqual(len(accepted[0].encode("utf-8")), 3)
        self.assertEqual(len(accepted[4].encode("utf-8")), 223)

    def test_a46_invalid_package_name_is_fixed_preaccept_rejection(self) -> None:
        self.require_admitted()
        rejected = ("", "a", "ab", "android", "singleSegment", "A" * 222 + ".b",
                    "1a.b", "a.2b", "_a.b", "a._b", ".a.b", "a..b", "a.b.",
                    "a.b\n", "a.b\r", "a.b\t", "a.\0b", "a.\x1fb", "a.\x7fb",
                    " a.b", "a.b ", "a.b/c", "a.b\\c", "a.b:c", 'a.b"c', "a.b-c",
                    "a.b+c", "a.b$c", "a.b%63", "a.é", "中.a", "a.ｂ", None, True, 1)
        self.assertEqual(len(rejected[5].encode("utf-8")), 224)
        for name in rejected:
            with self.subTest(name=name):
                self.request["lease"]["packageName"] = name
                self.write_request()
                self.rejected(self.launch())
                self.assertFalse((self.session / "fixture-pid").exists())
        del self.request["lease"]["packageName"]
        self.write_request()
        self.rejected(self.launch())

    def test_a46_json_escaped_ascii_is_decoded_before_grammar_and_byte_count(self) -> None:
        self.require_admitted()
        names = ((r"\u0041\u005f\u0030\u002e\u0042\u005f\u0039", "A_0.B_9"),
                 (r"\u0041" * 221 + r"\u002e\u0062", "A" * 221 + ".b"))
        for escaped, decoded in names:
            with self.subTest(decoded=decoded):
                self.reset_output()
                self.request["lease"]["packageName"] = decoded
                raw = json.dumps(self.request, separators=(",", ":")).encode()
                token = b'"packageName":' + json.dumps(decoded).encode()
                replacement = b'"packageName":"' + escaped.encode("ascii") + b'"'
                self.assertIn(token, raw)
                self.write_request(raw.replace(token, replacement))
                result = self.launch()
                values = self.events(result)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(values[0]["lease"]["packageName"], decoded)
                self.assertTrue(self.metadata(values)["valid"])

    def test_a46_different_valid_package_echo_precedes_semantic_failure(self) -> None:
        self.require_admitted()
        # The portable request has no selected-package source. Equality belongs
        # to Next prelaunch/accepted checks, not a driver hardcoded allowlist.
        self.request["lease"]["packageName"] = "Other_1.Package_2"
        self.request["action"] = "run"
        self.write_request()
        values = self.correlated(self.launch(), "unsupported_action")
        self.assertEqual(values[0]["lease"]["packageName"], "Other_1.Package_2")
        self.assertEqual([value["event"] for value in values], ["accepted", "error"])
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertFalse((self.session / "fixture-pid").exists())

    def test_preaccept_lease_abi_must_equal_compiled_abi(self) -> None:
        """A44: a supported ABI that is not this driver's compiled ABI is invalid."""
        self.assertTrue(COMPILED_ABI is not None, "hosted runners are a supported architecture")
        good = copy.deepcopy(self.request["lease"])
        for abi in ("arm64-v8a", "x86_64"):
            with self.subTest(abi=abi):
                self.reset_output()
                self.request["lease"] = dict(good, abi=abi)
                self.write_request()
                result = self.launch()
                if abi == COMPILED_ABI:
                    self.assert_success(result)
                else:
                    self.rejected(result)

    def test_preaccept_lease_version_string_is_closed(self) -> None:
        """Amendment 2: the lease longVersionCode is a positive signed-64-bit decimal."""
        good = copy.deepcopy(self.request["lease"])
        for accepted in ("1", "9", "9223372036854775807"):
            with self.subTest(accepted=accepted):
                self.reset_output()
                self.request["lease"] = dict(good, longVersionCode=accepted)
                self.write_request()
                # An admitted lease stays admitted, so an invalid sessionId still
                # rejects pre-accept and the canonical one correlates.
                self.request["sessionId"] = "g" * 32
                self.write_request()
                self.rejected(self.launch())
                self.request["sessionId"] = SESSION
                self.write_request()
                self.assert_success(self.launch())
        for rejected in ("0", "00", "01", "+1", "-1", " 1", "1 ", "1.0", "1e3", "",
                         "9223372036854775808", "9" * 20):
            with self.subTest(rejected=rejected):
                self.reset_output()
                self.request["lease"] = dict(good, longVersionCode=rejected)
                self.write_request()
                self.rejected(self.launch())

    def test_request_file_permissions_symlink_hardlink_fifo(self) -> None:
        self.request_path.chmod(0o644)
        self.rejected(self.launch())
        self.request_path.chmod(0o600)
        alias = self.session / "alias.json"
        alias.symlink_to(self.request_path)
        self.rejected(self.launch(path=alias))
        alias.unlink()
        os.link(self.request_path, alias)
        self.rejected(self.launch())
        alias.unlink()
        fifo = self.session / "request-fifo"
        os.mkfifo(fifo, 0o600)
        self.rejected(self.launch(path=fifo))

    def test_preaccept_symlink_request_parent_and_nonprivate_parent(self) -> None:
        # A symlinked parent refuses traversal before the file is opened; the
        # same request still correlates through its canonical directory.
        self.assert_success(self.launch())
        self.reset_output()
        alias = self.base / "session-alias"
        alias.symlink_to(self.session, target_is_directory=True)
        self.rejected(self.launch(path=alias / "request.json"))
        # A group/world-reachable session directory is pre-accept unsafe.
        self.session.chmod(0o755)
        self.rejected(self.launch())
        self.session.chmod(0o700)
        self.assert_success(self.launch())

    def test_preaccept_argument_forms(self) -> None:
        for arguments in ([], ["--qfli-request"], ["--qfli-req", str(self.request_path)],
                          ["--qfli-request", str(self.request_path), "extra"],
                          ["--qfli-request", "relative/request.json"],
                          ["--qfli-request", "/"]):
            with self.subTest(arguments=arguments):
                result = subprocess.run([str(self.driver), *arguments], input=b"",
                                        cwd=self.project, env=self.env, capture_output=True,
                                        timeout=8, check=False)
                self.rejected(result)

    def test_preaccept_artifact_id_token_rule(self) -> None:
        """A45: the decoded id is 1..64 visible ASCII characters, exactly."""
        self.assertTrue(IDENTIFIER.fullmatch("formatted-document"))
        self.assertTrue(IDENTIFIER.fullmatch("json-diagnostics"))
        for rejected in ("", " ", " a", "a ", "a b", "a\tb", "a\nb", "a\x00b", "a\x7fb",
                         "é", "中", "a" * 65):
            with self.subTest(rejected=rejected):
                self.assertIsNone(IDENTIFIER.fullmatch(rejected))
        for accepted in ("!", "~", "/", "\\", ":", '"', "a" * 64, "\\" * 64):
            with self.subTest(accepted=accepted):
                self.assertIsNotNone(IDENTIFIER.fullmatch(accepted))

    # Admitted rows. Each one needs a host architecture the driver compiles,
    # which the true compiled-ABI check gives on the hosted x86_64 runner.

    def test_success_is_correlated_and_source_immutable(self) -> None:
        self.require_admitted()
        source = self.source.read_bytes()
        values = self.events(self.launch())
        self.assertEqual(values[-1]["exitCode"], 0)
        self.assertTrue(self.metadata(values)["valid"])
        self.assertEqual([value["event"] for value in values], ["accepted", "artifact", "done"])
        self.assertEqual(self.source.read_bytes(), source)

    def test_format_artifact_descriptor_and_opaque_id(self) -> None:
        self.require_admitted()
        source = self.source.read_bytes()
        self.request["action"] = "format"
        self.write_request()
        values = self.events(self.launch())
        self.assertEqual([value["event"] for value in values], ["accepted", "artifact", "artifact", "done"])
        self.assertTrue(self.metadata(values)["valid"])
        self.assertEqual(self.artifact_bytes(values, "formatted-document"), b'{\n  "value": 1\n}')
        self.assertEqual(self.source.read_bytes(), source)

    def test_read_only_snapshot_has_no_writes(self) -> None:
        self.require_admitted()
        self.source.chmod(0o400)
        self.project.chmod(0o500)
        before = self.source.stat()
        original = self.source.read_bytes()
        try:
            self.request["action"] = "format"
            self.write_request()
            result = self.launch()
            self.assert_success(result)
            values = self.events(result)
            self.assertTrue(self.metadata(values)["valid"])
            self.assertEqual(self.source.read_bytes(), original)
            after = self.source.stat()
            self.assertEqual((before.st_ino, before.st_size, before.st_mode, before.st_mtime_ns, before.st_ctime_ns),
                             (after.st_ino, after.st_size, after.st_mode, after.st_mtime_ns, after.st_ctime_ns))
            self.assertEqual(list(self.project.iterdir()), [self.source])
        finally:
            self.project.chmod(0o700)
            self.source.chmod(0o600)

    def test_absolute_request_directory_paths_require_canonical_spelling(self) -> None:
        self.require_admitted()
        nested = self.project / "nested"
        nested.mkdir(mode=0o700)
        self.request["projectRoot"] = str(nested) + "/.."
        self.write_request()
        self.correlated(self.launch(), "bad_request")
        self.assertEqual(list(self.output.iterdir()), [])
        self.request["projectRoot"] = str(self.base)
        self.write_request()
        # Even canonical spelling cannot impersonate another cwd by string.
        self.correlated(self.launch(), "bad_request")
        self.request["projectRoot"] = str(self.project)
        self.write_request()
        self.assert_success(self.launch())

    def test_semantic_fields_are_rejected_only_after_acceptance(self) -> None:
        self.require_admitted()
        original = copy.deepcopy(self.request)
        cases = [("action", "run", "unsupported_action"), ("language", "dart", "unsupported_language"),
                 ("action", None, "bad_request"), ("timeoutMs", True, "bad_request"),
                 ("timeoutMs", 999, "bad_request"), ("timeoutMs", 120001, "bad_request"),
                 ("timeoutMs", 1000.0, "bad_request"), ("stdinPresent", True, "bad_request"),
                 ("stdinPresent", 0, "bad_request"), ("argv", ["--bad"], "bad_request"),
                 ("argv", {}, "bad_request"), ("options", {"executable": "/bin/false"}, "bad_request"),
                 ("options", [], "bad_request")]
        for field, bad, code in cases:
            with self.subTest(field=field, bad=bad):
                self.request = dict(original, **{field: bad})
                self.write_request()
                self.correlated(self.launch(), code)
                self.assertEqual(list(self.output.iterdir()), [])

        for field in ("action", "language", "projectRoot", "entry", "outputDir", "assetsRoot",
                      "timeoutMs", "stdinPresent", "argv"):
            with self.subTest(missing=field):
                self.request = copy.deepcopy(original)
                del self.request[field]
                self.write_request()
                self.correlated(self.launch(), "bad_request")
                self.assertEqual(list(self.output.iterdir()), [])

    def test_fractional_and_exponent_numbers_are_semantic(self) -> None:
        self.require_admitted()
        base = json.dumps(self.request, separators=(",", ":")).encode()
        for token in (b"1000.0", b"1000.5", b"1e3", b"1E3", b"10e2", b"0.1e4"):
            with self.subTest(token=token):
                raw = base.replace(b'"timeoutMs":1000', b'"timeoutMs":' + token)
                self.assertNotEqual(raw, base)
                self.write_request(raw)
                self.correlated(self.launch(), "bad_request")
                self.assertEqual(list(self.output.iterdir()), [])

    def test_escaped_nul_in_semantic_strings_is_correlated(self) -> None:
        self.require_admitted()
        for entry in ("source\0.json", "\0source.json", "source.json\0"):
            with self.subTest(entry=entry):
                self.request["entry"] = entry
                self.write_request()
                self.assertIn(b"\\u0000", self.request_path.read_bytes())
                self.correlated(self.launch(), "bad_request")
                self.assertEqual(list(self.output.iterdir()), [])

    def test_options_absent_is_allowed(self) -> None:
        self.require_admitted()
        del self.request["options"]
        self.write_request()
        self.assertEqual(self.events(self.launch())[-1]["exitCode"], 0)

    def test_stdin_none_rejects_one_byte_before_vm_or_output(self) -> None:
        self.require_admitted()
        self.correlated(self.launch(stdin=b"\0"), "bad_request")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_stdin_must_close_before_deadline(self) -> None:
        self.require_admitted()
        process = subprocess.Popen([str(self.driver), "--qfli-request", str(self.request_path)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   cwd=self.project, env=self.env)
        try:
            self.assertEqual(process.wait(timeout=5), 124)
            stdout = process.stdout.read()
            stderr = process.stderr.read()
            self.correlated(subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr), "timeout")
            self.assertEqual(list(self.output.iterdir()), [])
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdin.close()
            process.stdout.close()
            process.stderr.close()

    def test_project_entry_path_refusals(self) -> None:
        self.require_admitted()
        for entry in ("../source.json", "/source.json", "a//b.json", "./source.json", "a\\b.json",
                      "x\0.json", "a:b.json", "a\tb.json", "a\rb.json", "a\nb.json", "a\x7fb.json",
                      "/sdcard/source.json", "..", "."):
            with self.subTest(entry=entry):
                self.request["entry"] = entry
                self.write_request()
                self.correlated(self.launch(), "bad_request")
        self.request["entry"] = "linked.json"
        (self.project / "linked.json").symlink_to(self.source)
        self.write_request()
        self.correlated(self.launch(), "bad_request")
        self.request["entry"] = "source.json"
        self.write_request()
        self.assertEqual(self.events(self.launch())[0]["lease"], self.request["lease"])

    def test_symlink_intermediate_entry_and_project_root(self) -> None:
        self.require_admitted()
        (self.project / "linked").symlink_to(self.base, target_is_directory=True)
        self.request["entry"] = "linked/project/source.json"
        self.write_request()
        self.correlated(self.launch(), "bad_request")
        self.request["entry"] = "source.json"
        (self.base / "project-alias").symlink_to(self.project, target_is_directory=True)
        self.request["projectRoot"] = str(self.base / "project-alias")
        self.write_request()
        self.correlated(self.launch(), "bad_request")
        self.request["projectRoot"] = str(self.project)
        self.write_request()
        self.assert_success(self.launch())

    def test_fifo_source_never_blocks(self) -> None:
        self.require_admitted()
        self.source.unlink()
        os.mkfifo(self.source, 0o600)
        self.correlated(self.launch(timeout=4), "bad_request")

    def test_source_byte_cap_precedes_vm_and_publishes_one_terminal(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"\xff" + b"x" * 2097152)
        result = self.launch()
        values = self.correlated(result, "payload_too_large")
        self.assertEqual(result.returncode, 3)
        # The native cap runs before the VM; the driver supplies exactly the
        # frozen worker's bounded inputTooLarge bytes for semantic parity.
        self.assertEqual([value["event"] for value in values], ["accepted", "artifact", "error"])
        self.assertEqual(self.artifact_bytes(values, "json-diagnostics"),
                         b'{"valid":null,"failure":"inputTooLarge","message":"Input exceeds the 2 MiB UTF-8 byte limit.","problems":[]}')
        self.assertEqual(self.metadata_log.read_bytes(), b"")
        self.assertFalse((self.session / "fixture-pid").exists())

    def test_exact_source_byte_cap_reaches_worker(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"x" * 2097152)
        self.assertEqual(self.events(self.launch())[-1]["exitCode"], 0)

    def test_private_failure_metadata_keeps_its_terminal(self) -> None:
        self.require_admitted()
        cases = [(b"!utf8", 2, "invalidUtf8", "bad_request"),
                 (b"!input", 3, "inputTooLarge", "payload_too_large"),
                 (b"!output", 4, "outputTooLarge", "output_limit"),
                 (b"!internal", 70, "internal", "internal")]
        for source, status, failure, public in cases:
            for action in ("validate", "format"):
                with self.subTest(failure=failure, action=action):
                    self.reset_output()
                    self.source.write_bytes(source)
                    self.request["action"] = action
                    self.write_request()
                    result = self.launch()
                    values = self.correlated(result, public)
                    self.assertEqual(result.returncode, status)
                    self.assertEqual(self.metadata(values)["failure"], failure)
                    self.assertEqual([value["event"] for value in values], ["accepted", "artifact", "error"])
                    self.assertEqual([value["artifact"]["id"] for value in values if value["event"] == "artifact"],
                                     ["json-diagnostics"])

    def test_invalid_json_is_done_one_with_exact_ranges(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!invalid")
        for action in ("validate", "format"):
            with self.subTest(action=action):
                self.reset_output()
                self.request["action"] = action
                self.write_request()
                result = self.launch()
                values = self.events(result)
                self.assertEqual(result.returncode, 1)
                self.assertEqual([value["event"] for value in values], ["accepted", "artifact", "done"])
                self.assertEqual(self.metadata(values)["problems"][0], {
                    "message": "expected value", "startOffset": 0, "endOffset": 1, "line": 1, "column": 1,
                })

    def test_semantic_diagnostics_preserve_decoded_nul(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!nul-diagnostic")
        result = self.launch()
        values = self.events(result)
        semantic = self.metadata(values)
        self.assertEqual(semantic["message"], "duplicate key: \0")
        self.assertEqual(semantic["problems"][0]["message"], "duplicate key: \0")
        # Decoded NUL survives the semantic artifact, not public program text.
        self.assertEqual([value["event"] for value in values], ["accepted", "artifact", "done"])
        self.assertNotIn(b"duplicate key", result.stdout)

    def test_unicode_metadata_is_never_published_as_program_text(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!unicode")
        result = self.launch()
        values = self.events(result)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.metadata(values)["message"], "问题😀" * 1500)
        self.assertEqual([value["event"] for value in values], ["accepted", "artifact", "done"])
        self.assertNotIn("问题", result.stdout.decode("utf-8"))
        self.assertNotIn(b'"valid"', result.stdout)

    def test_exact_semantic_bytes_are_not_reserialized(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!whitespace-order")
        result = self.launch()
        values = self.events(result)
        self.assertTrue(self.metadata(values)["valid"])
        self.assertEqual(self.artifact_bytes(values, "json-diagnostics"),
                         b' { "problems" : [], "message" : null, "failure" : null, "valid" : true } ')
        self.assertNotIn(b'"valid"', result.stdout)

    def test_complete_semantic_response_byte_boundary(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!boundary-metadata")
        result = self.launch()
        values = self.correlated(result, "internal")
        self.assertEqual(result.returncode, 70)
        self.assertEqual(self.metadata(values)["failure"], "internal")
        self.assertEqual(len(self.artifact_bytes(values, "json-diagnostics")), 65536)
        self.reset_output()
        self.source.write_bytes(b"!boundary-plus-one")
        result = self.launch()
        values = self.correlated(result, "output_limit")
        self.assertEqual(result.returncode, 4)
        self.assertFalse(any(value["event"] == "artifact" for value in values))
        self.assertEqual(list(self.output.rglob("json-diagnostics.json")), [])

    def test_child_stderr_noise_is_not_semantic_or_public_output(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!stderr-noise")
        result = self.launch()
        values = self.events(result)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(self.metadata(values)["valid"])
        self.assertNotIn(b"private VM diagnostic", result.stdout)

    def test_malformed_private_protocol_never_becomes_success(self) -> None:
        self.require_admitted()
        for source in (b"!raw-invalid", b"!duplicate", b"!escaped-duplicate", b"!unknown", b"!mismatch",
                       b"!bad-problem", b"!fraction-problem", b"!extra-problem", b"!huge-offset", b"!deep-metadata",
                       b"!bad-range", b"!no-response", b"!trailing", b"!stderr-only", b"!unknown-status"):
            with self.subTest(source=source):
                self.reset_output()
                self.source.write_bytes(source)
                result = self.launch()
                values = self.correlated(result, "protocol_error")
                self.assertEqual(result.returncode, 70)
                self.assertFalse(any(value["event"] == "artifact" for value in values))
                self.assertEqual(list(self.output.rglob("json-diagnostics.json")), [])
        self.reset_output()
        self.source.write_bytes(b"!signal")
        result = self.launch()
        self.correlated(result, "internal")
        self.assertEqual(result.returncode, 70)

    def test_vm_output_overflow_is_drained_without_raw_log_copy(self) -> None:
        self.require_admitted()
        for source in (b"!overflow", b"!stderr"):
            with self.subTest(source=source):
                if any(self.output.iterdir()):
                    shutil.rmtree(self.output)
                    self.output.mkdir(mode=0o700)
                self.source.write_bytes(source)
                result = self.launch()
                self.correlated(result, "output_limit")
                self.assertLess(len(result.stdout), 4096)

    def test_unsafe_or_missing_artifact_is_not_delivered(self) -> None:
        self.require_admitted()
        self.request["action"] = "format"
        self.write_request()
        for source in (b"!symlink", b"!hardlink", b"!directory", b"!fifo", b"!missing", b"!permissive-artifact",
                       b"!invalid-artifact", b"!empty-artifact", b"!oversized-artifact", b"!extra-artifact"):
            with self.subTest(source=source):
                if any(self.output.iterdir()):
                    shutil.rmtree(self.output)
                    self.output.mkdir(mode=0o700)
                self.source.write_bytes(source)
                result = self.launch()
                values = self.events(result)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(v["event"] == "artifact" for v in values))
        # The same format request still delivers once the worker writes a safe file.
        if any(self.output.iterdir()):
            shutil.rmtree(self.output)
            self.output.mkdir(mode=0o700)
        self.source.write_bytes(b'{"value":1}')
        self.assertTrue(any(v["event"] == "artifact" for v in self.events(self.launch())))

    def test_aggregate_artifact_quota_includes_diagnostics(self) -> None:
        self.require_admitted()
        self.request.update(action="format", timeoutMs=20000)
        self.write_request()
        self.source.write_bytes(b"!aggregate-limit")
        result = self.launch(timeout=25)
        values = self.correlated(result, "output_limit")
        self.assertEqual(result.returncode, 4)
        self.assertFalse(any(value["event"] == "artifact" for value in values))
        self.reset_output()
        self.source.write_bytes(b"!aggregate-exact")
        result = self.launch(timeout=25)
        values = self.events(result)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(self.metadata(values)["valid"])
        document = self.artifact_bytes(values, "formatted-document")
        self.assertEqual(document[:1] + document[-1:], b'""')
        artifacts = [value["artifact"] for value in values if value["event"] == "artifact"]
        self.assertEqual(sum(artifact["size"] for artifact in artifacts), 33554432)

    def test_diagnostics_entry_is_never_overwritten_or_followed(self) -> None:
        self.require_admitted()
        victim = self.session / "victim"
        victim.write_bytes(b"keep original")
        for mode in (b"!inject-diagnostics", b"!diagnostics-symlink"):
            with self.subTest(mode=mode):
                self.reset_output()
                self.source.write_bytes(mode)
                values = self.correlated(self.launch(), "protocol_error")
                self.assertFalse(any(value["event"] == "artifact" for value in values))
                self.assertEqual(victim.read_bytes(), b"keep original")
                if mode == b"!inject-diagnostics":
                    path = next(self.output.rglob("json-diagnostics.json"))
                    self.assertEqual(path.read_bytes(), b"do not overwrite")

    def test_replaced_output_handles_cannot_deliver_artifacts(self) -> None:
        self.require_admitted()
        for mode in (b"!replace-private", b"!replace-root"):
            with self.subTest(mode=mode):
                self.reset_output()
                self.source.write_bytes(mode)
                result = self.launch()
                values = self.correlated(result, "payload_integrity")
                self.assertEqual(result.returncode, 70)
                self.assertFalse(any(value["event"] == "artifact" for value in values))
                self.assertEqual(list(self.output.rglob("json-diagnostics.json")), [])

    def test_output_must_not_write_inside_source_or_assets(self) -> None:
        self.require_admitted()
        for ancestor in (self.project, self.assets):
            with self.subTest(ancestor=ancestor):
                target = ancestor / "reserved-output"
                target.mkdir(mode=0o700)
                self.request["outputDir"] = str(target)
                self.write_request()
                self.correlated(self.launch(), "bad_request")
                self.assertEqual(list(target.iterdir()), [])
                self.assertFalse((self.session / "fixture-pid").exists())

    def test_validate_rejects_worker_document_artifact(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!unexpected-artifact")
        self.correlated(self.launch(), "protocol_error")

    def test_runtime_cannot_be_selected_by_caller_environment(self) -> None:
        self.require_admitted()
        self.env["DART_SDK"] = "/untrusted"
        self.env["QFLI_DART_SDK"] = "/untrusted"
        self.env["LD_LIBRARY_PATH"] = "/untrusted"
        values = self.events(self.launch())
        self.assertEqual(values[-1]["exitCode"], 0)
        self.assertEqual(self.metadata(values)["valid"], True)

    def test_missing_or_symlink_runtime_is_unavailable(self) -> None:
        self.require_admitted()
        self.vm.unlink()
        self.correlated(self.launch(), "toolchain_unavailable")
        self.vm.symlink_to(sys.executable)
        self.correlated(self.launch(), "toolchain_unavailable")
        self.vm.unlink()
        self.vm.write_text(f"#!{sys.executable}\n" + textwrap.dedent(FAKE_VM), encoding="utf-8")
        self.vm.chmod(0o700)
        self.assert_success(self.launch())

    def test_worker_link_is_not_followed(self) -> None:
        self.require_admitted()
        worker = self.assets / "worker/toolchain/json_worker.dart"
        worker.unlink()
        worker.symlink_to(self.source)
        self.correlated(self.launch(), "bad_request")
        worker.unlink()
        worker.write_text("// fixed hosted fixture only\n", encoding="utf-8")
        worker.chmod(0o600)
        self.assert_success(self.launch())

    def test_output_must_be_private_empty_owned_directory(self) -> None:
        self.require_admitted()
        (self.output / "existing").write_text("do not overwrite")
        self.correlated(self.launch(), "bad_request")
        self.assertEqual((self.output / "existing").read_text(), "do not overwrite")
        (self.output / "existing").unlink()
        self.output.chmod(0o755)
        self.correlated(self.launch(), "bad_request")
        self.output.chmod(0o700)
        self.assert_success(self.launch())

    def test_deadline_kills_and_reaps_term_ignoring_vm(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!wait")
        result = self.launch(timeout=7)
        self.correlated(result, "timeout")
        self.assertEqual(result.returncode, 124)
        pid = int((self.session / "fixture-pid").read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_sigterm_reaps_vm_before_cancelled_130(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!term")
        self.request["timeoutMs"] = 10000
        self.write_request()
        process = subprocess.Popen([str(self.driver), "--qfli-request", str(self.request_path)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   cwd=self.project, env=self.env)
        try:
            process.stdin.close()
            process.stdin = None
            deadline = time.monotonic() + 5
            while not (self.session / "fixture-pid").exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue((self.session / "fixture-pid").exists())
            pid = int((self.session / "fixture-pid").read_text())
            process.send_signal(signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=5)
            result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
            self.correlated(result, "cancelled")
            self.assertEqual(result.returncode, 130)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            for stream in (process.stdout, process.stderr):
                stream.close()

    def test_cancelled_complete_metadata_never_creates_diagnostics(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!cancel-metadata")
        self.request["timeoutMs"] = 10000
        self.write_request()
        process = subprocess.Popen([str(self.driver), "--qfli-request", str(self.request_path)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   cwd=self.project, env=self.env)
        try:
            process.stdin.close()
            process.stdin = None
            deadline = time.monotonic() + 5
            while not self.metadata_log.read_bytes() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(json.loads(self.metadata_log.read_bytes())["valid"])
            pid = int((self.session / "fixture-pid").read_text())
            process.send_signal(signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=5)
            result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
            values = self.correlated(result, "cancelled")
            self.assertEqual(result.returncode, 130)
            self.assertFalse(any(value["event"] == "artifact" for value in values))
            self.assertEqual(list(self.output.rglob("json-diagnostics.json")), [])
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            for stream in (process.stdout, process.stderr):
                stream.close()

    def test_unconfirmed_descendant_pipe_cleanup_has_no_terminal(self) -> None:
        self.require_admitted()
        self.source.write_bytes(b"!pipe-holder")
        process = subprocess.Popen([str(self.driver), "--qfli-request", str(self.request_path)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   cwd=self.project, env=self.env, start_new_session=True)
        try:
            stdout, stderr = process.communicate(input=b"", timeout=8)
            self.assertEqual(process.returncode, 70)
            result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
            values = self.events(result, terminal=False)
            self.assertEqual([value["event"] for value in values], ["accepted"])
            self.assertEqual(list(self.output.rglob("json-diagnostics.json")), [])
            descendant = int((self.session / "fixture-pipe-pid").read_text())
            os.kill(descendant, 0)
            # The test's outer supervisor owns the isolated group, just as Next
            # does in production. An absent driver terminal never proves stop.
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
            for stream in (process.stdout, process.stderr):
                stream.close()


if __name__ == "__main__":
    unittest.main()
