"""Read-only local audit capacity monitoring."""
import argparse
from contextlib import closing
import json
import os
import sqlite3
from urllib.parse import quote
from gateway.nbos_sqlite_audit import AUDIT_LIMIT, AuditIntegrityError, verify_audit


def capacity(db):
    db.execute("BEGIN")
    try:
        events = verify_audit(db)["events"]
        return {"events": events, "limit": AUDIT_LIMIT,
                "remaining": AUDIT_LIMIT - events,
                "utilization": events / AUDIT_LIMIT}
    finally:
        db.rollback()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    args = parser.parse_args(argv)
    if not os.path.isabs(args.database):
        parser.error("absolute database path required")
    try:
        with closing(sqlite3.connect("file:" + quote(args.database,safe="/") + "?mode=ro",
                                     uri=True,timeout=5,isolation_level=None)) as db:
            db.execute("PRAGMA query_only=ON")
            print(json.dumps(capacity(db),sort_keys=True))
    except (OSError,sqlite3.Error,AuditIntegrityError):
        print("audit_capacity_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
