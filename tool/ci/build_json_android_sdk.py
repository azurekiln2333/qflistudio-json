#!/usr/bin/env python3
"""Build a pinned Android Dart SDK on GitHub-hosted Actions, before ELF cleaning."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

SDK_REPOSITORY = "dart-lang/sdk"
SDK_REVISION = "04bcd1036cdc799ac6564988f159ee454d42c822"
SDK_VERSION = "3.13.5"
SDK_DEPS_BLOB = "e267e00724eb6c233543234a74ba7d17ef2f31df"
BUILDER_IMAGE = (
    "ghcr.io/termux/package-builder@sha256:"
    "191d41075f60f79c287735433777c94d38a869d652690fef3db7eae20a20c6d2"
)
BUILDER_CONFIG = "sha256:4e7fdf76aa062f9593f77c382eff9a81f7840e3f8c6dacebc187e5c30cdddf37"
DEPOT_REPOSITORY = "https://chromium.googlesource.com/chromium/tools/depot_tools.git"
ABIS = {"arm64-v8a": "arm64", "x86_64": "x64"}
INPUT_LOCK_PATH = "toolchain/android-runtime/source-build.lock.json"
PRODUCER_REPOSITORY = "azurekiln2333/qflistudio-json"
WORKFLOW_PATH = ".github/workflows/json-toolchain-runtime.yml"
PRODUCER_JOB = "build-android-sdk"
MAX_FILE_BYTES = 512 * 1024**2
MAX_TREE_BYTES = 2 * 1024**3
MAX_FILES = 100_000
MAX_INTEGRITY_JSON_BYTES = 64 * 1024
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
INSTANCE = re.compile(r"(?:[0-9a-f]{40}|[A-Za-z0-9_-]{43,44})\Z")
PYTHON_BOOTSTRAP = {
    "kind": "container-system-python", "python": "/usr/bin/python3",
    "vpythonBypass": "manually managed python not supported by chrome operations",
    "allowPackageInstall": False,
}
TOOL_PATHS = (
    "DEPS", "tools/build.py", "tools/gn.py", "tools/sdks/dart-sdk/bin/dart",
    "buildtools/gn", "buildtools/ninja/ninja",
    "buildtools/linux-x64/clang/bin/clang", "buildtools/linux-x64/clang/bin/ld.lld",
    "buildtools/linux-x64/clang/bin/llvm-strip",
    "third_party/android_tools/ndk/source.properties",
    "third_party/android_tools/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/clang",
    "third_party/android_tools/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/clang++",
    "third_party/android_tools/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip",
)


class BuildError(ValueError):
    pass


def require(value: object, message: str) -> None:
    if not value:
        raise BuildError(message)


def command(argv: list[str], cwd: Path, *, capture: bool = False) -> str:
    print("sdk-build: " + json.dumps(argv), flush=True)
    completed = subprocess.run(
        argv, cwd=cwd, check=True, text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return completed.stdout.strip() if capture else ""


def file_facts(path: Path) -> dict:
    info = path.stat()
    require(stat.S_ISREG(info.st_mode), f"not a regular file: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    after = path.stat()
    require(
        (info.st_size, info.st_mtime_ns, info.st_ino)
        == (after.st_size, after.st_mtime_ns, after.st_ino),
        f"file changed while hashing: {path}",
    )
    return {"bytes": info.st_size, "sha256": digest.hexdigest()}


def read_json(path: Path, limit: int = 8 * 1024**2) -> object:
    require(not path.is_symlink() and path.is_file(), f"missing regular JSON: {path}")
    require(path.stat().st_size <= limit, f"JSON exceeds bound: {path}")

    def unique(pairs: list[tuple[str, object]]) -> dict:
        result: dict = {}
        for key, value in pairs:
            require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def load_input_lock(path: Path) -> dict:
    lock = read_json(path)
    require(isinstance(lock, dict) and set(lock) == {
        "schemaVersion", "depotTools", "cipd", "pythonBootstrap",
    },
            "source input lock has unsupported fields")
    require(lock["pythonBootstrap"] == PYTHON_BOOTSTRAP
            and lock["pythonBootstrap"]["allowPackageInstall"] is False,
            "Python bootstrap route differs")
    require(type(lock["schemaVersion"]) is int and lock["schemaVersion"] == 1,
            "source input lock version differs")
    depot = lock["depotTools"]
    require(isinstance(depot, dict) and set(depot) == {
        "repository", "revision", "cipdClientVersion", "cipdClientSha256",
    }, "depot_tools lock is incomplete")
    require(depot["repository"] == DEPOT_REPOSITORY, "depot_tools repository differs")
    require(isinstance(depot["revision"], str) and HEX40.fullmatch(depot["revision"]),
            "depot_tools requires a full commit")
    require(isinstance(depot["cipdClientVersion"], str)
            and INSTANCE.fullmatch(depot["cipdClientVersion"]), "CIPD client instance is not immutable")
    require(isinstance(depot["cipdClientSha256"], str)
            and HEX64.fullmatch(depot["cipdClientSha256"]), "CIPD executable digest is absent")
    packages = lock["cipd"]
    require(isinstance(packages, dict) and packages, "CIPD dependency closure is absent")
    for name, instance in packages.items():
        require(re.fullmatch(r"[a-z0-9_+.-]+(?:/[a-z0-9_+.-]+)+", name),
                f"CIPD name is not expanded: {name}")
        require(isinstance(instance, str) and INSTANCE.fullmatch(instance),
                f"CIPD instance is not immutable: {name}")
    return lock


def hosted_identity() -> dict:
    require(os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted",
            "SDK builds require GitHub-hosted Actions")
    require(platform.system() == "Linux" and platform.machine() == "x86_64",
            "SDK producer requires Linux x86_64")
    require(os.environ.get("GITHUB_REPOSITORY") == PRODUCER_REPOSITORY,
            "producer repository differs")
    revision = os.environ.get("GITHUB_SHA", "")
    require(HEX40.fullmatch(revision), "producer source SHA is absent")
    for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"):
        require(re.fullmatch(r"[1-9][0-9]*", os.environ.get(key, "")), f"invalid {key}")
    require(os.environ.get("GITHUB_JOB") == PRODUCER_JOB, "producer job differs")
    workflow = os.environ.get("GITHUB_WORKFLOW_REF", "")
    require(workflow.startswith(f"{PRODUCER_REPOSITORY}/{WORKFLOW_PATH}@refs/"),
            "producer workflow differs")
    return {
        "repository": PRODUCER_REPOSITORY, "sourceSha": revision,
        "workflowRef": workflow, "runId": os.environ["GITHUB_RUN_ID"],
        "runAttempt": os.environ["GITHUB_RUN_ATTEMPT"], "job": PRODUCER_JOB,
    }


def build_command(abi: str) -> list[str]:
    return ["./tools/build.py", "--no-rbe", "--arch", ABIS[abi],
            "--mode", "release", "--os", "android", "create_sdk"]


def checkout(repository: str, revision: str, destination: Path) -> None:
    destination.mkdir()
    command(["git", "init", "--quiet"], destination)
    command(["git", "remote", "add", "origin", repository], destination)
    command(["git", "fetch", "--depth=1", "origin", revision], destination)
    command(["git", "checkout", "--detach", "FETCH_HEAD"], destination)
    require(command(["git", "rev-parse", "HEAD"], destination, capture=True) == revision,
            "checkout differs from pinned revision")


def bootstrap_client(depot: Path, lock: dict) -> None:
    target = depot / ".cipd_client"
    require(not target.exists(), "unexpected pre-existing CIPD client")
    query = urllib.parse.urlencode({"platform": "linux-amd64",
                                    "version": lock["cipdClientVersion"]})
    url = "https://chrome-infra-packages.appspot.com/client?" + query
    with urllib.request.urlopen(url, timeout=120) as response, target.open("xb") as output:
        size = 0
        for block in iter(lambda: response.read(1024 * 1024), b""):
            size += len(block)
            require(size <= 128 * 1024**2, "CIPD bootstrap exceeds bound")
            output.write(block)
    require(file_facts(target)["sha256"] == lock["cipdClientSha256"],
            "CIPD bootstrap digest differs")
    target.chmod(0o755)
    # This depot_tools revision reads this file in its CIPD shell wrapper.
    # Freeze the wrapper's selfupdate to the instance whose bytes we verified.
    (depot / "cipd_client_version").write_text(lock["cipdClientVersion"] + "\n", encoding="ascii")


def resolved_dependencies(gclient: list[str], workspace: Path, lock: dict, name: str) -> dict:
    destination = workspace / name
    command(gclient + ["revinfo", "--actual", "--output-json", str(destination)], workspace)
    resolved = read_json(destination)
    require(isinstance(resolved, dict) and resolved, "resolved dependencies are absent")
    packages: dict[str, str] = {}
    for path, item in resolved.items():
        require(isinstance(item, dict) and set(item) == {"url", "rev"},
                f"unknown dependency record: {path}")
        url, revision = item["url"], item["rev"]
        if url is None and revision is None:
            continue
        require(isinstance(url, str), f"dependency identity is incomplete: {path}")
        prefix = "https://chrome-infra-packages.appspot.com/"
        # The pinned gclient spells actual CIPD revisions as a package URL,
        # not the Git-style @revision used by its generic JSON encoder.
        if url.startswith(prefix + "p/") and "/+/" in url:
            require(revision is None, f"ambiguous CIPD revision: {path}")
            package, revision = url[len(prefix + "p/"):].rsplit("/+/", 1)
            url = prefix + package
            item["url"], item["rev"] = url, revision
        require(isinstance(revision, str), f"dependency revision is absent: {path}")
        if url.startswith(prefix):
            package = url[len(prefix):]
            require(INSTANCE.fullmatch(revision), f"unresolved CIPD instance: {path}")
            require(package not in packages or packages[package] == revision,
                    f"conflicting CIPD package: {package}")
            packages[package] = revision
        else:
            require(url.startswith("https://") and HEX40.fullmatch(revision),
                    f"unpinned Git dependency: {path}")
    require(packages == lock["cipd"], "actual CIPD closure differs from input lock")
    require(resolved.get("sdk", {}).get("rev") == SDK_REVISION, "resolved SDK revision differs")
    return resolved


def verify_declared_git_dependencies(gclient: list[str], workspace: Path, resolved: dict) -> None:
    destination = workspace / "declared-dependencies.json"
    command(gclient + ["revinfo", "--output-json", str(destination)], workspace)
    declared = read_json(destination)
    require(isinstance(declared, dict), "declared dependencies are absent")
    prefix = "https://chrome-infra-packages.appspot.com/"
    for path, item in resolved.items():
        url = item["url"]
        if url is None or url.startswith(prefix) or path == "sdk":
            continue
        require(declared.get(path) == item, f"Git dependency does not match immutable DEPS: {path}")


def verify_cipd_integrity(client: Path, workspace: Path, expected: dict) -> None:
    """Check the exact copy-mode deployment without applying CIPD actions."""
    require(isinstance(expected, dict) and expected, "CIPD integrity inventory is absent")
    require(all(isinstance(directory, str) for directory in expected),
            "CIPD integrity directory is invalid")
    lines = ["$ParanoidMode CheckIntegrity", "$OverrideInstallMode copy", ""]
    count = 0
    for directory, rows in sorted(expected.items()):
        require(isinstance(directory, str)
                and re.fullmatch(r"sdk/[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*", directory) is not None
                and all(part not in (".", "..") for part in directory.split("/")),
                "CIPD integrity directory is invalid")
        require(isinstance(rows, list) and rows, "CIPD integrity pins are absent")
        pins = {}
        for row in rows:
            require(isinstance(row, dict) and set(row) == {"package", "instanceId"},
                    "CIPD integrity pin fields differ")
            package, instance = row["package"], row["instanceId"]
            require(isinstance(package, str)
                    and re.fullmatch(r"[a-z0-9_+.-]+(?:/[a-z0-9_+.-]+)+", package) is not None
                    and all(part not in (".", "..") for part in package.split("/")),
                    "CIPD integrity package is invalid")
            require(isinstance(instance, str) and INSTANCE.fullmatch(instance),
                    "CIPD integrity instance is not immutable")
            require(package not in pins, "CIPD integrity package repeats in a directory")
            pins[package] = instance
            count += 1
        lines.append("@Subdir " + directory)
        lines.extend(f"{package} {instance}" for package, instance in sorted(pins.items()))
        lines.append("")
    payload = "\n".join(lines)
    require(count <= MAX_FILES and len(payload) <= 8 * 1024**2,
            "CIPD integrity ensure file exceeds bound")
    checkout = workspace.resolve(strict=True)
    source = Path(__file__).resolve().parents[2]
    require(not checkout.is_relative_to(source),
            "CIPD integrity checkout must be outside the source checkout")
    require(not checkout.parent.is_relative_to(source),
            "CIPD integrity scratch must be outside the source checkout")
    # A private sibling of the SDK workspace is neither source nor an exported
    # SDK/artifact. Cleanup also runs when the check fails; no ensure is applied.
    with tempfile.TemporaryDirectory(prefix="json-cipd-integrity-", dir=checkout.parent) as temporary:
        scratch = Path(temporary).resolve(strict=True)
        require(not scratch.is_relative_to(source) and not scratch.is_relative_to(checkout),
                "CIPD integrity scratch overlaps source or SDK checkout")
        ensure_file, result_file = scratch / "packages.ensure", scratch / "check.json"
        require(not result_file.exists() and not result_file.is_symlink(),
                "CIPD integrity output already exists")
        with ensure_file.open("x", encoding="ascii", newline="\n") as stream:
            stream.write(payload)
        argv = [str(client), "puppet-check-updates", "-root", str(checkout),
                "-ensure-file", str(ensure_file), "-json-output", str(result_file), "-disable-network"]
        print("sdk-build: " + json.dumps(argv), flush=True)
        started = time.time_ns()
        completed = subprocess.run(argv, cwd=checkout, check=False, text=True, stdin=subprocess.DEVNULL)
        # This pinned CLI returns 5 only for no actions. Zero means pending
        # actions OR a fatal error, and even 5 can mask a JSON-output error.
        require(type(completed.returncode) is int and completed.returncode == 5,
                "CIPD integrity checker did not return healthy exit 5")
        require(result_file.is_file() and not result_file.is_symlink(),
                "CIPD integrity output is missing or not a regular file")
        before = result_file.stat()
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1,
                "CIPD integrity output is not a single regular file")
        require(before.st_mtime_ns >= started, "CIPD integrity output is stale")
        try:
            response = read_json(result_file, limit=MAX_INTEGRITY_JSON_BYTES)
        except (OSError, ValueError, UnicodeError, RecursionError) as error:
            raise BuildError("CIPD integrity output is not strict bounded JSON") from error
        after = result_file.lstat()
        require((before.st_ino, before.st_size, before.st_mtime_ns, before.st_mode, before.st_nlink)
                == (after.st_ino, after.st_size, after.st_mtime_ns, after.st_mode, after.st_nlink),
                "CIPD integrity output changed while reading")
        require(isinstance(response, dict) and set(response) <= {"result"},
                "CIPD integrity output contains errors or unknown fields")
        result = response.get("result")
        require(result is None or (isinstance(result, dict) and not result),
                "CIPD integrity check reports actions or an invalid result")


def installed_dependencies(client: Path, workspace: Path, resolved: dict, name: str) -> dict:
    # The pinned client's installed command reads deployer.FindDeployed. The
    # separate dry-run check uses the same copy override as pinned gclient.
    destination = workspace / name
    command([str(client), "installed", "-root", str(workspace),
             "-json-output", str(destination)], workspace)
    response = read_json(destination)
    require(isinstance(response, dict) and not response.get("error"), "CIPD installed query failed")
    result = response.get("result")
    require(isinstance(result, dict) and result, "installed CIPD state is absent")
    installed: dict[str, list[dict]] = {}
    for subdir, rows in result.items():
        require(isinstance(subdir, str)
                and re.fullmatch(r"sdk/[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*", subdir) is not None
                and all(part not in (".", "..") for part in subdir.split("/")),
                "installed CIPD destination is outside the SDK or non-canonical")
        require(isinstance(rows, list) and rows, "empty installed CIPD row")
        installed[subdir] = []
        for row in rows:
            require(isinstance(row, dict) and not row.get("error"), "installed CIPD pin error")
            pin = row.get("pin")
            require(isinstance(pin, dict) and set(pin) == {"package", "instance_id"},
                    "installed CIPD pin is incomplete")
            require(row.get("package") == pin["package"], "installed CIPD name differs")
            normalized = {"package": pin["package"], "instanceId": pin["instance_id"]}
            require(not any(item["package"] == pin["package"] for item in installed[subdir]),
                    "duplicate installed CIPD pin")
            installed[subdir].append(normalized)
        installed[subdir].sort(key=lambda item: item["package"])
    expected: dict[str, list[dict]] = {}
    prefix = "https://chrome-infra-packages.appspot.com/"
    for path, item in resolved.items():
        if isinstance(item["url"], str) and item["url"].startswith(prefix):
            # gclient keeps the DEPS spelling in revinfo keys, but installs
            # benchmark destinations ending in one '/' without that suffix.
            subdir = path.split(":", 1)[0].removesuffix("/")
            require(re.fullmatch(r"sdk/[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*", subdir) is not None
                    and all(part not in (".", "..") for part in subdir.split("/")),
                    "resolved CIPD directory is invalid")
            package = item["url"][len(prefix):]
            rows = expected.setdefault(subdir, [])
            require(not any(row["package"] == package for row in rows),
                    "resolved CIPD package repeats in a canonical directory")
            rows.append({"package": package, "instanceId": item["rev"]})
    for rows in expected.values():
        rows.sort(key=lambda item: item["package"])
    if installed != expected:
        expected_pins = {
            (directory, row["package"], row["instanceId"])
            for directory, rows in expected.items() for row in rows
        }
        installed_pins = {
            (directory, row["package"], row["instanceId"])
            for directory, rows in installed.items() for row in rows
        }
        missing = sorted(expected_pins - installed_pins)
        extra = sorted(installed_pins - expected_pins)
        differences = {
            "missingCount": len(missing), "missing": missing[:16],
            "extraCount": len(extra), "extra": extra[:16],
        }
        diagnostic = json.dumps(differences, sort_keys=True)
        while len(diagnostic) > 4096:
            # Keep full triples and both totals even when paths are long.
            sample = "missing" if len(differences["missing"]) >= len(differences["extra"]) else "extra"
            differences[sample].pop()
            diagnostic = json.dumps(differences, sort_keys=True)
        print("sdk-build: installed CIPD differences " + diagnostic, flush=True)
    require(installed == expected, "installed CIPD pins differ from resolved locked dependencies")
    verify_cipd_integrity(client, workspace, expected)
    return installed


def host_tool_facts(depot: Path, workspace: Path) -> dict:
    python = Path(PYTHON_BOOTSTRAP["python"])
    git_path = Path("/usr/bin/git")
    tools = {
        "python": {"path": str(python), "version": command([str(python), "--version"], workspace, capture=True),
                   **file_facts(python)},
        "git": {"path": str(git_path), "version": command([str(git_path), "--version"], workspace, capture=True),
                **file_facts(git_path)},
    }
    print("sdk-build: host bootstrap " + json.dumps(tools, sort_keys=True), flush=True)
    # Import, rather than execute, pinned gclient to expose missing dependencies
    # before sync. No pip, vpython bootstrap or depot Python installation occurs.
    probe = (
        "import hashlib,json,pathlib,sys; "
        "sys.path.insert(0,sys.argv[1]); result={}; "
        "\ntry:\n import gclient\nfinally:\n"
        " for name,module in sorted(sys.modules.copy().items()):\n"
        "  path=getattr(module,'__file__',None)\n"
        "  if path and any(part in path.replace(chr(92),'/') for part in "
        "('/third_party/','/site-packages/','/dist-packages/')):\n"
        "   p=pathlib.Path(path).resolve(); data=p.read_bytes(); "
        "label=('depot_tools/'+p.relative_to(pathlib.Path(sys.argv[1])).as_posix() "
        "if p.is_relative_to(pathlib.Path(sys.argv[1])) else str(p)); "
        "result[name]={'path':label,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}\n"
        " pathlib.Path(sys.argv[2]).write_text(json.dumps(result),encoding='utf-8')\n"
        " print('sdk-build: imported Python dependencies '+json.dumps(result,sort_keys=True),flush=True)"
    )
    modules_path = workspace / "host-python-modules.json"
    command([str(python), "-c", probe, str(depot), str(modules_path)], workspace)
    modules = read_json(modules_path)
    require(isinstance(modules, dict) and modules, "gclient imported dependency evidence is absent")
    return {**tools, "pythonModules": modules}


def archive_sdk(sdk: Path, archive: Path) -> dict:
    require(sdk.is_dir() and not sdk.is_symlink(), "generated SDK is absent")
    require((sdk / "version").read_text(encoding="utf-8").strip() == SDK_VERSION,
            "generated SDK version differs")
    members: list[tuple[str, Path]] = []
    for path in sdk.rglob("*"):
        require(not path.is_symlink(), f"generated SDK contains a link: {path}")
        if path.is_dir():
            continue
        relative = path.relative_to(sdk).as_posix()
        require(not any(ord(char) < 32 or ord(char) == 127 for char in relative),
                "generated SDK member name contains control characters")
        require(path.is_file(), f"generated SDK member is not regular: {relative}")
        members.append((relative, path))
    require(0 < len(members) <= MAX_FILES, "generated SDK file count exceeds bound")
    tree_digest, total = hashlib.sha256(), 0
    with tarfile.open(archive, mode="x", format=tarfile.PAX_FORMAT) as output:
        for relative, path in sorted(members):
            facts = file_facts(path)
            require(facts["bytes"] <= MAX_FILE_BYTES, f"SDK file exceeds bound: {relative}")
            total += facts["bytes"]
            require(total <= MAX_TREE_BYTES, "generated SDK exceeds total bound")
            tree_digest.update(f'{facts["sha256"]}  {relative}\n'.encode("utf-8"))
            info = tarfile.TarInfo("dart-sdk/" + relative)
            info.size = facts["bytes"]
            info.mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
            with path.open("rb") as stream:
                output.addfile(info, stream)
            require(file_facts(path) == facts, f"SDK changed during export: {relative}")
    return {"treeSha256": tree_digest.hexdigest(), "fileCount": len(members),
            "totalBytes": total, "archive": {"path": archive.name, **file_facts(archive)}}


def inside_container(args: argparse.Namespace, lock: dict, identity: dict) -> None:
    require(os.environ.get("QFLI_SOURCE_BUILD_CONTAINER") == "1", "container marker is absent")
    root, output = args.work_dir, args.output_dir
    depot, workspace = root / "depot_tools", root / "checkout"
    workspace.mkdir()
    checkout(DEPOT_REPOSITORY, lock["depotTools"]["revision"], depot)
    os.environ.update({
        "DEPOT_TOOLS_UPDATE": "0", "DEPOT_TOOLS_METRICS": "0",
        "DEPOT_TOOLS_WIN_TOOLCHAIN": "0",
        "VPYTHON_BYPASS": PYTHON_BOOTSTRAP["vpythonBypass"],
        "PYTHONDONTWRITEBYTECODE": "1",
        "CIPD_CLIENT_VERSION": lock["depotTools"]["cipdClientVersion"],
        "PATH": "/usr/bin:/bin:" + str(depot),
    })
    print("sdk-build: bootstrap environment " + json.dumps({
        key: os.environ[key] for key in (
            "PATH", "DEPOT_TOOLS_UPDATE", "DEPOT_TOOLS_METRICS", "VPYTHON_BYPASS",
            "PYTHONDONTWRITEBYTECODE", "CIPD_CLIENT_VERSION",
        )
    }, sort_keys=True), flush=True)
    host_tools = host_tool_facts(depot, workspace)
    bootstrap_client(depot, lock["depotTools"])
    sdk = workspace / "sdk"
    checkout("https://dart.googlesource.com/sdk.git", SDK_REVISION, sdk)
    require(command(["git", "rev-parse", "HEAD:DEPS"], sdk, capture=True) == SDK_DEPS_BLOB,
            "pinned SDK DEPS blob differs")
    config = {"name": "sdk", "url": "https://dart.googlesource.com/sdk.git",
              "managed": False, "custom_vars": {"download_android_deps": True,
                                                   "download_reclient": False}}
    (workspace / ".gclient").write_text("solutions = " + repr([config]) + "\n", encoding="utf-8")
    print("sdk-build: gclient configuration " + json.dumps(config, sort_keys=True), flush=True)
    gclient = [PYTHON_BOOTSTRAP["python"], str(depot / "gclient.py")]
    command(gclient + ["sync", "--jobs=4", "--nohooks", "--noprehooks",
                       "--revision", "sdk@" + SDK_REVISION], workspace)
    resolved = resolved_dependencies(gclient, workspace, lock, "resolved-before.json")
    verify_declared_git_dependencies(gclient, workspace, resolved)
    installed = installed_dependencies(depot / ".cipd_client", workspace, resolved, "installed-before.json")
    command(gclient + ["runhooks"], workspace)
    started = time.monotonic()
    command(build_command(args.abi), sdk)
    elapsed = time.monotonic() - started
    require(resolved_dependencies(gclient, workspace, lock, "resolved-after.json") == resolved,
            "dependency identities changed during build")
    require(installed_dependencies(depot / ".cipd_client", workspace, resolved,
                                   "installed-after.json") == installed,
            "installed dependency identities changed during build")
    require(file_facts(depot / ".cipd_client")["sha256"]
            == lock["depotTools"]["cipdClientSha256"], "CIPD client changed during build")
    command(["git", "diff", "--exit-code", "HEAD"], sdk)
    configuration = "ReleaseAndroid" + ABIS[args.abi].upper()
    generated = sdk / "out" / configuration
    gn_path = generated / "args.gn"
    gn_args = gn_path.read_text(encoding="utf-8")
    require(len(gn_args.encode("utf-8")) <= 65536, "effective GN arguments exceed bound")
    require("use_rbe = true" not in gn_args, "remote execution was enabled")
    tool_facts = {}
    for relative in TOOL_PATHS:
        path = (sdk / relative).resolve(strict=True)
        require(path.is_relative_to(sdk), f"tool escapes SDK checkout: {relative}")
        tool_facts[relative] = file_facts(path)
    record = {
        "schemaVersion": 1, **identity, "abi": args.abi,
        "sdkRepository": SDK_REPOSITORY, "sdkRevision": SDK_REVISION, "sdkVersion": SDK_VERSION,
        "builderImage": BUILDER_IMAGE, "builderConfig": BUILDER_CONFIG, "inputs": lock,
        "resolvedDependencies": resolved, "installedCipd": installed,
        "toolFiles": tool_facts, "hostTools": host_tools,
        "buildCommand": build_command(args.abi), "gnArgs": gn_args,
        "gnArgsSha256": file_facts(gn_path)["sha256"],
        "buildSeconds": round(elapsed, 3),
        "sourceMethod": "git-exact-commit", "postprocessing": "none",
        "qualification": "internal-source-build-only",
        **archive_sdk(generated / "dart-sdk", output / "dart-sdk.tar"),
    }
    (output / "producer-record.json").write_text(
        json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abi", choices=tuple(ABIS), required=True)
    parser.add_argument("--input-lock", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--inside-container", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    identity, lock = hosted_identity(), load_input_lock(args.input_lock)
    if args.inside_container:
        inside_container(args, lock, identity)
        return
    repo = Path(__file__).resolve().parents[2]
    require(args.input_lock.resolve() == repo / INPUT_LOCK_PATH,
            "input lock must be the checked-in source-build lock")
    require(command(["git", "rev-parse", "HEAD"], repo, capture=True) == identity["sourceSha"],
            "producer checkout differs from GITHUB_SHA")
    command(["git", "ls-files", "--error-unmatch", "--",
             INPUT_LOCK_PATH, "tool/ci/build_json_android_sdk.py"], repo)
    command(["git", "diff", "--exit-code", "HEAD", "--",
             INPUT_LOCK_PATH, "tool/ci/build_json_android_sdk.py"], repo)
    paths = [args.work_dir.resolve(), args.output_dir.resolve()]
    require(all(not path.is_relative_to(repo) for path in paths), "outputs must be outside source")
    require(not paths[0].is_relative_to(paths[1]) and not paths[1].is_relative_to(paths[0]),
            "work and output directories must be disjoint")
    for path in paths:
        require(not path.exists(), f"producer directory already exists: {path}")
        path.mkdir(parents=True)
    (paths[0] / "home").mkdir()
    command(["docker", "pull", "--platform=linux/amd64", BUILDER_IMAGE], repo)
    actual_image = command(["docker", "image", "inspect", "--format={{.Id}}", BUILDER_IMAGE],
                           repo, capture=True)
    require(actual_image == BUILDER_CONFIG, "pulled container config differs")
    argv = ["docker", "run", "--rm", "--platform=linux/amd64",
            "--user", f"{os.getuid()}:{os.getgid()}",
            "--mount", f"type=bind,src={repo},dst=/repo,readonly",
            "--mount", f"type=bind,src={paths[0]},dst=/work",
            "--mount", f"type=bind,src={paths[1]},dst=/output",
            "--env", "HOME=/work/home", "--env", "QFLI_SOURCE_BUILD_CONTAINER=1",
            "--workdir=/work"]
    for key in ("GITHUB_ACTIONS", "RUNNER_ENVIRONMENT", "GITHUB_REPOSITORY", "GITHUB_SHA",
                "GITHUB_WORKFLOW_REF", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB"):
        argv += ["--env", key]
    argv += [BUILDER_IMAGE, PYTHON_BOOTSTRAP["python"], "/repo/tool/ci/build_json_android_sdk.py",
             "--inside-container", "--abi", args.abi,
             "--input-lock", "/repo/" + INPUT_LOCK_PATH,
             "--work-dir=/work", "--output-dir=/output"]
    command(argv, repo)
    print("sdk-build: exported exact pre-cleaner SDK; release and device gates remain separate")


if __name__ == "__main__":
    try:
        main()
    except (BuildError, OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"sdk-build-blocked: {error}") from error
