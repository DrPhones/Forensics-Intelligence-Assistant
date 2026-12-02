# ADR-0009: Signed custody events, checkpoints and external trust anchors

- Status: **Proposed (2026-12-02).** Needs the owner's decision: it adds FIA's first runtime
  dependency (optional). Nothing is implemented.
- Closes when implemented: KI-001; narrows KI-009, KI-023 and threat T5.

## Context

The custody log (`custody.jsonl`) is a hash chain: each event holds `prev_hash` and
`event_hash` = SHA-256 of its canonical JSON. A hash chain proves order and integrity *relative
to its head*. It is not a signature and proves no identity: anyone who can write the case can
rebuild the whole chain, and removing events from the end leaves a valid shorter chain. Today
only a head hash kept outside the case (`verify --expected-head`) catches either.

The owner's rules: standard, reviewed cryptography only; no custom algorithm; a hash chain is not
a substitute for a signature or identity; verification must not depend on FIA's servers.

The Python standard library has hashes and HMAC but no asymmetric signatures. HMAC is symmetric:
anyone who can verify can also forge, so it cannot prove who wrote an event.

## Decision (proposed)

### Algorithms and library

- **Ed25519** (RFC 8032) signatures, **SHA-256** hashes (already used).
- Library: **PyCA `cryptography`** (Apache-2.0 OR BSD-3-Clause; OpenSSL backend; the most
  reviewed Python cryptography library). An optional extra, `fia[signing]`, pinned by version and
  hash. FIA without it still runs and verifies unsigned cases.
- Optional external time: **RFC 3161** time-stamp tokens from a time-stamping authority (TSA)
  the lab chooses, verified offline with the TSA's certificate chain. `cryptography` handles the
  certificates but does not parse or verify RFC 3161 tokens; that needs one more reviewed library,
  chosen when time stamps are implemented (a separate decision).
- No other primitive and no home-made construction. The only FIA-defined part is *which bytes*
  are signed (below), which is message framing, not cryptography.

### What is signed

For each event, the examiner's key signs the UTF-8 bytes of:

```text
FIA-CUSTODY-EVENT-V1\n<case_id>\n<seq>\n<event_hash>\n
```

The prefix separates FIA custody signatures from any other use of the same key; `case_id` and
`seq` stop a signature being moved to another case or position. `event_hash` already covers the
whole event and, through `prev_hash`, everything before it.

Signatures are stored in a separate append-only file, `custody.sig.jsonl`, one line per event:
`{"seq", "event_hash", "key_id", "alg": "ed25519", "sig": <base64>}`. `key_id` is the SHA-256 of
the raw 32-byte public key. The event format, and therefore every existing hash, does not change.

### Requiring signatures (no silent downgrade)

`case.created` records `signing: {"required": true, "keys": [<key_id>...]}` when the case is
created with signing. Its hash is in the chain, so the requirement cannot be removed without
rebuilding the chain, and a rebuilt chain is signed by a key the verifier does not trust (next
section). For such a case, `verify` fails on any event without a valid signature by a key valid
at that event's time.

### Trust anchors (outside the case)

A signature only proves that *some* key signed. What makes it evidence is that the verifier knows
which keys to trust from outside the case:

1. **Trusted key list.** A JSON file of examiner public keys with validity periods, kept by the
   lab and given to `verify --trusted-keys FILE`. In a lab with a root key, the list itself is
   signed by that root key, and only the root key's fingerprint must be known out of band.
2. **Signed checkpoints.** At the end of each writing command, a `custody.checkpoint` statement
   `{case_id, seq, head_hash, time}` signed by the examiner's key. A checkpoint copied outside the
   case (printed on the paper custody form, emailed to the case officer, stored by the lab)
   proves the chain had at least that head at that time, so truncation and rebuilding after it
   are detected.
3. **Optional RFC 3161 time stamp** of each checkpoint, so the time does not rest on the
   examiner's clock. Requesting a token needs the network at that moment; verifying it does not.

### Key management and rotation

- One Ed25519 key per examiner. The private key never enters the case. It is stored encrypted
  with a passphrase (PKCS#8, the library's best available encryption) in the examiner's profile,
  or later in a hardware token (PKCS#11), which is a separate decision.
- **Rotation:** a `key.rotated` custody event names the new `key_id`, is signed by the old key,
  and carries a signature by the new key over the same framed bytes, so both keys vouch for the
  change. The trusted key list gives each key a validity period.
- **Revocation:** the trusted key list marks a key revoked from a time. Events signed by it after
  that time fail; events before it pass only if covered by a checkpoint copied out or
  time-stamped before the revocation time.
- Lost key: the case continues with a new key from a new `key.rotated` event signed by the lab
  root key instead of the lost key.

### Offline and export verification

- Verification needs only: the case (or an export of it), the trusted key list, the RFC 3161 TSA
  certificates if used, and a verifier. No FIA service and no network.
- An export package carries the custody log, `custody.sig.jsonl`, checkpoints, the public keys,
  time-stamp tokens, and a custody signature specification (a new architecture document,
  written when this is implemented): an exact description of the signed bytes so a third party
  can verify with any Ed25519 implementation, not only FIA's.
- A short standalone verifier script (Python plus `cryptography`) ships with FIA and is tested
  against the specification's test vectors.

### Backward compatibility

- Cases created before signing, or without it, verify exactly as today. `verify` adds an
  `unsigned` warning; `verify --require-signatures` turns it into a failure.
- A signed case read by an older FIA still verifies its hash chain; `custody.sig.jsonl` sits at
  the case root, outside the folders the unrecorded-file check covers, so it causes no failure
  there. The older FIA simply does not check the signatures.
- Turning signing on for an existing case: a `signing.enabled` event, signed, from which point
  signatures are required. Events before it remain hash-chained only, and `verify` says so.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Hash chain only (today) | Not a signature; proves no identity (owner rule) |
| HMAC with a lab secret | Symmetric: every verifier can forge |
| OpenSSH signatures (`ssh-keygen -Y sign`, SSHSIG) | No Python dependency and verifiable without FIA, but needs OpenSSH 8.1+, which not every Windows build ships, and one process per event. Kept as a possible second verification path |
| OpenPGP (GnuPG) | Large tool and key-management surface for a narrow need |
| Sigstore | Needs an online identity provider and transparency log; conflicts with offline work |
| PyNaCl (libsodium) | Also sound; `cryptography` also handles the X.509 certificates that time-stamp verification and a lab root key need |

## Tests required when implemented

RFC 8032 test vectors through FIA's signing path; sign-and-verify round trip; a changed event, a
moved signature (other seq or case), a deleted signature file on a signing-required case, an
unknown key, a key used outside its validity, a revoked key with and without an earlier
checkpoint, a rotation event missing either signature, truncation and rebuilding after a
copied-out checkpoint; unsigned cases unchanged; an older FIA reading a signed case; offline
verification with the network removed; the standalone verifier against the spec's vectors; Linux
and Windows.

## Consequences

- FIA gains an optional, pinned runtime dependency, added to the registry after review.
- Examiners must manage a key and a passphrase; labs must keep a trusted key list.
- Signing proves which key signed and, with checkpoints copied out or time-stamped, when. It does
  not prove the examiner's legal authority (KI-009), which needs signed authorization records
  from the authorizing party and builds on the same key list.
