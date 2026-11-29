"""Record and verify the SHA-256 and byte count of a local evidence copy."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

MANIFEST_LIMIT = 4096


def fingerprint(path: Path) -> dict:
    if not path.is_file():
        raise ValueError(f"Expected a regular file: {path}")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return {"version": 1, "sha256": digest.hexdigest(), "size_bytes": size}


def read_manifest(path: Path) -> dict:
    if not path.is_file():
        raise ValueError(f"Expected a regular manifest file: {path}")
    with path.open("rb") as stream:
        data = stream.read(MANIFEST_LIMIT + 1)
    if len(data) > MANIFEST_LIMIT:
        raise ValueError("Manifest exceeds 4096 bytes")
    manifest = json.loads(data.decode("utf-8"))
    if (
        not isinstance(manifest, dict)
        or manifest.keys() != {"version", "sha256", "size_bytes"}
        or type(manifest["version"]) is not int
        or manifest["version"] != 1
        or not isinstance(manifest["sha256"], str)
        or re.fullmatch(r"[0-9a-f]{64}", manifest["sha256"]) is None
        or type(manifest["size_bytes"]) is not int
        or manifest["size_bytes"] < 0
    ):
        raise ValueError("Invalid version 1 evidence manifest")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("record", "write a new evidence manifest"),
        ("verify", "compare an evidence copy with a trusted manifest"),
    ):
        subparser = commands.add_parser(command, help=help_text)
        subparser.add_argument("evidence", type=Path)
        subparser.add_argument("manifest", type=Path)
    args = parser.parse_args()

    try:
        if args.command == "record":
            manifest = fingerprint(args.evidence)
            with args.manifest.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(manifest, indent=2) + "\n")
            print("Recorded")
            return 0

        expected = read_manifest(args.manifest)
        if fingerprint(args.evidence) == expected:
            print("Match")
            return 0
        print("Evidence does not match the manifest", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
