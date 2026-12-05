# CIPD content verifier: PROPOSAL ONLY

Status: **PROPOSAL ONLY; no acceptance or implementation authorized.** This
records completed source research and planning. The current integer return-code
`5` plus fresh bounded empty-result JSON gate remains unchanged. Nonempty
actions, invalid evidence and diagnostic failures cannot become success. See
`.trellis/spec/backend/android-sdk-inputs.md` at `c6556e7ee258f308993ceea80d3b0a692cb50705`.
Root owns review, commits and hosted validation. P5 diagnostics remain observations.

## 1. Pinned facts and bounded lookup

Inputs: LUCI `3a05b9437e30d94dc2a107c1a3448cd8b50bc537`, depot_tools
`2eb244887ed0a8863c7fa5ac2f118cb767c78dc4`, package
`fuchsia/third_party/sysroot/linux`, instance
`dCkoVcYlgGIP_pmR61ZMIrSDgdrV81BtxcPeTRuyqlUC`. The instance encodes SHA-256
`74292855c62580620ffe9991eb564c22b48381dad5f3506dc5c3de4d1bb2aa55`
plus algorithm byte `2`, using unpadded URL-safe Base64.

The builder's site root is `/work/checkout`, mapped to the hosted runner's
`$RUNNER_TEMP/json-sdk-build/checkout`. Deployment metadata is:

```text
<root>/.cipd/pkgs/<slot>/description.json
<root>/.cipd/pkgs/<slot>/_current
<root>/.cipd/pkgs/<slot>/<expected-instance>/.cipdpkg/manifest.json
```

Slots are allocated numeric indices, not package digests. Bounded immediate-child
lookup must uniquely match description fields `subdir=sdk/buildtools/sysroot/linux`
and `package_name=fuchsia/third_party/sysroot/linux`. Require Linux `_current`
readlink equality with the expected instance. Read the literal instance path,
not through `_current`; reject symlink parents. CIPD's own description reader
can write legacy fixups, so use raw reads for read-only observations.

Manifest fields are `format_version`, `package_name`, optional `version_file`,
`install_mode`, `actual_install_mode`, `files`. Each file has `name`, `size`,
optional `executable`, `writable`, `modtime`, `win_attrs`, `symlink`, `hash`.
Names are destination-relative. Regular hashes encode digest plus algorithm,
not hexadecimal. Symlinks have target text, zero size and empty hash. Extraction
generates `files[]` and rewrites the manifest; these are not original ZIP bytes.

Despite its API comment, pinned `CheckIntegrity` only checks presence and link
reachability: `deployer.go:1352` retains the content-check TODO. Installed
inventory proves recorded tuples, not bodies; deployed metadata alone proves
neither current content nor original archive identity.

## 2. Original ZIP cache

An explicitly selected cache stores the raw ZIP without extension at
`<cache>/instances/<instance>`. `-cache-dir` precedes `CIPD_CACHE_DIR`; the
read-only counterpart uses `-read-only-cache-dir` or `CIPD_READ_ONLY_CACHE_DIR`.
No shard or package-name subtree exists. Persistent default eviction age is
48 hours since last CIPD access, evaluated against client/cache launch; state
synchronization interval is eight hours. Retention is not guaranteed. The
implemented GC is age-based, despite a stale size-limit comment.

Without persistent selection, `<root>/.cipd/tmp/dl_<random>/<instance>`
self-destructs on close; without a root, the prefix is system-temp
`cipd_dl_<random>`. Pinned gclient supplies no cache flag. Image-effective cache
environment was not measured. `.cipd/tagcache.db` and depot's special
`.cipd_client_cache` self-update cache do not establish retained sysroot bytes.
Lookup only the exact selected path; absent selection means unavailable, not
recursive discovery or repair.

## 3. Proposed verification contract

1. **Authenticate inputs.** On a separately approved hosted acquisition path,
   hash complete original ZIP bytes against the locked IID digest. Verify original
   manifest package identity. A filename, server response, local manifest hash,
   re-ZIP or tree digest cannot substitute. Complete coverage requires all 21
   selected packages; sysroot-only evidence stays explicitly scoped.
2. **Derive expected deployment.** Stream every member under finite count,
   member, total and decompression budgets. Check CRC/completion and ambiguous
   ZIP structures. Reject duplicates, aliases, unsafe names, unsupported types
   and ownership collisions. Derive body hashes, lengths, types, permissions and
   exact emitted link targets independently. Pin legacy writable-bit handling,
   copy override, service filtering, generated version files and manifest
   rewriting. Preserve raw ZIP targets separately from extractor-transformed
   targets. Validate descriptions, current pointers and actual copy mode.
