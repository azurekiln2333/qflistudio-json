# Android Dart source-build input freeze: research handoff

Date: 2026-12-04. Task: `12-02-cross-app-toolchains`, JSON PR 2.
Status: **source-only READY for the input handoff, not build-qualified**.
Owner: research only. The lead owns lock changes, implementation, commits and CI.

## Hosted bootstrap correction

The initial tuple below is historical. Run `47382081527` at JSON
`55d7d321cf58052d39501c066da38a29efe9ffd2`, ARM64 job `145217131874`,
measured Python `3.14.4` in the pinned image. Its executable SHA-256 was
`52e0a13e60a981d8c4b6478be2ba5176f69da07948a056bf49cf6f077e30cb41`.
At `2026-12-04T17:08:51Z`, old depot `gclient_utils.py:16` failed to import
`pipes`. Dependency sync and SDK compilation did not start.

The reviewed replacement changes only the three `depotTools` identity fields:

- Revision: `2eb244887ed0a8863c7fa5ac2f118cb767c78dc4`.
- CIPD client instance: `lCuaUknLFAJhrFwS5IUgSe-_UdgUAc6wczmcK0Ao9jAC`.
- Raw executable SHA-256: `7296d878d6ef509e59838769b79b29d7cc76a4a97f0678c5376ac26190924ec7`.

Official Gitiles tree `aab45f3829fa290921ed050bdf15aca761e7a601` uses
`shlex.quote` and `ast.Constant`. Startup imports the vendored schema,
colorama and repo modules, including an empty `repo/__init__.py`. It requires
the image's `lzma`, `ctypes` and `enum.StrEnum`. The current import probe and
module inventory must verify these actual dependencies on the hosted runner.
It has no startup requirement for `httplib2` or separately installed wheels.

Official CIPD metadata binds the instance to package SHA-256
`942b9a5249cb140261ac5c12e4852049efbf51d81401ceb073399c2b4028f630`,
distinct from the raw executable digest. Selector
`git_revision:43615ea9acdcc6c1c213c5c7a30a568fdeb7c3dc` belongs to
`infra/infra`, whose LUCI gitlink is
`3a05b9437e30d94dc2a107c1a3448cd8b50bc537`. Its `installed` result retains
the subdirectory/row/pin shape, and `deployment-check` uses integrity checking
with dry-run behavior. Candidate gclient retains CIPD instance URLs with
`rev: null`; the existing normalizer handles them.

Two independent source reviews found no required helper/schema adjustment.
The SDK 21-package map, image/config digests, system Python route, no-install
policy, import probe and installed-byte verification remain required. This
replacement is a source-reviewed input correction awaiting hosted execution.

The same run's x64 job `145217131487` stopped earlier because the log label
`sdk-build-x86_64` contained an underscore. Commit `4cf9f1d` corrected that
label and the selected-ABI comparison label without changing ABI arguments.

## 1. Result and immediate helper handoff

The proposed source freeze has a full depot_tools revision, a content-addressed
CIPD client instance, its separately pinned raw Linux executable digest, and
**21 distinct SDK DEPS package instances** for the configuration below. The
previous live count of 20 was an error. Both `buildtools/sysroot/linux` and
`buildtools/sysroot/focal` are selected. Keep both.

The SDK package map is complete for the selected top-level Dart `DEPS`.
Root selected the fixed-container system-Python bootstrap in §5. It excludes
the standard depot/vpython ensure, interpreter and wheel acquisitions.
Actual interpreter/import compatibility, installed dependency verification
and same-attempt build evidence remain gates. Do not promote the map into
a claim that a source build has succeeded.

Immediate Herdr handoffs to `w6Q:p1` supplied the full SDK package map, the
client tuple, the reclient condition conflict and the revinfo verification
limitation. The lead relays these to the hosted SDK helper owner. This file
changes no implementation, workflow, lock, CLI or product UI.

## 2. Already locked source and new depot candidate

| Input | Immutable identity | Source and boundary |
| --- | --- | --- |
| Dart SDK | `04bcd1036cdc799ac6564988f159ee454d42c822` | Existing `toolchain/android-runtime/runtime.lock.json`; [primary SDK source][sdk-deps] |
| Dart release tag object | `309cd0cc059b000c61a6a839c61f8b9cdbf93910` | Existing annotated tag `3.13.5`; the commit above remains authoritative |
| Termux recipe | `d0f94da1e578a0c9550a84d408bc8ed0003882ec` | [Primary recipe][termux-recipe], `packages/dart/build.sh`, blob `041d3e06490fecf1b655770ff76478633612a1ca` |
| Recipe raw SHA-256 | `5aeec239aefe2010eef1d6c0120069642e43694f987d06728f762a303fd75e2e` | Existing lock; prior research independently checked the decoded source |
| SDK DEPS blob | `e267e00724eb6c233543234a74ba7d17ef2f31df` | [Pinned `DEPS`][sdk-deps] read through GitHub contents API |
| depot_tools repository | `https://chromium.googlesource.com/chromium/tools/depot_tools.git` | The agreed repository identity, not a replacement GitHub fork |
| depot_tools candidate revision | `580b4ff3f5cd0dcaa2eacda28cefe0f45320e8f7` | [Primary Flutter DEPS][flutter-deps] pins this exact revision; Flutter commit `ad80825c24d770a19e33f67800fc0338a3b89ec7` is also the locked Dart DEPS `flutter_rev` |
| Flutter DEPS blob | `3e23d5c277c5b27ac0ebf9d8276e81fe75730ecd` | Confirms the depot_tools candidate provenance, not SDK tool substitution |

