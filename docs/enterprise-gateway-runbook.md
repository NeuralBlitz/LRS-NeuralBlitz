# Enterprise gateway operational runbook

Status: pre-production, local reference service. This document is an operator procedure, not a release certification.

## Release authorization

- Record the exact candidate commit and verify all four production quality jobs: extension regression, Python API/ASGI/live TCP, real NBOS client integration, and Compose security.
- Verify the repository audit and VSIX candidate workflows separately. Skipped tests or resolver failures are not evidence of a passing gate.
- Use the pinned Python 3.11 gateway requirements and `python -m pip check`. Keep the optional checkpoint signer isolated unless needed.
- Do not treat a successful merge as deployment authorization. Capture actual environment and artifact hashes.

## Local service boundaries

- Use loopback binding and a trusted external ingress if remote access is required. Configure TLS, connection limits and independent authentication controls at ingress.
- Provision high-entropy credentials outside Git. Prefer the scoped service registry; omit the legacy token when operating in scoped mode.
- Allocate least-privilege route capabilities. Do not recycle service IDs. Session access requires owner and independent session secret.
- Stop older workers before schema migrations; marker 2 is a fresh-start compatibility guard, not a fence against already-running old binaries.

## Saturation and uncertainty

| Signal | Operator response |
| --- | --- |
| 401 | Verify credential provisioning; do not log the credential. |
| 403 | Review the requested route capability and service identity. |
| 404 session_unavailable | Treat owner/secret/expiry/absence as indistinguishable. |
| 409 session_version_conflict | Read current version before deciding on another mutation. |
| 429 | Reduce concurrent demand; retry only with bounded backoff. |
| 503 reference_storage_busy | Investigate SQLite contention and outstanding work; do not blindly replay mutations. |
| 507 reference_audit_full | Stop mutation attempts and preserve evidence; do not delete journal entries. |

Cancellation is not rollback. A running SQLite transaction may commit after its caller disconnects. Reconcile uncertain execute outcomes with the session version and state. An uncertain create may leave an undisclosed session secret; let its bounded TTL expire rather than assume it failed.

## Backup and recovery

1. Stop accepting writes and quiesce all workers before migration or recovery.
2. Use SQLite's consistent backup mechanism; never copy only the live main DB file while WAL writers are active.
3. Retain database and signed checkpoints under independent trusted custody. Protect keys and paths.
4. Verify a restored copy with the audit verifier and separately supplied trusted checkpoint/public key/signature.
5. Verify expected session versions and configuration before reopening traffic. A valid journal prefix is not proof that register state or ownership is authentic.
6. Record restoration evidence, actual elapsed time and observed data loss; do not claim an RTO/RPO until measured.

## Operational evidence

Existing per-instance telemetry excludes request content and credentials but does not include server/proxy failures outside the middleware. Keep other logging sinks independently secured. Bound log volume and retain logs according to operator policy.

Record workload shape, request count, failure classifications, concurrency, latency and environment when testing capacity. Default limits are conservative configuration decisions, not throughput guarantees.

## Related contracts

- [Gateway operator guide](../gateway/README.md)
- [Reference session lifecycle](nbos-reference-sessions.md)
- [Signed checkpoints](nbos-signed-checkpoints.md)
- [Startup integrity](nbos-startup-integrity.md)
- [Production readiness](production-readiness.md)

The separately proposed health probe, preflight, reconciliation, backup and drain interfaces must be reviewed and merged before operators rely on them. None of these procedures establishes public-ingress security, OIDC, tenant isolation, disaster recovery objectives or a production SLA.
