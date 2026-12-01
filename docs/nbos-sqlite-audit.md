# SQLite NBOS reference mutation journal — verified scope

**Pre-production, local-only, SQLite mode only.** The optional bounded
[reference-session store](nbos-reference-sessions.md) now maintains a
separate mutation journal inside the **same SQLite transaction** as each
successful session mutation. The default in-memory session mode has **no
persistent audit log**.

## What the journal records

The local SQLite table `reference_audit` has an increasing integer
sequence and SHA-256 hash link for each committed mutation. Records
contain only:

| Field | Scope |
| --- | --- |
| Sequence | Monotonically increasing transaction order, beginning at 1 |
| Session fingerprint | SHA-256 of the random **public session ID**; the ID itself is not stored in the journal |
| Action | One of `create`, `execute`, `revoke`, `expire`, `import_existing` |
| Version | Bounded reference session's version at the event |
| Timestamp | Integer milliseconds from the SQLite store's wall clock; `0` on a labeled historical import |
| Previous hash | SHA-256 of the previous event, or 64 zeroes for the first |
| Entry hash | SHA-256 over a sorted-key, compact UTF-8 JSON encoding of the above fields |

The journal does **not** record bearer tokens, session tokens, raw
session IDs, NBCL programs, commands, register names or register values.
This is useful for development-level mutation accountability without
blindly duplicating executable input or credentials.

Every successful create, execute, or revoke appends its event **inside
the same SQLite `BEGIN IMMEDIATE` transaction**. When an operation
prunes expired sessions, it appends an `expire` event for each
expired session inside that operation's transaction. Failed/rejected
requests do **not** append an event; this is explicitly a **mutation
ledger, not a complete HTTP access log or forensic record of attempted
intrusions**. Invalid programs and stale versions do not alter either
state or journal. A process killed before SQL commit cannot leave an
orphan successful event.

When upgrading an existing SQLite session database without this table,
initialization inserts an `import_existing` baseline for each extant
session, marked with timestamp 0. **Earlier actions cannot be
reconstructed** and are not represented as authentic historical
events.

## Local offline verification

From the repository root, with an already initialized, trusted local
SQLite file and Python 3.11:

~~~sh
python -m gateway.nbos_sqlite_audit \
  "$HOME/.local/share/neuralblitz/reference-private/sessions.sqlite"
~~~

The verifier opens the database in **read-only mode** and prints only
three fields: `ok`, `events`, and `head_hash`. It requires
sequence continuity and validates each link and SHA-256 entry hash.
Corrupted, missing or reordered *interior* records return a nonzero exit
code. The verifier does not print tokens, session IDs, source or
register contents.

The implementation enforces a hard cap of **100,000 journal events per
SQLite file**. If a new mutation would exceed this limit, the
underlying SQL transaction is rolled back and the reference HTTP
operation returns **507** with the fixed code
`reference_audit_full`. No best-effort silent log truncation occurs.
There is no automatic log rotation, off-host archive, retention policy,
backup signing, or recovery after capacity exhaustion; operators must
plan a separately validated archive and new database lifecycle.

## What the hash chain does NOT prove

An unkeyed SHA-256 chain in a local writable SQLite database is
**not tamper-proof**. Anyone with OS-level write access could edit rows
and recompute subsequent hashes, drop the final events, restore an older
database snapshot, or delete the entire file. A trusted **externally
retained head hash**, immutable checkpoints, host integrity measures and
independent audit review are prerequisites for stronger evidence. The optional [checkpoint handoff and read-only prefix verifier](nbos-audit-checkpoints.md) now provide a *manual* workflow for exporting and comparing a retained journal head. Independent custody, signing, ongoing monitoring and immutable storage are **not** provided by this repository.
Even with such controls, these events do not establish real user
identity, externally audited causality or execution of arbitrary NBCL.

The chain covers **event metadata**, not a cryptographic commitment
to actual register values. Its verifier cannot prove that an
authorized backend returned a correct calculation or that session
contents were never tampered with independently. Restrict storage to
a private directory, never expose the SQLite file, and do not interpret
a passing offline check as production security certification.

## Regression evidence

The CI Python suite tests successful create/execute/revoke/expiry
events, fixed-size secret-free metadata, rejected request atomicity,
bounded journal capacity and fail-closed rollback, migration baseline,
detectable interior tampering, real separate-process concurrent
writers, and the read-only verifier. Existing forced process-crash
and real Uvicorn restart tests also verify **no phantom success events**
and durable journal continuity. Additional tests verify [retained checkpoint](nbos-audit-checkpoints.md) comparison against a valid earlier snapshot, complete locally recomputed hash chain, later appends and consistent SQLite online backup restoration. All of this remains limited to the
opt-in, single-host reference server; the root `main.py` gateway is
still NBOS-incompatible.