This selects a reviewable depot_tools **candidate**, not the historical Termux
clone HEAD. The Termux recipe shallow-clones an unpinned depot_tools branch.
No immutable depot_tools revision was printed in the historical log read.

GitHub has no readable `chromium/depot_tools` repository at the queried endpoint
(HTTP 404). Exact-revision depot source was read from the
[`rust-skia/depot_tools` mirror][depot-mirror]. Its commit message has Chromium
review provenance. The official repository fetch and commit/tree verification
remain a hosted gate. Do not describe that mirror read as a direct read of the
official Git repository.

## 3. Agreed schema: concrete values ready for the helper

This is a **research fragment**, not a newly created lock file. It supplies
the agreed `schemaVersion`, `depotTools`, `pythonBootstrap` and `cipd` values
for `source-build.lock.json` or the helper's checked-in `BUILD_INPUTS`
dictionary. Root approved the system-Python route in §5. The lead owns the
lock implementation and must fail closed if actual host/closure checks fail.

```json
{
  "schemaVersion": 1,
  "depotTools": {
    "repository": "https://chromium.googlesource.com/chromium/tools/depot_tools.git",
    "revision": "580b4ff3f5cd0dcaa2eacda28cefe0f45320e8f7",
    "cipdClientVersion": "PjmQ-niu5HymjDPWvIfQ2jtyIOSdHsIJ63PU7Gl4MLkC",
    "cipdClientSha256": "341314febc2b0e447914a20a3b845eb5052957451b30ed27b6221e8ddf9e0ed0"
  },
  "pythonBootstrap": {
    "kind": "container-system-python",
    "python": "/usr/bin/python3",
    "vpythonBypass": "manually managed python not supported by chrome operations",
    "allowPackageInstall": false
  },
  "cipd": {
    "dart/dart-sdk/linux-amd64": "cjOu39I5utH713xhwp4cLiNfKByAvQBEtnEmNJcscDwC",
    "fuchsia/third_party/clang/linux-amd64": "I8zOVJIhHp_XANhQs53amuyD0Nt62509rQfIumVlK6YC",
    "gn/gn/linux-amd64": "WPLm1l6tc78v9Ncph0yQSihbTL8fAv-8_X6BJ6zvv9sC",
    "infra/3pp/tools/ninja/linux-amd64": "YUD4fWqXb4Xz0OauVp4OjmQvyyXPNg2dQoW6_V9DtPUC",
    "flutter/android/sdk/all/linux-amd64": "lQr1hdyY6txjFQIkaYN2tVikSMX-Mf49GPC4d7eEvisC",
    "flutter/java/openjdk/linux-amd64": "j3W8fvLNPi6k8FEbn14S7SjI3Su4yHvcN1igIyH_2rMC",
    "fuchsia/third_party/sysroot/linux": "dCkoVcYlgGIP_pmR61ZMIrSDgdrV81BtxcPeTRuyqlUC",
    "fuchsia/third_party/sysroot/focal": "dC5Qr0E5Hq8_JCzvUNm1PcMFH726epp4jn2htrigwtYC",
    "dart/third_party/d8/linux-amd64": "9RUcSXNcyiLeqDBoO36o2dtCUglQg0Z6MEhQNcCwVnAC",
    "dart/third_party/d8/linux-arm64": "lUtVwd1mAK1_3BEydhuwwgRTH6JLVGfOqV7bqTzs50kC",
    "dart/third_party/d8/mac-amd64": "XInZ1Q0h0BcNtc3IQqdvJP-5hyMvCletEWXnCujorYUC",
    "dart/third_party/d8/mac-arm64": "81ymC2jGlulT30c0QS4N13eCAq0PRl2NBSTqhozcTw0C",
    "dart/third_party/d8/windows-amd64": "VdT3DsnKoM0eUxeDBRRf12B_LPAKiDgZL4eF2mgn4ZYC",
    "dart/third_party/flutter/devtools": "w9koUBFf29GtnkYryyuWo28_UYx0_bgIa00NTq2MHKoC",
    "dart/third_party/co19": "TL8LKDllWdgwRGRHU2e695ohOdfc2yfc3UySOdI3caYC",
    "infra/3pp/tools/gsutil": "YWnaBbFtJChB6VY8U3NGRUc5SVMUDNIigQd0c6a37xYC",
    "infra/rbe/client/linux-amd64": "RIgZbzyrfxCef-d3UAlcDQJywjWlod0R5NRaMJ9op88C",
    "dart/cfe/benchmark_data": "3lGik1IK8Qnq7Jmbn9dwFwNcXGThI7y3VpRauVw3A5AC",
    "dart/benchmarks/ffiboringssl": "5J1bcB2JwkaympN71im8tGidV0jMgzJFRVedjnvGlOIC",
    "dart/benchmarks/fficall": "ebF5aRXKDananlaN4Y8b0bbCNHT1MnkGbWqfpCpiND4C",
    "dart/benchmarks/nativecall": "w1JKzCIHSfDNIjqnioMUPq0moCXKwX67aUfhyrvw4E0C"
  }
}
```

