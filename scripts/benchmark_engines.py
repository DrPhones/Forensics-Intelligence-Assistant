"""Measure the built-in engines on synthetic text in several scripts.

Writes one SQLite database and one binary plist per script (ASCII, accented Latin, CJK, Arabic,
emoji) into a temporary folder, runs each engine on each file in a fresh child process, and
prints one JSON document: wall time, rows or values read, and peak memory. Peak memory is the
child's maximum resident set size as the operating system reports it (Linux and macOS; null on
Windows, where docs/memory/LOCAL_VALIDATION_QUEUE.md LV-005 measures it in Task Manager). Nothing
that slows the run, such as tracemalloc, is switched on. The numbers describe this machine only.

Usage: python scripts/benchmark_engines.py [--rows N] [--chars N]
"""

from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCHEMA = "fia.engine-benchmark/1"
SCRIPTS = {"ascii": "Synthetic text ", "latin": "Žluťoučký kůň ", "cjk": "合成测试数据文本",
           "arabic": "نَصٌّ تَجْرِيبِيٌّ ", "emoji": "🧪🔬📱🧾✅"}


def text_for(script: str, chars: int) -> str:
    unit = SCRIPTS[script]
    return (unit * (chars // len(unit) + 1))[:chars]


def write_inputs(folder: Path, script: str, rows: int, chars: int) -> dict[str, Path]:
    sys.path.insert(0, str(REPO))
    from fia.synthetic import write_messages_db, write_settings_plist
    body = text_for(script, chars)
    database = write_messages_db(folder / f"{script}.db", [
        (index, "+1-555-0100", "+1-555-0101", body, 1_700_000_000 + index, "outgoing")
        for index in range(1, rows + 1)])
    plist = write_settings_plist(folder / f"{script}.plist",
                                 data={f"k{index}": body for index in range(rows)})
    return {"sqlite": database, "plist": plist}


def measure(kind: str, path: Path) -> dict:
    """Run one engine on one file in this process and describe the run."""
    sys.path.insert(0, str(REPO))
    from fia.engines.base import EngineContext, Limits
    from fia.engines.plist_generic import GenericPlistEngine
    from fia.engines.sqlite_messages import SyntheticMessagesEngine
    engine = SyntheticMessagesEngine() if kind == "sqlite" else GenericPlistEngine()
    started = time.perf_counter()
    output = engine.run(EngineContext("BENCH", "0" * 64, path, Limits()))
    seconds = time.perf_counter() - started
    try:
        import resource
    except ImportError:  # Windows
        peak_mib = None
    else:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports kilobytes, macOS bytes.
        peak_mib = round(peak / (2**20 if sys.platform == "darwin" else 2**10), 1)
    return {"engine": engine.manifest.engine_id, "version": engine.manifest.version,
            "status": output.status, "values": len(output.artifacts),
            "warnings": len(output.warnings), "seconds": round(seconds, 3),
            "max_rss_mib": peak_mib}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=20_000, help="rows or plist values per file")
    parser.add_argument("--chars", type=int, default=1_000, help="characters per text value")
    parser.add_argument("--measure", nargs=2, metavar=("KIND", "PATH"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.measure:
        print(json.dumps(measure(args.measure[0], Path(args.measure[1]))))
        return 0
    runs = []
    with tempfile.TemporaryDirectory() as folder:
        for script in SCRIPTS:
            for kind, path in write_inputs(Path(folder), script, args.rows, args.chars).items():
                child = subprocess.run(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "--measure", kind,
                     str(path)], capture_output=True, text=True, timeout=1800, check=True)
                runs.append({"script": script, "input_bytes": path.stat().st_size,
                             **json.loads(child.stdout)})
    print(json.dumps({"schema": SCHEMA, "python": platform.python_version(),
                      "sqlite": sqlite3.sqlite_version, "platform": platform.system(),
                      "rows": args.rows, "chars": args.chars, "runs": runs}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
