# Original sysroot archive evidence

The original locked sysroot archive contains the four observed relative links.
Their named sibling targets are absent from this archive. This proves those
original entries, not installed-byte integrity, the full SDK input closure,
compiler usability or permission to bypass the existing CIPD gate.

## Exact hosted execution

- Repository: `azurekiln2333/qflistudio-json`, PR 2.
- PR head: `1c4d28ec053ebbac7379f7641cc55896be4cab2d`.
- Actually checked-out PR merge source: `5f63502d3a9e4119f84e62086a8f38ef971075d4`.
- Workflow: `.github/workflows/cipd-sysroot-evidence.yml`.
- Run: `47510607460`, attempt `1`, job `145644758413`, success.
- All 37 focused regressions passed at `2026-12-05T10:41:29.3321312Z`.
- The real evidence JSON was emitted at `2026-12-05T10:41:30.6607074Z`.

The helper and tests were committed at `53c38ff9fa5b91f128671d13b65e26e0ba1d8f7f`.
The workflow-only correction at `1c4d28e` moves `runner.temp` from job environment
to step environment. The earlier run `47510198681` failed validation before any
job: `(Line: 31, Col: 28): Unrecognized named-value: 'runner'`.

The inspector's SHA-256 is
`8573ccaba6a3fecbea0c51dc9ba6b425ed54278def7b213fa510a2fec1aef0f9`.
The tests' SHA-256 is
`274f29dbf9c8a7835b2b292a45d817a4befb826658145e2fefafa145ae61387d`.

## Authenticated original facts

| Fact | Observation |
| --- | --- |
| Package | `fuchsia/third_party/sysroot/linux` |
| Instance | `dCkoVcYlgGIP_pmR61ZMIrSDgdrV81BtxcPeTRuyqlUC` |
| Complete raw archive bytes | `186388923` |
| Complete raw archive SHA-256 | `74292855c62580620ffe9991eb564c22b48381dad5f3506dc5c3de4d1bb2aa55` |
| Central-directory names | `4103` |
| Original manifest name | `.cipdpkg/manifest.json` |
| Original manifest bytes | `162` |
| Original manifest SHA-256 | `3ae1bca59be4b8072eaddf737cb570a5286e55dd13ddd5bb9ac708f3c97d28dd` |
| Original manifest format | String `1.1` |
| Original manifest package | `fuchsia/third_party/sysroot/linux` |

Every row below is a symlink with exact raw target hex
`6c6962474c2e736f2e312e322e30`, decoded as `libGL.so.1.2.0`.

| Original member | Named sibling present in this archive |
| --- | --- |
| `usr/lib/aarch64-linux-gnu/libGL.so` | No |
| `usr/lib/arm-linux-gnueabihf/libGL.so` | No |
| `usr/lib/i386-linux-gnu/libGL.so` | No |
| `usr/lib/x86_64-linux-gnu/libGL.so` | No |

Acquisition ran on the GitHub-hosted runner through the fixed official CIPD
download URL and an allowed HTTPS redirect. The helper hashed the complete raw
ZIP before parsing, bounded and cross-checked central/local metadata, and read
only the original manifest and four link bodies with complete CRC/deflate
checks. It neither extracted nor deployed payload files. Private scratch was
cleaned by the hosted process. No archive or artifact was downloaded locally.

## Comparison and limits

Earlier installed observations belong to a different run, `47501316932`,
attempt 1, job `145615832697`, PR head
`1b37fa261fa1164cf6b9f71f69b987f63d06d88e`. At
`2026-12-05T08:56:06.3556992Z`, its checker returned 0 with four relink actions.
That `check.json` was 565 bytes, SHA-256
`64b44c64f5f92e9cfc4b9258a757bfc944781f430cbb818547217ff0bac120a4`.
The deployed manifest was 610699 bytes, SHA-256
`8a27d545b8f37d23e2e8a692b59822465a0ce6788d07fbccf361d53e7eca1849`.
Its four rows and actual readlinks used the same target text, and the actual
target probes returned ENOENT. These remain separate historical observations,
not a coherent installed snapshot for the archive-evidence run.

The evidence JSON explicitly records false for all-member-body verification,
installed-content verification, all-21-package verification, compiler usability
and CIPD gate acceptance. A sibling absent from this one package does not prove
that no other selected package/source owner requires it. The helper assumes its
private file has one writer; it does not claim concurrent-mutator snapshot
protection.

The current exact destination/package/instance equality and integer exit-5 plus
fresh empty-result gate remain unchanged. No repair, target creation, link
rewrite, exemption, package change or capability promotion is authorized by
this evidence. The separate `cipd-content-verifier-proposal.md` remains a design
proposal requiring a reviewed adoption decision and complete hosted coverage.
