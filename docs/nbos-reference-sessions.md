# NBOS reference sessions — bounded, expiring local state

**Status: pre-production, local development only.** This optional feature belongs exclusively to the separate [NBOS reference adapter](nbos-readonly-reference.md), not the main Python gateway. It supports only the [finite NBCL subset](nbcl-bounded-execution.md). It is **not** a NeuralBlitz agent runtime, production identity system, distributed session database, or general-purpose execution engine.

The original `POST /execute` remains stateless and allocates fresh registers for each request. New session endpoints preserve explicitly authorized register values **across requests**. The default remains process-local memory, which is lost on restart. An **explicitly enabled SQLite WAL store** can preserve these bounded values across restarts on one trusted host, subject to the same fixed expiry and revocation rules.

## Implemented contract

Every session route requires the normal `Authorization: Bearer <gateway-token>` header. All operations on an existing session also require the independent, randomly generated `X-NBOS-Session-Token` header. The gateway bearer token alone does not authorize reading or modifying an existing session.

| HTTP request | Verified contract |
| --- | --- |
| `POST /sessions` with `{"ttl_seconds":120}` | HTTP 201, returns a random 144-bit ID, distinct random 256-bit session token, version 0 and expiry. TTL is an integer from **30–900 seconds**. |
| `GET /sessions/{session_id}` | Returns current version, register values and remaining TTL **only** with both credentials; does not repeat the session secret. |
| `POST /sessions/{session_id}/execute` | Requires exactly `{"source":"...","expected_version":0}`; validates and executes bounded NBCL source, commits all register changes atomically, and increments the version once. |
| `DELETE /sessions/{session_id}` | HTTP 204 immediately revokes the reference session. |

Versioned capability discovery advertises `POST /sessions`, `GET /sessions/*`, `POST /sessions/*/execute` and `DELETE /sessions/*`. Agent boot, arbitrary code, file-path execution and debugger operations remain unsupported.

## Security, concurrency and resource constraints

- **Secret handling:** the session token is returned **only on creation**, stored server-side as a SHA-256 digest and checked using constant-time digest comparison. A missing, incorrect, expired or revoked token yields HTTP 404 without register disclosure. Session results carry `Cache-Control: no-store`.
- **Atomic compare-and-swap:** every execution supplies `expected_version`. Two concurrent writers submitting the same version cannot both commit. Stale versions return HTTP **409**, with no state changes. Successful executions advance the version, even when they only read state.
- **No partial results on invalid programs:** an invalid command, undefined register, overflow or ninth register returns HTTP **422** and leaves the committed state and version untouched.
- **Strict bounds:** at most 32 active sessions per Python process, a fixed absolute TTL of 30–900 seconds, up to eight registers per session (bounded integers ±1,000,000), and at most 16 operations, 64 lines or 4,096 characters per program. Capacity exhaustion returns HTTP **429**. Expired records are purged on subsequent session operations.
- **Default in-memory mode:** a process-local `asyncio.Lock` serializes changes; all state vanishes on restart. Multiple Uvicorn workers do not share state in this mode.
- **SQLite mutation evidence:** successful create, execute, revoke, and expiry transitions are accompanied by a [bounded, transaction-coupled metadata-only audit record](nbos-sqlite-audit.md). An offline hash-chain verifier detects some corruptions but is not tamper-proof. A separate [operator-retained checkpoint workflow](nbos-audit-checkpoints.md) can additionally detect rollback and recomputation of already checkpointed history **only if the checkpoint is held in independent trusted custody**. An optional [offline Ed25519 checkpoint signature](nbos-signed-checkpoints.md) can authenticate the exported checkpoint under a separately trusted public key; signer key custody and external publication remain the operator's responsibility. The in-memory mode has no durable mutation audit.
- **Explicit SQLite WAL mode:** an owner-only database file inside a real, owner-controlled private directory is required. SQLite `BEGIN IMMEDIATE` plus `synchronous=FULL` and WAL serialize version-checked commits across connections/processes **on the same host**; a successful committed register update is recoverable after a process restart. A transaction interrupted by process termination before commit is rolled back. SQLite records contain bounded register values and a SHA-256 digest of each 256-bit session secret, **not plaintext session secrets**. The store fails application startup for insecure or invalid paths instead of silently reverting to in-memory mode. Absolute expiry uses wall-clock time and therefore depends on correct host time.
- **Operational limits:** SQLite is still **not** production RBAC, an external identity provider, a user directory, cross-host high availability, an encrypted-at-rest database, rate limiting, robust backup/restore, TLS, or an internet-facing service. Sharing one SQLite database across NFS/network storage is unsupported. Use only a trusted local filesystem; workers sharing one SQLite file on one host have cross-process CAS, but broad multi-worker operational certification has not been performed.
- **User interface:** the typed `NBOSClient` methods are available to programmatic extension callers; the VS Code command UI does not yet offer interactive session management. Session secrets are held in the explicit returned lease object, not placed in VS Code settings, logs or a repository file.

