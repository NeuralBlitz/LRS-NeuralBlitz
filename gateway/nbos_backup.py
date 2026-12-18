"""Create a new verified local SQLite backup; retain independently."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat
import math
import time
from urllib.parse import quote

from gateway.nbos_sqlite_audit import AuditIntegrityError, verify_audit


def backup(database, output, *, copy_timeout=30.0):
    if type(copy_timeout) not in (int, float) or not math.isfinite(copy_timeout) or copy_timeout <= 0:
        raise ValueError("Invalid backup copy timeout")
    source, destination = Path(database), Path(output)
    if not source.is_absolute() or not destination.is_absolute():
        raise ValueError("Absolute paths required")
    if source.resolve(strict=True) != source or destination.parent.resolve(strict=True) != destination.parent:
        raise ValueError("Symlink paths are not supported")
    for path in (source.parent, destination.parent):
        info = path.stat(follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError("Owner-only database and backup directories required")
    info = source.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1:
        raise ValueError("Owner-only source database required")
    if source.parent == destination.parent:
        raise ValueError("Backup must use a separate directory")
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    try:
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        uri = "file:" + quote(str(source), safe="/") + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as src:
            with closing(sqlite3.connect(destination, timeout=5)) as dst:
                deadline = time.monotonic() + copy_timeout
                def progress(status, remaining, total):
                    if time.monotonic() >= deadline:
                        raise TimeoutError("SQLite backup copy deadline exceeded")
                src.backup(dst, pages=128, progress=progress, sleep=0.05)
                if dst.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                    raise AuditIntegrityError("Cannot finalize standalone backup")
                if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise AuditIntegrityError("Backup structural check failed")
                summary = verify_audit(dst)
        with destination.open("rb") as stream:
            os.fsync(stream.fileno())
        parent = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
        return {"ok": True, "events": summary["events"], "head_hash": summary["head_hash"]}
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("output")
    args = parser.parse_args(argv)
    try:
        result = backup(args.database, args.output)
        print("backup_ok events={}".format(result["events"]))
    except (OSError, ValueError, sqlite3.Error, AuditIntegrityError):
        print("backup_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
