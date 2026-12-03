# Next amendments 2–4 adoption — 2026-12-04

Authority: `azurekiln2333/qflistudio-next`, revision 1 amendment 4,
`bd9a9e5fd29ed2fbdaef3309efb719ea43fcbfcd`.
The lead read immutable Git objects from the contract checkout. The exact
design blob is `9ea3fe76c25afe3e007d338c06b15d4dd84892fc`; the implementation
plan blob is `5c3356c780153bfdceb9601bffd610b63ce3fe75`.
All paths below are relative to `.trellis/tasks/12-02-cross-app-toolchains/`
in that repository.

## Adopted changes

- Amendment 2, `9e74ae678acf87573700161c38bc83e4aa09334f`, closes lease
  version strings to positive signed-64-bit decimal values. It defines entry
  path admission, numeric-token semantics, and the separation between
  untrusted envelope rejection and accepted semantic errors. Next owns the
  complete private snapshot, capped at 32 MiB, 4096 files, 64 components and
  240 UTF-8 path bytes. SDK assets have a separate inventory. Ancestors need
  search permission; final descriptors still require their ownership checks.
- Amendment 3, `2ceb001003b4185b01544242116bb7fb0d07e1e4`, specifies recursive
  canonical escaping and scalar-value key order. The four exact byte/digest
  vectors live in `research/capability-canonical-vectors.json`. It requires
  queryModes only for query, compiled ABI agreement before acceptance, and
  accepted semantic rejection of escaped NUL in entry/argv. Semantic diagnostic
  text remains distinct from capability strings and path/identity tokens.
- Amendment 4 closes engine, archive ID and artifact ID to decoded visible
  ASCII fullmatch `[\x21-\x7e]{1,64}`. They are opaque exact identities, never
  path, URI or shell inputs. Preserve path rules, action membership, uniqueness
  and object schemas. Hosted A45 covers each affected boundary.

The lead also read `research/amendment2-review-receipt.md`,
`research/amendment3-review-receipt.md`,
`research/amendment4-review-receipt.md` and the canonical primitive vectors.
Those vectors are source fixtures, not complete capability documents or
executed results.

## Implementation ownership

- p2 owns runtime input preparation, staging records and its hosted test source.
- p3 owns the independent Android module, package inspector, canonical manifest
  generator and its hosted test source.
- p4 reviews the product/Core interface and product execution service.
- p5 owns the real PIE driver, its CMake configuration and hosted driver tests.
- The host author owns Android host admission, process-wide cleanup ownership,
  cancellation/response commitment and native capability validation.
- The lead owns product Dart integration, serialized commits, workflow changes
  and exact-revision GitHub verification.

## Unchanged acceptance boundaries

The release record schemas and main-only producer requirements remain in force.
Acquiring and hashing preserved runtime binaries in this run is not a
same-attempt runtime build. It cannot satisfy `producer:null`. A separate
runtime requires the adopted authenticated runtime build receipt unless a
later immutable amendment explicitly changes that requirement. The proposed
preserved-binary acquisition variant remains unadopted.

Core S3, the Next UID harness and its authenticated uploader/verifier pins have
not been delivered as accepted green implementations. The Core product hook
at `bdc51e3` is a source proposal. Keep the existing Core dependency pin until
the accepted implementation receipt arrives. Contract adoption does not prove
runtime execution, device acceptance, availability or release eligibility.

The signature classifier acceptance at
`3ae0f5b7648df0f3585cbdbb6fb2243b135383d2` is separate. HTTP preview and canonical
ZIP/payload inventory proposals are not adopted by amendment 4. Source work
continues within each frozen boundary; each unresolved external gate stays
explicitly pending.