The client **package** SHA-256 is
`3e3990fa78aee47ca68c33d6bc87d0da3b7220e49d1ec209eb73d4ec697830b9`.
It is not the raw executable SHA-256 in `cipdClientSha256`.
The raw digest comes from pinned depot_tools `cipd_client_version.digests`,
blob `8f156bc3d8e05c24ef5cf829bd8184fe5a51ec62`.
`cipd_client_version`, blob `ab588ed2659961047a11f036ff1e15b570270062`,
contains selector `git_revision:200dbdf0e967e81388359d3f85f095d39b35db67`.
That selector was resolved to the instance above. It is not an instance ID.

## 4. Metadata resolution and source-backed instance encoding

The user authorized official CIPD **metadata-only** resolution during this
session. No CIPD client, package body, SDK, cache or artifact was downloaded.
Each package in §3 was independently queried at:

```text
POST https://chrome-infra-packages.appspot.com/prpc/cipd.Repository/ResolveVersion
Content-Type: application/json
Accept: application/json
{"package":"<full expanded package>","version":"<selector or instance>"}
```

The response starts with the pRPC anti-XSSI prefix `)]}'` and a newline.
The following JSON supplies `package`, `instance.hashAlgo`,
`instance.hexDigest`, `registeredBy` and `registeredTs`.
All 21 selected SDK package responses use `hashAlgo: SHA256`.

Encoding is **not inferred from sample IDs**. Primary
`luci/luci-go` commit `582698d05177e48f5a7ccfcd79f4b4fa9c192573` supplies:

- [`cipd/common/iid.go:117–138,165–193`][cipd-iid], blob
  `5724c48ac9553d7b92538aa771bad2aac557af94`: append the hash-algorithm byte
  to the decoded digest, then use unpadded URL-safe Base64.
- [`cipd/api/cipd/v1/cas.proto:109–113`][cipd-cas], blob
  `dc23b48d4ffc94d2d860402767a073141951f539`: `SHA256 = 2`.

Thus these IDs encode `bytes.fromhex(hexDigest) + byte(2)`.
The client instance was also queried back by its encoded ID and returned the
same package digest and registration timestamp. This is metadata resolution,
not execution or byte verification of the client/package body.
A query for luci-go commit `200dbdf...` returned HTTP 404. The encoding source
claim therefore names the actually inspected `582698...` commit, not the
unreadable client-build revision.

### SDK DEPS selection and resolved metadata

Scope: Linux x64 host (`host_os=linux`, `host_cpu=x64`), solution `sdk`,
`download_android_deps=True`, `download_reclient=False`, no `custom_deps`
exclusions and otherwise pinned DEPS defaults. The selected 21 packages retain
unconditional testing/benchmark dependencies even though `create_sdk` does
not execute their tests. Changing acquisition exclusions changes this scope.

