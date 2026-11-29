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

Use a stable working copy and store the manifest through a trusted channel. The verifier compares content against the manifest you supply. The manifest is unsigned. Acquisition provenance, chain-of-custody records, timeline analysis, mobile acquisition, and AI-assisted review are outside the scope of this prototype.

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
