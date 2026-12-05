# JSON Backend and Packaging Guidelines

## Scope

This layer covers repository automation and package handoff: GitHub Actions,
Python CI helpers, release metadata, and OHOS/Android package evidence. The app
has no online JSON backend. Product parsing and schema validation are frontend
local operations.

## Pre-Development Checklist

1. Read [`../cloud-only.md`](../cloud-only.md) for hosted validation, pinned
   inputs, artifact retention, and signing boundaries.
2. Read [`unsigned-packages.md`](unsigned-packages.md) before changing the
   OHOS producer, native verifier, finalizer, stager, all-six gate, or release
   manifest.
3. Read `tool/ci/native-contract.json` and the relevant helper before changing
   native input or package verification.
4. Inspect `.github/workflows/app-installers.yml` and
   `.github/release-artifacts.json` before changing a workflow artifact name or
   central signing handoff identity.
5. Read `tool/ci/test_packaging.py` and the relevant product source/tests. Keep
   new packaging regressions in the GitHub verify job.
6. Read [`android-sdk-inputs.md`](android-sdk-inputs.md) before changing the
   Android source SDK's CIPD checks or failure diagnostics.

## Source Map

| Area | Source | Contract evidence |
| --- | --- | --- |
| Hosted verification and platform jobs | `.github/workflows/app-installers.yml` | PR-triggered `verify`, platform, OHOS, and `all-six` jobs |
| Central consumer identities | `.github/release-artifacts.json` | `tool/ci/test_packaging.py` |
| OHOS package inspection | `tool/ci/ohos_packages.py`, `tool/ci/build_ohos.py` | `tool/ci/test_packaging.py` |
| Native input and packaged-library verification | `tool/ci/native_dependencies.py`, `tool/ci/native-contract.json` | `tool/ci/test_packaging.py` and cloud native gate |
| Package finalization and staging | `tool/ci/finish_platform.py`, `tool/ci/stage_artifact.py` | `tool/ci/test_packaging.py` |
| Six-platform and release gates | `tool/ci/all_six_gate.py`, `tool/ci/publish_release.py` | cloud `all-six` and publication jobs |

## Quality Check

- Preserve fixed SDK, Flutter, core, native-source, lock, and package
  identities. Do not silently widen or regenerate dependency inputs.
- Bind packages, checksums, producer facts, native evidence, commit, run ID, and
  attempt. An extension or artifact filename alone proves no package content.
- Keep the OHOS `HAP`/`APP` pair unsigned and validate the APP's nested HAP.
  Keep Android release APK output debug-signed or unsigned in this repository.
- Keep production credentials and signing in the private `qflistudio-release`
  repository. JSON has no approved OHOS signing profile.
- Keep synthetic package tests in the GitHub verify job and real platform
  builds in their hosted jobs. Do not run Python tests, builds, linters, or
  package tools locally.
- Build and test workflows must include a `pull_request` trigger. Merge only
  after all required PR jobs succeed. See [`../cloud-only.md`](../cloud-only.md)
  for evidence and acceptance boundaries.