| Package / SDK destination | Selector in pinned DEPS | Package SHA-256 from ResolveVersion | Registered UTC |
| --- | --- | --- | --- |
| `dart/dart-sdk/linux-amd64` → `tools/sdks/dart-sdk` | `version:3.13.0-103.1.beta` | `7233aedfd239bad1fbd77c61c29e1c2e235f281c80bd0044b6712634972c703c` | 2026-05-06T08:25:34.189649Z |
| `fuchsia/third_party/clang/linux-amd64` → `buildtools/linux-x64/clang` | `git_revision:deb6854eec93529b2bd30178d400ad2ee7665cd4` | `23ccce5492211e9fd700d850b39dda9aec83d0db7adb9d3dad07c8ba65652ba6` | 2026-06-04T03:04:23.663087Z |
| `gn/gn/linux-amd64` → `buildtools` | `git_revision:b8becbd4f7979f63ab3542524b2b4d8db2ce3b52` | `58f2e6d65ead73bf2ff4d729874c904a285b4cbf1f02ffbcfd7e8127acefbfdb` | 2026-07-07T12:05:12.137288Z |
| `infra/3pp/tools/ninja/linux-amd64` → `buildtools/ninja` | `version:3@1.13.2.chromium.4` | `6140f87d6a976f85f3d0e6ae569e0e8e642fcb25cf360d9d4285bafd5f43b4f5` | 2025-11-20T20:17:58.019283Z |
| `flutter/android/sdk/all/linux-amd64` → `third_party/android_tools` | `version:36v3` | `950af585dc98eadc63150224698376b558a448c5fe31fe3d18f0b877b784be2b` | 2025-09-22T21:54:24.508822Z |
| `flutter/java/openjdk/linux-amd64` → `third_party/openjdk` | `version:21` | `8f75bc7ef2cd3e2ea4f0511b9f5e12ed28c8dd2bb8c87bdc3758a02321ffdab3` | 2025-04-08T21:46:34.959562Z |
| `fuchsia/third_party/sysroot/linux` → `buildtools/sysroot/linux` | `git_revision:fa7a5a9710540f30ff98ae48b62f2cdf72ed2acd` | `74292855c62580620ffe9991eb564c22b48381dad5f3506dc5c3de4d1bb2aa55` | 2023-09-07T19:04:43.899383Z |
| `fuchsia/third_party/sysroot/focal` → `buildtools/sysroot/focal` | `git_revision:fa7a5a9710540f30ff98ae48b62f2cdf72ed2acd` | `742e50af41391eaf3f242cef50d9b53dc3051fbdba7a9a788e7da1b6b8a0c2d6` | 2023-09-09T00:38:16.847838Z |
| `dart/third_party/d8/linux-amd64` → `third_party/d8/linux/x64` | `version:15.1.137` | `f5151c49735cca22dea830683b7ea8d9db4252095083467a30485035c0b05670` | 2026-06-17T16:01:02.556460Z |
| `dart/third_party/d8/linux-arm64` → `third_party/d8/linux/arm64` | `version:15.1.137` | `954b55c1dd6600ad7fdc1132761bb0c204531fa24b5467cea95edba93cece749` | 2026-06-17T16:01:09.727950Z |
| `dart/third_party/d8/mac-amd64` → `third_party/d8/macos/x64` | `version:15.1.137` | `5c89d9d50d21d0170db5cdc842a76f24ffb987232f0a57ad1165e70ae8e8ad85` | 2026-06-17T16:01:16.451617Z |
| `dart/third_party/d8/mac-arm64` → `third_party/d8/macos/arm64` | `version:15.1.137` | `f35ca60b68c696e953df4734412e0dd7778202ad0f465d8d0524ea868cdc4f0d` | 2026-06-17T16:01:22.661416Z |
| `dart/third_party/d8/windows-amd64` → `third_party/d8/windows/x64` | `version:15.1.137` | `55d4f70ec9caa0cd1e53178305145fd7607f2cf00a8838192f8785da6827e196` | 2026-06-17T16:01:28.324208Z |
| `dart/third_party/flutter/devtools` → `third_party/devtools` | `git_revision:12d595649f189f1896722623f72599077f476848` | `c3d92850115fdbd1ad9e462bcb2b96a36f3f518c74fdb8086b4d0d4ead8c1caa` | 2026-07-06T23:40:04.888866Z |
| `dart/third_party/co19` → `tests/co19/src` | `git_revision:4e646407a6ab60d1eabfc0c39e39caf0ed7b147e` | `4cbf0b28396559d8304464475367baf79a2139d7dcdb27dcdd4c9239d23771a6` | 2026-07-01T19:09:12.781569Z |
| `infra/3pp/tools/gsutil` → `third_party/gsutil` | `version:3@5.35` | `6169da05b16d242841e9563c5373464547394953140cd22281077473a6b7ef16` | 2025-06-25T12:14:59.271761Z |
| `infra/rbe/client/linux-amd64` → `buildtools/reclient-linux` | `re_client_version:28341fc74c68f05a5c8be35160ada940c4edb969` | `4488196f3cab7f109e7fe77750095c0d0272c235a5a1dd11e4d45a309f68a7cf` | 2025-05-26T14:55:16.212401Z |
| `dart/cfe/benchmark_data` → `pkg/front_end/test/types/benchmark_data` | `sha1sum:a0832fe5edeb158bf63dbe3ec10cf5d00186b3ff` | `de51a293520af109eaec999b9fd77017035c5c64e123bcb756945ab95c370390` | 2025-05-21T13:51:30.835157Z |
| `dart/benchmarks/ffiboringssl` → `benchmarks/FfiBoringssl/native/out` | `commit:a86c69888b9a416f5249aacb4690a765be064969` | `e49d5b701d89c246b29a937bd629bcb4689d5748cc83324545579d8e7bc694e2` | 2019-07-19T12:56:00.504384Z |
| `dart/benchmarks/fficall` → `benchmarks/FfiCall/native/out` | Instance already pinned in DEPS | `79b1796915ca0da9da9e568de18f1bd1b6c23474f53279066d6a9fa42a62343e` | 2020-06-15T09:39:31.267832Z |
| `dart/benchmarks/nativecall` → `benchmarks/NativeCall/native/out` | Instance already pinned in DEPS | `c3524acc220749f0cd223aa78a83143ead26a025cac17ebb6947e1cabbf0e04d` | 2021-11-03T12:05:20.655211Z |