## Opt-in SQLite WAL mode (local filesystem only)

The **default requires no configuration and remains volatile process memory**.
To select SQLite instead, set `LRS_NBOS_REFERENCE_SQLITE_PATH` to a
**fully absolute filename** before launching the *reference* Uvicorn process.
The parent directory must exist, be owned by the current OS user, be
private (no group/other permission bits), and contain no resolved symlinks.
The database must be a non-symlink, regular file owned by that user with
mode `0600`. Newly created files are opened with mode `0600`.
The database, `-wal` and `-shm` sidecars and the `reference_audit` table must remain inside that same
protected directory. Never locate it in a shared, public, NFS or
repository-tracked directory.

Example for a trusted Linux developer workstation:

~~~sh
umask 077
mkdir -p "$HOME/.local/share/neuralblitz/reference-private"
chmod 700 "$HOME/.local/share/neuralblitz/reference-private"
export LRS_NBOS_REFERENCE_SQLITE_PATH="$HOME/.local/share/neuralblitz/reference-private/sessions.sqlite"
export LRS_GATEWAY_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python -m uvicorn gateway.nbos_reference:app --host 127.0.0.1 --port 8765 --no-access-log
~~~

Use this SQLite configuration on the reference process **only**. It does
not alter the root `main.py` gateway, create new NBCL capabilities or
authorize user-supplied file paths. A missing path, permissive parent,
symlink, unexpected file owner or insecure file mode **fails startup**.
No automatic downgrade is permitted. SQLite startup validates the installed audit chain and refuses a missing or corrupted previously installed audit table; true pre-audit databases receive labeled `import_existing` baseline entries, not fabricated historical events. The audit has a 100,000-event ceiling; a mutation exceeding it rolls back and returns HTTP 507. The authenticated capability
response will report `reference_sessions.storage:
"sqlite_wal_local_disk"`; absent the setting it reports
`"process_memory_only"`. The SQLite mode additionally advertises `reference_sessions.mutation_audit: "transactional_sqlite_sha256_chain_offline_only"`; in-memory mode advertises `"none"`. See the [audit verification guide](nbos-sqlite-audit.md). Do not log full request URLs with secrets or
store session credentials in Git.

## Reproducible local example

Install the pinned Python dependencies in [gateway/README.md](../gateway/README.md), start `gateway.nbos_reference:app` on `127.0.0.1:8765` with a generated `LRS_GATEWAY_API_TOKEN`, then run the following in the **same private terminal**. The session creation response contains a secret; do not log or share it.

```sh
response=$(curl -fsS -H "Authorization: Bearer $LRS_GATEWAY_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"ttl_seconds":120}' http://127.0.0.1:8765/sessions)
export NBOS_SESSION_ID=$(printf '%s' "$response" | python -c \
  'import json,sys; print(json.load(sys.stdin)["session_id"])')
export NBOS_SESSION_TOKEN=$(printf '%s' "$response" | python -c \
  'import json,sys; print(json.load(sys.stdin)["session_token"])')

curl -fsS -H "Authorization: Bearer $LRS_GATEWAY_API_TOKEN" \
  -H "X-NBOS-Session-Token: $NBOS_SESSION_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"source":"/local.set --name=x --value=7\n/local.add --name=x --value=3","expected_version":0}' \
  "http://127.0.0.1:8765/sessions/$NBOS_SESSION_ID/execute"

curl -fsS -H "Authorization: Bearer $LRS_GATEWAY_API_TOKEN" \
  -H "X-NBOS-Session-Token: $NBOS_SESSION_TOKEN" \
  "http://127.0.0.1:8765/sessions/$NBOS_SESSION_ID"

curl -fsS -X DELETE -H "Authorization: Bearer $LRS_GATEWAY_API_TOKEN" \
  -H "X-NBOS-Session-Token: $NBOS_SESSION_TOKEN" \
  "http://127.0.0.1:8765/sessions/$NBOS_SESSION_ID"
unset NBOS_SESSION_ID NBOS_SESSION_TOKEN
```

The Python tests in `tests/test_nbos_session_store.py`, `tests/test_nbos_session_http.py`, `tests/test_nbos_sqlite_sessions.py`, and the **actual HTTP server restart** suite `tests/test_nbos_sqlite_live_restart.py`, plus real Axios/Uvicorn tests in `tests/nbosReference.real.integration.cjs`, verify the exact supported behavior. Passing them does **not** certify production multi-tenancy, live identity, multi-host failover, independent security assessment, real LRS-agent integration or full NBCL functionality.


## Experimental service-principal ownership

