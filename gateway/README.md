# Experimental FastAPI Gateway — isolated installation and auth contract

**Pre-production.** The root `main.py` contains a small API prototype. These pinned requirements install only the standard FastAPI/ASGI stack: they intentionally do not install the missing `lrs_agents` Gitlink, research/AI components, backend model service, cloud systems, or VS Code extension.

## Reproduce the isolated gateway environment

Python **3.11** is the CI baseline. From the repository root:

```sh
python3.11 -m venv .venv-gateway
. .venv-gateway/bin/activate
python -m pip install -r gateway/requirements-pinned.txt
python -m unittest discover -s tests -p 'test_gateway_asgi_integration.py' -v
```

Run the [real-process smoke test](../docs/gateway-nbos-boundary.md) to verify that Uvicorn actually starts on loopback, enforces Bearer authentication, and returns honest 404 errors for the NBOS routes not implemented by this gateway:

```sh
python -m unittest discover -s tests -p 'test_gateway_live_process.py' -v
```

All direct/transitive packages in `requirements-pinned.txt` have explicit versions; **hash-pinned artifacts and a cross-platform lock are not yet provided**. Use the CI job for an actual installation validation. The repository-root `pyproject.toml` / `uv.lock` still describe a historical empty workspace, **not** the gateway installation, and should not be presented as sufficient dependencies.

## Dependency compatibility and release gate

