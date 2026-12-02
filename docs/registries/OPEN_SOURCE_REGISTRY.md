# Open Source Registry

Status of third-party projects assessed for FIA. Nothing listed here is imported, vendored or
installed in this repository. FIA itself has **no third-party runtime dependencies** (Python
standard library only, see [Dependencies of FIA](#dependencies-of-fia)).

Verification method (2026-12-02): shallow clone of the default branch over anonymous Git, license
file read from the clone, commit recorded. Licenses are as stated by each project and have not
been reviewed by a lawyer. Re-check before any integration or distribution.

Decision values: **Adapter candidate** (run as a separate process behind an FIA adapter, never
vendored), **Reference** (study formats or ideas only), **Excluded** (do not integrate),
**Later** (not needed before a later roadmap phase).

## Mobile forensics (roadmap 0.2)

| Project | Commit (date) | License | Decision | Notes and risks |
|---|---|---|---|---|
| [abrignoni/iLEAPP](https://github.com/abrignoni/iLEAPP) | `7f58c82` (2026-12-01) | MIT | Adapter candidate | iOS logical-extraction parsers. 77-line `requirements.txt`, including prebuilt Windows wheels in `whl_files/`. Run in its own virtual environment as a subprocess. Parse its output into FIA artifacts with provenance. Never import it in-process. Validate each parser against FIA synthetic data before trusting it. |
| [abrignoni/ALEAPP](https://github.com/abrignoni/ALEAPP) | `eeeaa37` (2026-12-01) | MIT, plus bundled third-party components | Adapter candidate | Android counterpart. `LICENSES/` holds separate notices for bundled H.265/HEIF decoders and Go components. The adapter must carry those notices if ALEAPP is ever redistributed. Same isolation rule as iLEAPP. |
| [mvt-project/mvt](https://github.com/mvt-project/mvt) | `829becf` (2026-11-25) | MVT License 1.1 (MPL-derived, not OSI-approved) | **Excluded** | §3.0 "Consensual Use Restriction": use is permitted only when the data owner explicitly consents. That conflicts with warrant-based forensic use. Reference only for its indicator (STIX2) formats. Do not integrate. |
| [libimobiledevice](https://github.com/libimobiledevice/libimobiledevice) | `a7c6a13` (2026-11-25) | LGPL-2.1 library, GPL-2.0 tools | Later | Device communication and acquisition. Acquisition is out of Phase Zero scope and limited to authorized devices. Keep it as an external process. GPL tools must not be linked into commercial components. |

## Evidence integrity, file systems and timelines

| Project | Commit (date) | License | Decision | Notes and risks |
|---|---|---|---|---|
| [sleuthkit/sleuthkit](https://github.com/sleuthkit/sleuthkit) | `3dcb436` (2026-11-13) | Mixed per component (CPL-1.0, IBM Public License, GPL-2.0/3.0, BSD, MIT, Apache-2.0; see `licenses/`) | Later | File-system analysis for full images. The license must be checked per component before use. |
| [log2timeline/dfvfs](https://github.com/log2timeline/dfvfs) | `4f8e06d` (2026-11-30) | Apache-2.0 | Later | Virtual file-system layer for images and containers. Compatible with the Apache-2.0 core. |
| [log2timeline/plaso](https://github.com/log2timeline/plaso) | `34d63da` (2026-11-25) | Apache-2.0 | Reference / Later | Super-timeline engine. Its event model informs FIA timelines. Heavy dependency tree. |
| [exiftool/exiftool](https://github.com/exiftool/exiftool) | `3d7a053` (2026-11-16) | Perl Artistic License or GPL (dual) | Later | Media metadata. External process only. |

## Data standards

| Project | Commit (date) | License | Decision | Notes and risks |
|---|---|---|---|---|
| [casework/CASE](https://github.com/casework/CASE) | `8073d5a` (2026-07-24) | Apache-2.0 | Reference | Cyber-investigation ontology. FIA keeps its own lean JSON schema and plans a CASE/UCO export (see [data schema](../architecture/DATA_SCHEMA.md#casuco-mapping)). |
| [ucoProject/UCO](https://github.com/ucoProject/UCO) | `7ebb395` (2026-07-24) | Apache-2.0 | Reference | Foundation ontology under CASE. |

## Engineering tooling sources

| Project | Commit (date) | License | Decision | Notes |
|---|---|---|---|---|
| [obra/superpowers](https://github.com/obra/superpowers) | `22f0b46` (2026-11-03), plugin v7.0.2 | MIT | Adopt with conditions | See the [tooling registry](TOOLING_REGISTRY.md#plugins). |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) | `6a2c7ba` (2026-12-01) | Apache-2.0 (marketplace) | Source of plugins | Per-plugin decisions in the tooling registry. |
| [anthropics/claude-code-security-review](https://github.com/anthropics/claude-code-security-review) | `0c6a49f` (2026-02-11) | MIT | Later | A GitHub Action that sends diffs to the Anthropic API. Adding it to CI needs an owner decision and a repository secret. |
| [github/spec-kit](https://github.com/github/spec-kit) | `eab9f16` (2026-12-01) | MIT | Reference | Spec-driven workflow ideas only; FIA uses its own constitution. |
| [anthropics/skills](https://github.com/anthropics/skills) | `6e83444` (2026-12-01) | Per skill (no root license file; see `THIRD_PARTY_NOTICES.md`) | Reference | Some skills are source-available rather than open source. Check each skill's license before copying anything. |

Repositories from the owner's list that were **not found** at the given address on 2026-12-02:
`microsoft/onnxruntime`, `opencontrol/opencontrol` and `nextlevelbuilder/ui-ux-pro-max`
(found instead as `nextlevelbuilder/ui-ux-pro-max-skill`). Verify their current location before
relying on them. Excluded by owner decision: `Graphify-Labs/graphify`,
`cobusgreyling/loop-engineering`, and the UI skills (`impeccable`, `taste-skill`,
`ui-ux-pro-max`) while FIA has no user interface.

## Integration rules

1. Every third-party engine runs behind an FIA adapter that implements the
   [Universal Engine Protocol](../architecture/ENGINE_PROTOCOL.md). It runs as a separate process
   with its own environment, on a read-only working copy.
2. Record the name, version, commit, license and notices of every integrated project in this file
   before the code lands.
3. GPL or LGPL components are never linked into proprietary components. Process
   isolation and license review are required before distribution.
4. Custom licenses that restrict field of use (such as MVT §3.0) are excluded unless the owner and
   legal counsel approve.
5. A project is trusted only after it is validated against FIA synthetic data (scientific
   validation).

## Dependencies of FIA

| Component | Dependencies | License |
|---|---|---|
| `fia/` package, `evidence_integrity.py`, `scripts/environment_audit.py` | Python ≥ 3.11 standard library only (`sqlite3`, `plistlib`, `hashlib`, `json`, `argparse`, …) | Python Software Foundation License (runtime) |
| Tests | `unittest` (standard library) | — |
| CI | `actions/checkout`, `actions/setup-python`, pinned by commit SHA in `.github/workflows/tests.yml` | MIT |
