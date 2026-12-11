"""Offline structural diagnostic for the NBOS reference database."""
import argparse
from contextlib import closing
import json
import os
import sqlite3
from urllib.parse import quote

REQUIRED = {"reference_sessions": {"session_id","secret_digest","expires_at",
             "version","registers_json","owner"},
            "reference_audit":{"seq","session_fingerprint","action","version",
             "timestamp_ms","previous_hash","entry_hash"}}


def inspect_schema(db):
    db.execute("BEGIN")
    try:
        marker=db.execute("PRAGMA user_version").fetchone()[0]
        if marker != 2:
            raise ValueError("Unsupported session schema")
        for table,columns in REQUIRED.items():
            exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                              (table,)).fetchone()
            if not exists:
                raise ValueError("Required table missing")
            # Table names are fixed module constants, never operator inputs.
            actual={row[1] for row in db.execute("PRAGMA table_info("+table+")")}
            if not columns <= actual:
                raise ValueError("Required column missing")
        if db.execute("PRAGMA quick_check(1)").fetchall() != [("ok",)]:
            raise ValueError("Structural check failed")
        return {"ok":True,"schema_version":marker}
    finally:
        db.rollback()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    args=parser.parse_args(argv)
    if not os.path.isabs(args.database):
        parser.error("absolute database path required")
    try:
        with closing(sqlite3.connect("file:"+quote(args.database,safe="/")+"?mode=ro",
                                     uri=True,timeout=5,isolation_level=None)) as db:
            db.execute("PRAGMA query_only=ON")
            print(json.dumps(inspect_schema(db),sort_keys=True))
    except (ValueError,OSError,sqlite3.Error):
        print("storage_diagnostic_failed")
        return 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
