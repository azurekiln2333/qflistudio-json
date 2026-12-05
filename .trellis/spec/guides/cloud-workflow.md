# JSON Cloud Workflow Guide

## Source of Truth

`.github/workflows/app-installers.yml` is the JSON package verification and
installer workflow. It runs on pushes to `main`, pull requests targeting
`main`, and an explicit publication dispatch. The separate
`.github/workflows/resolve-lock.yml` is a manual lock-resolution utility, not a
PR build or test gate.

Read [`../cloud-only.md`](../cloud-only.md) for the required local/cloud
boundary, pinned toolchains, artifact retention, and signing policy. Read
[`../backend/unsigned-packages.md`](../backend/unsigned-packages.md) for package
contents, exact-run provenance, and the central release manifest.

## Validation Flow

- The `verify` job uses the enforced committed dependency lock, runs Python
  packaging regressions and product analysis/tests, and checks content
  reproducibility.
- Platform package jobs depend on `verify`. The OHOS job builds the unsigned
  HAP and APP pair, checks the nested HAP against the standalone HAP, and runs
  native verification before staging.
- The `all-six` gate consumes the six installer sets and six native-input sets.
  It validates exact-run metadata and package checksums before the workflow can
  publish a release.
- Publication runs only after the all-six gate and only through the approved
  main-branch workflow dispatch. Unsigned or debug-signed outputs remain
  evidence; they are not production-signed releases or device acceptance.

## Evidence Rules

- Validate source through GitHub Actions. Do not run local builds, tests,
  analyzers, linters, dependency restore, SDK installation, or package
  generation.
- Inspect workflow status and logs with GitHub metadata. Keep downloaded
  artifacts, SDKs, build caches, and package outputs out of the workspace.
- Record the exact source SHA, run ID/URL, job conclusions, package checksums,
  and signing limitation in the owning Trellis task or development record.
- Keep pull-request checks green before merge. After pushes to `main`, inspect
  every workflow for the final main SHA.
- If a gate requires the current run attempt, rerun all its producer jobs in
  that attempt. Rerunning only a failed platform leaves successful platforms'
  earlier-attempt artifacts in the same run. `all_six_gate.py` must reject that
  mixture; do not rewrite build facts or relax its identity comparison.
- Read [Android SDK input checks](../backend/android-sdk-inputs.md) before
  changing CIPD deployment checks or their failure diagnostics.

For package-specific acceptance and limitations, follow
[`../backend/unsigned-packages.md`](../backend/unsigned-packages.md).
