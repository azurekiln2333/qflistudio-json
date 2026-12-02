#!/usr/bin/env python3
"""Build a source-bound unsigned JSON HAP/APP pair on a GitHub runner."""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import zipfile
from ohos_packages import (PINNED_FLUTTER_COMMIT as PINNED_FLUTTER, flutter_build_commands,
                           inspect_pair, select_unsigned, validate_build_facts)

PACKAGING_FILTER = {'excludes': ['**/x86_64/*.so']}


def fail(message):
    raise SystemExit(f'::error::{message}')


def sha256(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def git(directory, *arguments):
    return subprocess.check_output(['git', '-C', str(directory), *arguments], text=True).strip()


def load_profile(path):
    text = path.read_text(encoding='utf-8-sig')
    # Preserve quoted strings while removing JSON5 comments. This profile uses
    # quoted JSON keys/strings; reject other syntax instead of guessing it.
    tokens = r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/'
    text = re.sub(tokens, lambda m: m[0] if m[0].startswith('"') else '', text)
    text = re.sub(r',\s*([}\]])', r'\1', text)
    return json.loads(text)


def validate_profile(profile):
    if profile.get('signingConfigs') != [] or any('signingConfig' in p for p in profile['products']):
        fail('The cloud OHOS profile must contain no signing material or signingConfig selection')
    product = [p for p in profile['products'] if p['name'] == 'default']
    if len(product) != 1 or product[0].get('targetSdkVersion') != '26.0.0':
        fail('The default OHOS product must target numeric SDK version 26.0.0 (API 26)')


def inspect_hap(path, facts):
    """Read emitted metadata and native members; never modify the HAP."""
    with zipfile.ZipFile(path) as package:
        entries = package.infolist()
        names = [entry.filename for entry in entries]
        facts['hapSha256'] = sha256(path)
        facts['hapMemberInventory'] = [
            {'path': entry.filename, 'bytes': entry.file_size} for entry in entries
        ]
        facts['compiledMetadata'] = {}
        parsed = {}
        for name in ('module.json', 'pack.info'):
            matches = [entry for entry in entries if entry.filename == name]
            evidence = {'present': bool(matches)}
            facts['compiledMetadata'][name] = evidence
            if not matches:
                continue
            if len(matches) != 1 or matches[0].file_size > 1024 * 1024:
                fail(f'Emitted {name} is ambiguous or exceeds the metadata limit')
            raw = package.read(matches[0])
            evidence.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
            try:
                evidence['text'] = raw.decode('utf-8-sig')
                parsed[name] = json.loads(evidence['text'])
            except (UnicodeError, ValueError) as error:
                evidence['parseError'] = str(error)
                fail(f'Emitted {name} is not UTF-8 JSON')

        native = []
        for entry in entries:
            if entry.is_dir() or not entry.filename.endswith('.so'):
                continue
            result = hashlib.sha256()
            with package.open(entry) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    result.update(chunk)
            match = re.fullmatch(r'libs/([^/]+)/[^/]+\.so', entry.filename)
            native.append({'path': entry.filename, 'bytes': entry.file_size,
                           'sha256': result.hexdigest(),
                           'abi': match.group(1) if match else None})
        facts['hapNativeMembers'] = native
        facts['hapNativeAbiSource'] = 'emitted libs/<abi>/<name>.so paths; ELF fingerprints use the separate native gate'
        facts['hapNativeAbis'] = sorted({item['abi'] for item in native if item['abi']})
        if len(names) != len(set(names)):
            fail('Unsigned HAP contains duplicate member names')
        if 'module.json' not in parsed or not isinstance(parsed['module.json'], dict):
            fail('Unsigned HAP must contain an emitted module.json object')
        compiled_app = parsed['module.json'].get('app')
        compiled_module = parsed['module.json'].get('module')
        if not isinstance(compiled_app, dict) or not isinstance(compiled_module, dict):
            fail('Emitted module.json must contain app and module objects')
        facts['compiledAppMetadata'] = {
            key: compiled_app.get(key) for key in
            ('bundleName', 'versionCode', 'versionName', 'targetAPIVersion',
             'minAPIVersion', 'compileSdkVersion', 'compileSdkType')
        }
        facts['compiledModuleName'] = compiled_module.get('name')
        if compiled_app.get('bundleName') != 'com.azurekiln.qfli.json' or compiled_module.get('name') != 'entry':
            fail('Emitted module.json does not identify the JSON entry application')
        target_api = compiled_app.get('targetAPIVersion')
        if type(target_api) is not int or not 0 <= target_api <= 2147483647:
            fail('Emitted module.json app.targetAPIVersion must be a valid integer')
        facts['compiledTargetApiValidation'] = (
            'recorded-only; API 26.0.0 numeric encoding is not inferred from the input profile'
        )
        if any(item['abi'] is None for item in native) or facts['hapNativeAbis'] != ['arm64-v8a']:
            fail('Unsigned HAP must package exactly the arm64-v8a native ABI')
        required = {f'libs/arm64-v8a/{name}' for name in
                    ('libapp.so', 'libflutter.so', 'libqfli_git.so')}
        if not required.issubset({item['path'] for item in native}):
            fail('Unsigned HAP lacks the arm64 app, Flutter engine or qfli_git library')
        facts['hapNativeAbiVerified'] = True


def append(name, lines):
    with open(os.environ[name], 'a', encoding='utf-8', newline='\n') as stream:
        for line in lines:
            if '\n' in line or '\r' in line:
                fail(f'Unexpected newline in {name}')
            stream.write(line + '\n')


def main():
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        fail('OHOS builds are restricted to GitHub Actions')
    parser = argparse.ArgumentParser()
    parser.add_argument('--app-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--api-level', default='26')
    parser.add_argument('--flutter-commit', default=PINNED_FLUTTER)
    args = parser.parse_args()
    app = args.app_dir.resolve(strict=True)
    output = args.output_dir.resolve()
    if args.api_level != '26' or args.flutter_commit != PINNED_FLUTTER:
        fail('Only the reviewed API 26 / Flutter OHOS commit is supported')
    if os.environ.get('RUNNER_OS') != 'Linux':
        fail('The OHOS release build is supported on a Linux GitHub runner')
    runner_temp = Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    if output == app or app in output.parents or runner_temp not in output.parents:
        fail('Stage the OHOS package outside the source tree, under RUNNER_TEMP')
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        fail('Output directory is not empty; refusing to mix build windows')

    profile_path = app / 'ohos/build-profile.json5'
    profile = load_profile(profile_path)['app']
    validate_profile(profile)
    module_profile_path = app / 'ohos/entry/build-profile.json5'
    module_profile = load_profile(module_profile_path)
    native_filter = module_profile.get('buildOption', {}).get('nativeLib', {}).get('filter')
    if native_filter != PACKAGING_FILTER:
        fail('The entry module must use only the reviewed x86_64 nativeLib packaging exclusion')
    profile_hashes = {str(path.relative_to(app)): sha256(path)
                      for path in (profile_path, module_profile_path)}
    native_archive = app / 'build/ci-native/ohos/native-inputs.tar.gz'
    prepared = json.loads((native_archive.parent / 'prepare.json').read_text(encoding='utf-8'))
    archive_before = sha256(native_archive)
    if (prepared.get('status') != 'prepared' or prepared.get('target') != 'ohos' or
            prepared.get('archive', {}).get('sha256') != archive_before):
        fail('Full native input archive must match the prepared OHOS evidence before building')
    sdk = Path(os.environ['HOS_SDK_HOME']).resolve(strict=True)
    metadata_path = sdk / 'default/sdk-pkg.json'
    metadata = json.loads(metadata_path.read_text(encoding='utf-8-sig'))['data']
    if metadata.get('apiVersion') != '26':
        fail('Installed SDK metadata does not report API string 26')
    node = Path(os.environ['NODE_HOME']) / 'bin/node'
    if subprocess.check_output([str(node), '--version'], text=True).strip() != 'v24.14.1':
        fail('Hvigor NODE_HOME does not select Node 24.14.1')
    flutter_command = shutil.which('flutter')
    if not flutter_command:
        fail('Flutter is not on PATH')
    flutter = Path(flutter_command).resolve(strict=True)
    flutter_root = flutter.parent.parent
    actual_flutter = git(flutter_root, 'rev-parse', 'HEAD')
    if actual_flutter != PINNED_FLUTTER:
        fail(f'Flutter is {actual_flutter}, expected {PINNED_FLUTTER}')
    core = app.parent / 'qflistudio-core'
    core_commit = git(core, 'rev-parse', 'HEAD')
    if core_commit != '8e031313ffc8d531c5a6b4d131f721f35da04c86':
        fail(f'Unreviewed shared-core revision: {core_commit}')
    huawei = (core / 'lib/pages/auth/huawei_quick_login_view.dart').read_bytes().replace(b'\r\n', b'\n')
    huawei_blob = hashlib.sha1(b'blob ' + str(len(huawei)).encode() + b'\0' + huawei).hexdigest()
    if huawei_blob != '0ed4033647630449f73bd9b51faee35bbd8cde64':
        fail('OHOS must retain the real pinned native view, not the official-Flutter stub')
    lock = app / 'pubspec.lock'
    lock_before = sha256(lock)
    roots = [app / 'build/ohos', app / 'ohos/entry/build', app / 'ohos/build']
    if any(root.is_dir() and any(path.is_file() for path in root.rglob('*')
                               if path.suffix in ('.hap', '.app')) for root in roots):
        fail('Pre-existing HAP/APP found; this job requires a fresh package window')
    # The pinned Flutter driver also supplies generated Dart defines to Hvigor.
    command, app_command = flutter_build_commands(str(flutter))
    log = output / 'flutter-build.log'
    app_log = output / 'hvigor-assemble-app.log'
    facts = {
        'appCommit': git(app, 'rev-parse', 'HEAD'),
        'coreCommit': core_commit,
        'huaweiViewGitBlob': huawei_blob,
        'flutterExecutable': str(flutter),
        'flutterCommit': actual_flutter,
        'flutterVersion': '3.41.10-ohos-1.0.1',
        'sdkApiVersion': metadata['apiVersion'],
        'sdkVersion': metadata['version'],
        'nodeVersion': '24.14.1',
        'targetSdkVersion': '26.0.0',
        'pubspecLockSha256': lock_before,
        'profileSha256': profile_hashes['ohos/build-profile.json5'],
        'profileSha256Before': profile_hashes,
        'nativePackagingFilter': native_filter,
        'expectedNativeAbis': ['arm64-v8a'],
        'nativeInputArchiveSha256Before': archive_before,
        'compiledTargetApiVerified': False,
        'compiledTargetApiValidation': 'not-inspected',
        'hapNativeAbiVerified': False,
        'command': command,
        'appCommand': app_command,
        'signing': 'unsigned; signing is required before distribution/installation',
        'deviceValidation': 'none',
        'run': f'{os.environ["GITHUB_SERVER_URL"]}/{os.environ["GITHUB_REPOSITORY"]}/actions/runs/{os.environ["GITHUB_RUN_ID"]}',
        'runId': os.environ['GITHUB_RUN_ID'],
        'runAttempt': os.environ['GITHUB_RUN_ATTEMPT'],
        'packageBuilt': False,
    }
    facts_path = output / 'build-facts.json'
    try:
        print('Running on the GitHub runner: ' + ' '.join(command), flush=True)
        with log.open('wb') as stream:
            process = subprocess.Popen(command, cwd=app, stdout=stream, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                code = process.wait(timeout=2700)
            except subprocess.TimeoutExpired:
                facts['timedOut'] = True
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                fail('OHOS build exceeded its 45-minute process deadline')
        facts['buildExitCode'] = code
        with log.open(encoding='utf-8', errors='replace') as stream:
            print(''.join(deque(stream, maxlen=120)))
        if code != 0:
            fail(f'Flutter HAP build exited {code}; see {log}')
        # Capture the Flutter output before assembleApp, so a later repack cannot
        # silently substitute a different current HAP.
        source = select_unsigned(roots, '.hap', source_root=app)
        hap_before = sha256(source)
        hap_anchor = (source, hap_before)
        facts['flutterHapAnchor'] = {
            'path': source.relative_to(app).as_posix(),
            'bytes': source.stat().st_size, 'sha256': hap_before,
        }
        inspect_hap(source, facts)
        print('Running on the GitHub runner: ' + ' '.join(app_command), flush=True)
        with app_log.open('wb') as stream:
            process = subprocess.Popen(app_command, cwd=app, stdout=stream,
                                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                       start_new_session=True)
            try:
                app_code = process.wait(timeout=1200)
            except subprocess.TimeoutExpired:
                facts['appTimedOut'] = True
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                fail('Flutter APP build exceeded its 20-minute process deadline')
        facts['appBuildExitCode'] = app_code
        with app_log.open(encoding='utf-8', errors='replace') as stream:
            print(''.join(deque(stream, maxlen=120)))
        if app_code != 0:
            fail(f'Flutter APP build exited {app_code}; see {app_log}')
        facts['profileSha256After'] = {
            str(path.relative_to(app)): sha256(path)
            for path in (profile_path, module_profile_path)
        }
        facts['nativeInputArchiveSha256After'] = sha256(native_archive)
        if facts['profileSha256After'] != profile_hashes:
            fail('Build changed the reviewed OHOS product or entry-module profile')
        if facts['nativeInputArchiveSha256After'] != archive_before:
            fail('Build changed the full immutable native input archive')
        if sha256(lock) != lock_before:
            fail('Build changed the enforced pubspec.lock')
        source = select_unsigned(roots, '.hap', hap_anchor=hap_anchor, source_root=app)
        if sha256(source) != hap_before:
            fail('Hvigor assembleApp changed the current Flutter unsigned HAP')
        app_source = select_unsigned(roots, '.app', source_root=app)
        inspect_pair([source, app_source])
        destination = output / 'qflistudio-json-ohos-arm64-unsigned.hap'
        app_destination = output / 'qflistudio-json-ohos-arm64-unsigned.app'
        shutil.copyfile(source, destination)
        shutil.copyfile(app_source, app_destination)
        pair = inspect_pair([destination, app_destination])
        facts.update(packageBuilt=True, hapPath=str(destination), hapSha256=pair['hap']['sha256'],
                     appPath=str(app_destination), appSha256=pair['app']['sha256'], ohosPackages=pair,
                     packageVerification='Unsigned containers, matching bundle/version and byte-identical nested HAP; compiled target API encoding is unverified; native fingerprint/CA/ABI verification remains a separate required gate')
        validate_build_facts(facts, pair, facts['appCommit'], facts['runId'], facts['runAttempt'])
        (output / 'SHA256SUMS').write_text(''.join(
            f"{pair[kind]['sha256']}  {pair[kind]['name']}\n" for kind in ('hap', 'app')),
            encoding='utf-8')
        append('GITHUB_ENV', [f'HAP_PATH={destination}', f'APP_PATH={app_destination}',
                              f'OHOS_BUILD_FACTS={facts_path}', f'OHOS_PACKAGE_DIR={output}'])
        append('GITHUB_OUTPUT', [f'hap-path={destination}', f'app-path={app_destination}',
                                 f'build-facts={facts_path}', f'package-dir={output}'])
        for kind in ('hap', 'app'):
            print(f"OHOS {pair[kind]['name']} SHA-256 {pair[kind]['sha256']}", flush=True)
        if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
            with Path(summary).open('a', encoding='utf-8') as stream:
                stream.write('## Unsigned OHOS HAP and APP\n\n')
                for kind in ('hap', 'app'):
                    stream.write(f"- `{pair[kind]['name']}`: `{pair[kind]['sha256']}`\n")
                stream.write('\nThe APP contains the exact current HAP bytes. Native verification follows.\n')
        print(f'Unsigned HAP and APP ready for the separate native-contract gate: {output}')
    except (Exception, SystemExit) as error:
        facts['error'] = str(error)
        raise
    finally:
        facts_path.write_text(json.dumps(facts, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