### Reclient conflict: exact condition

[SDK `DEPS:459–470`][sdk-deps] guards `sdk/buildtools/reclient` with
`download_reclient and ...`. Setting that variable to false disables this path.
However, **`DEPS:488–496`** declares a separate path:

```text
Var("dart_root") + '/buildtools/reclient-linux'
package: infra/rbe/client/linux-amd64
version: Var('reclient_version')
condition: host_os == "linux"
```

The second condition does not read `download_reclient`. `--no-rbe` sets the
build's `use_rbe` flag. It does not remove this acquisition dependency.
The helper must retain the pin above or explicitly freeze and review a
`custom_deps` exclusion for `sdk/buildtools/reclient-linux`. Such an exclusion
would be a different selected closure, not the documented 21-package scope.

## 5. Root decision: fixed container, system Python, no package installs

Root selected this bootstrap route during the handoff:

- Container digest:
  `sha256:191d41075f60f79c287735433777c94d38a869d652690fef3db7eae20a20c6d2`.
  The historical Termux builder repository/source names
  `ghcr.io/termux/package-builder`. Preserve the digest, not a moving tag.
- Interpreter: `/usr/bin/python3` from that exact image. Invoke
  `/usr/bin/python3 <pinned-depot_tools>/gclient.py` directly.
- For hooks and wrapper invocations, set exactly
  `VPYTHON_BYPASS="manually managed python not supported by chrome operations"`.
  Keep `DEPOT_TOOLS_UPDATE=0`. Ensure `python3` on the effective PATH is the
  same selected `/usr/bin/python3`; pinned `vpython3` uses PATH lookup.
- Use image-provided Git and imported third-party modules. Record the actual
  interpreter, Git, imported module paths and their hashes on GitHub.
  Record the image/runtime identity and effective environment as well.
- Set internal `pythonBootstrap.kind=container-system-python`,
  `python=/usr/bin/python3`, `vpythonBypass` to the exact phrase above and
  `allowPackageInstall=false`, as included in §3.
- Do **not** install the standard depot manifest, vpython CPython or wheels.
  Do **not** install packages with apt or pip. A missing import fails the
  hosted attempt. Do not silently change interpreter, image or bootstrap.

The immutable image identifies the selected preinstalled host bytes. It does
not prove those bytes are compatible with the candidate depot_tools. No image
was pulled or inspected locally, and this research does not claim a measured
interpreter version for the digest.

### Concrete source compatibility contradiction

The historical builder source at
`1b6180296c5b6c302f8c9bc9e1ed0b1e6f865c80` has:

- [`scripts/Dockerfile:7`][termux-dockerfile], blob
  `592609c87aeea91c15a089819c9c3d5f879eb2dd`: `FROM ubuntu:26.04`.
- [`scripts/setup-ubuntu.sh:75`][termux-setup], blob
  `efa182d608acd446242c8c839f08ee9dd99faea0`: installs `python3.14-venv`.
- Proposed depot `gclient.py:105` imports `gclient_utils`.
  `gclient_utils.py:16` unconditionally imports `pipes`; line 372 calls
  `pipes.quote`. Its blob is `95006cf0beb3ed3258e2cf09876a01fce949002c`.
- CPython commit `60403a5409ff2c3f3b07dd2ca91a7a3e096839c7` (the resolved
  `v3.13.0` release) states that `pipes` was removed in
  [`Doc/whatsnew/3.13.rst:180–187,1565–1566`][python-pipes], blob
  `a47d5e077a357b8de2e79ca92f90b279c593ae90`.

Therefore the proposed depot revision is incompatible with a stock Python
3.13+ interpreter lacking `pipes`, before sync begins. The builder source
points at Python 3.14-era inputs. The chosen digest's actual interpreter and
import availability must be recorded on GitHub to determine whether this
source contradiction occurs in that exact image. If it does, stop. Resolve it
through a separately reviewed depot/image/bootstrap decision. No source shim,
monkey patch, alternate unpinned interpreter or package install is approved.