The production gate run [47055947147](https://github.com/NeuralBlitz/LRS-NeuralBlitz/actions/runs/47055947147)
failed before Python runtime tests: FastAPI 0.128.2 required Starlette
>=0.40.0,<0.51.0, conflicting with the independently upgraded Starlette 1.3.1.
The extension and Compose jobs passed; the Python and real-client jobs did not
execute their tests.

The proposed repair pins FastAPI 0.136.3 while retaining Starlette 1.3.1.
FastAPI added Starlette 1.x support in 0.133.0 (see the
[upstream release history](https://fastapi.tiangolo.com/release-notes/#01330-2026-02-24)).
This is a targeted compatibility upgrade, not a claim that all dependencies
are vulnerability-free or that this new combination has passed runtime tests.

Validate coupled dependency updates together in a clean Python 3.11 environment:

```sh
python3.11 -m venv .venv-gateway-check
. .venv-gateway-check/bin/activate
python -m pip install --disable-pip-version-check -r gateway/requirements-pinned.txt
python -m pip check
python -m pip install --disable-pip-version-check -r gateway/requirements-checkpoint-signing.txt
python -m pip check
python -m unittest discover -s tests -p 'test_*.py' -v
```

The production workflow also exercises the real NBOS client against a live
gateway and reference server. Require both Python jobs and the remaining
production gates to pass on the proposed merge revision before release.
A dependency resolver failure or skipped test is not successful validation.
Do not automatically roll back security-sensitive dependencies merely to make
the resolver pass.

## Separate read-only NBOS reference adapter

A distinct, opt-in [NBOS protocol reference](../docs/nbos-readonly-reference.md) can be launched using `python -m uvicorn gateway.nbos_reference:app --host 127.0.0.1 --port 8765 --no-access-log`. It shares the same bearer-token validation and bounded-body middleware but implements **only** read-only status, system introspection, three standalone pure commands (`/status`, `/help`, bounded integer `/calc`), and prevalidated short inline programs supporting at most eight request-local integer registers with no state persisted between requests. It is intentionally **not** a full NBCL engine, agent boot service, debugger or replacement for this gateway. Review the [finite subset contract](../docs/nbcl-bounded-execution.md) before sending any source. A distinct [reference session lifecycle](../docs/nbos-reference-sessions.md) is opt-in through its own `/sessions` routes and independent session secret: at most 32 in-memory leases per process, 30–900-second absolute TTL, optimistic versioned updates and immediate revocation. The in-memory default has no durability. An explicitly selected [owner-only SQLite WAL mode](../docs/nbos-reference-sessions.md) persists bounded session state across process restarts and serializes same-host commits using SQLite transactions; the SQLite variant also records metadata-only mutation events in the same SQL transactions and includes a local [read-only hash-chain verifier](../docs/nbos-sqlite-audit.md). An [operator-run retained-checkpoint CLI](../docs/nbos-audit-checkpoints.md) can separately anchor a journal prefix and detect some rollback/rewrite attacks; it does not upload or independently protect the checkpoint. An optional, separately pinned [offline Ed25519 checkpoint signer](../docs/nbos-signed-checkpoints.md) encrypts the signer key and verifies detached signatures using a separately supplied trusted public key; no signer keys or crypto dependencies are loaded into the gateway by default. This is **not** an immutable or automatically published audit trail; there is still no external identity, cross-host coordination or production deployment security. Its Python ASGI tests and real Axios-to-Uvicorn integration test are separate from this gateway's negative compatibility test.

## Experimental scoped service identities

For root-mounted HTTP deployments, set `LRS_GATEWAY_SERVICE_IDENTITIES` to a JSON
object mapping service IDs to records with exactly `token_sha256` (lowercase
SHA-256 hex) and `capabilities` (array of explicit names). Generate unique
high-entropy credentials with `secrets.token_urlsafe(48)`; distribute them
securely to the corresponding service and retain only their SHA-256 digests
in the registry. Do not use human passwords or commit credentials or live
registries. Registry presence disables the legacy bearer token entirely;
an empty or invalid registry yields HTTP 503 rather than falling back.

Example registry shape (placeholder digest, not a working credential):

```json
{"monitor":{"token_sha256":"<64 lowercase hexadecimal characters>","capabilities":["status","discover"]}}
```

The exact allowlist is in `gateway/service_identity.py`:

- `discover`, `status`, `introspect`: discovery and read-only status operations.
- `execute`, `analyze`, `workflow`: distinct execution/analysis route permissions.
  A grant does not implement an otherwise unavailable backend.
- `session.create`, `session.read`, `session.execute`, `session.revoke`: separate
  route permissions. Sessions additionally require the creating service identity
  and an independent session secret; see [ownership and migration](../docs/nbos-reference-sessions.md).
  This is not tenant isolation.

Unknown routes, WebSockets, mounted paths, wildcard capabilities and malformed
registries are denied in scoped mode. The existing public GET / remains public.
The authenticated immutable principal is attached to the internal ASGI scope;
client identity headers are not consulted. HTTP 401 denotes missing/invalid
credentials, HTTP 403 insufficient route capability, and HTTP 503 invalid
registry configuration.

This is an experimental static service-credential provider, not an OIDC
implementation, user RBAC, tenant isolation, centralized secret management,
or production identity certification. Registry removal restores development
mode, so protect the service environment; deployments should omit the legacy
token entirely. Rotation and revocation require operator-managed configuration
updates and coordinated service restart. Distinct deployments should use
distinct credentials. Full integration and CI validation are pending.

## Authenticated HTTP workload admission

Each gateway middleware instance admits at most 32 concurrent authenticated
HTTP requests, including at most eight for any one scoped service ID.
The shared legacy credential is subject to the global limit only. Requests
that exceed capacity return HTTP 429 with `Retry-After: 1` and
`Cache-Control: no-store` before reading the request body. The retry value
is advisory, not a guaranteed wait time. There is no application admission
queue. Leases are released on normal return, exceptions and cancellation;
inactive identity counters are discarded.

This is a per-instance concurrency limit, not a requests-per-second limiter,
distributed quota, fairness reservation, or downstream execution deadline.
Unauthenticated traffic, the public homepage, and legacy WebSockets are
outside this admission mechanism. Upstream server/proxy connection and header
limits remain necessary. Cancellation releases the HTTP lease, but detached
or already running thread-pool work may continue. Deployments must independently
bound such work, downstream execution duration and worker counts.

Local isolated validation: all four committed tests in
`tests/test_request_admission.py` passed in 0.015 seconds on Python 3.13.5.
The reconstructed source and test Git blob hashes matched the repository
(`d957c2cd7929779ce6298b94c90e5101484a894b` and
`e733e53f9253512eaf166c42ac888ffcf3455808`). This does not establish full
middleware, live TCP, multi-worker or production load-test results.
The separate ASGI integration regressions require execution.

## HTTP request telemetry and correlation

The shared gateway middleware attaches a newly generated 32-character hexadecimal
`X-Request-ID` to HTTP response starts passing through this middleware, replacing
any existing response correlation header. Incoming client IDs are not trusted.
The in-memory telemetry instance records active requests, status classes,
completion/cancellation/error outcomes and cumulative monotonic duration.
Counters have fixed category cardinality; snapshots are detached copies for
in-process diagnostics. No public metrics endpoint or durable store is added.

Set `LRS_GATEWAY_REQUEST_LOGGING=1` before starting the process and configure
the Python logger `gateway.requests` at INFO to emit optional JSON records.
The fixed fields are event, request_id, status_class, outcome and duration_ns.
No URL, query, request body, identity, credential or exception message is
included. Other server/application loggers are outside this privacy contract.
Logging is disabled by default; production operators must bound log volume
and use a nonblocking or bounded sink. Exceptions from the log sink do not
replace the application result.

A completed outcome means the wrapped application returned normally after a
final response-body message was accepted by ASGI send; it does not prove
client receipt. Status classes describe successfully forwarded response starts,
not necessarily complete requests. Responses generated outside the middleware
(e.g. outer exception handling or server/proxy rejection) may lack correlation
and are not observed. WebSockets and lifespan messages are not measured.
Metrics are per middleware instance, reset on restart, and do not replace
distributed tracing, latency histograms, liveness/readiness or external monitoring.

Local validation: four committed telemetry-module tests passed in 0.010 seconds
on Python 3.13.5. Exact source/test Git blob matches:
`678a6f8546479bedf1a0a2efeb54007ffeef6e68` and
`9ce136c95ec777a490ca79163a8b8fd6ce0ff373`.
The separate gateway integration regression and full CI remain unverified.

## Local authenticated requests

Set a unique bearer token, generated outside the repository, with at least 32 ASCII characters (do not check it into Git or expose it in logs). For example:

```sh
export LRS_GATEWAY_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn main:app --host 127.0.0.1 --port 8000 &
LRS_GATEWAY_PID=$!
```

In the **same shell**, where the generated token is still available, query the gateway (the retries cover local startup):

```sh
curl --retry 5 --retry-connrefused --retry-delay 1 -fsS \
  -H "Authorization: Bearer ${LRS_GATEWAY_API_TOKEN}" \
  http://127.0.0.1:8000/api/integration/status

# Stop the process when finished:
kill "$LRS_GATEWAY_PID"
```

Only `GET /` (the static pre-production page) is public. **Every other HTTP path**, including OpenAPI/docs and dynamically registered routes, requires a matching Bearer token; WebSocket handshakes are checked by the same ASGI guard. If the token is missing or malformed, the API responds **503**; if configured but absent/incorrect, **401** with `WWW-Authenticate: Bearer`. The guard uses constant-time comparison, does not log tokens, and is not OAuth, JWT, RBAC, mTLS or production identity management. Authenticated HTTP requests are now bounded to **1 MiB (1,048,576 bytes)** before JSON parsing, including streamed/chunked bodies; oversized requests return **413** and authenticated requests with invalid Content-Length headers return **400**. This does not provide rate limiting, request timeouts, or a public DoS defense.

The versioned authenticated `GET /nbos/v1/capabilities` route returns `protocol: "nbos/1"`, `compatible: false`, and `operations: []`. This is **negative discovery** for the actual VS Code NBOS client; it cannot execute or debug through the gateway. A successful discovery HTTP response is not evidence of functional compatibility.

The gateway does not instantiate `OpenCodeTool` during startup (the pinned helper probes external executables), and it does not import experimental benchmark or enterprise modules by default. Opting in with `LRS_ENABLE_EXPERIMENTAL_ROUTES=1` loads those unreviewed modules and fails startup if their dependencies are absent; keep that switch unset in ordinary development. See the [pinned dependency source audit](../docs/audits/lrs-submodule-runtime-compatibility.md).

The endpoint status remains `integration_verified: false`: successful authentication only proves access to a **prototype gateway**, not LRS backend availability. The workflow endpoint returns **503** when components are unavailable and **501** when a valid task request cannot be executed. The CI suite tests these behaviors through the real ASGI application without an external server or network call.

**Operational boundary:** Run only on loopback in a trusted development environment. Do not expose port 8000, enable optional experimental routes, or deploy behind a public ingress without a completed security review, TLS, secret rotation, broader resource limits, rate limiting, audit controls and a backend integration contract. `LRS_ENABLE_EXPERIMENTAL_ROUTES=1` may register additional unreviewed endpoints and must remain unset.

See [production readiness](../docs/production-readiness.md) and [README evidence audit](../docs/readme-claim-audit.md).