3. **Separate authenticity from reachability.** Compare symlinks with `lstat`
   and exact `readlink`, without dereferencing. An absent referent required by
   any authenticated owner is corruption. Absence can be archive-authentic only
   inside a complete closed ownership/link graph where that referent is not
   required. External targets, cycles and ambiguous intermediate-link semantics
   remain unsupported/unverified. Authentic dangling links establish neither
   compiler usability nor permission to disregard CIPD actions.
4. **Close the namespace.** Union fully qualified destination/package/IID/member
   ownership across packages, implicit directories, independently verified Git
   owners and explicitly generated/service files. GN's `sdk/buildtools` overlaps
   nested destinations. Enumerate the declared namespace without following
   links and compare exact sets. Expected-only hashing cannot detect extras.
   Full-workspace claims additionally require an authenticated source baseline
   and phase-specific generated-file contract.
5. **Measure coherently.** Require an exclusive no-mutator phase, anchored
   descriptors and before/after identities; per-file stability alone is not a
   coherent snapshot. Recheck post-hook/build mutations under an explicit
   contract. Bind source, client, depot, image, verifier, run, attempt, ABI,
   complete tuple set, counts and canonical inventory digest.

## 4. Non-weakening and adoption dependencies

Never flatten identities, accept subsets, suppress duplicate slots, match
prefixes/basenames, resolve mutable selectors or normalize beyond the existing
single optional terminal slash. Correct bytes at the wrong destination fail.
Do not sample four links, ignore hidden/nested/unreadable entries, truncate
coverage, blanket-exclude `.cipd`/`.versions`/`.git`, or hide cross-owner clashes.
Do not trust CRC/size/mtime/local hashes instead of bodies; accept regular-file
substitutes, unexpected hardlinks/special files, symlink parents or races; or
collapse target spellings with `resolve`/`normpath`. Missing archives or unknown
ownership mean incomplete evidence, never success. No repair, target creation,
pin substitution, presence-only fallback, stale receipts or generic relink bypass.

Adoption requires explicit spec review and hosted negative vectors: changed
same-size body/target, missing required referent, authentic absent nonmember,
wrong tuple, duplicate/extra slot, hidden extra, nested collision, generated-file
mismatch, ambiguous ZIP, unsafe link graph, mutation and unavailable/oversized
input. Current gate remains blocking throughout proposal review. Build, ELF,
device, signing and release acceptance remain separate.

## 5. Exact primary source fingerprints

Official source prefixes: `https://chromium.googlesource.com/infra/luci/luci-go/+/`
and `https://chromium.googlesource.com/chromium/tools/depot_tools/+/`, followed
by the respective revision above. LUCI paths below start `cipd/client/cipd/`.

| Source and decisive lines | Git blob | Decoded-source SHA-256 |
| --- | --- | --- |
| `deployer/deployer.go:46–73,229–256,536–569,1031–1155,1297–1400` | `d159b38d0b89994b62d82812e302fa8d7de8b6be` | `f12f89a62fe538026f7be3ada1cc0f2974c66b521535c66cbdc45d193f6b7eeb` |
| `pkg/manifest.go:26–103` | `a1dff26fbf441d94330f74ee4c731f0308650923` | `9de19f6d15a3bdbc16a4eb6b39bceedde57a0ad6d8c7b07f011cd7beb32594f0` |
| `reader/reader.go:171–254,320–344,531–563` | `5ff5b84e1fad042c21bf70001639d78bbc36fb26` | `1bed97979e113f20cd4de6502d48f9dc6ca5c5e1eb17a1644bfce3cedd21dbfa` |
| `client.go:124,559–574,871–879,921–927,1039–1089` | `a6b0a7c7f645dfa2c056a2bff7bf3f4bc5cade8c` | `dcbec802bb64af152f096bd3fec1984fc549fa4b5974874a6693e4fb8eddb23e` |
| `internal/instancecache.go:48–59,145–182,210–225,284–303,375–410,504–545` | `534e42e203fc370fb5e748da9aa37701bf28fbac` | `3b9177e5172deaaa32fbec49f2ba655863e2db7f9dddd71b674a9cda7a3f76a8` |
| depot `gclient_scm.py:2438–2445,2464–2473` | `8726e7f2ff5c50afa866e542994b2af39a6fe51f` | `fe5004a9413f81617c8e9ddc1f7320695c2508559f009d1227ef50cb7f0cf7ec` |
| depot `cipd:295` | `bdd08b40f93b2a2a74fca2e386caae17c8bb027d` | `f64569f1bf5a3978724af8901af51b6462e4e8a64510b405e66c9dce3f1b55bc` |

Freeze: source-only research, model `newapi/gpt-6.1-sol/max`. No package body
was acquired or inspected. No new research, code, local validation, CI, Git
mutation, nested agent or watchdog contact occurred during persistence.
