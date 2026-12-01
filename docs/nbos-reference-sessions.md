# NBOS reference sessions — bounded, expiring process-local state

**Status: pre-production, local development only.** This optional feature belongs exclusively to the separate [NBOS reference adapter](nbos-readonly-reference.md), not the main Python gateway. It supports only the [finite NBCL subset](nbcl-bounded-execution.md). It is **not** a NeuralBlitz agent runtime, production identity system, distributed session database, or general-purpose execution engine.

The original `POST /execute` remains stateless and allocates fresh registers for each request. New session endpoints preserve explicitly authorized register values **across requests in one process**, but only until revocation, expiry, or restart.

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
- **Single-process only:** a process-local `asyncio.Lock` serializes mutations and expected-version checks. All state vanishes on restart; multiple Uvicorn workers or hosts cannot share session records. This is **not durable storage, RBAC, a user directory, cross-process coordination, rate limiting, TLS or an internet-facing service**.
- **User interface:** the typed `NBOSClient` methods are available to programmatic extension callers; the VS Code command UI does not yet offer interactive session management. Session secrets are held in the explicit returned lease object, not placed in VS Code settings, logs or a repository file.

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

The Python tests in `tests/test_nbos_session_store.py` and `tests/test_nbos_session_http.py`, plus real Axios/Uvicorn tests in `tests/nbosReference.real.integration.cjs`, exercise the exact limited behavior. Passing them does **not** certify production multi-tenancy, live identity, process restart recovery, independent security assessment, real LRS-agent integration or full NBCL functionality.
