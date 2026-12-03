# Enterprise integration acceptance checklist

This checklist describes required evidence, not completed validation. It applies to the draft wave based on dependency repair PR #103 and the earlier enterprise integration candidate #139.

## Baseline

- Confirm the corrected requirement files pass the offline pin policy and the actual isolated resolver.
- Require the complete Python, extension, real-client and Compose production workflow to finish successfully.
- Confirm the repository audit and VSIX candidate workflow on the same tested revision.
- Do not treat a queued, absent or skipped workflow as a pass.

## Shared-file consolidation

- Combine session-store changes with quota, ownership, expiry, corruption and transaction rollback tests.
- Combine gateway middleware changes with authorization, request framing, admission cleanup and telemetry tests.
- Combine client changes with endpoint scope, credential header, response contract and real TCP integration tests.
- Combine backup and checkpoint changes with custody, reconciliation, failure cleanup and restoration tests.
- Combine VSIX verifier changes with duplicate member, path, entry-type and expanded-size checks.

Retarget draft PRs after the baseline repair is merged, review overlaps, and run the combined candidate on the current main base. Never close original PRs as integrated without confirming their intended changes and regression coverage are present.

## Release evidence

- Record tested commit, toolchain versions, dependency inventory and artifact checksums.
- Exercise controlled failure and recovery, including uncertain mutation outcomes after cancellation.
- Report measured latency and throughput with workload and environment details.
- Distinguish local reference behavior from distributed service guarantees, production deployment, security certification and an SLA.

Any exception to these requirements must be explicitly documented; this checklist itself authorizes no deployment or merge.
