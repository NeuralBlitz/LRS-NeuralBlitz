"""Manual, independently retained NBOS reference audit checkpoints.

Snapshot and compare a trusted hash-chain prefix. No keys, bearer secrets,
session IDs, NBCL source or registers enter checkpoint records. Checkpoint
custody is the operator's responsibility; no remote attestation is claimed.
"""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
from urllib.parse import quote

from gateway.nbos_sqlite_audit import AuditIntegrityError, verify_audit

FORMAT = "nbos-reference-audit-checkpoint/v1"
_MAX_CHECKPOINT_BYTES = 1024
_HASH = re.compile(r"[a-f0-9]{64}", re.ASCII)


class CheckpointError(ValueError):
    """Invalid checkpoint, custody path or journal-anchoring condition."""


def _absolute_path(raw: str) -> Path:
    if not isinstance(raw, str) or not raw or not os.path.isabs(raw):
        raise CheckpointError("A full absolute path is required")
    return Path(raw)


def _snapshot(db_path: Path, checkpoint_events: int | None = None) -> dict:
    """Verify an entire consistent read transaction, then inspect its prefix."""
    uri = "file:" + quote(str(db_path), safe="/") + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        try:
            summary = verify_audit(db)
            if checkpoint_events is not None:
                if checkpoint_events > summary["events"]:
                    raise CheckpointError("Journal shorter than trusted checkpoint")
                row = db.execute(
                    "SELECT entry_hash FROM reference_audit WHERE seq=?",
                    (checkpoint_events,),
                ).fetchone()
                if row is None:
                    raise CheckpointError("Checkpoint event missing from journal")
                summary["checkpoint_entry_hash"] = row[0]
            db.rollback()
        except BaseException:
            db.rollback()
            raise
    return summary


def _private_checkpoint_parent(path: Path, db_path: Path) -> Path:
    parent = path.parent
    # This is an explicit second directory, not a self-checkpoint stored with
    # the primary DB. Independence from the host still requires manual
    # retention in a separate trusted system.
    if parent == db_path.parent:
        raise CheckpointError("Checkpoint must be outside the database directory")
    resolved = parent.resolve(strict=True)
    if resolved != parent:
        raise CheckpointError("Checkpoint parent may not contain symlinks")
    metadata = parent.stat(follow_symlinks=False)
    if not hasattr(os, "getuid") or not stat.S_ISDIR(metadata.st_mode):
        raise CheckpointError("Private checkpoint directory required")
    if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) & 0o077:
        raise CheckpointError("Checkpoint directory must be owner-only")
    if not hasattr(os, "O_NOFOLLOW"):
        raise CheckpointError("No-follow open support is required")
    return parent


def _encode_checkpoint(record: dict) -> bytes:
    return (json.dumps(
        record, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ) + "\n").encode("ascii")


def create_checkpoint(db_path: str, output: str) -> dict:
    """Write one owner-only, never-overwritten external handoff checkpoint."""
    db = _absolute_path(db_path)
    destination = _absolute_path(output)
    parent = _private_checkpoint_parent(destination, db)
    summary = _snapshot(db)
    if summary["events"] < 1:
        raise CheckpointError("Refuse unanchored checkpoint for an empty journal")
    record = {
        "format": FORMAT,
        "events": summary["events"],
        "head_hash": summary["head_hash"],
        "created_unix_ms": time.time_ns() // 1_000_000,
    }
    raw = _encode_checkpoint(record)
    if len(raw) > _MAX_CHECKPOINT_BYTES:
        raise CheckpointError("Checkpoint size exceeds supported format")

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    fd = os.open(destination, flags, 0o600)
    try:
        try:
            with os.fdopen(fd, "wb") as stream:
                fd = -1
                os.fchmod(stream.fileno(), 0o600)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Durability of the new directory entry, on supported POSIX FS.
            dir_flags = os.O_RDONLY | os.O_NOFOLLOW
            if hasattr(os, "O_DIRECTORY"):
                dir_flags |= os.O_DIRECTORY
            dir_fd = os.open(parent, dir_flags)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except BaseException:
            # The private directory is under operator custody. A failed
            # write must not leave a plausible but incomplete checkpoint.
            if fd >= 0:
                os.close(fd)
                fd = -1
            os.unlink(destination)
            raise
    finally:
        if fd >= 0:
            os.close(fd)
    # Do not return or print a path, database contents or credentials.
    return {"ok": True, "events": record["events"], "head_hash": record["head_hash"]}


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CheckpointError("Duplicate checkpoint property")
        result[key] = value
    return result