Pinned `auth.py:9` also imports third-party `httplib2` (blob
`de9ecfd4152d55d9a40a8152ca80c0e5aca0ac97`). Record actual imports and paths;
do not assume a standard-library-only bootstrap. A missing required import is
another hosted blocker under root's no-install decision.

### Why the standard bootstrap is excluded

At depot revision `580b4ff...`, `vpython3`, blob
`1ff7a2520cc9149a86132def5890603b0fa017fa`, checks the bypass phrase at line 7
and executes `python3` at line 33 before its default CIPD setup. Without the
bypass, `cipd_bin_setup.sh`, blob `8353335e2b29568d4d801257078397a26234fb41`,
ensures the whole `cipd_manifest.txt` into `.cipd_bin`.

`cipd_manifest.txt` blob `7ce6b19faf5e0f546cfbc04422a19e9f7367503f` uses
`$ResolvedVersions cipd_manifest.versions`, blob
`243757f42e9d417a3cb3a69d364a49c6f7a10a16`. It selects
`infra/rbe/client/linux-amd64` at
`LCOZhNACP54nV-xYsKIGGOzlFnVyacNwmv4YzqxxgOYC`, a different instance from
SDK `RIgZbzyrfxCef-d3UAlcDQJywjWlod0R5NRaMJ9op88C`. The agreed flat
package-to-instance map cannot express both at different install roots.
Root's bypass excludes that entire standard manifest and resolves this map
conflict. Keep the selected SDK map at 21 distinct packages.

For audit only, the earlier standard-bootstrap candidate queries resolved:

| Excluded candidate package | Selector | Immutable instance | Package SHA-256 |
| --- | --- | --- | --- |
| `infra/3pp/tools/cpython3/linux-amd64` | `version:2@3.11.6.chromium.30` | `B7J5-MZtfQAS-uKI14fMQAcXkcZHXlyXW3eDpCfjUd8C` | `07b279f8c66d7d0012fae288d787cc40071791c6475e5c975b7783a427e351df` |
| `infra/3pp/tools/git/linux-amd64` | `version:2@2.41.0.chromium.11` | `f87PEeZv8vqHXk1c4RrhB97A35WKqP4ivxnHYDInJDIC` | `7fcecf11e66ff2fa875e4d5ce11ae107dec0df958aa8fe22bf19c76032272432` |

Those entries are **not selected** and must not be added to the SDK map.
No standard vpython interpreter/wheel installation is permitted. No standard
manifest tool or Python-wheel selector is treated as an active unresolved
acquisition dependency under the root-approved route.

## 6. Sync, installed closure, hooks and actual revinfo

The agreed execution order is hosted-only:

1. Fetch and verify the exact SDK and depot commits. Disable depot self-update.
   Verify raw CIPD executable SHA-256 **before execution**. Use its immutable
   instance ID for client acquisition and prevent an unverified selector-based
   self-update from replacing it.
2. Freeze the `.gclient` configuration and chosen bootstrap route. Preserve
   solution name `sdk` and the reviewed custom variables/exclusions.
3. Run `gclient sync --nohooks --noprehooks` on the hosted runner.
4. Capture `gclient revinfo --actual --output-json` and verify Git identities.
   Independently inventory the **installed** `.cipd` deployment state/pins for
   every selected root. Match expanded package names, instances and destinations
   exactly. Reject missing, unexpected, conflicting or unresolved entries.
   Treat `.versions` markers as corroboration where provided, not a universal
   complete inventory format. Verify content/deployment integrity separately.
5. Only after closure checks pass, run the reviewed `gclient runhooks`.
   Preserve pre-hook evidence, hook logs and the effective post-hook state.
6. Build both Android `create_sdk` targets in the same run attempt. Export the
   fresh SDK trees before Termux's generic packaging/ELF-cleaner path.

### Why revinfo is not enough

Pinned depot `gclient.py`, blob
`59e2b4c5197928bdba1ef69bdbe637d7dfe471c1`, defines `--nohooks` and
`--noprehooks` at `3357–3365` and `revinfo --actual --output-json` at
`3670–3714`. `gclient.py:550–565` renders CIPD dependencies as
`https://chrome-infra-packages.appspot.com/p/<expanded-package>/+/<instance>`.
The JSON formatter at `2421–2425` splits revisions on `@`. Therefore a CIPD
entry can have the instance embedded in `url` and `rev: null`; a Git-only
parser that requires every `rev` to be populated is wrong.

Pinned `gclient_scm.py`, blob `6ade70bd716d45d636f42c684b9fa56902ffc028`,
at `1866–1898` obtains the CIPD instance through its ensure-file-resolve cache
or `cipd describe` using the configured selector.
`CipdRoot.resolved_packages()` at `1671–1674` can call
`ensure_file_resolve()` at `1768–1788`. That is selector resolution, not an
independent read of the installed payload. A fresh resolution can agree with
the lock even when the installed package state differs. Keep the separate
installed `.cipd` cross-check before any hook.

