"""A stand-in for iLEAPP in tests: the same command line and the same LAVA output layout as the
pinned release, with a mode file that makes it fail in each way the adapter must handle.
The real tool is run separately and recorded in docs/memory/TEST_RESULTS.md."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fia.engines.external import ToolInstall
from fia.engines.ileapp_accounts import OUTPUT_COLUMNS, PINNED_COMMIT, PINNED_VERSION

SCRIPT = r'''
import json, os, sqlite3, subprocess, sys, time
from pathlib import Path

here = Path(__file__).resolve().parent
config = json.loads((here / "fake_mode.json").read_text(encoding="utf-8"))
mode, args = config["mode"], sys.argv[1:]
Path(config["record"]).write_text(json.dumps({
    "argv": args, "env": dict(os.environ), "cwd": os.getcwd(),
    "profile": json.loads(Path(args[args.index("-m") + 1]).read_text(encoding="utf-8"))
    if "-m" in args else None,
    "ignore_environment": sys.flags.ignore_environment, "no_user_site": sys.flags.no_user_site,
    "dont_write_bytecode": sys.flags.dont_write_bytecode, "utf8_mode": sys.flags.utf8_mode}))
if mode == "fifo_stdout":  # replaces the file FIA keeps its output in with a pipe
    os.unlink("stdout.txt")
    os.mkfifo("stdout.txt")
if mode == "zero_stdout":  # ... with a link to a device that never ends
    os.unlink("stdout.txt")
    os.symlink("/dev/zero", "stdout.txt")
if mode == "missing_dependency":
    import fia_fake_dependency_that_does_not_exist  # noqa: F401
if mode == "crash":
    sys.exit(3)
if mode == "spawn_child":
    subprocess.Popen([sys.executable, "-c", "import pathlib, time; time.sleep(1.5); "
                      f"pathlib.Path({config['marker']!r}).write_text('alive')"])
if mode in ("sleep", "spawn_child"):
    time.sleep(60)
if mode == "orphan":  # leaves a process behind and exits normally
    subprocess.Popen([sys.executable, "-c", "import pathlib, time; time.sleep(0.5); "
                      f"pathlib.Path({config['marker']!r}).write_text('alive')"])

def opt(name):
    return args[args.index(name) + 1]

input_root, folder = Path(opt("-i")), Path(opt("-o")) / opt("--custom_output_folder")
if mode == "link_folder":  # the output folder is a link to a folder outside the workspace
    Path(config["outside"]).mkdir()
    os.symlink(config["outside"], folder, target_is_directory=True)
else:
    folder.mkdir()
if mode == "flood":  # keeps running after writing past the limit
    with (folder / "flood.bin").open("wb") as stream:
        stream.truncate(config["huge_bytes"])
    time.sleep(60)
database = next(input_root.rglob("Accounts3.sqlite"))
source = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
rows = source.execute(
    "SELECT zdate, zaccounttypedescription, zusername, zaccountdescription, "
    "zaccount.zidentifier, zaccount.zowningbundleid FROM zaccount, zaccounttype "
    "WHERE zaccounttype.z_pk = zaccount.zaccounttype").fetchall()
source.close()
def convert(value):
    """iLEAPP 2026.5.0: distantPast and distantFuture become ''; any other true value becomes
    whole Unix seconds (seconds before the scaling iLEAPP applies from 10**11); a false value
    (None, 0) passes through unchanged."""
    if value in (-63114076800, 63113904000):
        return ""
    return int(value + 978307200) if value else value
rows = [(convert(row[0]), *row[1:]) for row in rows]
if mode == "touch_input":
    with database.open("ab") as stream:
        stream.write(b"changed by the tool")
rows = {"empty": [], "drop_last": rows[:-1], "extra_row": rows + rows[:1],
        "long_text": [(row[0], row[1], "x" * 100, *row[3:]) for row in rows]}.get(mode, rows)
if "username" in config:
    rows = [(row[0], row[1], config["username"], *row[3:]) for row in rows]
if "blob_username" in config:
    rows = [(row[0], row[1], bytes.fromhex(config["blob_username"]), *row[3:]) for row in rows]
columns = dict(config["columns"])
db_columns, lava_columns = dict(columns), dict(columns)
if mode == "wrong_columns":  # the database differs from the pinned table
    db_columns["extra"] = "Extra"
if config.get("lava_extra_column"):  # the manifest differs from the pinned table
    lava_columns["extra"] = "Extra"
status = config.get("module_status") or ("Error" if mode == "module_error" else "Complete")
output = sqlite3.connect(folder / "_lava_artifacts.db")
if config.get("utf16"):
    output.execute("PRAGMA encoding = 'UTF-16le'")
artifacts = {}
if mode != "module_error":
    # Typed as the pinned release types them: the datetime column INTEGER, the rest TEXT.
    output.execute("CREATE TABLE accountdata (" + ", ".join(
        f'"{name}" ' + ("INTEGER" if name == "timestamp" else "TEXT") for name in db_columns)
        + ")")
    output.executemany("INSERT INTO accountdata (" + ", ".join(columns) + ") VALUES "
                       "(?, ?, ?, ?, ?, ?)", rows)
    entry = {"artifact_key": "accountData", "name": "Account Data",
             "tablename": config.get("tablename", "accountdata"), "module": "accountData",
             "column_map": lava_columns, "record_count": len(rows),
             "source_path": database.relative_to(input_root).as_posix()}
    artifacts = {"Accounts & Credentials": [entry] * (2 if config.get("duplicate_entry") else 1)}
output.commit()
output.close()
lava = {"lava_schema_version": config.get("lava_version", 2),
        "parser_info": {"leapp_name": "iLEAPP", "leapp_version": config["version"]},
        "processing_status": "Complete", "lava_db_name": "_lava_artifacts.db",
        "modules": [{"module_name": "accountData", "module_status": status,
                     "artifact_name": "accountData", "file_count": 1}] * (status != "absent")
                   + [{"module_name": "lastBuild", "module_status": "No files found",
                       "artifact_name": "lastBuild", "file_count": 0}],
        "artifacts": artifacts, "meta": {"modules": []}}
lava_path = folder / "_lava_data.lava"
if mode == "fifo_lava":
    os.mkfifo(lava_path)
elif mode == "link_lava":  # a valid manifest, but reached through a link out of the workspace
    Path(config["outside"]).write_text(json.dumps(lava), encoding="utf-8")
    os.symlink(config["outside"], lava_path)
else:
    lava_path.write_text("{not json" if mode == "bad_lava" else json.dumps(lava), encoding="utf-8")
if mode == "fifo_db":
    (folder / "_lava_artifacts.db").unlink()
    os.mkfifo(folder / "_lava_artifacts.db")
if mode == "readonly":  # what iLEAPP's copytree leaves when its own checkout is read-only
    elements = folder / "_HTML" / "_elements"
    elements.mkdir(parents=True)
    (elements / "style.css").write_text("synthetic", encoding="utf-8")
    os.chmod(elements / "style.css", 0o444)
    try:
        os.symlink(config["outside"], elements / "outside-link")
        os.symlink(config["outside_dir"], elements / "outside-dir-link", target_is_directory=True)
    except OSError:  # Windows without the symbolic-link privilege
        pass
    os.chmod(elements, 0o555)
if mode == "huge":
    with (folder / "big.bin").open("wb") as stream:
        stream.truncate(config["huge_bytes"])
'''


def install_fake(root: Path, mode: str, record: Path, version: str = PINNED_VERSION,
                 commit: str = PINNED_COMMIT, **extra: object) -> ToolInstall:
    """Write the fake tool into root and return its configuration."""
    (root / "data").mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir(exist_ok=True)
    (root / "ileapp.py").write_text(SCRIPT, encoding="utf-8")
    (root / "data" / "leapp_config.json").write_text(json.dumps({"version": version}),
                                                      encoding="utf-8")
    (root / ".git" / "HEAD").write_text(commit + "\n", encoding="ascii")
    (root / "fake_mode.json").write_text(json.dumps({
        "mode": mode, "record": str(record), "version": version,
        "columns": OUTPUT_COLUMNS, **extra}), encoding="utf-8")
    return ToolInstall("ileapp", Path(sys.executable), root / "ileapp.py")