def _read_checkpoint(checkpoint_path: str, db: Path) -> dict:
    path = _absolute_path(checkpoint_path)
    _private_checkpoint_parent(path, db)
    flags = os.O_RDONLY
    if not hasattr(os, "O_NOFOLLOW"):
        raise CheckpointError("No-follow open support is required")
    # Do not block opening a FIFO before the regular-file check.
    flags |= os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or
            not hasattr(os, "getuid") or
            metadata.st_uid != os.getuid() or
            stat.S_IMODE(metadata.st_mode) != 0o600 or
            metadata.st_nlink != 1 or
            metadata.st_size > _MAX_CHECKPOINT_BYTES):
            raise CheckpointError("Checkpoint file is not a private regular file")
        raw = stream.read(_MAX_CHECKPOINT_BYTES + 1)
    if len(raw) > _MAX_CHECKPOINT_BYTES:
        raise CheckpointError("Checkpoint exceeds size limit")
    try:
        record = json.loads(raw.decode("ascii"), object_pairs_hook=_unique_keys)
    except (UnicodeError, ValueError, RecursionError):
        raise CheckpointError("Unsupported or malformed checkpoint") from None
    if (type(record) is not dict or
        set(record) != {"format", "events", "head_hash", "created_unix_ms"} or
        record["format"] != FORMAT or
        type(record["events"]) is not int or record["events"] < 1 or
        type(record["created_unix_ms"]) is not int or
        record["created_unix_ms"] < 1 or
        type(record["head_hash"]) is not str or
        not _HASH.fullmatch(record["head_hash"])):
        raise CheckpointError("Unsupported or malformed checkpoint")
    return record


def verify_checkpoint(db_path: str, checkpoint_path: str) -> dict:
    """Require the trusted checkpoint's exact prefix in a valid full chain.

    Legitimate later append-only entries are permitted. A shorter chain or
    a hash mismatch at the checkpointed sequence is always refused.
    """
    db = _absolute_path(db_path)
    recorded = _read_checkpoint(checkpoint_path, db)
    return verify_checkpoint_record(db, recorded)


def verify_checkpoint_record(db: Path, recorded: dict) -> dict:
    """Check the exact previously validated record without re-reading its file."""
    summary = _snapshot(db, recorded["events"])
    if summary["checkpoint_entry_hash"] != recorded["head_hash"]:
        raise CheckpointError("Journal disagrees with retained checkpoint")
    return {
        "ok": True,
        "checkpoint_events": recorded["events"],
        "current_events": summary["events"],
        "current_head_hash": summary["head_hash"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Create/verify independently retained local NBOS audit checkpoints"
    )
    sub = parser.add_subparsers(dest="operation", required=True)
    for action in ("create", "verify"):
        command = sub.add_parser(action)
        command.add_argument("database", help="absolute local SQLite DB")
        command.add_argument("checkpoint", help="absolute checkpoint JSON")
    args = parser.parse_args(argv)
    try:
        if args.operation == "create":
            result = create_checkpoint(args.database, args.checkpoint)
        else:
            result = verify_checkpoint(args.database, args.checkpoint)
    except (sqlite3.Error, OSError, UnicodeError, ValueError,
            AuditIntegrityError) as exc:
        # Never echo a caller's path, JSON, register contents or credentials.
        print("Reference audit checkpoint failed: " +
              type(exc).__name__, file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
