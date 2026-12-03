"""Offline check of live session IDs/versions against the audit journal."""
import argparse
from contextlib import closing
import hashlib
import os
import re
import sqlite3
from urllib.parse import quote

from gateway.nbos_sqlite_audit import AuditIntegrityError, verify_audit
from gateway.nbos_sessions import MAX_ACTIVE_SESSIONS

_ID = re.compile(r"[A-Za-z0-9_-]{24}", re.ASCII)


def reconcile(db):
    db.execute("BEGIN")
    try:
        result = verify_audit(db)
        active = {}
        for fingerprint, action, version in db.execute(
            "SELECT session_fingerprint, action, version FROM reference_audit ORDER BY seq"
        ):
            if action in ("create", "import_existing"):
                if fingerprint in active or (action == "create" and version != 0):
                    raise AuditIntegrityError("Invalid session creation history")
                active[fingerprint] = version
                if len(active) > MAX_ACTIVE_SESSIONS:
                    raise AuditIntegrityError("Journal exceeds session capacity")
            elif action == "execute":
                if fingerprint not in active or version != active[fingerprint] + 1:
                    raise AuditIntegrityError("Invalid session version transition")
                active[fingerprint] = version
            else:
                if fingerprint not in active or active[fingerprint] != version:
                    raise AuditIntegrityError("Invalid session removal history")
                del active[fingerprint]
        actual = {}
        for identifier, version in db.execute("SELECT session_id, version FROM reference_sessions"):
            if type(identifier) is not str or not _ID.fullmatch(identifier) or type(version) is not int or version < 0:
                raise AuditIntegrityError("Invalid live session metadata")
            actual[hashlib.sha256(identifier.encode("ascii")).hexdigest()] = version
            if len(actual) > MAX_ACTIVE_SESSIONS:
                raise AuditIntegrityError("Live table exceeds session capacity")
        if active != actual:
            raise AuditIntegrityError("Live session metadata differs from journal")
        return {"ok": True, "events": result["events"], "active_sessions": len(actual)}
    finally:
        db.rollback()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    args = parser.parse_args(argv)
    if not os.path.isabs(args.database):
        parser.error("absolute database path required")
    try:
        with closing(sqlite3.connect("file:" + quote(args.database,safe="/") + "?mode=ro",uri=True,timeout=5,isolation_level=None)) as db:
            db.execute("PRAGMA query_only=ON")
            result = reconcile(db)
        print("reconcile_ok events={} active_sessions={}".format(result["events"], result["active_sessions"]))
    except (OSError, sqlite3.Error, AuditIntegrityError, ValueError):
        print("reconcile_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