`CipdRoot._create_ensure_file()` at `1704–1715` emits
`$ParanoidMode CheckPresence`, not a claim of full byte-integrity measurement.
The eventual helper must bind actual fetched/installed bytes and selected
versions, not only compare another metadata resolution result.

## 7. Android and host compiler inputs

All SDK paths below are at `04bcd1036cdc799ac6564988f159ee454d42c822`.

| Source | Blob SHA-1 | Verified input/behavior |
| --- | --- | --- |
| `build/toolchain/android/android_toolchain.gni` | `9a3e39bf9004540b453b216e04b7a69d3aa1c372` | `cc`, `cxx`, linker, `llvm-strip`, `llvm-readelf`, `llvm-ar`, `llvm-nm` come from the checkout's Android NDK prebuilt bin directory |
| `build/config/android/config.gni` | `dfeccda917d8753e12310f9c886b84c8552ded7f` | NDK root `third_party/android_tools/ndk`; Linux x64 host prebuilt directory; API 24 for arm64/x64 |
| `build/config/sysroot.gni` | `27ea1ea339f8b47f4265a5fdd8e25c662d254dc2` | Android uses NDK toolchain sysroot; ordinary host Linux uses `buildtools/sysroot/linux`, while riscv64 uses focal |
| `build/config/BUILDCONFIG.gn` | `cfb06870be95aba3455771a7576b1b432b454331` | Android target toolchain and Linux Clang host toolchain are separate |
| `tools/gn.py` | `88b05a4b4ebd2d21003432ff762374200d56a6ba` | `--no-rbe` controls `use_rbe`; Linux default Clang uses `dart_sysroot=debian`; non-product release preserves develop runtime behavior |
| `build/config/android/BUILD.gn` | `66f9c4960440dbe76598aafeaad2e072431b9855` | Android executable `-fPIE` / `-pie` source intent |
| `build/config/compiler/BUILD.gn` | `2932b8533fb3b30999f5b4ddf36b9079f6dfffd5` | Android max page size 65536 and API-bearing target triples |
| `tools/generate_package_config.py` | `35b18bb6647a1a7a79335858c4d5b9f7d14e2e78` | First DEPS hook executes the CIPD host Dart SDK, not the just-built Android VM |
| `tools/generate_sdk_version_file.py` | `85354a6d03b877e765984429882032833d6bd5d1` | Generates the SDK version file from source |
| `tools/generate_large_tests.py` | `7b5c2009036dfe019db29c47e6fbaec0f6cc3d6b` | Executes generators with the CIPD host Dart SDK |
| `tools/buildtools/update.py` | `b7a7510825f38715b08d14aa9c37bb97f8be4e22` | On Linux, creates GN/clang-format links; its Google Storage executable download branch is Windows-only |

The Fuchsia Clang package is therefore an input to host tools. It is **not**
the source-selected Android target compiler. The Android SDK CIPD instance in
§3 locks the package object, but its NDK `source.properties`, actual compiler
version, sysroot contents and tool executable digests still require hosted
inspection after pinned acquisition. No separate numeric NDK revision is
inferred from the package tag here. Driver NDK `28.2.13676358` and CMake
`3.22.1` remain separate inputs and must not silently replace the SDK NDK.

Preserve the already locked Termux invocation and ABI mapping:

```text
./tools/build.py --no-rbe --arch arm64 --mode release --os android create_sdk
./tools/build.py --no-rbe --arch x64 --mode release --os android create_sdk
arm64-v8a -> out/ReleaseAndroidARM64/dart-sdk
x86_64   -> out/ReleaseAndroidX64/dart-sdk
```

These commands are source quotations for the hosted helper. They were not run
locally. The generated SDK already includes GN-declared strip operations.
Record their actual tools/commands before final hashes. Do not run the generic
Termux ELF cleaner on exported SDK binaries and do not restore flags in old
`.deb` members as a substitute for source compilation.

## 8. Historical and current hosted evidence

Primary Termux run [36575536133][termux-run], attempt 1, source
`1b6180296c5b6c302f8c9bc9e1ed0b1e6f865c80`, workflow
`.github/workflows/packages.yml`, conclusion success:

- AArch64 job `109430068747`: success. Log read observed depot_tools clone at
  `2026-09-29T13:37:04.9305517Z`. No immutable depot ref or CIPD package IDs
  appeared in the acquisition/identity-filtered results read for this note.
- x86_64 job `109430068749`: success. Log read observed depot_tools clone at
  `2026-09-29T13:36:13.3388611Z`, followed by the four SDK hooks at
  `13:38:54.0415371Z`, `13:38:54.2566064Z`, `13:38:59.5772334Z` and
  `13:38:59.6940359Z`.