When the scoped service registry described in [the gateway guide](../gateway/README.md)
is configured, the reference adapter binds every new session to the authenticated
service ID supplied by the middleware, not to any client identity header or JSON
property. Each subsequent read, execute and revoke must present both the same
service identity and the independent session secret. An ownership mismatch
returns the same 404 error as an unknown session or invalid session secret.
Route capabilities are still required before a request reaches the session store.

Both memory and SQLite stores enforce ownership inside their existing serialized
operation boundary. SQLite adds a nullable owner column under a write transaction;
old sessions stay unowned and cannot be claimed by a scoped identity. Legacy
bearer mode can access only unowned sessions, not identity-bound sessions.

Deployment prerequisites: stop every old worker before upgrading the SQLite
schema, and do not run or roll back to an older binary against this database.
Earlier binaries ignore the owner column and do not enforce ownership once
running. The capacity/schema hardening upgrade sets SQLite `user_version=2`;
previous audit-aware binaries that accept only markers 0 and 1 reject this
marker on fresh startup. This is a compatibility guard, not a fence against
already-running workers, arbitrary older code or direct database access. Back up
the database consistently and allow legacy sessions to expire rather than
reassigning them. Treat service IDs as stable, never-recycled identities; reusing
an ID can restore access to sessions associated with that ID if the secret is
also known. Session capacity remains globally bounded at 32 (per process in
memory or per database in SQLite), with an additional fixed cap of eight active
sessions per scoped service ID. The legacy unowned mode retains its original
global capacity behavior. The owner cap is checked after expiry pruning, inside
the same lock or SQL write transaction as allocation; a cap rejection returns
HTTP 429 with `session_owner_capacity_exceeded`. Revocation and expiry release
capacity. This is not a guaranteed reservation or request-rate limiter. The existing
metadata-only audit chain does not authenticate ownership or register contents;
the owner column is protected by local filesystem custody, not signed attestation.

This is service-level session isolation within one trusted host, not enterprise
tenant isolation, federated user identity, distributed authorization or a
production security certification. The new regression suite includes both stores,
legacy-schema migration, restart persistence and ASGI identity-header spoofing;
all four committed methods passed locally; combined CI and live TCP validation remain pending.

Local evidence at `b52376c2494133e53c6f60f6b30172e788f3dbc1`: Python 3.13.5,
SQLite 3.46.1, FastAPI 0.128.2 and HTTPX 0.28.1 on Linux. Three storage
methods passed in 0.053 seconds; the complete four-method ownership suite,
including actual in-process ASGI requests, passed in 0.243 seconds. All nine
local Python source/test files used in this suite were matched to their remote
Git blob hashes. No full repository or reverse-proxy certification is implied.

```sh
python -m unittest discover -s tests -p 'test_nbos_session_ownership.py' -v
```

## Capacity and schema regression

The schema migration adds an owner index and records version 2 in one write
transaction; marker 2 with a missing owner column fails startup rather than
silently recreating it. Future unknown markers are rejected. The audit schema
and checkpoint hash format are unchanged. Before rollout stop all workers,
retain a consistent backup, and do not manually reset the version marker.

```sh
python -m unittest discover -s tests -p 'test_nbos_session_capacity_schema.py' -v
```

These regression methods cover concurrent allocation, release on expiry and
revocation, legacy global limits, audit consistency and schema rejection.
Full runtime and CI validation of this change are pending.


## Bounded SQLite worker execution

SQLite session operations share a process-local executor with four worker
threads and at most 32 submitted operations (running plus queued). Submissions
above this limit return HTTP 503 with `reference_storage_busy`; runtime
SQLite SQLITE_BUSY errors use the same fixed code. Other database errors are
not reclassified as capacity errors. The existing SQLite busy timeout remains
in effect. These are conservative defaults, not measured throughput targets.

The worker lease belongs to the underlying concurrent future, not the HTTP
awaiter. Cancellation marks a queued operation abandoned so it is skipped
if it has not begun when dequeued. Its lease remains held until dequeue,
preventing repeated cancellation from accumulating an unbounded executor
queue. An operation that has already started may still commit, even if its
caller is cancelled. Clients must reconcile uncertain outcomes by inspecting
session version/state when possible; do not blindly retry a mutation.
The executor bounds submissions per interpreter, not across hosts or process
workers. It is not a hard transaction deadline, distributed queue, or
guarantee of rollback on disconnect. Quiesce workers before maintenance.

Local executable evidence: four committed tests in
`tests/test_storage_workers.py` passed in 0.015 seconds on Python 3.13.5.
The tested implementation and test Git blob hashes match
`f57e5e9493025524fead3761a80775a8c7c26f78` and
`19fc886676d0b166761377d803dcec483d66f46f`. The separate SQLite transaction
integration tests and full repository CI remain pending.

```sh
python -m unittest discover -s tests -p 'test_storage_workers.py' -v
python -m unittest discover -s tests -p 'test_nbos_sqlite_workers.py' -v
```
