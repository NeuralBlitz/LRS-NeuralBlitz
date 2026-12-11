"""Transaction-coupled, bounded SQLite reference-session mutation journal.

This is an integrity-*checking* hash chain, NOT tamper-proof storage or
identity attestation. No tokens, NBCL source, register names or values are
recorded. A trusted external checkpoint is required to detect tail truncation
or an attacker recomputing a modified local chain.
"""

import argparse
from contextlib import closing
import hashlib
import json
import re
import sqlite3
import sys
from urllib.parse import quote

AUDIT_LIMIT = 100_000
GENESIS = "0" * 64
EVENT_TYPES = frozenset(("create", "execute", "revoke", "expire", "import_existing"))
_HASH = re.compile(r"[0-9a-f]{64}", re.ASCII)
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{24}", re.ASCII)


class AuditIntegrityError(RuntimeError):
    """Recorded mutations fail structural or hash-chain verification."""


class AuditCapacityError(RuntimeError):
    """Stop mutations rather than silently drop audit evidence."""


def _digest_session(identifier: str) -> str:
    """Public-ID fingerprint only; no bearer secret, source or register data."""
    return hashlib.sha256(identifier.encode("ascii")).hexdigest()


def _event_data(
    seq: int, fingerprint: str, action: str,
    version: int, timestamp_ms: int, previous: str,
) -> dict:
    return {
        "seq": seq,
        "session_fingerprint": fingerprint,
        "action": action,
        "version": version,
        "timestamp_ms": timestamp_ms,
        "previous_hash": previous,
    }


def _hash_event(data: dict) -> str:
    encoded = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def init_audit(connection: sqlite3.Connection) -> None:
    """Install table; record a labeled import baseline for pre-upgrade DBs.

    This migration does NOT infer or fabricate past events. Historical
    operations made before installing this table cannot be reconstructed.
    """
    # Lock *before* checking for an installed journal. Two independent
    # Uvicorn workers starting against a pre-audit SQLite DB must not both
    # decide the ledger is missing and duplicate the import baseline.
    connection.execute("BEGIN IMMEDIATE")
    try:
        existed = connection.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='reference_audit'"
        ).fetchone() is not None
        schema_marker = connection.execute("PRAGMA user_version").fetchone()[0]
        if schema_marker not in (0, 1, 2):
            raise AuditIntegrityError("Unsupported reference audit schema marker")
        if schema_marker in (1, 2) and not existed:
            raise AuditIntegrityError("Previously initialized audit table missing")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS reference_audit (
              seq INTEGER PRIMARY KEY,
              session_fingerprint TEXT NOT NULL,
              action TEXT NOT NULL,
              version INTEGER NOT NULL,
              timestamp_ms INTEGER NOT NULL,
              previous_hash TEXT NOT NULL,
              entry_hash TEXT NOT NULL
            )
            """
        )
        if not existed:
            rows = connection.execute(
                "SELECT session_id, version FROM reference_sessions ORDER BY session_id"
            )
            for count, (identifier, version) in enumerate(rows, start=1):
                if count > AUDIT_LIMIT:
                    raise AuditCapacityError("Reference session audit capacity exhausted")
                append_audit(
                    connection, identifier, "import_existing", version, 0
                )
        # Detect broken interior rows and missing sequence links before
        # the server starts accepting mutations. Unkeyed hashes still cannot
        # detect a fully recomputed chain or untrusted local database admin.
        verify_audit(connection)
        # Preserve the owner-aware store marker; this verifier does not
        # perform ownership schema migration or downgrade a newer database.
        if schema_marker == 0:
            connection.execute("PRAGMA user_version=1")
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def append_audit(
    connection: sqlite3.Connection, identifier: str, action: str,
    version: int, timestamp_ms: int,
) -> str:
    """Append inside caller's open SQL transaction, never commit separately."""
    if not connection.in_transaction:
        raise AuditIntegrityError("Audit append requires an active transaction")
    if (type(identifier) is not str or not _SESSION_ID.fullmatch(identifier) or
        action not in EVENT_TYPES or
        type(version) is not int or version < 0 or
        type(timestamp_ms) is not int or timestamp_ms < 0):
        raise ValueError("Invalid reference audit event")
    last = connection.execute(
        "SELECT seq, entry_hash FROM reference_audit ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    if last and (type(last[0]) is not int or last[0] < 1
                 or type(last[1]) is not str or not _HASH.fullmatch(last[1])):
        raise AuditIntegrityError("Invalid reference audit tail")
    seq = last[0] + 1 if last else 1
    if seq > AUDIT_LIMIT:
        raise AuditCapacityError("Reference session audit capacity exhausted")
    previous = last[1] if last else GENESIS
    data = _event_data(
        seq, _digest_session(identifier), action, version,
        timestamp_ms, previous,
    )
    entry_hash = _hash_event(data)
    connection.execute(
        """INSERT INTO reference_audit
           (seq, session_fingerprint, action, version,
            timestamp_ms, previous_hash, entry_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            seq, data["session_fingerprint"], action,
            version, timestamp_ms, previous, entry_hash,
        ),
    )
    return entry_hash


def verify_audit(connection: sqlite3.Connection) -> dict:
    """Check continuity and hash integrity; read-only, no secrets returned."""
    previous, expected, count = GENESIS, 1, 0
    for row in connection.execute(
        """SELECT seq, session_fingerprint, action, version,
                  timestamp_ms, previous_hash, entry_hash
           FROM reference_audit ORDER BY seq"""
    ):
        seq, fingerprint, action, version, timestamp_ms, link, stored = row
        if (type(seq) is not int or seq != expected or
            type(fingerprint) is not str or _HASH.fullmatch(fingerprint) is None or
            action not in EVENT_TYPES or
            type(version) is not int or version < 0 or
            type(timestamp_ms) is not int or timestamp_ms < 0 or
            link != previous or
            type(stored) is not str or _HASH.fullmatch(stored) is None):
            raise AuditIntegrityError(
                "Reference audit sequence or entry shape invalid at record " +
                str(expected)
            )
        calculated = _hash_event(
            _event_data(seq, fingerprint, action, version, timestamp_ms, link)
        )
        if calculated != stored:
            raise AuditIntegrityError(
                "Reference audit hash mismatch at record " + str(expected)
            )
        previous = stored
        expected += 1
        count += 1
        if count > AUDIT_LIMIT:
            raise AuditIntegrityError("Reference audit exceeds capacity")
    return {"ok": True, "events": count, "head_hash": previous}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only verifier for local NBOS SQLite audit hash chain"
    )
    parser.add_argument("database", help="absolute path to trusted local SQLite DB")
    args = parser.parse_args()
    if not args.database.startswith("/"):
        parser.error("database must use an absolute local path")
    uri = "file:" + quote(args.database, safe="/") + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
            summary = verify_audit(connection)
    except (sqlite3.Error, AuditIntegrityError) as error:
        # Avoid dumping arbitrary database paths or SQL row contents.
        print("Reference audit verification failed: " +
              type(error).__name__, file=sys.stderr)
        return 1
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
