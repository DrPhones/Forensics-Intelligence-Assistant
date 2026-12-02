# Forensics-Intelligence-Assistant

Forensics-Intelligence-Assistant is a prototype for authorized digital-forensics workflows. The current command-line tool helps examiners record the SHA-256 hash and byte count of a local evidence copy, then check whether another copy has identical content. The longer-term goal is to support Android and iOS artifact analysis, timeline correlation, and reports that cite source evidence.

## Get the source

Download the source archive from [Releases](https://github.com/DrPhones/Forensics-Intelligence-Assistant/releases) or clone the repository:

```console
git clone https://github.com/DrPhones/Forensics-Intelligence-Assistant.git
cd Forensics-Intelligence-Assistant
```

## Run the example

Use Python 3.11 or later. From the repository root, create a fresh temporary directory with synthetic data and verify an identical copy:

```console
python -c "from pathlib import Path; from tempfile import mkdtemp; p = Path(mkdtemp(prefix='evidence-demo-')); (p / 'original.bin').write_bytes(b'synthetic evidence'); (p / 'copy.bin').write_bytes(b'synthetic evidence'); print(p)"
python evidence_integrity.py record "<demo-dir>/original.bin" "<demo-dir>/manifest.json"
python evidence_integrity.py verify "<demo-dir>/copy.bin" "<demo-dir>/manifest.json"
```

Replace `<demo-dir>` with the directory printed by the first command. A successful check prints `Match`. Exit codes are `0` for success, `1` for a content mismatch, and `2` for invalid arguments, input, or I/O errors.

The tool opens evidence read-only, reads it in chunks, and refuses to overwrite an existing manifest. The JSON manifest contains the schema version, SHA-256 digest, and byte count. File names are omitted so an evidence copy can be verified after renaming.

Use a stable working copy and store the manifest through a trusted channel. The verifier compares content against the manifest you supply. The manifest is unsigned. This script does not record acquisition provenance or chain of custody; the `fia` package below does.

## FIA core (Genesis, experimental)

The `fia` package (Python standard library only) runs a complete, limited case workflow on synthetic data. It creates a case with an authorization record and acquires evidence into a read-only working copy whose hash is verified. It parses SQLite and property-list files, builds a timeline with provenance, keeps a hash-chained custody log, writes JSON and HTML reports, and verifies the whole case read-only:

```console
python -m fia synthetic --output-dir demo/src
python -m fia init --case-dir demo/case --case-id DEMO-1 --title "Synthetic demo" --examiner "Examiner A" --auth-ref LAB-1 --auth-scope sqlite,plist --auth-valid-until 2099-12-31
python -m fia add --case-dir demo/case --source demo/src/synthetic_messages.db
python -m fia add --case-dir demo/case --source demo/src/synthetic_settings.plist
python -m fia analyze --case-dir demo/case
python -m fia report --case-dir demo/case
python -m fia verify --case-dir demo/case
```

`verify` prints the custody head hash. Keep it outside the case (for example with the report you deliver); later, `python -m fia verify --case-dir demo/case --expected-head <hash>` fails if any event recorded up to then was removed.

The SQLite engine reads only FIA's synthetic test schema, not real application databases. Mobile app parsers, recovery, timeline correlation and AI-assisted review are not implemented yet. See [docs/memory/CAPABILITY_MATRIX.md](docs/memory/CAPABILITY_MATRIX.md) for what is tested, and [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) for the design.

## Run the tests

```console
python -B -m unittest discover -s tests -v
```

Use synthetic files or redacted outputs when reporting a reproducible issue. See [security reporting](SECURITY.md) for sensitive findings.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to report a reproducible problem, share feedback from a lab workflow, or propose a change.

## License

The open-source core is licensed under [Apache License 2.0](LICENSE).

Copyright 2026 DrPhones.