- Both job reads exposed image digest
  `sha256:191d41075f60f79c287735433777c94d38a869d652690fef3db7eae20a20c6d2`.
  Root subsequently selected that fixed digest for the system-Python route in
  §5. The historical log does not identify every preinstalled interpreter or
  import. Hosted measurement remains required.

Repeated full-log reads also hit TLS/timeouts. The successful reads above,
not the failed calls, are the evidence boundary. No historical bootstrap or
CIPD instance is invented from the clone timestamp.

Current JSON run [47350295704][json-run], attempt 1, PR-head source
`97529e824d29fd676bababd8368f907901e7727f`: stage job `145105555170` failed
at `2026-12-04T14:20:18.2817419Z` with:

```text
runtime-blocked: arm64-v8a: ELF is neither a PIE nor a shared object (eType=3, interp="/system/bin/linker64", df1Pie=false); sdkPath="bin/dart"
```

The source-regression jobs succeeded. Product/extension build was skipped.
This remains an acquired-binary failure, not a source-build attempt or proof
that either freshly built SDK satisfies the ELF classifier.

## 9. Remaining gates and explicit blockers

1. **Bootstrap compatibility.** Root froze the container-system-Python route
   and prohibited standard depot/vpython/package installs. The Python `pipes`
   contradiction in §5 remains an explicit gate until the exact image's
   interpreter/import evidence is recorded. Fail on missing imports.
2. **Actual immutable-host measurements.** The selected container digest is
   fixed. Record actual Python/Git/import paths and hashes, effective PATH and
   environment, image/platform identity and resource budget in the hosted run.
   No `ubuntu-24.04` label, mutable container tag or apt/pip repair substitutes
   for that root decision.
3. **Actual Git/dependency closure.** Persist the exact `.gclient`, selected Git
   URLs/revisions and actual installed CIPD pins. Reject moving refs or extra
   inputs. The SDK DEPS source is fixed, but no hosted sync/installed comparison
   has occurred for this proposed producer.
4. **Android package contents.** Inspect the pinned Android NDK/sysroot and
   actual target/host compiler, linker and strip bytes on GitHub. Metadata alone
   does not prove their version/layout or successful GN consumption.
5. **Same-attempt execution.** Both fresh `create_sdk` builds, pre-cleaner SDK
   exports, staged native/data inventories, receipt and product/extension byte
   equality must bind to the same current run attempt and checked-out JSON
   producer source. Old Termux or mirror artifacts do not satisfy this gate.
6. **Acceptance remains separate.** Strict all-ELF PIE/shared classification,
   ABI/dependency closure, 16 KiB ELF/APK compatibility, JSON parity, full format
   artifacts, Next-UID child execution, lifecycle/cancellation, signer/device
   and promotion evidence remain required. No availability is granted.

Only this research file was authored. Local operations were source/text and
Git metadata inspection, GitHub source/job/log reads, authorized CIPD metadata
queries and in-memory digest/instance representation work. No build, test,
lint, analyze, package/dependency installation, emulator, native compilation,
artifact/installer/SDK/cache download, Git mutation, workflow dispatch or
subagent was used. No validation success is claimed. The lead owns commits and
cloud validation.

[sdk-deps]: https://github.com/dart-lang/sdk/blob/04bcd1036cdc799ac6564988f159ee454d42c822/DEPS
[termux-recipe]: https://github.com/termux/termux-packages/blob/d0f94da1e578a0c9550a84d408bc8ed0003882ec/packages/dart/build.sh
[flutter-deps]: https://github.com/flutter/flutter/blob/ad80825c24d770a19e33f67800fc0338a3b89ec7/DEPS
[depot-mirror]: https://github.com/rust-skia/depot_tools/tree/580b4ff3f5cd0dcaa2eacda28cefe0f45320e8f7
[cipd-iid]: https://github.com/luci/luci-go/blob/582698d05177e48f5a7ccfcd79f4b4fa9c192573/cipd/common/iid.go
[cipd-cas]: https://github.com/luci/luci-go/blob/582698d05177e48f5a7ccfcd79f4b4fa9c192573/cipd/api/cipd/v1/cas.proto
[termux-dockerfile]: https://github.com/termux/termux-packages/blob/1b6180296c5b6c302f8c9bc9e1ed0b1e6f865c80/scripts/Dockerfile
[termux-setup]: https://github.com/termux/termux-packages/blob/1b6180296c5b6c302f8c9bc9e1ed0b1e6f865c80/scripts/setup-ubuntu.sh
[python-pipes]: https://github.com/python/cpython/blob/60403a5409ff2c3f3b07dd2ca91a7a3e096839c7/Doc/whatsnew/3.13.rst
[termux-run]: https://github.com/termux/termux-packages/actions/runs/36575536133
[json-run]: https://github.com/azurekiln2333/qflistudio-json/actions/runs/47350295704
